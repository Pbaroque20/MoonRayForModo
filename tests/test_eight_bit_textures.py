# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay's own way with 8-bit images (the Source Override native.eight_bit_textures): an 8-bit sRGB image kept 8-bit
(maketx -d uint8, no colour conversion, '.srgb8' in its name) and its Image Map's gamma on, so MoonRay (and XPU2)
linearize it as they read it. An 8-bit image of values (a normal map, roughness) is kept 8-bit too, '.data8' in its
name and its gamma off. Everything else is made 32-bit float and linearized beforehand, its gamma off, as before.
A tester's Enterprise: 520 4K tiles as float, MoonRay's texture cache thrashing. Sponza: 67 8-bit maps of values packed as
32-bit float, 4.6 GB, most of the time its images took."""
import pathlib
import struct
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import graph as shader_tree, native, nodes, textures  # noqa: E402


class Converted:
    """textures._prepare with its converter caught: the maketx arguments and the target, nothing run."""

    def __init__(self, folder):
        self.args = None
        self.folder = folder

    def __enter__(self):
        def convert(args, staged, target, source, runtime):
            self.args, self.target = args, target
            pathlib.Path(target).write_bytes(b'tx')
        self.patches = [mock.patch.object(textures, '_convert', convert),
                        mock.patch.object(textures, 'cache_root', lambda: pathlib.Path(self.folder)),
                        mock.patch.object(native, 'tool', lambda name, *rest: pathlib.Path(self.folder) / name),
                        mock.patch('moonray_modo.conversions.run', lambda key, work: work())]
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in self.patches:
            p.stop()


class EightBit(unittest.TestCase):
    def setUp(self):
        self.held = tempfile.TemporaryDirectory()
        self.folder = pathlib.Path(self.held.name)
        self.image = self.folder / 'wood.png'
        self.image.write_bytes(b'png')

    def tearDown(self):
        self.held.cleanup()

    def prepared(self, on=True, eight=True, **named):
        # A cache of its own each time: a texture made before is taken as it is, and nothing would be converted.
        cache = pathlib.Path(tempfile.mkdtemp(dir=self.folder))
        with mock.patch.object(native, 'eight_bit_textures', lambda: on), \
                mock.patch.object(textures, 'eight_bit', lambda source: eight), Converted(cache) as caught:
            path = textures._prepare(self.image, **named)
        return path, caught.args

    def test_an_8_bit_srgb_image_is_kept_8_bit_and_read_with_gamma(self):
        path, args = self.prepared(srgb=True, native8=True)
        self.assertIn('.srgb8', path)
        self.assertEqual(textures.native_gamma(path), '1')
        self.assertEqual(args[args.index('-d') + 1], 'uint8')
        self.assertNotIn('--colorconvert', args)

    def test_as_before_where_it_does_not_apply(self):
        for named, on, eight in [(dict(srgb=True, native8=True), False, True),     # the override off
                                 (dict(srgb=True, native8=True), True, False),     # a 16-bit or float image
                                 (dict(srgb=False, native8=True), False, True),    # a map of values, the override off
                                 (dict(srgb=False, native8=True), True, False),    # one of 16 bits or float
                                 (dict(srgb=False, native8=False), True, True),    # a caller that writes no gamma
                                 (dict(srgb=False, native8=True, mipmaps=False), True, True),
                                 (dict(srgb=True, native8=False), True, True),
                                 (dict(srgb=True, native8=True, light=True), True, True)]:  # a light's image
            path, args = self.prepared(on=on, eight=eight, **named)
            self.assertNotIn('.srgb8', path, named)
            self.assertNotIn('.data8', path, named)
            self.assertEqual(textures.native_gamma(path), '0', named)
            self.assertEqual(args[args.index('-d') + 1], 'float', named)

    def test_an_8_bit_map_of_values_is_kept_8_bit_and_read_without_gamma(self):
        for named in (dict(srgb=False), dict(srgb=True, color_space='raw'), dict(srgb=True, color_space='linear'), dict(color_space='(none)')):
            path, args = self.prepared(native8=True, **named)
            self.assertIn('.data8', path, named)
            self.assertEqual(textures.native_gamma(path), '0', named)
            self.assertEqual(args[args.index('-d') + 1], 'uint8', named)
            self.assertNotIn('--colorconvert', args, named)

    def test_an_ocio_colour_space_is_still_made_float(self):
        config = self.folder / 'config.ocio'
        config.write_text('ocio')
        token = textures._policy.set({'config': str(config)})
        try:
            path, args = self.prepared(native8=True, color_space='ACEScct')
        finally:
            textures._policy.reset(token)
        self.assertEqual(args[args.index('-d') + 1], 'float')
        self.assertIn('--colorconvert', args)
        self.assertNotIn('.data8', path)

    def again(self, cache, image=None, on=True, **named):
        with mock.patch.object(native, 'eight_bit_textures', lambda: on), \
                mock.patch.object(textures, 'eight_bit', lambda source: True), Converted(cache) as caught:
            return textures._prepare(image or self.image, native8=True, **named), caught.args

    def test_one_made_float_before_is_taken_as_it_is(self):
        # A scene's images made by 0.6.5.1 hold the same values: nobody waits for them a second time.
        cache = pathlib.Path(tempfile.mkdtemp(dir=self.folder))
        before, args = self.again(cache, on=False)
        self.assertEqual(args[args.index('-d') + 1], 'float')
        after, args = self.again(cache)
        self.assertEqual((after, args), (before, None))
        # An sRGB one is not (its colours were turned linear beforehand), nor a half written, empty one.
        self.assertNotEqual(self.again(cache, srgb=True)[0], self.again(cache, srgb=True, on=False)[0])
        pathlib.Path(before).write_bytes(b'')
        after, args = self.again(cache)
        self.assertIn('.data8', after)
        self.assertEqual(args[args.index('-d') + 1], 'uint8')

    def test_a_udim_set_of_values(self):
        for tile in (1001, 1002):
            (self.folder / ('bump.%d.png' % tile)).write_bytes(b'png')
        wanted = self.folder / 'bump.<UDIM>.png'
        cache = pathlib.Path(tempfile.mkdtemp(dir=self.folder))
        path, args = self.again(cache, wanted)
        self.assertRegex(path, r'\.data8.tile\.<UDIM>\.tx$')
        self.assertEqual(args[args.index('-d') + 1], 'uint8')
        self.assertEqual(textures.native_gamma(path), '0')
        self.assertEqual(sorted(p.name for p in pathlib.Path(path).parent.iterdir()), ['tile.1001.tx', 'tile.1002.tx'])
        # A set made float before, whole: taken as it is. With a tile of it missing: made anew.
        cache = pathlib.Path(tempfile.mkdtemp(dir=self.folder))
        before, _ = self.again(cache, wanted, on=False)
        self.assertNotIn('.data8', before)
        self.assertEqual(self.again(cache, wanted), (before, None))
        (pathlib.Path(before).parent / 'tile.1002.tx').unlink()
        self.assertIn('.data8', self.again(cache, wanted)[0])

    def test_an_image_heights_are_read_from_is_made_float_as_before(self):
        # From one texel to the next a smaller level's rounding is a slope: a bump or a displacement keeps its 32 bits.
        path, args = self.prepared(srgb=False, native8=textures.COLOURS)
        self.assertNotIn('.data8', path)
        self.assertEqual(args[args.index('-d') + 1], 'float')
        path, args = self.prepared(srgb=True, native8=textures.COLOURS)   # an sRGB one is kept 8-bit, as it was
        self.assertIn('.srgb8', path)

    def test_a_roughness_map_and_a_bump_of_one_image_are_two_textures(self):
        # What the last look found (_READY) is held by what was asked.
        cache = pathlib.Path(tempfile.mkdtemp(dir=self.folder))
        with mock.patch.object(native, 'eight_bit_textures', lambda: True), mock.patch.object(textures, 'eight_bit', lambda source: True), \
                mock.patch.dict(textures._READY, clear=True), Converted(cache):
            for _ in range(2):
                values = textures.prepare(self.image, False, native8=True)
                heights = textures.prepare(self.image, False, native8=textures.COLOURS)
                self.assertIn('.data8', values)
                self.assertNotIn('.data8', heights)

    def asked(self, write):
        """How each image was asked for as a material was written: {its file's name: native8}."""
        found = {}

        def prepare(source, srgb, mipmaps, color_space, light, native8, alpha):
            found[pathlib.Path(source).name] = native8
            return str(source)
        with mock.patch.object(textures, '_prepare', prepare), mock.patch.object(textures, 'missing', lambda source: False), \
                mock.patch.dict(textures._READY, clear=True):
            write()
        return found

    def file(self, name):
        path = self.folder / name
        path.write_bytes(b'png')
        return str(path)

    def test_the_shader_trees_layers_ask_by_their_effects(self):
        layers = [{'effect': effect, 'path': self.file(effect + '.png'), 'kind': 'imageMap', 'blend': 'normal', 'opacity': 1, 'coordinate_key': 'uv'}
                  for effect in ('rough', 'normal', 'metallic', 'bump', 'coatBump', 'displace')]
        asked = self.asked(lambda: shader_tree.bindings({'layers': layers, 'displacement_distance': .1}, 0, []))
        self.assertEqual(asked, {'rough.png': True, 'normal.png': True, 'metallic.png': True, 'bump.png': textures.COLOURS,
                                 'coatBump.png': textures.COLOURS, 'displace.png': textures.COLOURS})

    def test_a_graphs_images_ask_by_what_they_feed(self):
        def image(name):
            return {'type': 'image', 'parameters': {'file': self.file(name), 'srgb': False, 'uv_map': 'Texture'}, 'inputs': {}}
        graph = nodes.new()
        graph['nodes'].update(img=image('height.png'), rough=image('rough.png'),
                              bump={'type': 'bump', 'parameters': {'amplitude': .01}, 'inputs': {'height': 'img'}})
        graph['nodes']['surface']['inputs'].update(input_normal='bump', roughness='rough')
        material = {'node_graph': graph, 'color': [.5] * 3}
        self.assertEqual(self.asked(lambda: nodes.emit(material, '/test', [0], [], {})), {'height.png': textures.COLOURS, 'rough.png': True})
        # A displacement's own network: every image in it is a height.
        graph = nodes.new()
        graph['nodes'].update(img=image('height.png'), moved={'type': 'NormalDisplacement', 'parameters': {}, 'inputs': {'height': 'img'}})
        graph['displacement'] = 'moved'
        self.assertEqual(self.asked(lambda: nodes.emit({'node_graph': graph, 'color': [.5] * 3}, '/test', [0], [], {}, output='displacement')),
                         {'height.png': textures.COLOURS})

    def test_a_set_with_a_deeper_tile_is_made_float_whole(self):
        for tile in (1001, 1002):
            (self.folder / ('bump.%d.png' % tile)).write_bytes(b'png')
        cache = pathlib.Path(tempfile.mkdtemp(dir=self.folder))
        with mock.patch.object(native, 'eight_bit_textures', lambda: True), Converted(cache) as caught, \
                mock.patch.object(textures, 'eight_bit', lambda source: '1002' not in str(source)):
            path = textures._prepare(self.folder / 'bump.<UDIM>.png', native8=True)
        self.assertNotIn('.data8', path)
        self.assertEqual(caught.args[caught.args.index('-d') + 1], 'float')

    def test_the_old_float_texture_is_not_taken_for_the_new(self):
        on, _ = self.prepared(srgb=True, native8=True)
        off, _ = self.prepared(on=False, srgb=True, native8=True)
        self.assertNotEqual(pathlib.Path(on).name.split('.')[0], pathlib.Path(off).name.split('.')[0])

    def test_eight_bit_by_its_kind(self):
        self.assertTrue(textures.eight_bit(self.folder / 'x.jpg'))
        for name in ('x.exr', 'x.hdr', 'x.tx'):
            self.assertFalse(textures.eight_bit(self.folder / name))

    def test_a_png_is_asked_in_its_own_header(self):
        # No program is started for it: oiiotool for each of a scene's 135 took 4 s of every first preview.
        def png(name, depth, kind):
            path = self.folder / name
            path.write_bytes(b'\x89PNG\r\n\x1a\n' + struct.pack('>I4sIIBBBBB', 13, b'IHDR', 4096, 4096, depth, kind, 0, 0, 0) + b'\0\0\0\0')
            return path

        with mock.patch.object(textures.subprocess, 'run', side_effect=AssertionError('a program started')):
            for depth, kind in ((8, 2), (8, 6), (8, 0), (8, 3), (4, 3), (1, 0)):
                self.assertTrue(textures.eight_bit(png('eight-%d-%d.png' % (depth, kind), depth, kind)))
            for kind in (0, 2, 6):
                self.assertFalse(textures.eight_bit(png('sixteen-%d.PNG' % kind, 16, kind)))

    def test_a_png_that_is_none_is_left_to_oiiotool(self):
        path = self.folder / 'renamed.png'
        path.write_bytes(b'\xff\xd8\xff\xe0' + b'\0' * 60)
        said = mock.Mock(returncode=0, stdout='renamed.png : 64 x 64, 3 channel, uint8 jpeg')
        with mock.patch.object(native, 'tool', lambda name, *rest: self.folder / name), mock.patch.object(native, 'environment', lambda *a: {}), \
                mock.patch.object(textures.subprocess, 'run', return_value=said) as run:
            self.assertTrue(textures.eight_bit(path))
        run.assert_called_once()


if __name__ == '__main__':
    unittest.main()

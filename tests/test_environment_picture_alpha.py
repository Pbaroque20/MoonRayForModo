# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""An environment picture with an alpha channel (environment_layers.image_pixels, whole): its colours are the file's own,
whatever its alpha, as in Modo. A tester's 8K HDRI (2026-12-29) holds 200.1 in the alpha of every pixel: divided by it, the
environment came out black. The numbers called Modo's are its own renderer's, of the same pictures over the same colour. A
picture on a material follows the same rule there."""
import os
import pathlib
import re
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import cache_folder, environment_layers, environment_layout, environments, moonlightipr_scene, native, textures  # noqa: E402

RUNTIME = pathlib.Path(os.environ.get('MOONRAY_TEST_RUNTIME') or ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime')
TOOL = RUNTIME / 'oiiotool.exe'
COLOUR, UNDER = (.5, .25, .125), (.1, .2, .4)
WIDTH, HEIGHT = 16, 8


@unittest.skipUnless(TOOL.is_file(), 'needs the runtime oiiotool')
class PictureAlpha(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder = pathlib.Path(held.name)
        for patch in (mock.patch.object(native, 'tool', return_value=TOOL), mock.patch.object(textures, 'asset_path', side_effect=pathlib.Path),
                      mock.patch.object(cache_folder, 'kept', return_value=None), mock.patch.object(cache_folder, 'keep'),
                      mock.patch.object(environment_layout, 'cache_root', return_value=self.folder / 'cache')):
            patch.start()
            self.addCleanup(patch.stop)
        environment_layers._WHOLE.clear()
        self.addCleanup(environment_layers._WHOLE.clear)

    def picture(self, name, colour, alpha, clear=None):
        """A picture of one colour and alpha; clear: another colour, its left half's, whose alpha is 0 there."""
        whole = name.endswith(('.png', '.tga'))
        fill = ['--fill:color=%s,%r' % (','.join(map(repr, colour)), alpha), '%dx%d' % (4 * WIDTH, 4 * HEIGHT)]
        if clear:
            fill += ['--fill:color=%s,0' % ','.join(map(repr, clear)), '%dx%d' % (2 * WIDTH, 4 * HEIGHT)]
        subprocess.run([str(TOOL), '--create', '%dx%d' % (4 * WIDTH, 4 * HEIGHT), '4'] + fill + ['--chnames', 'R,G,B,A']
                       + (['--attrib', 'oiio:UnassociatedAlpha', '1', '-d', 'uint8'] if whole else ['-d', 'float'])
                       + ['-o', str(self.folder / name)], check=True, env=native.environment(RUNTIME), stdout=subprocess.PIPE)
        return self.folder / name

    def read(self, path, channel='use', srgb=False, size=(WIDTH, HEIGHT)):
        """[(colour, alpha)] of the picture's pixels as the layers are given them; alpha None where it has none to use."""
        pixels, alpha = environment_layers.image_pixels({'kind': 'image', 'path': str(path), 'srgb': srgb, 'image_channel': channel},
                                                        self.folder, *size)
        return [(pixels[3 * i:3 * i + 3], None if alpha is None else alpha[i]) for i in range(size[0] * size[1])]

    def shown(self, found, under=UNDER):
        """A pixel over a colour, as the layers are laid."""
        colour, alpha = found
        amount = 1.0 if alpha is None else alpha
        return [u + (c - u) * amount for u, c in zip(under, colour)]

    def near(self, found, wanted, within=1e-3, about=''):
        for a, b in zip(found, wanted):
            self.assertAlmostEqual(a, b, delta=within, msg='%s: %s, not %s' % (about, list(found), list(wanted)))

    def test_a_picture_shows_over_what_is_under_it_as_in_modo(self):
        modo = {1.0: (.5, .25, .125), .5: (.3, .225, .2625), 0.0: UNDER}
        for alpha, wanted in modo.items():
            for name in ('picture.exr', 'picture.tif'):
                found = self.read(self.picture(name, COLOUR, alpha))
                self.near(self.shown(found[0]), wanted, about='%s, alpha %s' % (name, alpha))
                self.near(self.shown(found[-1]), wanted, about='%s, alpha %s' % (name, alpha))

    def test_an_alpha_over_1_is_solid(self):
        for alpha in (2.0, 200.109344):
            colour, held = self.read(self.picture('picture.exr', COLOUR, alpha))[5]
            self.near(colour, COLOUR, about='alpha %s' % alpha)
            self.assertIsNone(held)

    def test_a_pngs_colours_are_as_stored(self):
        # 204, 102, 51 of 255 in sRGB, its alpha 128 of 255. Modo: (0.353, 0.1665, 0.215) used, (0.604, 0.1333, 0.0314) ignored.
        for name in ('picture.png', 'picture.tga'):
            path = self.picture(name, (.8, .4, .2), .5)
            self.near(self.shown(self.read(path, srgb=True)[5]), (.353, .1665, .215), .003, name)
            self.near(self.shown(self.read(path, 'ignore', srgb=True)[5]), (.604, .1333, .0314), .003, name)

    def test_an_alpha_that_is_ignored_changes_nothing(self):
        for alpha in (0.0, .5, 200.109344):
            colour, held = self.read(self.picture('picture.exr', COLOUR, alpha), 'ignore')[5]
            self.near(colour, COLOUR, about='alpha %s' % alpha)
            self.assertIsNone(held)

    def test_the_colour_of_clear_pixels_is_not_seen_at_their_edge(self):
        # Shrunk to three pixels across, the middle one is half clear (bright green in the file) and half COLOUR.
        path = self.picture('picture.exr', COLOUR, 1.0, clear=(0.0, 9.0, 0.0))
        middle, alpha = self.read(path, size=(3, 1))[1]
        self.assertAlmostEqual(alpha, .5, delta=.02)
        self.near(middle, COLOUR, .01)

    def environment(self, path, **own):
        """The picture over Modo's own environment material, as environments.read_environment gives the two."""
        stat = path.stat()
        shared = {'name': 'Environment', 'identity': 'environment1', 'intensity': 2.0, 'camera': True}
        layer = {'effect': 'envColor', 'groups': [], 'opacity': 1.0, 'blend': 'normal', 'invert': False}
        image = dict(shared, **layer, kind='image', path=str(path), mtime=stat.st_mtime_ns, size=stat.st_size, srgb=path.suffix != '.exr',
                     color_space='', image_channel='use', flips=[False] * 3, transformed=False, matrix=[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])
        return dict(shared, kind='stack', layers=[dict(image, **own), dict(shared, **layer, kind='constant', zenith=list(UNDER))])

    def test_a_picture_whose_alpha_hides_nothing_is_sent_whole(self):
        for name, colour, alpha in (('solid.exr', COLOUR, 1.0), ('over.exr', COLOUR, 200.109344), ('solid.png', (.8, .4, .2), 1.0)):
            sent = environment_layers.whole(self.environment(self.picture(name, colour, alpha)))
            self.assertEqual((sent['kind'], sent['image_channel'], sent['intensity'], sent['laid_out_from']), ('image', 'ignore', 2.0, str(self.folder / name)))
            told = subprocess.run([str(TOOL), '--no-autopremult', sent['path'], '--printstats'], env=native.environment(RUNTIME), stdout=subprocess.PIPE)
            told = ' '.join(told.stdout.decode().split())
            self.assertIn('%d x %d, 3 channel' % (4 * WIDTH, 4 * HEIGHT), told)
            found = [float(v) / (255 if name.endswith('.png') else 1) for v in told.split('Stats Avg:')[1].split('(')[0].split()]
            self.near(found, colour, about=name)

    def test_one_that_hides_something_is_laid_over_what_is_under_it(self):
        for name, colour, alpha, clear in (('half.exr', COLOUR, .5, None), ('part.exr', COLOUR, 1.0, (0.0, 1.0, 0.0)), ('half.png', (.8, .4, .2), .5, None)):
            environment = self.environment(self.picture(name, colour, alpha, clear))
            self.assertIs(environment_layers.whole(environment), environment, name)

    def test_only_an_untouched_picture_on_top_is_looked_through_and_once(self):
        path = self.picture('solid.exr', COLOUR, 1.0)
        with mock.patch.object(environment_layers, 'solid', return_value=True) as looked:
            for own in ({'opacity': .5}, {'blend': 'add'}, {'invert': True}, {'transformed': True}, {'corrections': {'gamma': 2.0}}, {'flips': [True, False, False]},
                        {'groups': [{}]}, {'effect': 'layerMask'}, {'image_channel': 'only'}):
                environment = self.environment(path, **own)
                self.assertIs(environment_layers.whole(environment), environment, own)
            self.assertFalse(looked.called)
            environment = self.environment(path)
            sent = [environment_layers.whole(environment) for _ in range(3)]
            self.assertEqual(looked.call_count, 1)
            self.assertEqual(sent[0], sent[2])
            # Clear Cache takes the copy: it is made again.
            pathlib.Path(sent[0]['path']).unlink()
            self.assertTrue(pathlib.Path(environment_layers.whole(environment)['path']).is_file())

    def test_moonray_and_moonlightipr_are_sent_it(self):
        environment = {'kind': 'stack', 'intensity': 1.0, 'layers': []}
        with mock.patch.object(environment_layers, 'whole', return_value={'kind': 'constant', 'intensity': 1.0, 'zenith': [.25, .5, .75]}) as whole:
            lines = []
            environments.emit([environment], lines)
            self.assertIn('Rgb(0.25, 0.5, 0.75)', '\n'.join(lines))
            moonlightipr_scene.environment_section({'environments': [environment]}, 0.0, [], RUNTIME)
        self.assertEqual([call.args for call in whole.call_args_list], [(environment,)] * 2)


class OnMaterials(unittest.TestCase):
    """A material divides a picture's colours by its alpha where they come multiplied by it (textures.multiplied): one whose alpha is used,
    but for an EXR, held as the file has it, and one kept 8-bit sRGB, whose colours are the file's own. Divided too, one of alpha 0.5
    came out twice as bright, and where it is 0, ignored, a colour by almost nothing."""
    PATHS = {'card.png': True, 'card.TGA': True, 'card.<UDIM>.png': True, 'card.exr': False, 'card.EXR': False, 'card.<UDIM>.exr': False}

    def divided(self, lines):
        """Whether the one division written is by the picture's alpha, or by one."""
        found, = re.findall(r'\["foreground"\] = (.+),\n  \["blend"\] = 5,', '\n'.join(lines))
        if 'ImageMap' not in found:
            self.assertEqual(found, 'Rgb(1, 1, 1)')
        return 'ImageMap' in found

    def test_a_shader_tree_layer(self):
        from moonray_modo.graph import bindings
        for path, divided in self.PATHS.items():
            for channel, way in (('use', textures.FILLED), ('ignore', textures.PLAIN), ('red', textures.PLAIN), ('only', textures.FILLED)):
                for made in ('card.tx', 'card.srgb8.tx'):
                    lines = []
                    with mock.patch.object(textures, 'prepare', return_value=made) as prepare:
                        bindings({'color': [1] * 3, 'layers': [{'kind': 'imageMap', 'effect': 'diffColor', 'path': path, 'image_channel': channel}]}, 0, lines)
                    self.assertEqual(prepare.call_args[1]['alpha'], way, (path, channel))
                    if channel != 'only':
                        self.assertIs(self.divided(lines), divided and channel == 'use' and made == 'card.tx', (path, channel, made))

    def test_a_graphs_image_node(self):
        # Its alpha wired to a coverage, through other nodes too, is its own; wired anywhere else it is a map like another.
        from moonray_modo import nodes
        for path, divided in self.PATHS.items():
            for wired, used in ((None, False), ('presence', True), ('roughness', False)):
                graph = nodes.new()
                image = {'type': 'image', 'parameters': {'file': path, 'uv_map': 'Texture'}, 'inputs': {}}
                graph['nodes']['img'] = image
                graph['nodes']['surface']['inputs']['albedo'] = 'img'
                if wired:
                    graph['nodes']['alpha'] = dict(image, parameters=dict(image['parameters'], channel=4))
                    graph['nodes']['half'] = {'type': 'multiply', 'parameters': {'in2': [.5] * 3}, 'inputs': {'in1': 'alpha'}}
                    graph['nodes']['surface']['inputs'][wired] = 'half'
                self.assertEqual(nodes.covers(graph), {path} if used else set())
                for made in ('card.tx', 'card.srgb8.tx'):
                    lines = []
                    with mock.patch.object(textures, 'prepare', return_value=made) as prepare, mock.patch.object(textures, 'missing', return_value=False):
                        nodes.emit({'node_graph': graph, 'color': [.5] * 3}, '/test', [0], lines, {})
                    # (Its colours and its alpha from one texture.)
                    self.assertEqual({call[1]['alpha'] for call in prepare.call_args_list}, {textures.FILLED if used else textures.PLAIN})
                    by, = re.findall(r'_img"\) \{\n  \["background"\] = .+\n  \["foreground"\] = (.+),\n  \["blend"\] = 5,', '\n'.join(lines))
                    self.assertIs('ImageMap' in by, divided and used and made == 'card.tx', (path, wired, made))


def png(path, *pixels, across=16):
    """A PNG of these pixels side by side, each as wide as the next, the colour under a clear one included."""
    chunk = lambda name, data: struct.pack('>I', len(data)) + name + data + struct.pack('>I', zlib.crc32(name + data))
    kind = {1: 0, 2: 4, 3: 2, 4: 6}[len(pixels[0])]
    row = b'\0' + b''.join(bytes(pixel) * (across // len(pixels)) for pixel in pixels)
    path.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', across, across, 8, kind, 0, 0, 0))
                     + chunk(b'IDAT', zlib.compress(row * across)) + chunk(b'IEND', b''))
    return path


def pixels(path):
    """A Targa's pixels, (red, green, blue, alpha), the top row's."""
    data = path.read_bytes()
    width, height, start = data[12] | data[13] << 8, data[14] | data[15] << 8, 18 + data[0]
    row = data[start + (0 if data[17] & 0x20 else height - 1) * width * 4:][:width * 4]
    return [(row[i + 2], row[i + 1], row[i], row[i + 3]) for i in range(0, len(row), 4)]


# What a picture with an alpha may hold side by side: a white letter, its soft shadow, something faint, and nothing, with green under it.
LETTER = ((255, 255, 255, 255), (0, 0, 0, 77), (200, 40, 40, 1), (0, 255, 0, 0))


def linear(value):
    return value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4


@unittest.skipUnless(TOOL.is_file(), 'needs the runtime oiiotool')
class Converted(unittest.TestCase):
    """What the renderers read of a picture with an alpha, made by the runtime's own tools: MoonRay turns an 8-bit sRGB one linear. Its
    colours came multiplied by the alpha as they stood, for the material to divide again: half-clear pixels were less than half as bright as
    in Modo, those under clear ones black, and every cut-out's edge had a dark rim."""
    COLOUR = (204, 102, 51)

    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder = pathlib.Path(held.name)
        for wanted in (mock.patch.object(textures, 'cache_root', return_value=self.folder), mock.patch.object(native, 'tool', lambda name, *_: RUNTIME / name)):
            wanted.start()
            self.addCleanup(wanted.stop)

    def held(self, texture):
        """Its average colour, (red, green, blue, alpha), as shares."""
        told = subprocess.run([str(TOOL), str(texture), '--printstats'], check=True, env=native.environment(RUNTIME), stdout=subprocess.PIPE).stdout.decode()
        line = told.split('Stats Avg:')[1].split('\n')[0]
        return [float(v) / (255 if 'of 255' in line else 1) for v in line.split('(')[0].split()]

    def shown(self, texture, picture, used):
        """The colour a material gets of it, dividing by the alpha where that is used and the colours come multiplied."""
        found = self.held(texture)
        colour = [linear(v) for v in found[:3]] if textures.native_gamma(texture) == '1' else found[:3]
        return [v / found[3] for v in colour] if used and textures.multiplied(picture, texture) else colour

    def row(self, texture):
        """A texture's pixels as they stand, across its top."""
        seen = self.folder / 'seen.tga'
        subprocess.run([str(TOOL), '--no-autopremult', str(texture), '--selectmip', '0', '--attrib', 'oiio:UnassociatedAlpha', '1', '-d', 'uint8', '--compression', 'none',
                        '-o', str(seen)], check=True, env=native.environment(RUNTIME))
        return pixels(seen)

    def test_the_colours_are_modos(self):
        wanted = [linear(v / 255) for v in self.COLOUR]
        for eight in (True, False):
            for alpha in (128, 40, 10, 0):
                picture = png(self.folder / ('card%d.png' % alpha), self.COLOUR + (alpha,))
                with mock.patch.object(native, 'eight_bit_textures', return_value=eight):
                    plain = textures.prepare(picture, True, native8=True, alpha=textures.PLAIN)
                    filled = textures.prepare(picture, True, native8=True, alpha=textures.FILLED)
                self.assertEqual('.srgb8' in plain, eight)
                for found, value in zip(self.shown(plain, picture, False), wanted):
                    self.assertAlmostEqual(found, value, delta=.004, msg=(eight, alpha, 'plain'))
                if alpha:
                    # (In linear light, multiplied and divided: to one of the picture's own steps, which divided by a small alpha is the
                    # more, as much less is seen of it.)
                    for found, value in zip(self.shown(filled, picture, True), wanted):
                        self.assertAlmostEqual(found, value, delta=.004 if eight else 2 / alpha, msg=(eight, alpha, 'filled'))

    def test_only_what_is_clear_is_filled(self):
        picture = png(self.folder / 'letter.png', *LETTER)
        found = self.row(textures.prepare(picture, True, native8=True, alpha=textures.FILLED))
        for pixel, wanted in zip(found, [p for p in LETTER[:3] for _ in range(4)] + [LETTER[2][:3] + (0,)] * 4):
            self.assertEqual(pixel[3], wanted[3])
            for value, sought in zip(pixel, wanted):
                self.assertAlmostEqual(value, sought, delta=1)
        # Ignored, the alpha hides nothing: green there.
        self.assertEqual(self.row(textures.prepare(picture, True, native8=True, alpha=textures.PLAIN)), [p for p in LETTER for _ in range(4)])

    def test_a_cut_outs_edge(self):
        # The smaller levels of a leaf: its own colour however little of it a pixel holds, where it went dark.
        picture = png(self.folder / 'leaf.png', self.COLOUR + (255,), (0, 0, 255, 0))
        texture = textures.prepare(picture, True, native8=True, alpha=textures.FILLED)
        for level in (0, 1, 2, 3, 4):
            seen = self.folder / 'level.tga'
            subprocess.run([str(TOOL), '--no-autopremult', texture, '--selectmip', str(level), '--attrib', 'oiio:UnassociatedAlpha', '1', '--compression', 'none',
                            '-o', str(seen)], check=True, env=native.environment(RUNTIME))
            for pixel in pixels(seen):
                for value, sought in zip(pixel, self.COLOUR):
                    self.assertAlmostEqual(value, sought, delta=2, msg=(level, pixel))
        self.assertAlmostEqual(pixels(seen)[0][3], 128, delta=2)

    def test_values_are_as_the_file_has_them(self):
        picture = png(self.folder / 'packed.png', self.COLOUR + (10,))
        found = textures.prepare(picture, False, native8=True, alpha=textures.PLAIN)
        self.assertIn('.data8', found)
        for value, wanted in zip(self.held(found), self.COLOUR + (10,)):
            self.assertAlmostEqual(value, wanted / 255, delta=.001)

    def test_a_grey_one(self):
        picture = png(self.folder / 'grey.png', (204, 128))
        for way in (textures.PLAIN, textures.FILLED):
            for value in self.shown(textures.prepare(picture, True, native8=True, alpha=way), picture, way == textures.FILLED):
                self.assertAlmostEqual(value, linear(.8), delta=.004)

    def test_one_with_nothing_clear_is_made_once(self):
        # As it was up to 0.6.5.2, whose own texture is taken: nobody waits for it again.
        picture = png(self.folder / 'whole.png', self.COLOUR + (255,))
        before = textures.prepare(picture, True, native8=True)
        with mock.patch.object(textures, '_convert', side_effect=AssertionError('converted again')):
            for way in (textures.FILLED, textures.PLAIN):
                found = textures.prepare(picture, True, native8=True, alpha=way)
                self.assertNotEqual(found, before)
                self.assertTrue(os.path.samefile(found, before))
                self.assertIn('.srgb8', found)

    def test_one_with_no_alpha_is_as_it_was(self):
        for pixel in (self.COLOUR, (204,)):
            picture = png(self.folder / ('none%d.png' % len(pixel)), pixel)
            self.assertFalse(textures.has_alpha(picture))
            self.assertEqual(len({textures.prepare(picture, True, native8=True, alpha=way) for way in ('', textures.FILLED, textures.PLAIN)}), 1)

    def test_a_set_of_tiles(self):
        for tile, alpha in ((1001, 255), (1002, 128)):
            png(self.folder / ('skin.%d.png' % tile), self.COLOUR + (alpha,))
        wanted = self.folder / 'skin.<UDIM>.png'
        plain, filled, usual = (textures.prepare(wanted, True, native8=True, alpha=way) for way in (textures.PLAIN, textures.FILLED, ''))
        self.assertEqual(len({plain, filled, usual}), 3)
        for tile in ('1001', '1002'):
            for path, used in ((plain, False), (filled, True)):
                for value, sought in zip(self.shown(path.replace('<UDIM>', tile), wanted, used), self.COLOUR):
                    self.assertAlmostEqual(value, linear(sought / 255), delta=.004, msg=(path, tile))

    def test_which_have_an_alpha(self):
        self.assertTrue(textures.has_alpha(png(self.folder / 'a.png', self.COLOUR + (9,))))
        self.assertTrue(textures.has_alpha(png(self.folder / 'b.png', (204, 9))))
        clear = png(self.folder / 'c.png', self.COLOUR)
        # (A colour of it said to be clear.)
        body = clear.read_bytes()
        clear.write_bytes(body[:33] + struct.pack('>I', 6) + b'tRNS' + struct.pack('>HHH', *self.COLOUR) + struct.pack('>I', zlib.crc32(b'tRNS' + struct.pack('>HHH', *self.COLOUR))) + body[33:])
        self.assertTrue(textures.has_alpha(clear))
        for name in ('d.tga', 'e.tif'):
            path = self.folder / name
            for channels in (3, 4):
                subprocess.run([str(TOOL), '--create', '8x8', str(channels), '-d', 'uint8', '-o', str(path)], check=True, env=native.environment(RUNTIME))
                os.utime(path, (channels, channels))
                self.assertIs(textures.has_alpha(path), channels == 4, (name, channels))
        for name in ('f.exr', 'g.jpg', 'gone.png'):
            self.assertFalse(textures.has_alpha(self.folder / name))
        (self.folder / 'h.png').write_bytes(b'\x89PNG\r\n\x1a\n')
        self.assertFalse(textures.has_alpha(self.folder / 'h.png'))


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A picture's alpha in MoonLightIPR. A float one's (an EXR) was left out: its session is given three floats a pixel, so a layer that uses
the alpha covered everything. It now comes as a picture of its own, read into a mask register before the colour's row. An 8-bit one's comes
with its colours, which have nothing of what lies under clear pixels where the alpha is used, and are the file's own where it is ignored.
And an Image node of a graph set to one channel was read as the whole picture."""
import os
import pathlib
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tests'))
from moonray_modo import moonlightipr_materials as mm, native, textures  # noqa: E402
from test_environment_picture_alpha import LETTER, RUNTIME, TOOL, pixels, png  # noqa: E402

COLOUR = (204, 102, 51)


@unittest.skipUnless(TOOL.is_file(), 'needs the runtime oiiotool')
class Pictures(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder = pathlib.Path(held.name)
        for wanted in (mock.patch.object(mm, 'cache_folder', return_value=self.folder), mock.patch.object(native, 'tool', lambda name, *_: RUNTIME / name),
                       mock.patch('moonray_modo.cache_folder.kept', return_value=None), mock.patch('moonray_modo.cache_folder.keep')):
            wanted.start()
            self.addCleanup(wanted.stop)

    def made(self, path, alpha, **layer):
        """The file the session is given of a picture, and how it is to read it."""
        compiler = mm.Compiler(RUNTIME, side=1024)
        compiler.texture(dict({'path': str(path), 'srgb': True}, **layer), alpha=alpha)
        record, = compiler.textures
        flags, length = struct.unpack_from('<2I', record, 8)
        return pathlib.Path(record[16:16 + length].decode()), flags

    def test_only_what_is_clear_is_filled(self):
        # (A colour of alpha 1 of 255 comes multiplied by it, in 8 bits: hardly any of it is left, nor seen.)
        path = png(self.folder / 'letter.png', *LETTER)
        found = pixels(self.made(path, mm.FILLED)[0])
        self.assertEqual(found[:8], [LETTER[0]] * 4 + [LETTER[1]] * 4)
        self.assertEqual([p[3] for p in found[8:]], [1] * 4 + [0] * 4)
        self.assertEqual(pixels(self.made(path, mm.PLAIN)[0]), [p for p in LETTER for _ in range(4)])

    def test_an_edge(self):
        path = png(self.folder / 'edge.png', COLOUR + (255,), (0, 0, 255, 0), across=8)
        filled, flags = self.made(path, mm.FILLED)
        self.assertEqual(flags & mm.TEXTURE_SRGB, mm.TEXTURE_SRGB)
        found = pixels(filled)
        self.assertEqual(found[:4], [COLOUR + (255,)] * 4)
        self.assertEqual([p[3] for p in found[4:]], [0] * 4)
        for pixel in found[4:]:
            for value, wanted in zip(pixel, COLOUR):
                self.assertAlmostEqual(value, wanted, delta=2)
        self.assertEqual(pixels(self.made(path, mm.PLAIN)[0]), [COLOUR + (255,)] * 4 + [(0, 0, 255, 0)] * 4)

    def test_a_faint_one_ignored(self):
        for alpha in (128, 3, 0):
            self.assertEqual(pixels(self.made(png(self.folder / ('faint%d.png' % alpha), COLOUR + (alpha,)), mm.PLAIN)[0])[0], COLOUR + (alpha,))

    def test_one_with_nothing_clear_is_made_once(self):
        # As it was up to 0.6.5.2: what the session made of that file for the card (.mlt) goes with it.
        path = png(self.folder / 'whole.png', COLOUR + (255,))
        before, flags = self.made(path, '')
        before.with_name(before.name + '.mlt').write_bytes(b'ready')
        with mock.patch.object(mm.Compiler, 'convert', side_effect=AssertionError('converted again')):
            for alpha in (mm.FILLED, mm.PLAIN):
                found, same = self.made(path, alpha)
                self.assertNotEqual(found, before)
                self.assertTrue(os.path.samefile(found, before))
                self.assertEqual(found.with_name(found.name + '.mlt').read_bytes(), b'ready')
                self.assertEqual(same, flags)

    def test_one_with_no_alpha_is_as_it_was(self):
        path = png(self.folder / 'none.png', COLOUR)
        self.assertEqual(len({self.made(path, alpha)[0] for alpha in ('', mm.FILLED, mm.PLAIN)}), 1)

    def exr(self, name, alpha):
        path = self.folder / name
        subprocess.run([str(TOOL), '--create', '16x16', '4', '--fill:color=2,.25,.125,%s' % alpha, '16x16', '--chnames', 'R,G,B,A', '-o', str(path)], check=True,
                       env=native.environment(RUNTIME))
        return path

    def test_an_exrs_alpha(self):
        path = self.exr('half.exr', .5)
        self.assertTrue(mm.Compiler(RUNTIME).alpha_beside(str(path)))
        alone, flags = self.made(path, mm.ALONE)
        self.assertEqual((alone.suffix, flags & 3), ('.tga', 0))
        self.assertEqual(pixels(alone)[0], (128, 128, 128, 255))
        # Its colours are as they were, whatever is asked: the file's own, in floats.
        self.assertEqual(len({self.made(path, alpha)[0] for alpha in ('', mm.FILLED, mm.PLAIN)}), 1)
        colours, flags = self.made(path, mm.FILLED)
        self.assertEqual((colours.suffix, flags & 3), ('.pfm', mm.TEXTURE_FLOAT))
        self.assertEqual([round(v, 4) for v in struct.unpack('<3f', colours.read_bytes()[-12:])], [2.0, .25, .125])

    def test_an_exr_with_nothing_clear_takes_no_room(self):
        alone, _ = self.made(self.exr('whole.exr', 1), mm.ALONE)
        self.assertEqual(pixels(alone), [(255,) * 4] * 4)
        self.assertEqual(alone.stat().st_size, 18 + 64)

    def test_a_targa_is_asked_about_once(self):
        # At every start of Modo oiiotool was run for each Targa and TIFF of the scene.
        path, held = self.folder / 'card.tga', {}
        subprocess.run([str(TOOL), str(png(self.folder / 'card.png', COLOUR + (128,))), '-o', str(path)], check=True, env=native.environment(RUNTIME))
        with mock.patch('moonray_modo.cache_folder.kept', side_effect=lambda kind, key: held.get((kind, key))), \
                mock.patch('moonray_modo.cache_folder.keep', side_effect=lambda kind, key, value: held.update({(kind, key): value})):
            self.assertTrue(textures.has_alpha(path))
            for known in (textures._TOLD, textures._ALPHA):
                known.clear()
            with mock.patch.object(textures.subprocess, 'run', side_effect=AssertionError('asked again')):
                self.assertTrue(textures.has_alpha(path))

    def test_a_picture_with_no_alpha_has_none_beside(self):
        for name in ('photo.png', 'gone.exr', 'sky.hdr'):
            if name != 'gone.exr':
                (self.folder / name).write_bytes(b'#?RADIANCE')
            self.assertFalse(mm.Compiler(RUNTIME).alpha_beside(str(self.folder / name)), name)


ROW = ('channel', 'blend', 'flags', 'texture', 'slot', 'red', 'green', 'blue', 'opacity')


class Rows(unittest.TestCase):
    """What the card is given: worked out here as it works its rows out (kernel.cu, evalLayers)."""

    def packed(self, layers, beside=True, tiled=False):
        asked = []

        def texture(compiler, layer, source=None, wrap=None, alpha=''):
            asked.append((alpha, layer['path']))
            return len(asked) - 1
        with mock.patch.object(mm.Compiler, 'texture', texture), mock.patch.object(mm.Compiler, 'alpha_beside', lambda compiler, path: beside), \
                mock.patch.object(textures, 'source_tiles', lambda path: {1001: pathlib.Path('a.1001.exr')} if '<UDIM>' in str(path) else {0: pathlib.Path(path)}):
            compiler = mm.Compiler()
            compiler.material({'color': [.1, .2, .4], 'layers': layers}, 'Test')
        rows = [dict(zip(ROW, struct.unpack_from('<3Ii1I4f', row))) for row in compiler.layers]
        return rows, asked, compiler

    def colour(self, rows, read):
        """The base colour the rows come to, read(texture) being what a picture holds: ((red, green, blue), alpha)."""
        channel, masks = [.1, .2, .4], [1.0] * mm.MASK_REGISTERS
        for row in rows:
            weight = masks[row['flags'] >> mm.LAYER_MASK_SHIFT & 3] if row['flags'] & mm.LAYER_MASKED else 1.0
            value = [row['red'], row['green'], row['blue']]
            if row['texture'] >= 0:
                value, alpha = read(row['texture'])
                if row['flags'] & mm.LAYER_ALPHA_ONLY:
                    value = [alpha] * 3
                if row['flags'] & mm.LAYER_ALPHA_MASK:
                    weight *= alpha
            if row['flags'] & mm.LAYER_INVERT:
                value = [1 - v for v in value]
            weight *= row['opacity']
            if row['channel'] >= mm.LAYER_MASK_BASE:
                masks[row['channel'] - mm.LAYER_MASK_BASE] = sum(1 + (v - 1) * weight for v in value) / 3
            elif row['channel'] == mm.CHANNELS['diffCol']:
                channel = [a + (b - a) * weight for a, b in zip(channel, value)]
        return [round(v, 6) for v in channel]

    def layer(self, **named):
        return dict({'kind': 'imageMap', 'effect': 'diffCol', 'path': 'card.exr', 'image_channel': 'use', 'identity': 'card'}, **named)

    def shown(self, layers, **named):
        rows, asked, compiler = self.packed(layers, **named)
        self.assertEqual(compiler.warnings(), [])
        held = {(mm.ALONE, 'card.exr'): ([.5] * 3, 1.0), (mm.FILLED, 'card.exr'): ([2.0, .25, .125], 1.0), (mm.PLAIN, 'card.exr'): ([2.0, .25, .125], 1.0),
                (mm.PLAIN, 'mask.png'): ([.25] * 3, 1.0), (mm.FILLED, 'card.png'): ([.6, .1, 0.0], .5)}
        return self.colour(rows, lambda index: held[asked[index]])

    def test_used(self):
        # Modo's own: the colour as it is, by the alpha, over what is beneath.
        self.assertEqual(self.shown([self.layer()]), [1.05, .225, .2625])
        self.assertEqual(self.shown([self.layer(opacity=.5)]), [.575, .2125, .33125])

    def test_ignored_and_alone(self):
        self.assertEqual(self.shown([self.layer(image_channel='ignore')]), [2.0, .25, .125])
        self.assertEqual(self.shown([self.layer(image_channel='only')]), [.5, .5, .5])
        self.assertEqual(self.shown([self.layer(image_channel='only', invert=True)]), [.5, .5, .5])

    def test_with_a_mask_of_its_own(self):
        mask = {'kind': 'imageMap', 'effect': 'layerMask', 'path': 'mask.png', 'image_channel': 'ignore', 'mask_target': 'card', 'identity': 'mask'}
        rows, asked, _ = self.packed([mask, self.layer()])
        # (The mask's picture has no alpha beside it: only the card's is asked for.)
        self.assertEqual([a for a, _ in asked], [mm.PLAIN, mm.FILLED, mm.ALONE])
        self.assertEqual(self.shown([mask, self.layer()]), [round(a + (b - a) * .125, 6) for a, b in zip((.1, .2, .4), (2.0, .25, .125))])

    def test_several_need_one_register(self):
        rows, _, compiler = self.packed([self.layer(identity='card%d' % n) for n in range(9)])
        self.assertEqual(compiler.warnings(), [])
        self.assertEqual({row['channel'] for row in rows if row['channel'] >= mm.LAYER_MASK_BASE}, {mm.LAYER_MASK_BASE})

    def test_its_alpha_is_read_where_it_is(self):
        where = dict(coordinate_key='uv:Other', projection='uv')
        rows, _, _ = self.packed([self.layer(**where)])
        self.assertEqual(rows[0]['slot'], rows[1]['slot'])
        rows, asked, compiler = self.packed([self.layer(path='skin.<UDIM>.exr')])
        self.assertEqual([a for a, _ in asked], [mm.FILLED, mm.ALONE])
        self.assertTrue(all(row['flags'] & mm.LAYER_UDIM for row in rows))

    def test_an_8_bit_one_is_as_it_was(self):
        rows, asked, _ = self.packed([self.layer(path='card.png')], beside=False)
        self.assertEqual((len(rows), [a for a, _ in asked]), (1, [mm.FILLED]))
        self.assertEqual(self.shown([self.layer(path='card.png')], beside=False), [.35, .15, .2])


class Graphs(unittest.TestCase):
    def node(self, channel, **graph):
        nodes = dict({'img': {'type': 'image', 'parameters': {'file': 'card.png', 'channel': channel}, 'inputs': {}}}, **graph)
        return mm.graph_image(nodes['img'], {'version': 1, 'root': 'out', 'nodes': nodes})

    def test_a_channel(self):
        for channel, wanted in ((1, 'red'), (2, 'green'), (3, 'blue'), (4, 'only')):
            self.assertEqual(self.node(channel)['image_channel'], wanted)
        self.assertNotIn('image_channel', self.node(0))
        self.assertIs(self.node(4)['alpha_covers'], False)

    def test_a_colour_whose_alpha_covers(self):
        alpha = {'type': 'image', 'parameters': {'file': 'card.png', 'channel': 4}, 'inputs': {}}
        out = {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'albedo': 'img', 'presence': 'alpha'}}
        self.assertIs(self.node(0, alpha=alpha, out=out)['alpha_covers'], True)
        self.assertIs(self.node(0, alpha=alpha, out=dict(out, inputs={'albedo': 'img', 'roughness': 'alpha'}))['alpha_covers'], False)


if __name__ == '__main__':
    unittest.main()

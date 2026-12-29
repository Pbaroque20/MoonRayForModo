# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay's own way with 8-bit images (the Source Override native.eight_bit_textures): an 8-bit sRGB image kept 8-bit
(maketx -d uint8, no colour conversion, '.srgb8' in its name) and its Image Map's gamma on, so MoonRay (and XPU2)
linearize it as they read it; everything else made 32-bit float and linearized beforehand, its gamma off, as before.
A tester's Enterprise: 520 4K tiles as float, MoonRay's texture cache thrashing."""
import pathlib
import struct
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import native, textures  # noqa: E402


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
                                 (dict(srgb=False, native8=True), True, True),     # a data map (raw)
                                 (dict(srgb=True, native8=False), True, True),     # a caller that writes no gamma
                                 (dict(srgb=True, native8=True, light=True), True, True)]:  # a light's image
            path, args = self.prepared(on=on, eight=eight, **named)
            self.assertNotIn('.srgb8', path, named)
            self.assertEqual(textures.native_gamma(path), '0', named)
            self.assertEqual(args[args.index('-d') + 1], 'float', named)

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

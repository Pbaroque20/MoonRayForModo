# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The preview window's Save Image saves a JPEG too, and a PNG of the beauty with its alpha straight, premultiplied or
not at all, as asked. The user, 2026-12-21: "have the "save image" in right-click context in preview window be able to
save jpg, and when saving in png having it ask if the user wants an alpha embedded, if so straight/premult"."""
import pathlib
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python'
sys.path.insert(0, str(KIT))
from moonray_modo import image_formats  # noqa: E402

RUNTIME = ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime'
TOOLS = (KIT / 'moonray_modo/panel_tools.py').read_text(encoding='utf-8')


class Arguments(unittest.TestCase):
    def test_premultiplied_multiplies_the_colour_as_shown_by_the_alpha(self):
        straight = image_formats.with_alpha('png8', 'beauty.exr', 'out.png', {}, background=('sky.exr', '0,1,2'), alpha=('alpha.exr', 'R'))
        premultiplied = image_formats.with_alpha('png8', 'beauty.exr', 'out.png', {}, background=('sky.exr', '0,1,2'),
                                                 alpha=('alpha.exr', 'R'), premultiplied=True)
        self.assertNotIn('--premult', straight)
        self.assertEqual(premultiplied.count('--premult'), 1)
        # After the view transform and the alpha laid beside the colour, held to 0-1, before the file's numbers are chosen.
        at = premultiplied.index('--premult')
        self.assertEqual(premultiplied[at - 2:at], ['--chappend', '--clamp:min=0:max=1'])
        self.assertEqual(premultiplied[at + 1], '-d')
        self.assertGreater(at, premultiplied.index('--unpremult'))
        # Stored as written: the PNG writer must not divide it by its alpha again.
        self.assertEqual(premultiplied[-5:], ['--attrib:type=int', 'oiio:UnassociatedAlpha', '1', '-o', 'out.png'])
        self.assertEqual([a for a in premultiplied if a not in ('--premult', '--clamp:min=0:max=1')], straight)


class SaveImage(unittest.TestCase):
    def test_png_and_jpeg_are_offered(self):
        self.assertIn("SAVE_TYPES = (('PNG image (*.png)', 'png8', ('png',)), ('JPEG image (*.jpg *.jpeg)', 'jpg', ('jpg', 'jpeg')))", TOOLS)
        self.assertIn("self._save_shown(path, 'JPG', quality)", TOOLS)
        # JPEG holds no alpha, nor does a PNG saved without it: saved from an image without one.
        # And as it is seen: with the split, the difference or another take that is looked at (compare_view.Compare.flat).
        self.assertIn('return self.preview.compare.flat().convertToFormat(QtGui.QImage.Format_RGB888).save(path, kind, quality)', TOOLS)
        self.assertIn("self._save_shown(path, 'PNG')", TOOLS)

    def test_a_png_of_the_beauty_asks_for_its_alpha(self):
        self.assertIn("PNG_ALPHA = ('straight', 'premultiplied', 'none')", TOOLS)
        # (Not while something is compared: what is saved then is the picture as it is seen.)
        self.assertIn('if key in self.WITH_ALPHA and self.preview.compare.mode is None and self._preview_has_alpha(key):\n            chosen = self._ask_png_alpha()', TOOLS)
        self.assertIn("self._save_with_alpha(key, Path(path), chosen == 'premultiplied')", TOOLS)
        self.assertIn("self.settings.setValue('output/png_alpha', chosen)", TOOLS)
        # MoonLightIPR's alpha and Environment background are asked of its session with the picture.
        self.assertIn("self._moonlightipr_fetch([key, 'alpha', 'environment_background'])", TOOLS)
        self.assertIn("return self.write_buffer(frame, key, target, 'png8', premultiplied=premultiplied)", TOOLS)

    def test_the_menu_still_offers_it(self):
        panel = (KIT / 'moonray_modo/panel.py').read_text(encoding='utf-8')
        self.assertIn("menu.addAction('Save Image...',self.save_preview)", panel)


def png_pixels(path):
    """An 8-bit RGBA PNG's pixels as stored, each (r, g, b, a) from 0 to 1: read here, so nothing multiplies or divides
    them on the way."""
    data = pathlib.Path(path).read_bytes()
    at, chunks, header = 8, b'', None
    while at < len(data):
        size, kind = struct.unpack('>I4s', data[at:at + 8])
        body = data[at + 8:at + 8 + size]
        if kind == b'IHDR':
            header = struct.unpack('>IIBBBBB', body)
        elif kind == b'IDAT':
            chunks += body
        at += 12 + size
    width, height, depth, colour = header[:4]
    assert depth == 8 and colour == 6, (depth, colour)
    raw, stride, rows, previous = zlib.decompress(chunks), width * 4, [], bytearray(width * 4)
    for y in range(height):
        kind, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            left = line[i - 4] if i >= 4 else 0
            up, corner = previous[i], previous[i - 4] if i >= 4 else 0
            if kind == 1:
                line[i] = (line[i] + left) & 255
            elif kind == 2:
                line[i] = (line[i] + up) & 255
            elif kind == 3:
                line[i] = (line[i] + (left + up) // 2) & 255
            elif kind == 4:
                p = left + up - corner
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - corner)
                line[i] = (line[i] + (left if pa <= pb and pa <= pc else up if pb <= pc else corner)) & 255
        rows += [[v / 255 for v in line[x * 4:x * 4 + 4]] for x in range(width)]
        previous = line
    return rows


def pfm(path, pixels):
    path.write_bytes(b'PF\n%d 1\n-1.0\n' % len(pixels) + b''.join(struct.pack('<3f', *p) for p in pixels))


@unittest.skipUnless((RUNTIME / 'oiiotool.exe').is_file(), 'needs the kit runtime')
class Pixels(unittest.TestCase):
    """Five pixels: a surface whole (alpha 1), a soft edge over the sky (alpha 0.5), the sky alone (alpha 0), black, and
    a bright surface's soft edge (3 times over what the file shows, alpha 0.25)."""
    SURFACE = (0.6, 0.3, 0.1)
    SKY = (0.2, 0.4, 0.8)
    BRIGHT = (3.0, 2.0, 1.5)
    ALPHA = (1.0, 0.5, 0.0, 1.0, 0.25)

    def written(self, premultiplied):
        from moonray_modo import native
        with tempfile.TemporaryDirectory() as folder:
            folder = pathlib.Path(folder)
            edge = tuple(0.5 * s + k for s, k in zip(self.SURFACE, self.SKY))   # half the surface, all the sky behind it
            bright = tuple(0.25 * s + k for s, k in zip(self.BRIGHT, self.SKY))
            pfm(folder / 'beauty.pfm', [self.SURFACE, edge, self.SKY, (0, 0, 0), bright])
            pfm(folder / 'sky.pfm', [(0, 0, 0), self.SKY, self.SKY, (0, 0, 0), self.SKY])
            pfm(folder / 'alpha.pfm', [(a, a, a) for a in self.ALPHA])
            target = folder / 'out.png'
            args = image_formats.with_alpha('png8', folder / 'beauty.pfm', target, {'view': 'raw'},
                                            background=(folder / 'sky.pfm', '0,1,2'), alpha=(folder / 'alpha.pfm', 'R'), premultiplied=premultiplied)
            done = subprocess.run([str(RUNTIME / 'oiiotool.exe')] + [str(a) for a in args], env=native.environment(RUNTIME),
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertEqual(done.returncode, 0, done.stdout.decode(errors='replace'))
            return png_pixels(target)

    def test_straight_keeps_the_surface_colour_whole(self):
        pixels = self.written(False)
        self.assertEqual(len(pixels), 5)
        for got, want in zip(pixels[0][:3] + pixels[1][:3], self.SURFACE + self.SURFACE):
            self.assertAlmostEqual(got, want, delta=1.5 / 255)
        self.assertEqual([round(p[3], 2) for p in pixels], [1.0, 0.5, 0.0, 1.0, 0.25])
        # The sky alone: no surface, nothing of the sky left in it.
        self.assertEqual([round(v, 3) for v in pixels[2][:3]], [0.0, 0.0, 0.0])

    def test_premultiplied_multiplies_it_by_its_alpha(self):
        pixels = self.written(True)
        for got, want in zip(pixels[0][:3], self.SURFACE):
            self.assertAlmostEqual(got, want, delta=1.5 / 255)
        # The soft edge: the surface's colour at half, the sky taken out.
        for got, want in zip(pixels[1][:3], self.SURFACE):
            self.assertAlmostEqual(got, 0.5 * want, delta=1.5 / 255)
        self.assertEqual([round(p[3], 2) for p in pixels], [1.0, 0.5, 0.0, 1.0, 0.25])
        self.assertEqual([round(v, 3) for v in pixels[2][:3]], [0.0, 0.0, 0.0])
        # A premultiplied colour is never more than its alpha, a bright edge's neither: it shows white at its alpha.
        for pixel in pixels:
            self.assertLessEqual(max(pixel[:3]), pixel[3] + 1 / 255, pixel)
        self.assertEqual([round(v * 255) for v in pixels[4]], [64, 64, 64, 64])


if __name__ == '__main__':
    unittest.main()

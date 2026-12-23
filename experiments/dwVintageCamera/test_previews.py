# SPDX-License-Identifier: Apache-2.0
"""Run with the experiment toolchain. No MoonRay runtime or Modo kit required."""
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

import garden
import validate


class Previews(unittest.TestCase):
    def check_srgb(self, path):
        # Check the actual PNG chunks that viewers use, independently of OIIO.
        tags = {}
        with path.open('rb') as f:
            self.assertEqual(f.read(8), b'\x89PNG\r\n\x1a\n')
            while True:
                size, tag = struct.unpack('>I4s', f.read(8))
                if tag == b'IDAT':
                    break
                tags[tag] = f.read(size)
                f.read(4)  # CRC
        self.assertIn(b'sRGB', tags)
        self.assertEqual(tags[b'gAMA'], struct.pack('>I', 45455))
        self.assertNotIn(b'lin_rec709_scene', b''.join(tags.values()))

    def test_gallery(self):
        for path in validate.lab.glob('*.png'):
            with self.subTest(image=path.name):
                self.check_srgb(path)

    def test_linear_to_srgb(self):
        tool = validate.bin_dir / 'oiiotool.exe'
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / 'ramp.exr'
            image = folder / 'ramp.png'
            linear = (.0031308, .18, 1.)
            subprocess.run([tool, '--pattern', 'constant:color=.0031308,.18,1', '2x2',
                            '3', '-d', 'float', '-o', source], check=True)
            for convert, gain in ((validate.preview, 1.), (garden.preview, 2**(-2/3))):
                convert(folder, 'ramp')
                self.check_srgb(image)
                data = subprocess.check_output([tool, '--dumpdata:empty=1', image])
                pixel = data.split(b'Pixel (0, 0):', 1)[1].split()[:3]
                self.assertEqual(len(pixel), 3)
                for code, channel in zip(pixel, linear):
                    x = gain * channel
                    y = 12.92*x if x <= .0031308 else 1.055*x**(1/2.4)-.055
                    self.assertAlmostEqual(int(code), 255*y, delta=1.)


if __name__ == '__main__':
    unittest.main()

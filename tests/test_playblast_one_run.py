# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A MoonLightIPR frame saved in one run of the image tool (playblast.frame_arguments) gives the same EXR and the same
picture as the three runs it replaced (the EXR; the picture type with image_formats.convert; the EXR made premultiplied
with image_formats.take_out_environment). A tester: "Why does MoonLight need to rerun OIIOtool.exe after every rendered
frame?" Runs the runtime's oiiotool on a small made-up frame: a colour, an alpha and an Environment background."""
import os
import random
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))


def runtime():
    for candidate in (os.environ.get('MOONRAY_MODO_RUNTIME'), ROOT / 'runtime/native-avx', ROOT / 'test-results/mirror-depth/runtime'):
        if candidate and (Path(candidate) / 'oiiotool.exe').is_file():
            return Path(candidate)
    return None


RUNTIME = runtime()


def pfm(path, w, h, values):
    path.write_bytes(('PF\n%d %d\n-1.0\n' % (w, h)).encode('ascii') + struct.pack('<%df' % len(values), *values))


def read_float(tool, path, channels, folder, name):
    """A file's channels as floats (through a TIFF, as the kit reads big pictures: pfm_files)."""
    tif = folder / (name + '.tif')
    subprocess.run([str(tool), '--no-autopremult', str(path), '--ch', channels, '-d', 'float', '-o', str(tif)], check=True,
                   capture_output=True, env=env())
    raw = folder / (name + '.pfm')
    subprocess.run([str(tool), str(tif), '--ch', '0,1,2', '-d', 'float', '-o', str(raw)], check=True, capture_output=True, env=env())
    data = raw.read_bytes().split(b'\n', 3)[3]
    return struct.unpack('<%df' % (len(data) // 4), data)


def env():
    from moonray_modo import native
    return native.environment(RUNTIME)


@unittest.skipIf(RUNTIME is None or sys.platform != 'win32', 'needs a MoonRay runtime with oiiotool.exe')
class OneRun(unittest.TestCase):
    W, H = 24, 16

    def frame(self, folder):
        rng = random.Random(7)
        n = self.W * self.H
        colour = [rng.uniform(0, 3) for _ in range(n * 3)]
        alpha = []
        for i in range(n):
            a = rng.choice((0.0, 1.0, rng.uniform(0, 1)))
            alpha += [a, a, a]
        sky = [rng.uniform(0, 1) for _ in range(n * 3)]
        paths = folder / 'frame.pfm', folder / 'alpha.pfm', folder / 'environment.pfm'
        for path, values in zip(paths, (colour, alpha, sky)):
            pfm(path, self.W, self.H, values)
        return paths

    def old(self, tool, folder, beauty, alpha, sky, premultiplied, key):
        from moonray_modo import image_formats
        from moonray_modo.image_formats import BACKGROUND
        target, shown = folder / 'old.exr', folder / ('old.' + image_formats.find(key)[2])
        args = [str(tool), str(beauty)]
        if alpha is not None:
            args += [str(alpha), '--ch', 'R', '--chnames', 'A', '--chappend']
            if sky is not None:
                args += [str(sky), '--ch', '0,1,2', '--chnames', ','.join(BACKGROUND), '--chappend']
        subprocess.run(args + ['-o', str(target)], check=True, capture_output=True, env=env())
        image_formats.convert(RUNTIME, key, target, shown, None, 92, alpha=alpha is not None, background=target)
        if premultiplied:
            os.environ['MOONRAY_MODO_PREMULTIPLIED_EXR'] = '1'
            image_formats.take_out_environment(RUNTIME, target)
        return target, shown

    def new(self, tool, folder, beauty, alpha, sky, premultiplied, key):
        from moonray_modo import image_formats
        from moonray_modo.image_formats import frame_arguments
        target, shown = folder / 'new.exr', folder / ('new.' + image_formats.find(key)[2])
        args = [str(tool), '--no-autopremult'] + frame_arguments(beauty, target, alpha, sky, premultiplied, (key, shown, None, 92))
        subprocess.run(args, check=True, capture_output=True, env=env())
        return target, shown

    def check(self, with_alpha, with_sky, premultiplied, key='png8'):
        tool = RUNTIME / 'oiiotool.exe'
        with tempfile.TemporaryDirectory() as held:
            folder = Path(held)
            beauty, alpha, sky = self.frame(folder)
            alpha = alpha if with_alpha else None
            sky = sky if with_sky else None
            old_exr, old_shown = self.old(tool, folder, beauty, alpha, sky, premultiplied and with_alpha and with_sky, key)
            new_exr, new_shown = self.new(tool, folder, beauty, alpha, sky, premultiplied, key)
            for name in ('R,G,B', 'A,A,A') if alpha is not None else ('R,G,B',):
                a = read_float(tool, old_exr, name, folder, 'old-' + name.replace(',', ''))
                b = read_float(tool, new_exr, name, folder, 'new-' + name.replace(',', ''))
                self.assertEqual(len(a), len(b))
                self.assertLess(max(abs(x - y) for x, y in zip(a, b)), 1e-6, 'EXR ' + name)
            diff = subprocess.run([str(tool), str(old_shown), str(new_shown), '--diff'], capture_output=True, text=True, env=env())
            self.assertEqual(diff.returncode, 0, diff.stdout[-400:])

    def test_alpha_and_sky_premultiplied(self):
        self.check(True, True, True)

    def test_alpha_and_sky_as_rendered(self):
        self.check(True, True, False)

    def test_alpha_alone(self):
        self.check(True, False, True)

    def test_no_alpha(self):
        self.check(False, False, True)

    def test_jpeg_with_alpha_and_sky(self):
        # A type that holds no alpha: the beauty as shown, from the EXR as written.
        self.check(True, True, True, 'jpg')

    def test_one_run(self):
        from moonray_modo.image_formats import frame_arguments
        args = frame_arguments('b.pfm', 't.exr', 'a.pfm', 's.pfm', True, ('png8', 't.png', None, 92))
        self.assertEqual(args.count('-o'), 2)  # the EXR and the picture, in one command


if __name__ == '__main__':
    unittest.main()

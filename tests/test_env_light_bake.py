# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A MoonRay EnvLight's picture placed and colour-corrected by MoonRay for MoonLightIPR (env_light_bake): rendered through a
latitude-longitude camera and shifted back a quarter turn into the light's own layout. The wiring audit, 2026-12-07:
an EnvLight's placement and corrections reached MoonRay and not MoonLightIPR."""
import pathlib
import struct
import subprocess
import sys
import tempfile
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for name in ('lx', 'lxu', 'lxifc', 'modo', 'lxu.command', 'lxu.select', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
from moonray_modo import env_light_bake  # noqa: E402

RUNTIME = ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime'
W, H = 64, 32


def source_picture(folder):
    """Red rising left to right, green top to bottom, as an EXR."""
    from moonray_modo import native
    rows = [[v for x in range(W) for v in (x / (W - 1), y / (H - 1), 0.25)] for y in range(H)]
    pfm = folder / 'src.pfm'
    pfm.write_bytes(b'PF\n%d %d\n-1.0\n' % (W, H) + b''.join(struct.pack('<%df' % (W * 3), *row) for row in reversed(rows)))
    exr = folder / 'src.exr'
    subprocess.run([str(RUNTIME / 'oiiotool.exe'), str(pfm), '-d', 'float', '-o', str(exr)], env=native.environment(RUNTIME), check=True)
    return exr, rows


def read(path, folder):
    """Rows top first, each a list of floats."""
    from moonray_modo import native, pfm_files
    target = folder / (pathlib.Path(path).stem + '-read.pfm')
    pfm_files.through_tiff(lambda tiff: subprocess.run([str(RUNTIME / 'oiiotool.exe'), str(path), '--ch', 'R,G,B', '-d', 'float',
                                                        '--compression', 'none', '-o', str(tiff)],
                                                       env=native.environment(RUNTIME), check=True, stdout=subprocess.PIPE), target)
    data = target.read_bytes().split(b'\n', 3)
    w, h = map(int, data[1].split())
    values = struct.unpack('<%df' % (w * h * 3), data[3][:w * h * 12])
    return [list(values[(h - 1 - y) * w * 3:(h - y) * w * 3]) for y in range(h)]


class Changes(unittest.TestCase):
    def test_defaults_bake_nothing(self):
        self.assertEqual(env_light_bake.changes({'texture_rotation': 0.0, 'gain': [1, 1, 1]}), {})
        self.assertEqual(env_light_bake.bake('C:/x/sky.exr', {}, None), 'C:/x/sky.exr')

    def test_a_border_colour_alone_changes_nothing(self):
        self.assertEqual(env_light_bake.changes({'texture_border_color': [1, 0, 0]}), {})


@unittest.skipUnless((RUNTIME / 'moonray.exe').is_file(), 'needs the kit runtime')
class Baked(unittest.TestCase):
    def setUp(self):
        self.folder = pathlib.Path(tempfile.mkdtemp())
        self.source, self.rows = source_picture(self.folder)

    def test_gain_two_is_twice_the_picture_in_its_own_layout(self):
        baked = env_light_bake.bake(str(self.source), {'gain': [2.0, 2.0, 2.0]}, str(RUNTIME))
        got = read(baked, self.folder)
        # Away from the poles and the seam, every pixel twice the source's, where it was.
        for y in (8, 16, 24):
            for x in (8, 20, 40, 52):
                for c in range(2):
                    self.assertAlmostEqual(got[y][x * 3 + c], 2 * self.rows[y][x * 3 + c], delta=0.06, msg=(x, y, c))

    def test_repeats_mirrored_follow_moonrays_transform(self):
        baked = env_light_bake.bake(str(self.source), {'texture_reps_u': 2.0, 'texture_mirror_u': True}, str(RUNTIME))
        got = read(baked, self.folder)
        y = 16
        for x in (6, 20, 40, 56):
            u = (x + 0.5) / W * 2.0                      # MoonRay: u * reps / coverage
            whole = int(u)
            u -= whole
            if whole & 1:
                u = 1.0 - u                              # mirrored on odd repeats
            want = u * W / (W - 1)                       # the source's red at that u (x / (W - 1))
            self.assertAlmostEqual(got[y][x * 3], min(1.0, want), delta=0.08, msg=x)


if __name__ == '__main__':
    unittest.main()

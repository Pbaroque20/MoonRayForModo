# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A light's picture colour-corrected for MoonLightIPR as MoonRay corrects it (moonlightipr_materials.picture_ops, from
pbr ImageColorCorrect: saturation, Nuke's contrast about 18%, gamma, gain and offset, temperature as TMI, nothing below
0). The wiring audit, 2026-12-07: a light's gamma, contrast, saturation, gain, offset and temperature reached MoonRay
and not MoonLightIPR. The oiiotool steps are run on known colours and compared with MoonRay's formula."""
import math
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
from moonray_modo import moonlightipr_materials as mm  # noqa: E402

RUNTIME = ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime'
COLOURS = [(0.5, 0.25, 0.125), (0.18, 0.18, 0.18), (1.5, 0.75, 0.05), (0.02, 0.6, 0.9)]


def moonray(colour, c):
    """MoonRay's PBR_colorCorrectFormatArray on one colour."""
    r, g, b = colour
    y = r * 0.212671 + g * 0.715160 + b * 0.072169
    s = c.get('saturation', [1, 1, 1])
    r, g, b = y + (r - y) * s[0], y + (g - y) * s[1], y + (b - y) * s[2]
    k = c.get('contrast', [1, 1, 1])
    r, g, b = [(x / 0.18) ** kk * 0.18 if x > 0 else x * (1 / 0.18) ** kk * 0.18 for x, kk in zip((r, g, b), k)]
    gm = c.get('gamma', [1, 1, 1])
    r, g, b = [x ** (1 / gg) if x > 0 else x for x, gg in zip((r, g, b), gm)]
    gain, offset = c.get('gain', [1, 1, 1]), c.get('offset', [0, 0, 0])
    r, g, b = [x * gn + of for x, gn, of in zip((r, g, b), gain, offset)]
    t, m, i = c.get('temperature', [0, 0, 0])
    if (t, m, i) != (0, 0, 0):
        e = 2.0 ** i
        rs = (6 * e + 2 * m - 3 * t) / 6
        gs = (3 * e - 2 * m) / 3
        r, g, b = r * rs, g * gs, b * (rs + t)
    return [max(0.0, x) for x in (r, g, b)]


@unittest.skipUnless((RUNTIME / 'oiiotool.exe').is_file(), 'needs the kit runtime')
class PictureCorrections(unittest.TestCase):
    def run_ops(self, corrections):
        from moonray_modo import native, pfm_files
        ops = mm.picture_ops(corrections)
        with tempfile.TemporaryDirectory() as folder:
            source = pathlib.Path(folder) / 'in.pfm'
            source.write_bytes(b'PF\n%d 1\n-1.0\n' % len(COLOURS) + b''.join(struct.pack('<3f', *c) for c in COLOURS))
            target = pathlib.Path(folder) / 'out.pfm'
            pfm_files.through_tiff(lambda tiff: subprocess.run(
                [str(RUNTIME / 'oiiotool.exe'), str(source), '--ch', '0,1,2'] + ops + ['-d', 'float', '--compression', 'none', '-o', str(tiff)],
                env=native.environment(RUNTIME), check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT), target)
            data = target.read_bytes()
        body = data.split(b'\n', 3)[3]
        values = struct.unpack('<%df' % (3 * len(COLOURS)), body[:12 * len(COLOURS)])
        return [values[3 * k:3 * k + 3] for k in range(len(COLOURS))]

    def check(self, corrections):
        got = self.run_ops(corrections)
        for colour, out in zip(COLOURS, got):
            want = moonray(colour, corrections)
            for a, b in zip(out, want):
                self.assertTrue(math.isclose(a, b, rel_tol=1e-4, abs_tol=1e-5), (corrections, colour, out, want))

    def test_each_on_its_own(self):
        for corrections in ({'saturation': [0.3, 1.5, 0.8]}, {'contrast': [1.4, 0.7, 1.0]}, {'gamma': [2.2, 1.0, 0.5]},
                            {'gain': [2.0, 0.5, 1.5], 'offset': [0.1, 0.0, -0.05]}, {'temperature': [0.5, -0.3, 0.7]}):
            with self.subTest(corrections):
                self.check(corrections)

    def test_all_at_once(self):
        self.check({'saturation': [0.6, 0.6, 0.6], 'contrast': [1.2, 1.2, 1.2], 'gamma': [1.5, 1.5, 1.5],
                    'gain': [1.3, 1.1, 0.9], 'offset': [0.02, 0.0, 0.0], 'temperature': [-0.4, 0.2, 0.5]})


class Defaults(unittest.TestCase):
    def test_defaults_change_nothing(self):
        self.assertEqual(mm.picture_ops({'gamma': [1, 1, 1], 'contrast': [1, 1, 1], 'saturation': [1, 1, 1],
                                         'gain': [1, 1, 1], 'offset': [0, 0, 0], 'temperature': [0, 0, 0]}), [])
        self.assertEqual(mm.picture_ops({}), [])

    def test_the_light_carries_them(self):
        from moonray_modo import entities
        entity = {'class': 'RectLight', 'name': 'r', 'identity': 'r', 'parameters': {'gain': [2.0, 2.0, 2.0], 'temperature': [0.5, 0.0, 0.0]}}
        found = entities.picture_corrections(entity)
        self.assertEqual(found['gain'], [2.0, 2.0, 2.0])
        self.assertEqual(found['temperature'], [0.5, 0.0, 0.0])


if __name__ == '__main__':
    unittest.main()

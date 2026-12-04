# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Enhance: Modo Geometric Star (modo_patterns.h, pattern 213) as Modo draws it: nested stars round the origin, a tip
pointing down, each rising inward over Smooth (round 39, 2026-12-01: Modo's pictures on an 8 m wall at several Radius,
Points, Length and Smooth, Region Seed 0). Checked here through the C++ code itself where the toolchain is present:
its mean over the wall against Modo's, and Smooth 0 white."""
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
GXX = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
SOURCE = r'''
#include <cstdio>
#include <cmath>
#include <algorithm>
#include "modo_patterns.h"
int main() {
    float radius, points, length, smooth;
    while (std::scanf("%f %f %f %f", &radius, &points, &length, &smooth) == 4) {
        MP_Settings s = {};
        s.v[1] = radius; s.v[2] = points; s.v[3] = length; s.v[4] = smooth; s.v[15] = 1.0f;
        double sum = 0; int n = 0;
        for (int j = 0; j < 256; ++j)
            for (int i = 0; i < 256; ++i) {
                float x = -4.0f + 8.0f * (i + 0.5f) / 256.0f, y = 4.0f - 8.0f * (j + 0.5f) / 256.0f;
                sum += mp_enhance_geometric(213, 0, x, y, 0.0f, s); ++n;
            }
        std::printf("%.4f\n", sum / n);
    }
}
'''
# Radius, Points, Length, Smooth: Modo's mean over the 8 m wall.
MODO = [((1, 5, 2, 0.5), 0.739), ((0.5, 5, 2, 0.5), 0.751), ((2, 5, 2, 0.5), 0.701), ((1, 5, 1, 0.5), 0.754),
        ((1, 5, 3, 0.5), 0.741), ((1, 8, 2, 0.5), 0.749), ((1, 5, 2, 1.0), 0.489), ((1, 5, 2, 0.0), 1.0)]


class Star(unittest.TestCase):
    @unittest.skipUnless(GXX.is_file(), 'needs the toolchain')
    def test_means_as_modo_draws_them(self):
        folder = pathlib.Path(tempfile.mkdtemp())
        try:
            (folder / 's.cpp').write_text(SOURCE)
            env = dict(os.environ, PATH=str(GXX.parent) + ';' + os.environ.get('PATH', ''))
            subprocess.run([str(GXX), '-O1', '-I', str(ROOT / 'native-port/maps/ModoProcedural'), str(folder / 's.cpp'),
                            '-o', str(folder / 's.exe')], check=True, env=env, capture_output=True)
            lines = '\n'.join(' '.join(str(v) for v in case) for case, _ in MODO) + '\n'
            out = subprocess.run([str(folder / 's.exe')], input=lines, capture_output=True, text=True, check=True,
                                 env=env).stdout.split()
            for (case, want), got in zip(MODO, out):
                self.assertAlmostEqual(float(got), want, delta=0.02, msg=str(case))
        finally:
            shutil.rmtree(folder, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()

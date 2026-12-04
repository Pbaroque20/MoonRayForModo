# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2's sampling generations with a render region (2026-12-04, a video of a region render): an 8x8 tile across the
region's edge was judged by all its pixels, and those outside the region never take a sample, so their error stayed
unknown and the tile lived for ever: the tiles along the border kept taking the frame's samples and never settled.
A tile is now judged by its pixels inside the region alone (adaptive::Cellular::deadForever keeps the masks)."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
SOURCE = r"""
#include "async_adaptive.h"
#include <cassert>
#include <vector>
using namespace xpu2::interactive::async::adaptive;
int main() {
    // A 16x8 image: two tiles. The region takes the first tile's left half; the second tile is outside it.
    const int w = 16, h = 8;
    std::vector<std::uint64_t> inImage(2, 0);
    for (int y = 0; y < 8; ++y)
        for (int x = 0; x < 4; ++x) inImage[0] |= 1ull << (y * 8 + x);
    std::vector<float> errors(size_t(w) * h, -1.0f);   // unknown: never sampled
    for (int y = 0; y < 8; ++y)
        for (int x = 0; x < 4; ++x) errors[size_t(y) * w + x] = 0.0f;   // converged inside the region
    Cellular cells(w, h, 0.01f);
    cells.deadForever(inImage);
    assert(cells.alive(0) && !cells.alive(1));
    cells.update(errors.data());
    assert(!cells.alive(0));   // settled: the unknown pixels are outside the region
    // A pixel inside still unknown keeps it alive.
    errors[0] = -1.0f;
    cells.update(errors.data());
    assert(cells.alive(0));
    // Without a region every pixel counts, as before.
    Cellular whole(w, h, 0.01f);
    std::vector<float> half(errors);
    half[0] = 0.0f;
    whole.update(half.data());
    assert(whole.alive(0));
    return 0;
}
"""


class RegionBorderTiles(unittest.TestCase):
    def test_a_border_tile_settles_on_its_pixels_inside_the_region(self):
        self.assertTrue(COMPILER.exists(), 'Native compiler required')
        with tempfile.TemporaryDirectory() as name:
            out = Path(name)
            (out / 'test.cc').write_text(SOURCE)
            env = os.environ.copy()
            env['PATH'] = str(COMPILER.parent) + os.pathsep + env['PATH']
            built = subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-I' + str(ROOT / 'xpu2/interactive'), str(out / 'test.cc'),
                                    '-o', str(out / 'test.exe')], env=env, capture_output=True, text=True, timeout=300)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = subprocess.run([str(out / 'test.exe')], env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(ran.returncode, 0, ran.stderr[-2000:])


if __name__ == '__main__':
    unittest.main()

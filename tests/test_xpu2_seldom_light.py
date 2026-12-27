# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2's sampling generations where light is seldom seen (2026-12-26, a render through a dwVintageCamera with a narrow
hood, haze and dust: black 8x8 squares in the dim parts of the denoised picture). A pixel that no sample has found light
in reports no error, so a tile whose first samples all missed stopped there while its neighbours went on, and the
denoiser kept the black square. Such tiles are judged with the neighbours that see light as seldom as they do
(adaptive::Cellular::seldomLit); black background beside a silhouette is done, as before."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
SOURCE = r"""
#include "async_adaptive.h"
#include <cmath>
#include <cstdio>
#include <vector>
using namespace xpu2::interactive::async;
using namespace xpu2::interactive::async::adaptive;
static int failed = 0;
static void check(bool ok, const char* what) { if (!ok) { std::printf("FAILED: %s\n", what); ++failed; } }
constexpr int Tiles = 9, Side = Tiles * 8;
// The tiles' errors as `of` has them (a pixel at a time), all at n samples; the generation after them.
template <class F> static Cellular after(F of, U32 n, double left, float floor = 0) {
    std::vector<float> errors(Side * Side);
    for (int y = 0; y < Side; ++y) for (int x = 0; x < Side; ++x) errors[y * Side + x] = of(x, y);
    std::vector<U32> samples(Side * Side, n);
    Cellular cells(Side, Side, 1.0f);
    const Budget budget{&samples, left * Side * Side, 1024, floor};
    cells.update(errors.data(), &budget);
    return cells;
}
static unsigned next(unsigned& s) { s ^= s << 13; s ^= s >> 17; s ^= s << 5; return s; }
static double unit(unsigned& s) { return next(s) / 4294967296.0; }
int main() {
    const size_t middle = size_t(Tiles / 2) * Tiles + Tiles / 2;
    // Light in three pixels of every tile but the middle one, whose samples all missed.
    auto seldom = [&](int x, int y) {
        const bool mid = x / 8 == Tiles / 2 && y / 8 == Tiles / 2;
        const int at = (y % 8) * 8 + x % 8;
        return !mid && (at == 9 || at == 30 || at == 52) ? 0.5f : 0.0f;
    };
    check(after(seldom, 5, 60).alive(middle), "a tile that missed among tiles that seldom see light goes on");
    // The same after 200 samples a pixel: were the light there as it is about it, some would have been found.
    auto many = [&](int x, int y) {
        const bool mid = x / 8 == Tiles / 2 && y / 8 == Tiles / 2;
        return !mid && (x * 7 + y * 3) % 5 < 2 ? 0.5f : 0.0f;
    };
    check(!after(many, 200, 60).alive(middle), "a tile where many samples found nothing is done");
    // A silhouette over black: noise to its left, a few pixels of it in the tiles it crosses, nothing beyond.
    auto edge = [&](int x, int) { return x < 4 * 8 + 2 ? 0.4f : 0.0f; };
    const Cellular beside = after(edge, 5, 60);
    check(beside.alive(4 * Tiles + 2), "the noisy side goes on");
    for (int tx = 5; tx < Tiles; ++tx) check(!beside.alive(size_t(4) * Tiles + tx), "black beside a silhouette is done");
    const Cellular black = after([](int, int) { return 0.0f; }, 5, 60);
    for (size_t t = 0; t < size_t(Tiles) * Tiles; ++t) check(!black.alive(t), "black is done");

    // A picture whose rays are stopped more and more often toward its corners, rendered to 48 samples a pixel.
    const int W = 256, H = 256, average = 48;
    std::vector<double> sum(size_t(W) * H * 4), odd(size_t(W) * H * 4);
    std::vector<U32> planned(size_t(W) * H, 0);
    std::vector<float> errors(size_t(W) * H);
    auto chance = [&](int x, int y) { return std::pow(std::max(0.0, 1 - std::hypot(x - 128.0, y - 128.0) / 165), 3.0); };
    Cellular cells(W, H, 1.0f);
    unsigned seed = 2026;
    double spent = 0;
    const double most = double(average) * W * H;
    for (const Pass& pass : schedule(1024)) {
        const U32 size = pass.end - pass.start;
        const bool first = pass.start < 4;
        if (!first) {
            if (spent >= most) break;
            for (size_t i = 0; i < errors.size(); ++i) errors[i] = pixelError(&sum[i * 4], &odd[i * 4], planned[i]);
            const Budget budget{&planned, most - spent, 1024, 0.0002f};
            if (!cells.update(errors.data(), &budget)) break;
        }
        for (int y = 0; y < H; ++y) for (int x = 0; x < W; ++x) {
            if (!first && !cells.alive(size_t(y / 8) * (W / 8) + x / 8)) continue;
            const size_t i = size_t(y) * W + x;
            for (U32 k = 0; k < size; ++k) {
                const U32 at = planned[i]++;
                const double light = unit(seed) < chance(x, y) ? 0.3 * (0.5 + unit(seed)) : 0.0;
                for (int c = 0; c < 3; ++c) { sum[i * 4 + c] += light; if (at & 1) odd[i * 4 + c] += light; }
            }
            spent += size;
        }
    }
    double tiles = 0, holes = 0, got = 0, want = 0;
    for (int ty = 0; ty < H / 8; ++ty) for (int tx = 0; tx < W / 8; ++tx) {
        double g = 0, w = 0;
        for (int y = ty * 8; y < ty * 8 + 8; ++y) for (int x = tx * 8; x < tx * 8 + 8; ++x) {
            const size_t i = size_t(y) * W + x;
            g += sum[i * 4] / planned[i] / 64;
            w += 0.3 * chance(x, y) / 64;
        }
        if (w < 0.001) continue;
        ++tiles, holes += g < 0.3 * w, got += g / w, want += 1;
    }
    std::printf("tiles %.0f holes %.0f light %.4f samples %.1f\n", tiles, holes, got / want, spent / W / H);
    check(tiles > 600, "the picture has light");
    check(holes <= 0.01 * tiles, "no squares left black where there is light");  // 12 to 19 in a hundred of the dimmer tiles before
    check(std::fabs(got / want - 1) < 0.02, "its light is what it should be");     // several hundredths too dark before
    return failed ? 1 : 0;
}
"""


class SeldomLight(unittest.TestCase):
    def test_a_tile_that_missed_the_light_its_neighbours_seldom_see_goes_on(self):
        self.assertTrue(COMPILER.exists(), 'Native compiler required')
        with tempfile.TemporaryDirectory() as name:
            out = Path(name)
            (out / 'test.cc').write_text(SOURCE)
            env = os.environ.copy()
            env['PATH'] = str(COMPILER.parent) + os.pathsep + env['PATH']
            built = subprocess.run([str(COMPILER), '-std=c++17', '-O2', '-I' + str(ROOT / 'xpu2/interactive'), str(out / 'test.cc'),
                                    '-o', str(out / 'test.exe')], env=env, capture_output=True, text=True, timeout=300)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = subprocess.run([str(out / 'test.exe')], env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr[-2000:])

    def test_the_renderer_gives_the_samples_with_and_without_a_budget(self):
        source = (ROOT / 'xpu2/interactive/async_render.h').read_text(encoding='utf-8')
        self.assertIn('cells.update(e, plan.sampleBudget ? &budget : nullptr, &planned)', source)


if __name__ == '__main__':
    unittest.main()

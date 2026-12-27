# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2's sampling generations where light is seldom seen (2026-12-26, a render through a dwVintageCamera with a narrow
hood, haze and dust: black 8x8 squares in the dim parts of the denoised picture). A pixel that no sample has found light
in reports no error, so a tile whose first samples all missed stopped there while its neighbours went on, and the
denoiser kept the black square. Such tiles are judged with the neighbours that see light as seldom as they do
(adaptive::Cellular::seldomLit); black background beside a silhouette is done, as before.

In that lens's very corners the light falls off so steadily that no tile has neighbours like itself (2026-12-27): some
stopped at 11 samples beside others at 181. They are judged by their own lit pixels, and those with none by the
neighbours in which light goes on being found."""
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
// A picture rendered by the generations as a frame does it, to `average` samples a pixel: a sample finds light, from low to
// high, with the chance its pixel has.
struct Frame {
    int W, H;
    double most, spent = 0;
    std::vector<double> sum, odd;
    std::vector<U32> planned;
    std::vector<float> errors;
    Cellular cells;
    unsigned seed;
    size_t pass = 0;
    Frame(int w, int h, double average, unsigned s = 2026)
        : W(w), H(h), most(average * w * h), sum(size_t(w) * h * 4), odd(sum.size()), planned(size_t(w) * h, 0), errors(planned.size()),
          cells(w, h, 1.0f), seed(s) {}
    // Its next passes, as many as are asked for.
    template <class C> void go(C chance, double low, double high, int passes = 999) {
        const std::vector<Pass> all = schedule(1024);
        for (; pass < all.size() && passes-- > 0; ++pass) {
            const U32 size = all[pass].end - all[pass].start;
            const bool first = all[pass].start < 4;
            if (!first) {
                if (spent >= most) return;
                for (size_t i = 0; i < errors.size(); ++i) errors[i] = pixelError(&sum[i * 4], &odd[i * 4], planned[i]);
                const Budget budget{&planned, most - spent, 1024, 0.0002f};
                if (!cells.update(errors.data(), &budget)) return;
            }
            for (int y = 0; y < H; ++y) for (int x = 0; x < W; ++x) {
                if (!first && !cells.alive(size_t(y / 8) * (W / 8) + x / 8)) continue;
                const size_t i = size_t(y) * W + x;
                for (U32 k = 0; k < size; ++k) {
                    const U32 at = planned[i]++;
                    const double light = unit(seed) < chance(x, y) ? low + (high - low) * unit(seed) : 0.0;
                    for (int c = 0; c < 3; ++c) { sum[i * 4 + c] += light; if (at & 1) odd[i * 4 + c] += light; }
                }
                spent += size;
            }
        }
    }
    double samples(int tx, int ty) const { return planned[size_t(ty * 8) * W + tx * 8]; }
};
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

    // A tile that no light was found in, beside tiles that see it more often than it can: looked at after 5 samples and
    // after 11, with so many lit pixels in each of the others then and now.
    auto twice = [&](int then, int now, bool saved) {
        Cellular cells(Side, Side, 1.0f);
        for (int look = 0; look < 2; ++look) {
            std::vector<float> errors(Side * Side, 0.0f);
            std::vector<U32> samples(Side * Side, look ? 11 : 5);
            for (int y = 0; y < Side; ++y) for (int x = 0; x < Side; ++x) {
                const size_t tile = size_t(y / 8) * Tiles + x / 8, at = size_t(y) * Side + x;
                const int place = ((y % 8) * 8 + x % 8) * 37 % 64;
                if (tile != middle && place < (look ? now : then)) errors[at] = 0.5f;
                if (look && !cells.alive(tile)) samples[at] = 5;
            }
            const Budget budget{&samples, 60.0 * Side * Side, 1024, 0.0f};
            cells.update(errors.data(), &budget);
            if (!look && saved) {
                const std::vector<char> kept = cells.save();
                cells = Cellular(Side, Side, 1.0f);
                check(cells.load(kept), "a save is read back");
            }
        }
        return cells.alive(middle);
    };
    check(twice(10, 20, false), "a tile without light goes on beside tiles where light goes on being found");
    check(twice(10, 20, true), "and does where the render was taken up from a save in between");
    check(!twice(20, 20, false), "it is done where they found no more");

    // A picture whose rays are stopped more and more often toward its corners, rendered to 48 samples a pixel.
    const int W = 256, H = 256;
    auto chance = [&](int x, int y) { return std::pow(std::max(0.0, 1 - std::hypot(x - 128.0, y - 128.0) / 165), 3.0); };
    Frame hood(W, H, 48);
    hood.go(chance, 0.15, 0.45);
    double tiles = 0, holes = 0, got = 0, want = 0;
    for (int ty = 0; ty < H / 8; ++ty) for (int tx = 0; tx < W / 8; ++tx) {
        double g = 0, w = 0;
        for (int y = ty * 8; y < ty * 8 + 8; ++y) for (int x = tx * 8; x < tx * 8 + 8; ++x) {
            const size_t i = size_t(y) * W + x;
            g += hood.sum[i * 4] / hood.planned[i] / 64;
            w += 0.3 * chance(x, y) / 64;
        }
        if (w < 0.001) continue;
        ++tiles, holes += g < 0.3 * w, got += g / w, want += 1;
    }
    std::printf("tiles %.0f holes %.0f light %.4f samples %.1f\n", tiles, holes, got / want, hood.spent / W / H);
    check(tiles > 600, "the picture has light");
    check(holes <= 0.01 * tiles, "no squares left black where there is light");  // 12 to 19 in a hundred of the dimmer tiles before
    check(std::fabs(got / want - 1) < 0.02, "its light is what it should be");     // several hundredths too dark before

    // A lens's corner: black, and from there the light falls in more often from tile to tile, as fast as rendered.
    auto corner = [](int x, int y) { return std::min(0.95, std::max(0.0, 0.0059 * (std::hypot(x + 20.0, y + 20.0) - 70))); };
    int left = 0, lit = 0;
    double dark = 0;
    for (unsigned run = 0; run < 6; ++run) {
        Frame f(W, H, 40, 2026 + 977 * run);
        f.go(corner, 0.9, 1.1);
        for (int ty = 0; ty < 16; ++ty) for (int tx = 0; tx < 16; ++tx) {
            double w = 0, near = 0;
            for (int y = 0; y < 8; ++y) for (int x = 0; x < 8; ++x) w += corner(tx * 8 + x, ty * 8 + y) / 64;
            if (tx + ty <= 2) dark = std::max(dark, f.samples(tx, ty));  // black, and so is all about them
            if (w < 0.0015) continue;
            for (int j = std::max(0, ty - 1); j <= ty + 1; ++j) for (int i = std::max(0, tx - 1); i <= tx + 1; ++i) near = std::max(near, f.samples(i, j));
            ++lit, left += f.samples(tx, ty) * 5 <= near;
        }
    }
    std::printf("corner: %d of %d tiles left behind, the black corner at %.0f samples\n", left, lit, dark);
    check(lit > 1000, "the corner has light");
    check(left == 0, "no tile of a corner stops at a fifth of its neighbour's samples");
    check(dark > 0 && dark <= 11, "the black in the corner is done");

    // Saved after some passes and taken up again: it goes on as it would have.
    Frame whole(W, H, 40), first(W, H, 40);
    whole.go(corner, 0.9, 1.1);
    first.go(corner, 0.9, 1.1, 5);
    Frame again = first;
    again.cells = Cellular(W, H, 1.0f);
    const std::vector<char> saved = first.cells.save();
    check(again.cells.load(saved), "a save is read back");
    again.go(corner, 0.9, 1.1);
    check(again.pass == whole.pass && again.pass > 6 && again.planned == whole.planned && again.sum == whole.sum, "taken up from a save it goes on as it would have");
    check(!Cellular(W, H, 1.0f).load(std::vector<char>(saved.begin(), saved.end() - 16)), "a save with less in it is not");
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

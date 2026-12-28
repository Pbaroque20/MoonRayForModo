# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2's sampling generations where light is seldom found: a picture's dark parts come out as clean as its bright ones, with
no black 8x8 squares (the user, 2026-12-26 and 27, renders through a dwVintageCamera with a narrow hood, haze and dust).

MoonRay's pixel error is over the root of the pixel's own light. A pixel no sample has found light in reports none, and a
dot that one sample makes counts as if the pixel were as bright as the dot, so dark tiles read as up to three times
cleaner than they were and stopped early, one by luck and not the next, which a denoiser keeps for things in the
picture. A tile is judged by its light as a whole as well, and by the noise of the tiles about it
(adaptive::Cellular::judge): in a lens's corners where the light falls off steadily, under a glow that every sample brings
(its haze, lit by the whole view), and on the coffee maker's wall, here by its own samples. Where several devices render, a
pixel's error is worked out from all its samples (adaptive::jointError)."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
SOURCE = r"""
#include "async_adaptive.h"
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <vector>
using namespace xpu2::interactive::async;
using namespace xpu2::interactive::async::adaptive;
static int failed = 0;
static void check(bool ok, const char* what) { if (!ok) { std::printf("FAILED: %s\n", what); ++failed; } }
constexpr int Tiles = 9, Side = Tiles * 8;
// The generation after n samples a pixel, `of` them having brought a pixel (light, 1 each) an even and an odd one.
template <class F> static Cellular after(F of, U32 n, float floor) {
    std::vector<float> errors(Side * Side);
    std::vector<Halves> halves(Tiles * Tiles);
    for (int y = 0; y < Side; ++y) for (int x = 0; x < Side; ++x) {
        const int found = of(x, y);
        const double odd[4] = {double(found / 2), double(found / 2), double(found / 2), 0}, total[4] = {double(found), double(found), double(found), 0};
        errors[y * Side + x] = pixelError(total, odd, n);
        halves[(y / 8) * Tiles + x / 8].add(total, odd, n);
    }
    std::vector<U32> samples(Side * Side, n);
    Cellular cells(Side, Side, 1.0f);
    const Budget budget{&samples, 1000.0 * Side * Side, 1024, floor};
    cells.update(errors.data(), &budget, nullptr, {}, halves.data());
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
    std::vector<Halves> halves;
    Cellular cells;
    unsigned seed;
    size_t pass = 0;
    double glow = 0;        // what every sample finds besides, on average
    float floor = 0.0002f;  // the noise target
    Frame(int w, int h, double average, unsigned s = 2026)
        : W(w), H(h), most(average * w * h), sum(size_t(w) * h * 4), odd(sum.size()), planned(size_t(w) * h, 0), errors(planned.size()),
          cells(w, h, 1.0f), seed(s) {}
    // Its next passes, as many as are asked for.
    template <class C> void go(C chance, double low, double high, int passes = 999) {
        render([&](unsigned& s, int x, int y) {
            double light = unit(s) < chance(x, y) ? low + (high - low) * unit(s) : 0.0;
            if (glow > 0) light += 2 * glow * unit(s);
            return light;
        }, passes);
    }
    // The same of any picture: a sample's light at a pixel.
    template <class L> void render(L sample, int passes = 999) {
        const std::vector<Pass> all = schedule(1024);
        for (; pass < all.size() && passes-- > 0; ++pass) {
            const U32 size = all[pass].end - all[pass].start;
            const bool first = all[pass].start < 4;
            if (!first) {
                if (spent >= most) return;
                look();
                const Budget budget{&planned, most - spent, 1024, floor};
                if (!cells.update(errors.data(), &budget, nullptr, {}, halves.data())) return;
            }
            for (int y = 0; y < H; ++y) for (int x = 0; x < W; ++x) {
                if (!first && !cells.alive(size_t(y / 8) * (W / 8) + x / 8)) continue;
                const size_t i = size_t(y) * W + x;
                for (U32 k = 0; k < size; ++k) {
                    const U32 at = planned[i]++;
                    const double light = sample(seed, x, y);
                    for (int c = 0; c < 3; ++c) { sum[i * 4 + c] += light; if (at & 1) odd[i * 4 + c] += light; }
                }
                spent += size;
            }
        }
    }
    // Its pixels' errors and its tiles' halves as they stand.
    void look() {
        const Film film{sum.data(), odd.data(), planned.data()};
        halves.assign(size_t(W / 8) * (H / 8), {});
        for (size_t i = 0; i < errors.size(); ++i) errors[i] = jointError(&film, 1, i, halves[i / W / 8 * (W / 8) + i % W / 8]);
    }
    // How far the light of its blocks of tiles tx0 to tx1 is from what it should be: between the roots, on average.
    template <class L> double off(L light, int tx0, int tx1) const {
        double sum2 = 0;
        for (int ty = 0; ty < H / 8; ++ty) for (int tx = tx0; tx < tx1; ++tx) {
            double got = 0, want = 0;
            for (int y = ty * 8; y < ty * 8 + 8; ++y) for (int x = tx * 8; x < tx * 8 + 8; ++x)
                got += sum[(size_t(y) * W + x) * 4] / planned[size_t(y) * W + x] / 64, want += light(x, y) / 64;
            const double d = std::sqrt(got) - std::sqrt(want);
            sum2 += d * d;
        }
        return std::sqrt(sum2 / (H / 8 * (tx1 - tx0)));
    }
    double samples(int tx, int ty) const { return planned[size_t(ty * 8) * W + tx * 8]; }
    // Its black squares: blocks most of whose pixels are under a quarter of `light`, the picture's.
    int squares(double light) const {
        int found = 0;
        for (int ty = 0; ty < H / 8; ++ty) for (int tx = 0; tx < W / 8; ++tx) {
            int dark = 0;
            for (int y = ty * 8; y < ty * 8 + 8; ++y) for (int x = tx * 8; x < tx * 8 + 8; ++x) {
                const size_t i = size_t(y) * W + x;
                dark += sum[i * 4] / planned[i] < 0.25 * light;
            }
            found += dark >= 38;
        }
        return found;
    }
};
int main() {
    const size_t middle = size_t(Tiles / 2) * Tiles + Tiles / 2;
    // Light in three pixels of every tile but the middle one, whose samples all missed.
    auto seldom = [&](int x, int y) {
        const bool mid = x / 8 == Tiles / 2 && y / 8 == Tiles / 2;
        const int at = (y % 8) * 8 + x % 8;
        return !mid && (at == 9 || at == 30 || at == 52) ? 1 : 0;
    };
    check(after(seldom, 5, 0.004f).alive(middle), "a tile that missed among tiles that seldom see light goes on");
    const Cellular black = after([](int, int) { return 0; }, 5, 0.0002f);
    for (size_t t = 0; t < size_t(Tiles) * Tiles; ++t) check(!black.alive(t), "black is done");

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

    // A silhouette over black, two of its pixels in the last tiles it reaches: beside it a tile takes a small part of its samples,
    // for the noise of the three of its neighbours that it lies in; the black beyond is done at the first look.
    Frame edge(W, H, 64);
    edge.floor = 0.002f;
    edge.go([](int x, int) { return x < 130 ? 1.0 : 0.0; }, 0.1, 0.9);
    double inside = 0, next1 = 0, beyond = 0;
    for (int ty = 0; ty < H / 8; ++ty) {
        for (int tx = 0; tx < 15; ++tx) inside += edge.samples(tx, ty) / (15 * H / 8);
        next1 += edge.samples(17, ty) / (H / 8);
        for (int tx = 18; tx < W / 8; ++tx) beyond = std::max(beyond, edge.samples(tx, ty));
    }
    std::printf("a silhouette: %.1f samples on it, %.1f beside it, %.0f beyond\n", inside, next1, beyond);
    check(inside > 30 && next1 < 0.3 * inside, "black beside a silhouette takes few samples");
    check(beyond <= 5, "the black beyond it is done");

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
    std::vector<char> older = saved;  // 0.6.5's, with two more counts of each tile
    older.insert(older.end(), 2 * (sizeof(uint64_t) + size_t(W / 8) * (H / 8) * sizeof(double)), 0);
    check(Cellular(W, H, 1.0f).load(older), "a save of 0.6.5 is read back");

    // Light that one sample in 25 finds, under a glow that all of them bring: 32 samples a pixel, a noise target of 40.
    int squares = 0, behind = 0;
    for (unsigned run = 0; run < 3; ++run) {
        Frame f(W, H, 32, 2026 + 977 * run);
        f.glow = 0.005, f.floor = 0.004f;
        f.go([](int, int) { return 0.04; }, 0.6, 1.4);
        squares += f.squares(0.045);
        for (int ty = 0; ty < H / 8; ++ty) for (int tx = 0; tx < W / 8; ++tx) behind += f.samples(tx, ty) <= 11;
    }
    std::printf("under a glow: %d black squares, %d tiles left at 11 samples or fewer, of %d\n", squares, behind, 3 * (W / 8) * (H / 8));
    check(squares <= 3, "no black squares under a glow");  // 951 before
    check(behind <= 3, "no tile under a glow is left at its first samples");

    // The coffee maker's dark wall by its own samples (30,784 of them, one a pixel): what part of them brings how much light at
    // most. A third bring none, half a glow, and the rest lights of all strengths, the lamp one in a hundred. Lighter to the right.
    const double part[] = {0, .355, .38, .5, .7, .86, .88, .9, .94, .96, .98, .988, .99, .995, 1};
    const double brings[] = {0, 0, .0094, .0139, .0186, .0268, .0441, .0523, .0640, .1036, .2443, .3637, .7793, 1.0009, 1.1506};
    auto lamp = [&](unsigned& s) {
        const double u = unit(s);
        int i = 1;
        while (i < 14 && u > part[i]) ++i;
        return brings[i - 1] + (brings[i] - brings[i - 1]) * (u - part[i - 1]) / (part[i] - part[i - 1]);
    };
    double usual = 0;
    for (int i = 1; i < 15; ++i) usual += (part[i] - part[i - 1]) * (brings[i] + brings[i - 1]) / 2;
    int stopped = 0, half = 0, walls = 0;
    for (unsigned run = 0; run < 4; ++run) {
        Frame f(W, H, 32, 2026 + 977 * run);
        f.floor = 0.004f;
        f.render([&](unsigned& s, int x, int) { return (0.5 + x / 256.0) * lamp(s); });
        for (int ty = 0; ty < H / 8; ++ty) for (int tx = 0; tx < W / 8; ++tx, ++walls) {
            std::vector<double> about;
            for (int j = std::max(0, ty - 1); j <= std::min(H / 8 - 1, ty + 1); ++j) for (int i = std::max(0, tx - 1); i <= std::min(W / 8 - 1, tx + 1); ++i)
                if (i != tx || j != ty) about.push_back(f.samples(i, j));
            std::sort(about.begin(), about.end());
            stopped += 3 * f.samples(tx, ty) <= about[about.size() / 2], half += 2 * f.samples(tx, ty) <= about[about.size() / 2];
        }
    }
    std::printf("the coffee maker's wall: %d of %d tiles left behind, %d at half their neighbours' samples or fewer\n", stopped, walls, half);
    check(stopped == 0, "no tile of the coffee maker's wall is left behind");  // 233 in 0.6.5
    check(half <= 8, "nor stops at half its neighbours' samples");  // 791 in 0.6.5

    // That wall beside an evenly lit one, to the same noise target with samples to spare: both come out as clean.
    Frame both(W, H, 400);
    both.floor = 0.004f;
    both.render([&](unsigned& s, int x, int) { return x < W / 2 ? lamp(s) : 0.1 + 0.6 * unit(s); });
    const auto real = [&](int x, int) { return x < W / 2 ? usual : 0.4; };
    const double darkOff = both.off(real, 0, W / 16 - 1), litOff = both.off(real, W / 16 + 1, W / 8);
    std::printf("the dark wall is off by %.4f, the lit one by %.4f\n", darkOff, litOff);
    check(darkOff < 1.25 * litOff && litOff < 1.25 * darkOff, "a picture's dark parts come out as clean as its bright ones");  // 0.0141 to 0.0051 in 0.6.5

    // A smooth wall that one sample in 5,000 leaves a spark on, 40 to 120 times white: no number of samples settles those, and
    // they do not take the picture's.
    Frame spark(W, H, 32);
    spark.floor = 0.004f;
    spark.render([&](unsigned& s, int, int) { return 0.4 * unit(s) + (unit(s) < 0.0002 ? 40 + 80 * unit(s) : 0.0); });
    std::printf("a wall with sparks: %.1f samples a pixel\n", spark.spent / W / H);
    check(spark.spent / W / H < 16, "sparks do not take the picture's samples");  // 37.6 where a spark counts for all it is

    // A wall half of whose pixels are quiet by its own look takes the samples that an evenly noisy one with the same noise in a
    // block takes, not many times as many.
    auto quiet = [](int x, int y) { unsigned s = unsigned(x * 73856093) ^ unsigned(y * 19349663) ^ 0x9e3779b9u; for (int i = 0; i < 4; ++i) next(s); return s & 1; };
    Frame grain(W, H, 200), even(W, H, 200);
    grain.floor = even.floor = 0.002f;
    grain.render([&](unsigned& s, int x, int y) { return quiet(x, y) ? 0.3 : 0.02 + 0.56 * unit(s); });
    even.render([&](unsigned& s, int, int) { return 0.3 + 0.28 * std::sqrt(2.0) * (unit(s) - 0.5); });
    std::printf("a wall of quiet and noisy pixels: %.1f samples a pixel, an even one %.1f\n", grain.spent / W / H, even.spent / W / H);
    check(grain.spent < 1.3 * even.spent, "a wall's own quiet pixels are not taken for some that missed the light");

    // Its rows of tiles on several threads, in whatever order: the same generation.
    Cellular one(W, H, 1.0f), many2(W, H, 1.0f);
    even.look();
    for (int again2 = 0; again2 < 2; ++again2) {
        const Budget budget{&even.planned, 40.0 * W * H, 1024, 0.0002f};
        const size_t a = one.update(even.errors.data(), &budget, nullptr, {}, even.halves.data());
        const size_t b = many2.update(even.errors.data(), &budget, nullptr, [](unsigned parts, const std::function<void(unsigned)>& f) { while (parts) f(--parts); }, even.halves.data());
        bool same = a == b && a > 0;
        for (size_t t = 0; t < size_t(W / 8) * (H / 8); ++t) same = same && one.alive(t) == many2.alive(t) && one.ratio(t) == many2.ratio(t);
        check(same, "the rows in another order give the same generation");
    }

    // A pixel's samples taken by three devices: its error is the one a single device finds.
    double sums[3][4] = {}, odds[3][4] = {}, all[4] = {}, allOdd[4] = {};
    U32 counts[3] = {};
    unsigned dice = 77;
    for (U32 k = 0; k < 23; ++k) {
        const int device = int(next(dice) % 3);
        const double light = unit(dice) < 0.2 ? 1 + unit(dice) : 0.01 * unit(dice);
        for (int c = 0; c < 4; ++c) {
            sums[device][c] += light, all[c] += light;
            if (k & 1) odds[device][c] += light, allOdd[c] += light;
        }
        ++counts[device];
    }
    const Film films[3] = {{sums[0], odds[0], &counts[0]}, {sums[1], odds[1], &counts[1]}, {sums[2], odds[2], &counts[2]}};
    Halves together, alone;
    const float joint = jointError(films, 3, 0, together), single = pixelError(all, allOdd, 23);
    alone.add(all, allOdd, 23);
    check(joint > 0 && std::fabs(joint / single - 1) < 1e-5, "several devices' samples have one error");
    check(alone.apart > 0 && std::fabs(together.light / alone.light - 1) < 1e-9 && std::fabs(together.apart / alone.apart - 1) < 1e-9, "and one pair of halves");
    // Two of a pixel's 11 samples the processor's, one of which found the light: pooled by their counts, as it was, less than half.
    const double found[4] = {1, 1, 1, 0}, none[4] = {0, 0, 0, 0}, dim[4] = {0.045, 0.045, 0.045, 0}, dimOdd[4] = {0.02, 0.02, 0.02, 0};
    const U32 two = 2, nine = 9;
    const Film pair[2] = {{found, none, &two}, {dim, dimOdd, &nine}};
    const float whole2 = jointError(pair, 2, 0), ec = pixelError(found, none, two), eg = pixelError(dim, dimOdd, nine);
    const double pooled = std::sqrt(81.0 * eg * eg + 4.0 * ec * ec) / 11;
    std::printf("light one device found: error %.3f, pooled by counts %.3f\n", whole2, pooled);
    check(pooled < 0.5 * whole2, "the light one device alone has found counts in full");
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

    def test_the_renderer_gives_the_samples_and_the_halves_with_and_without_a_budget(self):
        source = (ROOT / 'xpu2/interactive/async_render.h').read_text(encoding='utf-8')
        self.assertIn('cells.update(e, plan.sampleBudget ? &budget : nullptr, &planned, spread, halves.data())', source)

    def test_every_device_mix_is_judged_by_all_its_samples(self):
        render = (ROOT / 'xpu2/interactive/async_render.h').read_text(encoding='utf-8')
        self.assertIn('bool readsFilms() const { return cpuSamples || cellular; }', render)
        self.assertIn('gpu_->filmWithErrors(state.readsFilms())', render)
        self.assertIn('rebuild(readsFilms() ? judged(gpu, film, pool) : gpu->errors(), pool);', render)
        self.assertIn('rebuild(judged(nullptr, film, pool), pool);', render)  # the processor alone
        self.assertIn('adaptive::jointError(films.data(), films.size(), i, of)', render)
        lane = (ROOT / 'xpu2/interactive/async_gpu.h').read_text(encoding='utf-8')
        pooled = lane[lane.index('void poolErrors() {'):]
        self.assertIn('adaptive::jointError(', pooled[:pooled.index('\n    }\n')])


if __name__ == '__main__':
    unittest.main()

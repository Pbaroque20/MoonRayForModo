# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The light in broad reflections smoothed over a grid eight nodes at a time (rhea/wide_light.h): the plain loop's numbers, a
node at a time, to the last bit."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
CHECK = r'''
#include <chrono>
#include <cstdio>
#include <random>
#include "wide_light.h"
struct Node { float back[3], rough, w, wide[3]; std::uint32_t obj; };
static float expDown(float x) {
    if (!(x > -16.0f)) return 0.0f;
    const float t = std::min(x, 0.0f) * 1.44269504f;
    const int i = int(t) - 1;
    const float f = t - float(i);
    const std::uint32_t bits = std::uint32_t(i + 127) << 23;
    float whole;
    std::memcpy(&whole, &bits, sizeof whole);
    return whole * (1.0f + f * (0.696f + f * (0.224138275f + f * 0.079861725f)));
}
// The loop as it was, a node at a time.
static void plain(const std::vector<Node>& g, int gw, int gh, int passes, std::vector<float>& light) {
    const size_t n = g.size();
    std::vector<float> next(n * 3), x(n), y(n), z(n), whole(n);
    light.assign(n * 3, 0.0f);
    for (size_t k = 0; k < n; ++k) {
        if (!g[k].obj) continue;
        const float* b = g[k].back;
        const float l = std::sqrt(b[0] * b[0] + b[1] * b[1] + b[2] * b[2]);
        if (l > 0) whole[k] = 1.0f, x[k] = b[0] / l, y[k] = b[1] / l, z[k] = b[2] / l;
        for (int c = 0; c < 3; ++c) light[k * 3 + c] = g[k].wide[c];
    }
    static constexpr float H[5] = {0.0625f, 0.25f, 0.375f, 0.25f, 0.0625f};
    for (int pass = 0; pass < passes; ++pass) {
        const int step = 1 << pass;
        for (int j = 0; j < gh; ++j)
            for (int i = 0; i < gw; ++i) {
                const size_t k = size_t(j) * gw + i;
                for (int c = 0; c < 3; ++c) next[k * 3 + c] = light[k * 3 + c];
                const Node& o = g[k];
                if (!o.obj) continue;
                const float deep = 0.15f * o.w, turn = rhea::WideLight::turnOf(o.rough);
                float sum[3] = {0, 0, 0}, all = 0;
                for (int dy = -2; dy <= 2; ++dy)
                    for (int dx = -2; dx <= 2; ++dx) {
                        const int ii = i + dx * step, jj = j + dy * step;
                        if (ii < 0 || jj < 0 || ii >= gw || jj >= gh) continue;
                        const size_t q = size_t(jj) * gw + ii;
                        const Node& p = g[q];
                        if (p.obj != o.obj || std::fabs(p.rough - o.rough) > 0.12f || std::fabs(p.w - o.w) > deep) continue;
                        const float apart = whole[q] * whole[k] - (x[q] * x[k] + y[q] * y[k] + z[q] * z[k]);
                        const float weight = H[dx + 2] * H[dy + 2] * expDown(-turn * apart);
                        for (int c = 0; c < 3; ++c) sum[c] += weight * light[q * 3 + c];
                        all += weight;
                    }
                if (all > 0)
                    for (int c = 0; c < 3; ++c) next[k * 3 + c] = sum[c] / all;
            }
        light.swap(next);
    }
}
int main() {
    int bad = 0;
    double slow = 0, fast = 0;
    rhea::WideLight wide;  // (one for all of them: a view of another size, a grid with fewer objects)
    for (int test = 0; test < 9; ++test) {
        std::mt19937 at(test + 1);
        std::uniform_real_distribution<float> u(0.0f, 1.0f);
        const int sizes[9][2] = {{208, 208}, {1, 1}, {7, 3}, {8, 9}, {61, 47}, {130, 5}, {33, 64}, {9, 40}, {208, 112}};
        const int gw = sizes[test][0], gh = sizes[test][1], passes = test == 7 ? 6 : (test + 4) % 5;
        std::vector<Node> g(size_t(gw) * gh);
        for (int j = 0; j < gh; ++j)
            for (int i = 0; i < gw; ++i) {
                Node& o = g[size_t(j) * gw + i];
                o.obj = u(at) < 0.1f ? 0u : (unsigned(i / 11) + unsigned(j / 9) * 3u) % 5u == 4u ? 0x80000001u : 1u + unsigned(i / 23);
                const float turned = 0.3f * u(at);
                o.back[0] = u(at) < 0.02f ? 0.0f : 0.8f * std::sin(turned + i * 0.01f), o.back[1] = o.back[0] == 0 ? 0.0f : std::cos(turned), o.back[2] = o.back[0] == 0 ? 0.0f : 0.1f * u(at);
                o.rough = 0.05f + 0.9f * (0.5f + 0.5f * std::sin(i * 0.05f + j * 0.03f)), o.w = 0.2f + 0.002f * i + 0.03f * u(at);
                for (float& v : o.wide) v = u(at) < 0.01f ? 60.0f : u(at);
            }
        std::vector<float> want;
        const auto a = std::chrono::steady_clock::now();
        plain(g, gw, gh, passes, want);
        const auto b = std::chrono::steady_clock::now();
        wide.lay(gw, gh, passes);
        for (int j = 0; j < gh; ++j)
            for (int i = 0; i < gw; ++i) {
                const Node& o = g[size_t(j) * gw + i];
                if (o.obj) wide.set(i, j, o.obj, o.back, o.rough, o.w, o.wide);
                else wide.none(i, j);
            }
        wide.smooth(passes, [](int count, const auto& each) { for (int j = 0; j < count; ++j) each(size_t(j)); });
        const auto c = std::chrono::steady_clock::now();
        if (!test) slow = std::chrono::duration<double, std::milli>(b - a).count(), fast = std::chrono::duration<double, std::milli>(c - b).count();
        size_t other = 0, moved = 0;
        for (int j = 0; j < gh; ++j)
            for (int i = 0; i < gw; ++i)
                for (int e = 0; e < 3; ++e) {
                    const float is = wide.light[e][wide.at(i, j)], was = want[(size_t(j) * gw + i) * 3 + e];
                    other += std::memcmp(&is, &was, 4) != 0, moved += was != g[size_t(j) * gw + i].wide[e] && g[size_t(j) * gw + i].obj;
                }
        std::printf("%d x %d, %d passes: %zu numbers of %d not the plain loop's, %zu smoothed\n", gw, gh, passes, other, gw * gh * 3, moved);
        bad += other != 0 || (passes && gw > 8 && gh > 8 && !moved);
    }
    std::printf("a node at a time %.2f ms, eight %.2f ms\n%s\n", slow, fast, bad ? "BAD" : "ALL RIGHT");
    return bad ? 1 : 0;
}
'''


@unittest.skipUnless(COMPILER.is_file(), 'no compiler here')
class EightAtATime(unittest.TestCase):
    def built(self, *flags):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'check.cc', Path(folder) / 'check.exe'
            source.write_text(CHECK, encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
            made = subprocess.run([str(COMPILER), '-std=c++17', '-O2', '-Wall', '-Wextra', '-ffp-contract=off', *flags, '-I', str(ROOT / 'rhea'), str(source), '-o', str(program)],
                                  env=env, capture_output=True, text=True)
            self.assertEqual(made.returncode, 0, made.stderr[-3000:])
            self.assertNotIn('warning', made.stderr, made.stderr[-3000:])
            return subprocess.run([str(program)], env=env, capture_output=True, text=True, timeout=60)

    def test_the_plain_loops_numbers(self):
        # As XPU2's session is built for AVX, and with no vectors in the processor at all (GCC makes them of plain ones).
        for flags in (('-mavx', '-mno-fma', '-mno-avx2'), ('-mno-avx', '-Wno-psabi')):
            with self.subTest(flags):
                done = self.built(*flags)
                self.assertEqual(done.returncode, 0, done.stdout)
                self.assertIn('ALL RIGHT', done.stdout)

    def test_the_grid_is_smoothed_by_it(self):
        warp = (ROOT / 'rhea/object_warp.h').read_text(encoding='utf-8')
        grid = warp.split('void wideGrid(Grid& g, unsigned threads) {')[1].split('\n    }\n')[0]
        self.assertIn('wide_.smooth(', grid)


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Hair on a skin that bends (xpu2/interactive/strand_roots.h): each strand is held by the place it grows from, and turns with that as long and as
curled as it was. Strands on a bumpy sheet that is then turned whole must come out turned whole; on one that is bent each keeps its length and its
angle to the skin; and each is found the triangle it stands on."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
CHECK = r"""
#include "strand_roots.h"
#include <chrono>
#include <cstdio>
#include <random>
using namespace strand_roots;
int main(int argc, char** argv) {
    const int N = argc > 1 ? 1200 : 60, strands = argc > 1 ? 150000 : 4000;
    std::mt19937 dice(7);
    std::uniform_real_distribution<float> any(0, 1);
    std::vector<float> skin;
    std::vector<unsigned> tris;
    const auto height = [](float x, float y) { return 0.15f * std::sin(5 * x) * std::cos(4 * y); };
    for (int j = 0; j <= N; ++j)
        for (int i = 0; i <= N; ++i) { const float x = 2.0f * i / N, y = 1.0f * j / N; skin.insert(skin.end(), {x, y, height(x, y)}); }
    for (int j = 0; j < N; ++j)
        for (int i = 0; i < N; ++i) {
            const unsigned a = j * (N + 1) + i, b = a + 1, c = a + N + 2, d = a + N + 1;
            tris.insert(tris.end(), {a, b, c, a, c, d, a, a, b});   // (and one of no area)
        }
    // Strands of five points that stand on it, each grown from a place on one of its triangles.
    std::vector<unsigned> counts(strands, 5), grown(strands);
    std::vector<float> points;
    for (int s = 0; s < strands; ++s) {
        size_t t;
        do t = dice() % (tris.size() / 3); while (tris[3 * t] == tris[3 * t + 1]);
        grown[s] = unsigned(t);
        const F3 a = at(skin.data(), tris[3 * t], 3), b = at(skin.data(), tris[3 * t + 1], 3), c = at(skin.data(), tris[3 * t + 2], 3);
        float u = any(dice), v = any(dice);
        if (u + v > 1) u = 1 - u, v = 1 - v;
        Frame f;
        frameOf(a, b, c, f);
        const F3 root = plus(a, plus(times(minus(b, a), u), times(minus(c, a), v)));
        const float lean = any(dice) - .5f;
        for (int k = 0; k < 5; ++k) {
            const F3 p = plus(root, plus(times(f.out, .03f * k), times(f.along, .004f * k * k * lean)));
            points.insert(points.end(), {p.x, p.y, p.z, .001f});
        }
    }
    const auto before = std::chrono::steady_clock::now();
    const Roots r = rootsOf(points.data(), 4, counts, skin.data(), skin.size() / 3, tris.data(), tris.size() / 3);
    const double took = std::chrono::duration<double>(std::chrono::steady_clock::now() - before).count() * 1e3;
    if (r.strands() != size_t(strands) || r.points() != points.size() / 4) return std::printf("not all of them\n"), 1;
    // Each on a triangle that has its root, and as it stands now where it stood.
    double off = 0, aside = 0;
    for (size_t i = 0; i < r.points(); ++i) {
        const F3 p = posed(r, i, skin.data()), q = at(points.data(), i, 4), d = minus(p, q);
        off = std::fmax(off, std::sqrt(dot(d, d)));
        if (i % 5 == 0) aside = std::fmax(aside, std::fabs(r.local[3 * i]) + std::fabs(r.local[3 * i + 1]) + std::fabs(r.local[3 * i + 2]));
    }
    // The sheet turned whole, and carried off.
    const float c = std::cos(1.1f), s = std::sin(1.1f);
    const auto turned = [&](F3 p) { return F3{c * p.x - s * p.z + 3, p.y - 1, s * p.x + c * p.z}; };
    std::vector<float> other(skin.size());
    for (size_t v = 0; v < skin.size() / 3; ++v) { const F3 p = turned(at(skin.data(), v, 3)); other[3 * v] = p.x, other[3 * v + 1] = p.y, other[3 * v + 2] = p.z; }
    double whole = 0;
    for (size_t i = 0; i < r.points(); ++i) { const F3 d = minus(posed(r, i, other.data()), turned(at(points.data(), i, 4))); whole = std::fmax(whole, std::sqrt(dot(d, d))); }
    // Rolled into a tube: no strand is longer or shorter, and each still stands as it did to the skin.
    for (size_t v = 0; v < skin.size() / 3; ++v) { const F3 p = at(skin.data(), v, 3); const float a = 1.5f * p.x, R = .6f + p.z; other[3 * v] = R * std::sin(a), other[3 * v + 1] = p.y, other[3 * v + 2] = R * std::cos(a); }
    double length = 0;
    for (int q = 0; q < strands; ++q)
        for (int k = 1; k < 5; ++k) {
            const size_t i = size_t(q) * 5 + k;
            const F3 now = minus(posed(r, i, other.data()), posed(r, i - 1, other.data())), then = minus(at(points.data(), i, 4), at(points.data(), i - 1, 4));
            length = std::fmax(length, std::fabs(std::sqrt(dot(now, now)) - std::sqrt(dot(then, then))));
        }
    std::printf("stand %.7f, roots off their triangles %.7f, turned whole %.7f, longer %.7f, reach %.4f; %.0f ms\n", off, aside, whole, length, r.reach, took);
    return off < 2e-6 && aside < 2e-3 && whole < 2e-5 && length < 1e-5 && r.reach > .11f && r.reach < .16f ? 0 : 1;
}
"""


@unittest.skipUnless(COMPILER.is_file(), 'the project has no compiler here')
class StrandRoots(unittest.TestCase):
    def run_check(self, *arguments):
        with tempfile.TemporaryDirectory() as folder:
            source, exe = Path(folder) / 'check.cpp', Path(folder) / 'check.exe'
            source.write_text(CHECK, encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
            made = subprocess.run([str(COMPILER), '-O2', '-Wall', '-std=gnu++17', '-static', '-I' + str(ROOT / 'xpu2/interactive'), str(source), '-o', str(exe)],
                                  env=env, capture_output=True, text=True)
            self.assertEqual(made.returncode, 0, made.stderr[-3000:])
            return subprocess.run([str(exe), *arguments], env=env, capture_output=True, text=True)

    def test_they_stand_where_they_grew_and_turn_with_it(self):
        done = self.run_check()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == '__main__':
    import sys
    if sys.argv[1:] == ['time']:
        print(StrandRoots().run_check('time').stdout)
    else:
        unittest.main()

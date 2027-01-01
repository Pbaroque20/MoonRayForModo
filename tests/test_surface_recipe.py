# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A mesh that a joint bends, in MoonLightIPR: its surface is the same mix of its cage's points in every pose (moonlightipr/surface_recipe.h), recorded as
it is subdivided. Cages of every kind of face, corner and crease are given other points, and the recipe's surface must be the one that
subdividing them anew gives; the processor's way and the graphics card's are both held against it."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
CHECK = r"""
#include "subdivide.h"
#include <chrono>
#include <cmath>
#include <cstdio>
#include <random>
using namespace moonlightipr;
// A strip of cells bent over itself, some of them made two triangles or left out, one a fan of many sides, with creases of every sharpness.
static Cage cageOf(unsigned seed, int across, int up) {
    std::mt19937 dice(seed);
    const auto chance = [&](double p) { return std::uniform_real_distribution<double>(0, 1)(dice) < p; };
    Cage cage;
    const auto at = [&](int i, int j) { return uint32_t(j * (across + 1) + i); };
    cage.positions.resize(size_t(across + 1) * (up + 1) * 3);
    const auto face = [&](std::initializer_list<uint32_t> v) { cage.faceSizes.push_back(uint32_t(v.size())); cage.corners.insert(cage.corners.end(), v); };
    for (int j = 0; j < up; ++j)
        for (int i = 0; i < across; ++i) {
            if (seed && chance(0.07)) continue;                                  // (a hole, and edges that one face alone borders)
            const uint32_t a = at(i, j), b = at(i + 1, j), c = at(i + 1, j + 1), d = at(i, j + 1);
            if (seed && chance(0.15)) face({a, b, c}), face({a, c, d});
            else if (seed && i + 2 < across && chance(0.05)) face({a, b, at(i + 2, j), at(i + 2, j + 1), c, d}), ++i;
            else face({a, b, c, d});
        }
    if (seed) face({at(0, 0), at(1, 0), at(across, up)});                        // (an edge that three faces border)
    for (int k = 0; seed && k < across * up / 6; ++k) {
        const int i = int(dice() % unsigned(across)), j = int(dice() % unsigned(up));
        cage.creaseEdges.push_back(at(i, j)), cage.creaseEdges.push_back(chance(0.5) ? at(i + 1, j) : at(i, j + 1));
        cage.creaseSharpness.push_back(float(chance(0.3) ? 10.0 : std::uniform_real_distribution<double>(0, 3)(dice)));
    }
    return cage;
}
static void place(Cage& cage, unsigned seed) {
    std::mt19937 dice(seed);
    std::normal_distribution<float> n(0.0f, 1.0f);
    for (float& v : cage.positions) v = 3.0f * n(dice);
}
int main(int argc, char** argv) {
    double worst = 0;
    for (unsigned seed = 0; seed < 24; ++seed) {
        Cage cage = cageOf(seed, 3 + int(seed % 7), 2 + int(seed % 5));
        const uint32_t levels = seed % 4;
        place(cage, 100 + seed);
        SurfaceRecipe recipe;
        const Triangles first = subdivide(cage, levels, &recipe), plain = subdivide(cage, levels);
        if (first.positions != plain.positions || first.indices != plain.indices) return std::printf("recording it gave another surface\n"), 1;
        if (recipe.cage * 3 != cage.positions.size() || recipe.vertices() * 3 != first.positions.size()) return std::printf("another number of points\n"), 1;
        for (unsigned pose = 0; pose < 3; ++pose) {
            if (pose) place(cage, 1000 * pose + seed);
            const std::vector<float> want = subdivide(cage, levels).positions, got = recipe.surface(cage.positions.data());
            for (size_t k = 0; k < want.size(); ++k) worst = std::fmax(worst, std::fabs(double(want[k]) - got[k]));
        }
    }
    // Split further for a displacement, evenly and by distance: the same mix still, round after round. (By distance: where the first pose split it.)
    for (unsigned seed = 0; seed < 12; ++seed) {
        Cage cage = cageOf(seed, 4 + int(seed % 3), 3);
        place(cage, 300 + seed);
        const uint32_t levels = seed % 3, more = 1 + seed % 2;
        SurfaceRecipe even, near;
        const Triangles fine = subdivide(cage, levels, &even);
        subdivide(cage, levels, &near);
        const Triangles split1 = split(fine, more, &even), plain = split(fine, more);
        const float camera[3] = {0, 0, 6};
        std::vector<float> none;
        const Triangles first = splitByDistance(fine, none, camera, 0.6f, 3, 200000, &near);
        if (split1.positions != plain.positions || even.vertices() * 3 != plain.positions.size() || near.vertices() * 3 != first.positions.size()) return std::printf("split into another number of points\n"), 1;
        if (first.positions.size() <= fine.positions.size()) return std::printf("not split by distance\n"), 1;
        for (unsigned pose = 0; pose < 2; ++pose) {
            if (pose) place(cage, 4000 + seed);
            const Triangles posed = subdivide(cage, levels);
            std::vector<float> moved = posed.positions;
            splitByDistance(fine, moved, camera, 0.6f, 3, 200000);
            const std::vector<float> wants[2] = {split(posed, more).positions, moved}, gets[2] = {even.surface(cage.positions.data()), near.surface(cage.positions.data())};
            for (int which = 0; which < 2; ++which) {
                if (wants[which].size() != gets[which].size()) return std::printf("another size\n"), 1;
                for (size_t k = 0; k < wants[which].size(); ++k) worst = std::fmax(worst, std::fabs(double(wants[which][k]) - gets[which][k]));
            }
        }
    }
    std::printf("worst %.9f\n", worst);
    if (argc > 1) {  // how long it takes
        Cage cage = cageOf(0, 200, 200);
        place(cage, 5);
        const auto now = [] { return std::chrono::steady_clock::now(); };
        const auto ms = [](auto a, auto b) { return std::chrono::duration<double>(b - a).count() * 1e3; };
        const auto a = now(); const Triangles plain = subdivide(cage, 3);
        const auto b = now(); SurfaceRecipe recipe; const Triangles first = subdivide(cage, 3, &recipe);
        const auto c = now(); const std::vector<float> got = recipe.surface(cage.positions.data());
        const auto d = now(); size_t rows = 0; for (const auto& r : recipe.rounds) rows += r.of.size();
        std::printf("40,000 cells, 3 rounds, %zu vertices: subdivided in %.0f ms, recorded in %.0f, posed here in %.0f; %zu shares\n", plain.positions.size() / 3, ms(a, b), ms(b, c), ms(c, d), rows);
    }
    return worst < 2e-5 ? 0 : 1;
}
"""


@unittest.skipUnless(COMPILER.is_file(), 'the project has no compiler here')
class SurfaceRecipe(unittest.TestCase):
    def run_check(self, *arguments):
        with tempfile.TemporaryDirectory() as folder:
            source, exe = Path(folder) / 'check.cpp', Path(folder) / 'check.exe'
            source.write_text(CHECK, encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
            made = subprocess.run([str(COMPILER), '-O2', '-std=gnu++17', '-static', '-I' + str(ROOT / 'moonlightipr/session'), '-I' + str(ROOT / 'moonlightipr/include'),
                                   str(source), str(ROOT / 'moonlightipr/session/subdivide.cpp'), '-o', str(exe)], env=env, capture_output=True, text=True)
            self.assertEqual(made.returncode, 0, made.stderr[-3000:])
            return subprocess.run([str(exe), *arguments], env=env, capture_output=True, text=True)

    def test_every_pose_is_the_same_mix(self):
        done = self.run_check()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == '__main__':
    import sys
    if sys.argv[1:] == ['time']:
        print(SurfaceRecipe().run_check('time').stdout)
    else:
        unittest.main()

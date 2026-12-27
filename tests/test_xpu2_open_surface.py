# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Whether a mesh is an open sheet (its index of refraction is then the same from either side) is asked of every mesh XPU2 makes,
and of a posed one before its picture. xpu2/interactive/open_surface.h answers in two parts, what the triangles enclose and
whether an edge borders one of them alone; here both are compiled and held against the plain way of asking, a map of places and a
map of edges, on closed bodies, sheets, bodies with holes, split seams and broken triangles."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'xpu2/interactive'
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
PROGRAM = r'''
#include "open_surface.h"
#include <array>
#include <chrono>
#include <cstdio>
#include <map>
#include <string>
struct V3 { float x, y, z; };
struct Tri { unsigned a, b, c; };
struct Shape { std::string name; std::vector<V3> p; std::vector<Tri> t; };

// The plain way: every place and every edge in a map.
static bool plainBorder(const Shape& s) {
    std::map<std::array<uint32_t, 3>, uint32_t> places;
    std::vector<uint32_t> at;
    for (const V3& p : s.p) {
        std::array<uint32_t, 3> k;
        std::memcpy(k.data(), &p, 12);
        at.push_back(places.emplace(k, uint32_t(places.size())).first->second);
    }
    std::map<std::pair<uint32_t, uint32_t>, int> edges;
    for (const Tri& t : s.t) {
        if (t.a >= at.size() || t.b >= at.size() || t.c >= at.size()) continue;
        const uint32_t v[3] = {at[t.a], at[t.b], at[t.c]};
        if (v[0] == v[1] || v[1] == v[2] || v[0] == v[2]) continue;
        for (int e = 0; e < 3; ++e) ++edges[{std::min(v[e], v[(e + 1) % 3]), std::max(v[e], v[(e + 1) % 3])}];
    }
    for (const auto& e : edges)
        if (e.second == 1) return true;
    return false;
}

// A ball's or a part of a ball's net: from latitude a to b (0 to 1), turned from 0 to `round` of a full turn. Its seam's
// vertices are its own where `split` (as at a UV seam), at the very places of the first ones.
static Shape ball(const char* name, int across, int down, double a, double b, double round, bool split) {
    Shape s{name, {}, {}};
    const double pi = 3.14159265358979323846;
    const bool whole = round >= 1;
    const int columns = whole && !split ? across : across + 1;
    for (int j = 0; j <= down; ++j)
        for (int i = 0; i < columns; ++i) {
            const double th = pi * (a + (b - a) * j / down), ph = 2 * pi * round * (whole ? i % across : i) / across;
            // The poles are one place each, whatever the angle.
            const bool pole = (j == 0 && a <= 0) || (j == down && b >= 1);
            s.p.push_back({pole ? 0.0f : float(std::sin(th) * std::cos(ph)), pole ? 0.0f : float(std::sin(th) * std::sin(ph)), float(std::cos(th))});
        }
    const auto at = [&](int i, int j) { return unsigned(j * columns + (columns == across ? i % across : i)); };
    for (int j = 0; j < down; ++j)
        for (int i = 0; i < across; ++i) {
            s.t.push_back({at(i, j), at(i, j + 1), at(i + 1, j + 1)});
            s.t.push_back({at(i, j), at(i + 1, j + 1), at(i + 1, j)});
        }
    return s;
}

// A box with its six sides' vertices apart (hard edges), without those sides that `without` names.
static Shape box(const char* name, unsigned without) {
    Shape s{name, {}, {}};
    for (int side = 0; side < 6; ++side) {
        if (without >> side & 1) continue;
        const int axis = side / 2;
        const float at = side % 2 ? 1.0f : -1.0f;
        const unsigned first = unsigned(s.p.size());
        for (int k = 0; k < 4; ++k) {
            const float u = (k == 1 || k == 2) ? 1.0f : -1.0f, v = k >= 2 ? 1.0f : -1.0f;
            float p[3];
            p[axis] = at, p[(axis + 1) % 3] = u, p[(axis + 2) % 3] = v;
            s.p.push_back({p[0], p[1], p[2]});
        }
        if (side % 2) s.t.push_back({first, first + 1, first + 2}), s.t.push_back({first, first + 2, first + 3});
        else s.t.push_back({first, first + 2, first + 1}), s.t.push_back({first, first + 3, first + 2});
    }
    return s;
}

int main(int argc, char**) {
    if (argc > 1) {  // the time a posed body takes: a net about as dense as a creature's, two sizes
        for (int across : {600, 1300}) {
            const Shape s = ball("dense", across, across / 2, 0, 1, 1, true);
            for (int part = 0; part < 2; ++part) {
                const auto from = std::chrono::steady_clock::now();
                const bool is = part ? openmesh::border(s.p, s.t) : openmesh::sheet(s.p, s.t);
                std::printf("%s %zu triangles: %d in %.1f ms\n", part ? "border" : "sheet", s.t.size(), int(is), std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - from).count());
            }
        }
        return 0;
    }
    std::vector<Shape> all;
    all.push_back(ball("ball", 40, 20, 0, 1, 1, false));
    all.push_back(ball("ball, split seam", 40, 20, 0, 1, 1, true));
    all.push_back(ball("ball open at its poles", 40, 20, 0.05, 0.95, 1, true));
    all.push_back(ball("bowl", 40, 10, 0.5, 1, 1, true));
    all.push_back(ball("strip", 30, 4, 0.48, 0.52, 0.08, false));
    all.push_back(ball("wing", 12, 12, 0.4, 0.6, 0.1, false));
    all.push_back(box("box", 0));
    all.push_back(box("room without a wall", 1));
    all.push_back(box("tube", 3));
    all.push_back(box("plane", 0x3e));
    // One triangle of a ball gone: a border, but no sheet.
    Shape hole = ball("ball without a triangle", 40, 20, 0, 1, 1, false);
    hole.t.erase(hole.t.begin() + 301);
    all.push_back(hole);
    // Triangles that are none (two corners at one place) and triangles that name no vertex are passed over by both.
    Shape broken = ball("ball with broken triangles", 40, 20, 0, 1, 1, false);
    broken.t.push_back({5, 5, 9});
    broken.t.push_back({1, 2, 4000000});
    all.push_back(broken);
    // The same plane twice, back to back: every edge has two triangles, nothing is enclosed, and there is no border.
    Shape twice = box("plane, both ways", 0x3e);
    twice.t.push_back({0, 1, 2});
    twice.t.push_back({0, 2, 3});
    twice.t.push_back({0, 2, 1});
    twice.t.push_back({0, 3, 2});
    all.push_back(twice);
    all.push_back({"nothing", {{0, 0, 0}, {1, 0, 0}, {0, 1, 0}}, {}});
    for (const Shape& s : all) {
        const bool sheet = openmesh::sheet(s.p, s.t), border = openmesh::border(s.p, s.t), plain = plainBorder(s);
        std::printf("%s|%d|%d|%d\n", s.name.c_str(), int(sheet), int(border), int(plain));
    }
}
'''
WANTED = {'ball': (0, 0), 'ball, split seam': (0, 0), 'ball open at its poles': (0, 1), 'bowl': (0, 1), 'strip': (1, 1), 'wing': (1, 1), 'box': (0, 0),
          'room without a wall': (0, 1), 'tube': (0, 1), 'plane': (1, 1), 'ball without a triangle': (0, 1), 'ball with broken triangles': (0, 0),
          'plane, both ways': (1, 0), 'nothing': (0, 0)}


@unittest.skipUnless(COMPILER.is_file(), 'needs the toolchain')
class OpenSurfaceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        source = Path(cls.folder.name) / 'open.cc'
        source.write_text(PROGRAM, encoding='utf-8', newline='\n')
        cls.program = Path(cls.folder.name) / 'open.exe'
        cls.env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
        made = subprocess.run([str(COMPILER), '-std=c++17', '-O2', '-Wall', '-Wextra', '-Werror', '-I' + str(SOURCE), str(source), '-o', str(cls.program)],
                              capture_output=True, text=True, env=cls.env)
        if made.returncode:
            raise AssertionError(made.stderr[-3000:])
        said = subprocess.run([str(cls.program)], capture_output=True, text=True, env=cls.env, check=True).stdout
        cls.found = {name: tuple(map(int, rest)) for name, *rest in (line.split('|') for line in said.splitlines())}

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_every_shape_was_asked(self):
        self.assertEqual(set(self.found), set(WANTED))

    def test_a_border_is_found_as_the_plain_way_finds_it(self):
        for name, (_, border, plain) in self.found.items():
            with self.subTest(name):
                self.assertEqual(border, plain)

    def test_sheets_and_borders(self):
        for name, wanted in WANTED.items():
            with self.subTest(name):
                self.assertEqual(self.found[name][:2], wanted)

    def test_the_scene_asks_the_quick_question_first(self):
        text = (SOURCE / 'cpu_scene.h').read_text(encoding='utf-8')
        self.assertIn('openmesh::sheet(m.positions,m.triangles)&&openmesh::border(m.positions,m.triangles)', text)
        self.assertIn('modoSourceOverride("MOONRAY_MODO_OPEN_MESH_REFRACTION")', text)


if __name__ == '__main__':
    unittest.main()

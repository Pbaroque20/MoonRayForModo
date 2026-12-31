# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A ray whose line goes past the boxes round all volumes calls none of their programs (async_integrator.h's volumesAhead, the boxes by
cpu_scene.h's volumeBoxes): a car with one glowing lamp's glass took more than twice as long for it. That must never leave out a ray that
meets one: both functions as they stand in the sources, against every triangle of random volumes, placed, turned and mirrored."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GXX = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'

PROGRAM = r'''
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdio>
#include <memory>
#include <mutex>
#include <random>
#include <vector>
#define X2_HD
typedef unsigned U32;
struct V3 { float x, y, z; };
struct Tri { unsigned a, b, c; };
@PART@
namespace guide { struct Table {}; }
namespace mixed { struct Config { U32 volumeCount = 1; static constexpr U32 VolumeBoxes = 8; U32 volumeBoxes = ~0u; float volumeBox[VolumeBoxes][6] = {}; }; }
struct MeshData { std::vector<V3> positions; std::vector<Tri> triangles; std::vector<std::vector<V3>> steps; mutable std::vector<PartBox> parts; };
struct Mesh { std::shared_ptr<const MeshData> data; int volume = -1; unsigned visibility = 0xffu; unsigned instance = 0; float objectToWorld[12] = {1,0,0,0,1,0,0,0,1,0,0,0}; };
struct Plan { std::vector<Mesh> meshes; struct { bool on = false; } motion; };
@BOXES@
@AHEAD@
typedef double D;
struct W { D x, y, z; };
static W at(const Mesh& m, V3 p) {
    if (!m.instance) return {p.x, p.y, p.z};
    const float* t = m.objectToWorld;
    return {D(p.x) * t[0] + D(p.y) * t[3] + D(p.z) * t[6] + t[9], D(p.x) * t[1] + D(p.y) * t[4] + D(p.z) * t[7] + t[10], D(p.x) * t[2] + D(p.y) * t[5] + D(p.z) * t[8] + t[11]};
}
static bool meets(W a, W b, W c, V3 o, V3 d, float tnear) {
    const W e{b.x - a.x, b.y - a.y, b.z - a.z}, f{c.x - a.x, c.y - a.y, c.z - a.z};
    const W p{d.y * f.z - d.z * f.y, d.z * f.x - d.x * f.z, d.x * f.y - d.y * f.x};
    const D det = e.x * p.x + e.y * p.y + e.z * p.z;
    if (det == 0) return false;
    const W s{o.x - a.x, o.y - a.y, o.z - a.z};
    const D u = (s.x * p.x + s.y * p.y + s.z * p.z) / det;
    const W q{s.y * e.z - s.z * e.y, s.z * e.x - s.x * e.z, s.x * e.y - s.y * e.x};
    const D v = (d.x * q.x + d.y * q.y + d.z * q.z) / det, t = (f.x * q.x + f.y * q.y + f.z * q.z) / det;
    return u >= 0 && v >= 0 && u + v <= 1 && t >= tnear;
}
int main() {
    std::mt19937 made(5);
    std::uniform_real_distribution<float> unit(0, 1);
    const auto within = [&](float a, float b) { return a + (b - a) * unit(made); };
    long met = 0, left = 0, wrong = 0, rays = 0, stripRays = 0, stripMet = 0, stripLeft = 0, stripOne = 0;
    for (int scene = 0; scene < 60; ++scene) {
        Plan plan;
        const int count = scene % 3 == 0 ? 1 : scene % 3 == 1 ? 6 : 40;
        const float far_ = scene % 5 == 4 ? 4000.0f : 3.0f, size = scene % 4 == 0 ? 0.02f : 0.4f;  // (a scene far from the middle)
        for (int i = 0; i < count + 2; ++i) {
            auto data = std::make_shared<MeshData>();
            const V3 middle{within(-3, 3) + (far_ > 3 ? far_ : 0), within(-3, 3), within(-3, 3)};
            Mesh m;
            m.instance = i % 3 == 1 ? 1 : 0;
            for (int k = 0; k < 9; ++k) {
                V3 p{within(-size, size), within(-size, size), within(-size, size)};
                if (!m.instance) p = {p.x + middle.x, p.y + middle.y, p.z + middle.z};
                data->positions.push_back(p);
            }
            if (m.instance) {  // turned, scaled, now and then mirrored
                for (int k = 0; k < 9; ++k) m.objectToWorld[k] = within(-1.5f, 1.5f);
                m.objectToWorld[9] = middle.x, m.objectToWorld[10] = middle.y, m.objectToWorld[11] = middle.z;
            }
            if (scene % 6 == 0 && !i) {  // a strip that follows a bend and climbs, as a car's lamp does
                data->positions.clear();
                for (int k = 0; k <= 40; ++k) {
                    const float turn = 0.08f * k, wide = 1.6f;
                    const V3 p{m.instance ? 0 : middle.x, m.instance ? 0 : middle.y, m.instance ? 0 : middle.z};
                    data->positions.push_back({p.x + wide * std::cos(turn), p.y + 0.05f * k, p.z + wide * std::sin(turn)});
                    data->positions.push_back({p.x + wide * std::cos(turn), p.y + 0.05f * k + 0.1f, p.z + wide * std::sin(turn)});
                }
            }
            for (unsigned k = 0; k + 2 < data->positions.size(); ++k) data->triangles.push_back({k, k + 1, k + 2});
            if (!m.instance && i % 4 == 3) {  // one that moves in the shutter
                data->steps.push_back(data->positions);
                for (V3& p : data->steps[0]) p = {p.x + 1, p.y - 0.5f, p.z + 0.2f};
            }
            m.volume = i < count ? i : -1;                     // the last two: no volumes
            if (i == count - 1 && count > 1) m.visibility = 0u;  // and one that no ray sees
            m.data = data;
            plan.meshes.push_back(m);
        }
        mixed::Config c;
        c.volumeBoxes = volumeBoxes(plan, c.volumeBox, mixed::Config::VolumeBoxes);
        mixed::Config one;  // as many boxes as there are volumes
        one.volumeBoxes = volumeBoxes(plan, one.volumeBox, unsigned(std::min(count, 8)));
        if (c.volumeBoxes > 8 || !c.volumeBoxes) { std::printf("boxes %u\n", c.volumeBoxes); return 1; }
        for (int r = 0; r < 3500; ++r, ++rays) {
            V3 o{within(-5, 5) + (far_ > 3 ? far_ : 0), within(-5, 5), within(-5, 5)}, d{within(-1, 1), within(-1, 1), within(-1, 1)};
            if (r % 10 == 0) d.x = 0;           // along the axes, where a slab is never crossed
            if (r % 20 == 0) d.y = 0;
            if (r % 40 == 0) d.y = -0.0f;
            if (r % 2) {  // half of them at a volume, its corners and edges among what they are aimed at
                const Mesh& m = plan.meshes[size_t(r / 2) % count];
                const size_t k = size_t(r / 7) % (m.data->positions.size() - 2);
                const W a = at(m, m.data->positions[k]), b = at(m, m.data->positions[k + 1]), e = at(m, m.data->positions[k + 2]);
                const float u = r % 11 == 0 ? 0.0f : unit(made), v = r % 13 == 0 ? 0.0f : (1 - u) * unit(made);
                d = {float(a.x + u * (b.x - a.x) + v * (e.x - a.x) - o.x), float(a.y + u * (b.y - a.y) + v * (e.y - a.y) - o.y), float(a.z + u * (b.z - a.z) + v * (e.z - a.z) - o.z)};
            }
            const float length = std::sqrt(d.x * d.x + d.y * d.y + d.z * d.z);
            d = {d.x / length, d.y / length, d.z / length};
            const float tnear = r % 7 == 0 ? 0.5f : 0.0f;
            bool hit = false;
            for (const Mesh& m : plan.meshes) {
                if (m.volume < 0 || !m.visibility) continue;
                for (size_t k = 0; k + 2 < m.data->positions.size() && !hit; ++k)
                    hit = meets(at(m, m.data->positions[k]), at(m, m.data->positions[k + 1]), at(m, m.data->positions[k + 2]), o, d, tnear);
                for (const auto& step : m.data->steps)
                    for (size_t k = 0; k + 2 < step.size() && !hit; ++k) hit = meets(at(m, step[k]), at(m, step[k + 1]), at(m, step[k + 2]), o, d, tnear);
            }
            const bool ahead = volumesAhead(c, o, d, tnear);
            met += hit, left += !ahead, wrong += hit && !ahead;
            if (scene % 6 == 0) stripMet += hit, stripLeft += !ahead, stripRays += 1, stripOne += !volumesAhead(one, o, d, tnear);
        }
        // None at all, or not known: as it says.
        mixed::Config none; none.volumeCount = 0;
        mixed::Config unknown;
        if (volumesAhead(none, {0, 0, 0}, {0, 0, 1}, 0) || !volumesAhead(unknown, {0, 0, 0}, {0, 0, 1}, 0)) return 2;
        plan.motion.on = true;
        bool placed = false;
        for (const Mesh& m : plan.meshes) placed = placed || (m.instance && m.volume >= 0 && m.visibility);
        if (placed != (volumeBoxes(plan, c.volumeBox, 8) == ~0u)) return 3;
    }
    std::printf("%ld %ld %ld %ld %ld %ld %ld %ld\n", rays, met, left, wrong, stripRays, stripMet, stripLeft, stripOne);
    return 0;
}
'''


def lifted(source, begins, ends):
    text = (ROOT / 'xpu2/interactive' / source).read_text(encoding='utf-8')
    start = text.index(begins)
    return text[start:text.index(ends, start) + len(ends)]


@unittest.skipUnless(GXX.is_file(), 'needs the toolchain')
class VolumeBoxes(unittest.TestCase):
    def test_no_ray_that_meets_a_volume_is_left_out(self):
        program = PROGRAM.replace('@BOXES@', lifted('cpu_scene.h', 'inline float boxArea(', ' return unsigned(lots.size());}')).replace(
            '@PART@', lifted('cpu_scene.h', 'struct PartBox{', '};')).replace('@AHEAD@', lifted('async_integrator.h', 'X2_HD inline bool volumesAhead(', '    return false;\n}'))
        self.assertNotIn('@', re.sub(r'//.*', '', program))
        with tempfile.TemporaryDirectory() as folder:
            source, made = Path(folder) / 'boxes.cpp', Path(folder) / 'boxes.exe'
            source.write_text(program, encoding='utf-8')
            env = {'PATH': str(GXX.parent), 'SystemRoot': 'C:\\Windows', 'TEMP': folder, 'TMP': folder}
            built = subprocess.run([str(GXX), '-std=c++17', '-O2', '-static', str(source), '-o', str(made)], capture_output=True, text=True, env=env)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = subprocess.run([str(made)], capture_output=True, text=True, env=env)
        self.assertEqual(ran.returncode, 0, ran.stdout)
        rays, met, left, wrong, strip, on_strip, past_parts, past_one = map(int, ran.stdout.split())
        self.assertEqual(wrong, 0)
        self.assertGreater(met, rays // 3)
        self.assertGreater(left, (rays - met) // 3)     # and many of those that meet none are
        # A strip round a bend: of the rays that meet nothing, the boxes round its parts stop far fewer than the one round it all.
        self.assertLess(3 * (strip - on_strip - past_parts), 2 * (strip - on_strip - past_one), (strip, on_strip, past_parts, past_one))

    def test_where_the_path_tracer_asks(self):
        source = re.sub(r'\s+', ' ', (ROOT / 'xpu2/interactive/async_integrator.h').read_text(encoding='utf-8'))
        self.assertIn('if (volumesAhead(c, ray.origin, ray.direction, ray.nearT)) { volumeLight = volumeRadianceCall(', source)
        self.assertIn('if (volumesAhead(c, shadowOrigin, wi, shadowNear)) {', source)
        # A light sample whose bounce stands for its shadow ray: again where no volume lies on the way, as in a scene without any.
        self.assertIn('dims = volumesAhead(c, shadowFrom, wi, shadowNear);', source)
        self.assertIn('!dims && shadowNear == start &&', source)


if __name__ == '__main__':
    unittest.main()

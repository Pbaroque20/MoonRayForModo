# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The light's looks into Rhea's store (rhea_light_core.h storeAt, cellMeans, cellLight; rhea/DESIGN.md 61) against the store's own
(rhea_store_core.h lookupHit), which are made in doubles: a graphics card for games does one sum of those in the time of sixty-four of
floats. The same cells, the same light, for each kind of camera, by the scene's middle and 100 km from it."""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
XPU2 = ROOT / 'xpu2/interactive'
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
CHECK = r"""
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <random>
#include <vector>
#include "async_integrator.h"
#include "rhea_light_core.h"
using namespace xpu2::interactive;
namespace rl = rhealight;
using surface::V3;
static std::mt19937 at(61);
static double U(double a = 0, double b = 1) { return std::uniform_real_distribution<double>(a, b)(at); }
static V3 way() {
    for (;;) {
        const double x = U(-1, 1), y = U(-1, 1), z = U(-1, 1), d = x * x + y * y + z * z;
        if (d > 1e-3 && d < 1) return V3{float(x / std::sqrt(d)), float(y / std::sqrt(d)), float(z / std::sqrt(d))};
    }
}
int main() {
    for (double far : {0.0, 1000.0, 100000.0})
        for (int kind = 0; kind < 3; ++kind) {
            // A camera turned any way, standing so far out.
            double q[4], l = 0, r[3][3];
            for (double& c : q) c = U(-1, 1), l += c * c;
            for (double& c : q) c /= std::sqrt(l);
            const double w = q[0], x = q[1], y = q[2], z = q[3];
            const double m[3][3] = {{1 - 2 * (y * y + z * z), 2 * (x * y + w * z), 2 * (x * z - w * y)},
                                    {2 * (x * y - w * z), 1 - 2 * (x * x + z * z), 2 * (y * z + w * x)},
                                    {2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y)}};
            std::memcpy(r, m, sizeof r);
            const double eye[3] = {far + 1.2345678, 2.3456789 - far, 0.5 * far + 3.4567891};
            rl::Settings s{};
            rheastore::View& v = s.store;
            v.kind = kind, v.levels = 4, v.lookupUp = 5, v.byObject = 1, v.scale = 2, v.grazing = 8, v.angle = kind == 1 ? 0.004 : 0.0012;
            v.fp[0] = kind ? 0 : 0.01, v.fp[1] = 0, v.fp[2] = 0;
            for (int i = 0; i < 3; ++i)
                for (int j = 0; j < 3; ++j) v.toCamera[i][j] = r[j][i], v.toCamera[3][j] -= eye[i] * r[j][i];
            v.toCamera[3][3] = 1;
            rl::lookFrom(s);
            // Surfaces before it, and the cells about each of them: some pixels' places and light in every one.
            struct Seen { float p[3], n[3], d[3]; unsigned geom; };
            std::vector<Seen> seen(20000);
            std::vector<rheastore::Entry> cells(1u << 20);
            std::vector<rheastore::Grad> slopes(cells.size());
            v.slots = cells.data(), v.grads = slopes.data(), v.mask = cells.size() - 1;
            for (Seen& o : seen) {
                const double depth = std::exp(U(-1, 3)), c[3] = {U(-0.4, 0.4) * depth, U(-0.4, 0.4) * depth, -depth};
                double p[3], d[3], along = 0;
                for (int i = 0; i < 3; ++i) p[i] = eye[i] + c[0] * r[0][i] + c[1] * r[1][i] + c[2] * r[2][i], o.p[i] = float(p[i]), d[i] = p[i] - eye[i], along += d[i] * d[i];
                const V3 n = way();
                o.n[0] = n.x, o.n[1] = n.y, o.n[2] = n.z, o.geom = unsigned(U(0, 3));
                for (int i = 0; i < 3; ++i) o.d[i] = float(d[i] / std::sqrt(along));
                // (Its size, as the store's own look works it out: found where the finest cells are put there.)
                double nn[3] = {n.x, n.y, n.z}, facing = 0;
                for (int i = 0; i < 3; ++i) facing += nn[i] * d[i];
                if (facing > 0) for (double& a : nn) a = -a;
                unsigned char bins[2];
                rheastore::binsOf(nn, bins);
                const double foot = kind == 1 ? v.angle : v.angle * (kind == 2 ? std::sqrt(along) : depth), way3[3] = {o.d[0], o.d[1], o.d[2]};
                const int first = rheastore::levelOf(foot * rheastore::stretch(nn, way3, v.grazing) * v.scale) + int(U(0, 2.2));
                const double size = std::ldexp(1.0, first);
                for (int corner = 0; corner < 8; ++corner) {
                    if (U() < 0.25) continue;
                    long long k[3];
                    for (int i = 0; i < 3; ++i) k[i] = (long long)std::floor(double(o.p[i]) / size - 0.5) + (corner >> i & 1);
                    unsigned long long h = rheastore::hashOf(k[0], k[1], k[2], first, bins[0], o.geom + 1) & v.mask;
                    while (cells[h].full && !(cells[h].x == k[0] && cells[h].y == k[1] && cells[h].z == k[2] && cells[h].level == first && cells[h].bin == bins[0] && cells[h].obj == o.geom + 1))
                        h = (h + 1) & v.mask;
                    if (cells[h].full) continue;
                    rheastore::Entry& e = cells[h];
                    e.x = k[0], e.y = k[1], e.z = k[2], e.level = short(first), e.bin = bins[0], e.full = 1, e.obj = o.geom + 1;
                    const double base[3] = {U(0, 2), U(0, 2), U(0, 2)}, g[3] = {U(-2, 2), U(-2, 2), U(-2, 2)};
                    for (int pixel = 0; pixel < 1 + int(U(0, 9)); ++pixel) {
                        const double a[3] = {U(-0.5, 0.5), U(-0.5, 0.5), 0.1 * U(-0.5, 0.5)}, much = U(0.01, 1);
                        float* t = slopes[h].s;
                        const int ia[6] = {0, 1, 2, 0, 0, 1}, ib[6] = {0, 1, 2, 1, 2, 2};
                        for (int i = 0; i < 3; ++i) t[i] += float(much * a[i]);
                        for (int i = 0; i < 6; ++i) t[3 + i] += float(much * a[ia[i]] * a[ib[i]]);
                        for (int ch = 0; ch < 3; ++ch) {
                            const double light = std::max(0.0, base[ch] + g[0] * a[0] + g[1] * a[1] + g[2] * a[2] + U(-0.1, 0.1));
                            e.v[ch] += float(much * light), e.v[3 + ch] += float(much * 0.5), e.v[6 + ch] += float(much * 0.1);
                            for (int i = 0; i < 3; ++i) t[9 + ch * 3 + i] += float(much * light * a[i]);
                        }
                        e.v[9] += float(much);
                    }
                }
            }
            int found = 0, parted = 0, sizes = 0, off = 0;
            double sum = 0, most = 0;
            for (const Seen& o : seen) {
                rheastore::Look a, b;
                rheastore::lookupHit(v, o.d, o.p, o.n, o.geom, a);
                rl::storeAt(s, v, V3{o.d[0], o.d[1], o.d[2]}, V3{o.p[0], o.p[1], o.p[2]}, V3{o.n[0], o.n[1], o.n[2]}, o.geom, b);
                if (a.found != b.found) { ++parted; continue; }
                if (!a.found) continue;
                ++found;
                if (a.up != b.up) { ++sizes; continue; }
                double worst = std::fabs(a.conf - b.conf);
                for (int ch = 0; ch < 3; ++ch)
                    worst = std::max({worst, std::fabs(a.rgb[ch] - b.rgb[ch]) / (0.01 + std::fabs(a.rgb[ch])), std::fabs(a.albedo[ch] - b.albedo[ch]) / 0.5});
                sum += worst, most = std::max(most, worst), off += worst > 1e-2;
            }
            std::printf("looks_%d_%d %d parted %d sizes %d off %d mean %.3g most %.3g\n", int(far), kind, found, parted, sizes, off, sum / std::max(1, found), most);
        }
    // Nothing there, and places no whole number tells of, are not found, and end.
    rl::Settings s{};
    std::vector<rheastore::Entry> none(16);
    s.store.slots = none.data(), s.store.mask = 15, s.store.angle = 0.001, s.store.toCamera[0][0] = s.store.toCamera[1][1] = s.store.toCamera[2][2] = s.store.toCamera[3][3] = 1;
    rl::lookFrom(s);
    int wrong = 0;
    for (const V3& p : {V3{0, 0, -1}, V3{1e30f, 0, -1}, V3{0, 0, 0}, V3{0, 0, 1}, V3{NAN, 0, -1}}) {
        rheastore::Look b;
        rl::storeAt(s, s.store, V3{0, 0, -1}, p, V3{0, 0, 1}, 0, b);
        wrong += b.found;
    }
    std::printf("nothing %d\n", wrong);
}
"""


class StoreLooks(unittest.TestCase):
    @unittest.skipUnless(COMPILER.is_file(), 'needs the compiler in toolchain/')
    def test_as_the_stores_own(self):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'looks.cc', Path(folder) / 'looks.exe'
            source.write_text(CHECK, encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ['PATH'])
            made = subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-w', '-I', str(XPU2), str(source), '-o', str(program)], capture_output=True, text=True, env=env)
            self.assertEqual(made.returncode, 0, made.stderr[-3000:])
            said = subprocess.run([str(program)], capture_output=True, text=True, env=env, timeout=120).stdout
        looks = re.findall(r'looks_(\d+)_(\d) (\d+) parted (\d+) sizes (\d+) off (\d+) mean (\S+) most (\S+)', said)
        self.assertEqual(len(looks), 9, said)
        for far, kind, found, parted, sizes, off, mean, most in looks:
            self.assertGreater(int(found), 15000, said)
            # A size on the edge between two may fall to either side of it, once in a great many.
            self.assertLessEqual(int(parted) + int(sizes) + int(off), 10, said)
            self.assertLess(float(mean), 1e-4, said)
        self.assertIn('nothing 0', said)

    def test_no_doubles_where_the_card_looks(self):
        source = (XPU2 / 'rhea_light_core.h').read_text(encoding='utf-8')
        looks = source[source.index('// --- The looks into the store ---'):source.index("// The store's light where a ray from afar came to")]
        lines = [line.strip() for line in looks.splitlines() if re.search(r'\bdouble\b', line) and not line.strip().startswith('//')]
        self.assertEqual(len(lines), 1, lines)       # (partsOf: where a place lies, once a look)
        for name in ('lookupHit(', 'rheastore::means(', 'cellColour(', 'rheastore::stretch('):
            self.assertNotIn(name, re.sub(r'//.*', '', source), name)


if __name__ == '__main__':
    unittest.main()

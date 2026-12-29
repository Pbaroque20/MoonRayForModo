# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The lamps in a reflection, as Rhea's drags look for them (xpu2/interactive/rhea_light_core.h nextGlint, lampIn): a lobe of plain
facets asked by its own function gives the general one's numbers to the last bit, what a lamp is said to add at the most is as good
as never less than what it adds, and one small against the lobe is told by its middle."""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
CHECK = r'''
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <random>
#include "async_integrator.h"
#include "rhea_light_core.h"
using namespace xpu2::interactive;
namespace rl = rhealight;
namespace sh = shade;
using surface::V3;
static std::mt19937 at(20261228);
static float U(float a = 0, float b = 1) { return std::uniform_real_distribution<float>(a, b)(at); }
static float dot3(const V3& a, const V3& b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
static V3 way() {
    for (;;) {
        const V3 v{U(-1, 1), U(-1, 1), U(-1, 1)};
        const float d = dot3(v, v);
        if (d > 1e-3f && d < 1) return V3{v.x / std::sqrt(d), v.y / std::sqrt(d), v.z / std::sqrt(d)};
    }
}
static V3 above(const V3& n, float least) {
    for (;;) {
        const V3 v = way();
        if (dot3(v, n) > least) return v;
    }
}
static bool same(const sh::Color& a, const sh::Color& b) { return a.x == b.x && a.y == b.y && a.z == b.z; }
static float lum(const sh::Color& c) { return 0.2126f * c.x + 0.7152f * c.y + 0.0722f * c.z; }
int main() {
    static sh::Bsdf b;
    int apart = 0, asked = 0, lamps = 0, over = 0, small = 0, told = 0;
    double worst = 0, off = 0;
    for (int t = 0; t < 6000; ++t) {
        sh::reset(b);
        const V3 N = way(), wo = above(N, 0.03f);
        const int kind = t % 5;
        const float rough = U(0.09f, 1.0f);
        const sh::Color tint{U(0.05f, 1), U(0.05f, 1), U(0.05f, 1)};
        const unsigned r = kind == 0   ? sh::lambertLobe(b, N, tint, true)
                           : kind == 1 ? sh::orenNayarLobe(b, N, tint, rough, true)
                                       : sh::cookTorranceLobe(b, kind == 2 ? sh::KindCookTorrance : sh::KindGGX, N, rough,
                                                              t % 3 ? sh::rgb(U(0.02f, 0.9f)) : sh::rgb(0), sh::rgb(0));
        const float spec = U() < 0.5f ? U(0.02f, 0.08f) : U(0.3f, 0.98f);
        if (t % 4) b.records[r].fresnel = sh::schlickFresnel(b.fresnels, sh::rgb(spec), 1.0f);
        b.records[r].scale = tint;
        sh::addLobe(b, r);
        const sh::Slice s{N, wo, sh::AllLobeTypes, sh::StfOff, true, true};
        // Asked in a direction, for a direction, and for all of it: as the general functions answer.
        apart += !same(rl::lobeWhole(b, r, s), sh::lobeAlbedo(b, r, s));
        for (int k = 0; k < 8; ++k, ++asked) {
            const V3 wi = k & 1 ? way() : above(N, 0.0f);
            float p = 0, q = 0;
            apart += !same(rl::lobeAsked(b, r, s, wi, p), sh::lobeEval(b, r, s, wi, q)) || p != q;
            V3 v{0, 0, 0}, w{0, 0, 0};
            const float r1 = U(), r2 = U();
            apart += !same(rl::lobeWay(b, r, s, r1, r2, v, p), sh::lobeSample(b, r, s, r1, r2, w, q)) || p != q || v.x != w.x || v.y != w.y || v.z != w.z;
        }
        if (kind < 2) continue;
        // A lamp in it: what it is said to add at the most against what it adds, its directions all taken.
        const sh::Color much = rl::lobeWhole(b, r, s);
        shade::State st{};
        st.P = V3{0, 0, 0}, st.N = st.Ng = N, st.wo = wo;
        for (int k = 0; k < 6; ++k) {
            lights::Light L{};
            L.type = lights::Sphere, L.sidedness = lights::Regular, L.radiance = V3{U(0.2f, 1), U(0.2f, 1), U(0.2f, 1)}, L.fallback = V3{1, 1, 1};
            const float d = U(1, 20);
            // Half of them about the lobe's middle.
            const float c = 2 * dot3(N, wo);
            const V3 mirror{c * N.x - wo.x, c * N.y - wo.y, c * N.z - wo.z}, any = above(N, -0.3f);
            V3 to = k & 1 ? V3{mirror.x + 0.4f * any.x, mirror.y + 0.4f * any.y, mirror.z + 0.4f * any.z} : any;
            const float l = std::sqrt(dot3(to, to));
            to = V3{to.x / l, to.y / l, to.z / l};
            L.radius = d * U(0.002f, 0.24f), L.radiusSq = L.radius * L.radius, L.position = V3{to.x * d, to.y * d, to.z * d};
            rl::Lamp lamp;
            rl::lampIn(b.records[r], st, lum(much), L, lamp);
            if (!(lamp.most < rl::Far)) continue;
            ++lamps;
            const float cosMost = std::sqrt(1 - L.radiusSq / (d * d));
            const sh::Frame f = sh::frame(to);
            double sum = 0;
            constexpr int Ways = 256;
            for (int q = 0; q < Ways; ++q) {
                const float z = 1 - (q + 0.5f) / Ways * (1 - cosMost), e = std::sqrt(std::max(0.0f, 1 - z * z)), a = 2.39996323f * q;
                const V3 wi{f.x.x * e * std::cos(a) + f.y.x * e * std::sin(a) + to.x * z, f.x.y * e * std::cos(a) + f.y.y * e * std::sin(a) + to.y * z,
                            f.x.z * e * std::cos(a) + f.y.z * e * std::sin(a) + to.z * z};
                float p = 0;
                const sh::Color got = sh::lobeEval(b, r, s, wi, p);
                sum += 0.2126 * got.x * L.radiance.x + 0.7152 * got.y * L.radiance.y + 0.0722 * got.z * L.radiance.z;
            }
            const double adds = sum / Ways * lamp.open;
            // (its solid angle, by itself)
            off = std::max(off, std::fabs(lamp.open / (2 * 3.14159265358979 * (1 - std::sqrt(1 - double(L.radiusSq) / (double(d) * d)))) - 1));
            if (adds > lamp.most) ++over, worst = std::max(worst, adds / std::max(1e-12f, lamp.most));
            // One small against the lobe: its middle alone against all of it.
            if (!lamp.small || !(adds > 1e-3 * lamp.open)) continue;
            float p = 0;
            const sh::Color got = sh::lobeEval(b, r, s, lamp.to, p);
            const double middle = (0.2126 * got.x * L.radiance.x + 0.7152 * got.y * L.radiance.y + 0.0722 * got.z * L.radiance.z) * lamp.open;
            ++small, told += std::fabs(middle / adds - 1) > 0.03;
        }
    }
    std::printf("asked %d apart %d lamps %d over %d worst %.3f small %d told %d off %.2g\n", asked, apart, lamps, over, worst, small, told, off);
}
'''


class Glints(unittest.TestCase):
    @unittest.skipUnless(COMPILER.is_file(), 'needs the compiler in toolchain/')
    def test_against_the_general_lobes(self):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'glints.cc', Path(folder) / 'glints.exe'
            source.write_text(CHECK, encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
            made = subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-w', '-I' + str(ROOT / 'xpu2/interactive'), '-I' + str(ROOT / 'rhea'),
                                   str(source), '-o', str(program)], capture_output=True, text=True, env=env)
            self.assertEqual(made.returncode, 0, made.stderr[-2000:])
            said = subprocess.run([str(program)], capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(said.returncode, 0, said.stdout + said.stderr)
        found = {name: float(value) for name, value in re.findall(r'(\w+) ([\d.e+-]+)', said.stdout)}
        self.assertEqual(found['asked'], 48000, said.stdout)
        self.assertEqual(found['apart'], 0, said.stdout)
        self.assertGreater(found['lamps'], 15000, said.stdout)
        # What is passed over adds up to a hundredth of a point's light: a lamp of the paint's own colour may come to twice what
        # its brightness tells, and that in one of two thousand.
        self.assertLess(found['over'], found['lamps'] / 1000, said.stdout)
        self.assertLess(found['worst'], 2.5, said.stdout)
        self.assertGreater(found['small'], 1500, said.stdout)
        self.assertLess(found['told'], found['small'] / 40, said.stdout)
        self.assertLess(found['off'], 1e-5, said.stdout)

    def test_every_lamp_and_direction_where_it_is_switched_off(self):
        core = (ROOT / 'xpu2/interactive/rhea_light_core.h').read_text(encoding='utf-8')
        self.assertIn('if (s.glintLeast > 0) lampIn(lobe, st, g.whole, L, lamp);', core)
        # (A lamp not asked about may add anything, and is none of the small ones.)
        lamp = core.split('struct Lamp {', 1)[1].split('\n};', 1)[0]
        self.assertIn('float most = Far;', lamp)
        self.assertIn('bool small = false;', lamp)
        session = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
        self.assertIn('XPU2_SESSION_RHEA_LIGHT_GLINT_LEAST', session)


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2's path guiding (xpu2/interactive/guide_core.h): the map's density is a density, its draws land where their
density says, and a lobe's samples drawn half from a learned map, weighed by both pdfs together, estimate the same
light as the lobe's own samples (unbiased), with less noise where the light comes from a small part of the sky."""
import os, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(r"C:\Users\Raphael Tobar\MoonRayForModo\toolchain\msys64\ucrt64\bin\g++.exe")
SOURCE = r"""
#include "interactive/guide_core.h"
#include <cassert>
#include <cmath>
#include <cstdio>
#include <random>
#include <vector>
using namespace xpu2::interactive::guide;
// Light from a small patch of the sky (about z 0.95 or more, x > 0), 50 there, 0.2 elsewhere.
static float light(float x, float y, float z) { return (z > 0.6f && x > 0.6f) ? 50.0f : 0.2f; }
int main() {
    std::mt19937 rng(7);
    std::uniform_real_distribution<float> U(0.0f, 0.99999994f);
    std::vector<Cell> cells(1u << 10);
    for (auto& c : cells) c = Cell{};
    Table t;
    t.cells = cells.data();
    t.mask = GU32(cells.size() - 1);
    t.minimum = 8;
    const float eye[3] = {0, 0, 0};
    // The same point finds the same cell; a point across the surface (its normal the other way) another.
    const GU64 k = keyOf(t, eye, 3.0f, 1.0f, 2.0f, 0, 0, 1), back = keyOf(t, eye, 3.0f, 1.0f, 2.0f, 0, 0, -1);
    assert(k != 0 && k != back);
    const GU32 cell = cellOf(t, k, true);
    assert(cell != ~0u && cellOf(t, k, false) == cell && cellOf(t, k, true) == cell && cellOf(t, back, false) == ~0u);
    noteNormal(t, cell, 0, 0, 1);
    Map m;
    readMap(t, cell, m);
    assert(!m.on);  // nothing learned yet: not used
    // Learning from the lobe's own (cosine) samples: light over the chance it was drawn with.
    for (int i = 0; i < 20000; ++i) {
        const float r1 = U(rng), r2 = U(rng);
        const float z = std::sqrt(r1), s = std::sqrt(1 - r1 * 1), phi = 2 * Pi * r2;
        const float sx = std::sqrt(std::max(0.0f, 1 - z * z));
        const float x = sx * std::cos(phi), y = sx * std::sin(phi);
        (void)s;
        learn(t, cell, binOf(x, y, z), light(x, y, z) / (z / Pi));
    }
    readMap(t, cell, m);
    assert(m.on && m.share > 0.25f && m.share < 0.5f);
    // Prepared by the cell as it learned (8, 32, 128... samples): a few times, its last table in use.
    assert(cells[cell].version >= 5 && cells[cell].lock == 0);
    // A density over the sphere: its integral one (uniform directions); none under the surface (n = z).
    double integral = 0;
    const int N = 400000;
    for (int i = 0; i < N; ++i) {
        const float z = 1 - 2 * U(rng), phi = 2 * Pi * U(rng), s = std::sqrt(std::max(0.0f, 1 - z * z));
        integral += pdf(m, s * std::cos(phi), s * std::sin(phi), z) * 4 * Pi;
        if (z < -0.5f) assert(pdf(m, s * std::cos(phi), s * std::sin(phi), z) == 0.0f);
    }
    integral /= N;
    std::printf("integral %f\n", integral);
    assert(std::fabs(integral - 1.0) < 0.01);
    // Its draws: in the bin picked, at the density pdf gives there.
    for (int i = 0; i < 20000; ++i) {
        float x, y, z;
        const float p = sample(m, U(rng), U(rng), x, y, z);
        assert(std::fabs(x * x + y * y + z * z - 1) < 1e-4f);
        assert(std::fabs(p - pdf(m, x, y, z)) <= 1e-5f * p + 1e-7f);
    }
    // The light a Lambert surface facing z gathers (light times cos over pi), by the lobe alone and by half the map's
    // draws weighed by both pdfs: the same on average, the guided far less noisy.
    auto gather = [&](bool guided, double& variance) {
        const int n = 200000;
        double sum = 0, sq = 0;
        for (int i = 0; i < n; ++i) {
            const float pick = U(rng), r1 = U(rng), r2 = U(rng);
            float x, y, z;
            if (guided && pick < m.share) {
                sample(m, r1, r2, x, y, z);
            } else {
                z = std::sqrt(r1);
                const float sx = std::sqrt(std::max(0.0f, 1 - z * z)), phi = 2 * Pi * r2;
                x = sx * std::cos(phi), y = sx * std::sin(phi);
            }
            const float lobe = z > 0 ? z / Pi : 0.0f;  // the lobe's pdf, and f (cos / pi) alike
            const float p = guided ? (1 - m.share) * lobe + m.share * pdf(m, x, y, z) : lobe;
            const double v = p > 0 ? double(light(x, y, z)) * lobe / p : 0.0;
            sum += v, sq += v * v;
        }
        const double mean = sum / n;
        variance = sq / n - mean * mean;
        return mean;
    };
    double vPlain, vGuided;
    const double plain = gather(false, vPlain), guided = gather(true, vGuided);
    std::printf("plain %f (var %f) guided %f (var %f)\n", plain, vPlain, guided, vGuided);
    assert(std::fabs(plain - guided) < 4 * std::sqrt((vPlain + vGuided) / 200000.0) + 1e-3);
    assert(vGuided < 0.5 * vPlain);
    return 0;
}
"""


class PathGuideCore(unittest.TestCase):
    def test_density_draws_and_unbiased_mix(self):
        self.assertTrue(COMPILER.exists(), "Native compiler required")
        with tempfile.TemporaryDirectory() as name:
            out = Path(name)
            src = out / 'test.cc'
            src.write_text(SOURCE)
            env = os.environ.copy()
            env['PATH'] = str(COMPILER.parent) + os.pathsep + env['PATH']
            built = subprocess.run([str(COMPILER), '-std=c++17', '-O2', '-I' + str(ROOT / 'xpu2'), str(src), '-o', str(out / 'test.exe')],
                                   env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = subprocess.run([str(out / 'test.exe')], env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)


class AlwaysOn(unittest.TestCase):
    def test_the_kit_always_asks_for_it_and_offers_no_switch(self):
        # The user, 2026-12-09: "let's have path guiding the default on and remove the switch in the UI".
        kit = ROOT / 'kit/MoonRayForModo'
        rdla = (kit / 'python/moonray_modo/rdla.py').read_text(encoding='utf-8')
        self.assertIn("1 if scene.get('_realtime') else 0,1]", rdla)
        for name in ('python/moonray_modo/scene_settings.py', 'render_settings.cfg', 'lxserv/moonray_render_settings.py'):
            self.assertNotIn('xpu2_guiding', (kit / name).read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()

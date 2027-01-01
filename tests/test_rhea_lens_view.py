# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Rhea through a dwVintageCamera's lens (rhea/lens_view.h, view.h; rhea/DESIGN.md 62): a pinhole at the lens's pupil, bent and darkened
by the place in the picture, against the lens's own ray through the middle of its iris, for every lens the camera has; and what its haze,
dust and filters spread of the light in it (rhea/lens_glow.h)."""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
XPU2 = ROOT / 'xpu2/interactive'
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
# (The scene's header stood in for: a view asks it for a mesh's corners alone.)
SCAN = r"""
#pragma once
#include <cstdint>
#include <vector>
#include "bvd.h"
namespace xpu2::interactive::cpu {
struct Corners { std::uint32_t a, b, c; };
struct Mesh {};
struct MeshData { std::vector<Corners> triangles; };
}
namespace rhea {
namespace cpu = xpu2::interactive::cpu;
inline surface::V3 vertexOf(const cpu::Mesh&, const cpu::MeshData&, std::uint32_t) { return {}; }
}
"""
CHECK = r"""
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <random>
#include <vector>
#include "async_integrator.h"
#include "view.h"
#include "lens_glow.h"
#include "lens_table.h"
#include "rhea_light_core.h"
using namespace xpu2::interactive;
int main() {
    std::mt19937 at(62);
    auto U = [&](double a, double b) { return std::uniform_real_distribution<double>(a, b)(at); };
    int lenses = 0, unmade = 0, missed = 0, brighter = 0, remade = 0, worn = 0, turned = 0, rings = 0, behind = 0, dull = 0, spots = 0, wrong = 0;
    long steps = 0;
    double back = 0, near = 0, far = 0, through = 0, card = 0, light = 0, glowing = 0, least = 9, greatest = 0, without = 0, even = 0;
    for (int model = 0; model < 40; ++model) {
        helios::Options o;
        o.model = model, o.focus = 1500;
        helios::Lens lens;
        try { lens.setup(o); } catch (...) { continue; }
        const auto table = lenstrace::Table::of(o, 1000, nullptr);
        const lenstrace::Lens& L = table->lens();
        if (!(L.focal > 0)) continue;
        ++lenses;
        // A camera placed and turned, of a part of its picture.
        const unsigned W = 960, H = 540;
        surface::Camera c{};
        c.type = surface::CameraPerspective, c.flags = surface::PerspectiveLens, c.map = table->words.data();
        c.dof = 1, c.lensRadius = 0.01f, c.focusDistance = 1.5f, c.nearClip = 0.001f, c.farClip = 1e4f, c.regionX = 3, c.regionY = 2;
        const float p = 36.0f / W / L.focal;
        c.rasterToCamera.m[0][0] = c.rasterToCamera.m[1][1] = p, c.rasterToCamera.m[2][2] = c.rasterToCamera.m[3][3] = 1;
        c.rasterToCamera.m[3][0] = -0.5f * W * p, c.rasterToCamera.m[3][1] = -0.5f * H * p;
        const float w = 0.9510565f, x = 0.1f, y = 0.2744f, z = 0.0957f;
        const float q[3][3] = {{1 - 2 * (y * y + z * z), 2 * (x * y + w * z), 2 * (x * z - w * y)},
                               {2 * (x * y - w * z), 1 - 2 * (x * x + z * z), 2 * (y * z + w * x)},
                               {2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y)}};
        surface::Matrix r{};
        for (int i = 0; i < 3; ++i)
            for (int j = 0; j < 3; ++j) r.m[i][j] = q[i][j];
        r.m[3][0] = 4, r.m[3][1] = -2, r.m[3][2] = 7, r.m[3][3] = 1;
        c.cameraToRender = c.camera2Render = r;
        rhea::View v, again;
        if (!v.init(c, W, H) || !v.lensView() || surface::tracesLens(v.lens())) {
            ++unmade;
            continue;
        }
        remade += !again.init(c, W, H) || again.lensView() != v.lensView();
        surface::Camera drag = c;  // (a drag's steps': all three colours in a ray)
        drag.map = table->rays(true).data();
        remade += !again.init(drag, W, H) || again.lensView() != v.lensView();
        rhealight::Settings s{};
        s.lens = 1, v.lensOnCard(s.lensAt, s.lensPer, s.lensBend, s.lensPast);
        for (int k = 0; k < 1500; ++k) {
            const double px = U(0, W), py = U(0, H), deep = U(0.8, 30);
            surface::LensRay want;
            surface::Ray got;
            if (surface::lensSample(c, float(px), float(py), 0.5f, 0.5f, 0.0f, want) != surface::CameraResult::Made) continue;
            // Where each of them has a thing so deep before the film, in the picture; the view's ray through its own point of it.
            surface::V3 mine;
            const rhea::D3 a = v.camera(want.ray.origin), b = v.camera(surface::add(want.ray.origin, want.ray.direction));
            const surface::V3 theirs = surface::add(want.ray.origin, surface::mul(want.ray.direction, float((-deep - a.z) / (b.z - a.z))));
            double x1, y1, w1, x2, y2, w2;
            if (!v.ray(px, py, got) || !v.pointAt(px, py, deep, mine) || !v.lift(mine, x1, y1, w1) || !v.lift(theirs, x2, y2, w2)) {
                ++missed;
                continue;
            }
            behind += !(got.nearT >= 0) || got.nearT > 0.01f || !(got.farT > 9000);  // (a ray that begins before its place meets nothing on the card)
            back = std::max(back, std::hypot(x1 - px, y1 - py));
            double& off = deep < 3 ? near : far;
            off = std::max(off, std::hypot(x2 - px, y2 - py));
            const double t[3] = {double(mine.x) - got.origin.x, double(mine.y) - got.origin.y, double(mine.z) - got.origin.z};
            const double d[3] = {got.direction.x, got.direction.y, got.direction.z};
            through = std::max(through, std::hypot(t[1] * d[2] - t[2] * d[1], t[2] * d[0] - t[0] * d[2], t[0] * d[1] - t[1] * d[0]) / deep / p);
            float cx = float(px), cy = float(py);
            double bx = px, by = py;
            rhealight::throughLens(s, cx, cy), v.bent(bx, by);
            card = std::max(card, std::hypot(cx - bx, cy - by));
        }
        // The same glass with haze, dust, a hood and a diffusion filter before it, in a tall picture whose corners it may not cover: the
        // same bend, from the same place, and a view of it all the same.
        helios::Options used = o;
        used.haze = 0.1, used.dust = 0.03, used.hoodLength = 50, used.plateCount = 1;  // (fractions: the camera's 10 and 3 per cent)
        used.plates[0].diffusion = 0.05, used.plates[0].ghosts = true, used.plates[0].thickness = 5, used.plates[0].spacing = 3;
        const auto old = lenstrace::Table::of(used, 1000, nullptr);
        const double tall = std::hypot(18.0, 22.5) / L.focal;
        const auto clean = rhea::LensView::of(L, tall), dusty = rhea::LensView::of(old->lens(), tall);
        if (!clean || !dusty) ++worn;
        else {
            for (int k = 0; k <= 20; ++k) turned += std::fabs(clean->bent(tall * tall * k / 20) - dusty->bent(tall * tall * k / 20)) > 2e-3;
            // No rings in its light: no lighter anywhere farther out.
            float had[3], much[3];
            dusty->through(0, had);
            for (int k = 1; k <= 200; ++k) {
                dusty->through(std::pow(tall * k / 200, 2), much);
                rings += much[1] > 1.01f * had[1], had[1] = std::min(had[1], much[1]);
            }
        }
        // And the light it turns aside (every fourth lens). A lamp in the dark, seen through it: the lens's own samples at a few places, none
        // of them out of focus, against a picture of the lamp through the same glass with nothing on it, which the glow is laid over.
        if (lenses % 4 == 1) {
        used.focus = 1e7;
        const auto clear = lenstrace::Table::of(used, 1000, nullptr);
        surface::Camera h = c;
        h.map = clear->words.data();
        rhea::View hazy, clean;
        surface::Camera wiped = h;
        wiped.map = clear->rays(false, true).data();
        // (Its own block for those rays, and none for a lens with nothing on it.)
        wrong += clear->clear.empty() || wiped.map == h.map || table->rays(false, true).data() != table->words.data() || clear->rays(true, true).data() == clear->rays(true).data();
        if (!hazy.init(h, W, H) || !hazy.lensView() || !hazy.lensView()->spreads || !clean.init(wiped, W, H) || clean.lensView()->spreads) {
            ++worn;
            continue;
        }
        const double lampX = 330, lampY = 200, lampR = 45;
        const double axisX = 0.5 * W - c.regionX, axisY = 0.5 * H - c.regionY;
        const auto seen = [&](double a, double b) { return std::hypot(a - lampX, b - lampY) < lampR ? 200.0 : 0.1; };
        std::vector<float> drawn(size_t(W) * H * 4), made(size_t(W) * 3);
        for (unsigned y = 0; y < H; ++y)
            for (unsigned x = 0; x < W; ++x) {
                double bx = x + 0.5, by = y + 0.5;
                float much[3];
                clean.bent(bx, by), clean.dims(x + 0.5, y + 0.5, much);
                for (int k = 0; k < 3; ++k) drawn[(size_t(y) * W + x) * 4 + k] = float(seen(bx, by)) * much[k];
            }
        rhea::LensGlow glow;
        const auto each = [](size_t n, const auto& f) { for (size_t k = 0; k < n; ++k) f(k); };
        dull += !glow.of(hazy.lensFrame(), drawn.data(), 4, W, H, each) || glow.of(clean.lensFrame(), drawn.data(), 4, W, H, each) || !glow.of(hazy.lensFrame(), drawn.data(), 4, W, H, each);
        // In steps, for a picture that stays on the card (moonlightipr/src/picture/picture.cu's pictureCells and pictureDrawn, by hand here).
        rhea::LensGlow parts;
        steps += !parts.ready(hazy.lensFrame(), W, H) || parts.ready(clean.lensFrame(), W, H);
        {
            const unsigned size = parts.cell(), across = parts.across(), down = parts.down();
            std::vector<float> sums(size_t(across) * down * 3), rowMade(size_t(W) * 3);
            for (unsigned y = 0; y < H; ++y)
                for (unsigned x = 0; x < W; ++x)
                    for (int k = 0; k < 3; ++k) sums[(size_t(y / size) * across + x / size) * 3 + k] += drawn[(size_t(y) * W + x) * 4 + k];
            const float* laid = parts.laid(sums.data(), each);
            const auto between = [&](unsigned at, unsigned cells, float& way) {
                const float s = std::min(std::max((float(at) + 0.5f) / float(size) - 0.5f, 0.0f), float(cells - 1));
                const unsigned cell = std::min(unsigned(s), cells - 2);
                way = s - float(cell);
                return cell;
            };
            for (unsigned y = 0; y < H; y += 7) {
                glow.row(y, &drawn[size_t(y) * W * 4], 4, rowMade.data());
                float f, g;
                const unsigned row = between(y, down, f);
                for (unsigned x = 0; x < W; ++x) {
                    const float* a = laid + (size_t(row) * across + between(x, across, g)) * 3;
                    for (int k = 0; k < 3; ++k) {
                        const float here = a[k] + f * (a[across * 3 + k] - a[k]), there = a[3 + k] + f * (a[across * 3 + 3 + k] - a[3 + k]);
                        steps += drawn[(size_t(y) * W + x) * 4 + k] * parts.stays()[k] + here + g * (there - here) != rowMade[x * 3 + k];
                    }
                }
            }
        }
        for (const auto& at : {std::pair<unsigned, unsigned>{430, 200}, {480, 270}, {330, 330}, {640, 300}, {200, 420}}) {
            double sum = 0;
            constexpr int N = 40000;
            for (int n = 0; n < N; ++n) {
                lenstrace::Traced ray;
                const double q = std::sqrt(U(0, 1)), turn = U(0, 6.283185307179586);
                const auto any = [&](unsigned, float* u) { for (int k = 0; k < 4; ++k) u[k] = float(U(0, 0.9999999)); };
                lenstrace::trace(clear->lens(), float((axisX - at.first - 0.5) * p * L.focal), float((axisY - at.second - 0.5) * p * L.focal), float(q * std::cos(turn)),
                                 float(q * std::sin(turn)), n % std::max(1, clear->lens().bands), any, ray);
                if (ray.rgb[1] > 0) sum += ray.rgb[1] * seen(axisX - ray.d.x / ray.d.z / p, axisY - ray.d.y / ray.d.z / p) / N;
            }
            const float* from = &drawn[size_t(at.second) * W * 4];
            glow.row(at.second, from, 4, made.data());
            const double mine = made[at.first * 3 + 1];
            glowing += std::fabs(mine / sum - 1), least = std::min(least, mine / sum), greatest = std::max(greatest, mine / sum), ++spots;
            without += from[at.first * 4 + 1] * hazy.lensView()->kept[1] / sum;
        }
        // A picture of one brightness: as much light as the lens's own samples bring to its middle.
        std::fill(drawn.begin(), drawn.end(), 0.0f);
        for (unsigned y = 0; y < H; ++y)
            for (unsigned x = 0; x < W; ++x) clean.dims(x + 0.5, y + 0.5, &drawn[(size_t(y) * W + x) * 4]);
        glow.of(hazy.lensFrame(), drawn.data(), 4, W, H, each), glow.row(H / 2, &drawn[size_t(H / 2) * W * 4], 4, made.data());
        double all = 0;
        for (int n = 0; n < 40000; ++n) {
            lenstrace::Traced ray;
            const double q = std::sqrt(U(0, 1)), turn = U(0, 6.283185307179586);
            const auto any = [&](unsigned, float* u) { for (int k = 0; k < 4; ++k) u[k] = float(U(0, 0.9999999)); };
            lenstrace::trace(clear->lens(), 0.0f, 0.0f, float(q * std::cos(turn)), float(q * std::sin(turn)), n % std::max(1, clear->lens().bands), any, ray);
            all += ray.rgb[1] / 40000;
        }
        even = std::max(even, std::fabs(made[W / 2 * 3 + 1] / all - 1));
        }
        // Its light against the lens's own samples', at a few places from the middle out; no lighter anywhere farther out.
        float before = 1e9f;
        for (int k = 0; k <= 100; ++k) {
            float much[3];
            v.dims((0.5 - 0.005 * k) * W - 3, (0.5 - 0.005 * k) * H - 2, much);
            brighter += much[1] > 1.01f * before, before = much[1];
        }
        for (int k = 0; k < 4; ++k) {
            const float px = (0.5f - 0.15f * k) * W - 3, py = (0.5f - 0.15f * k) * H - 2;
            double sum = 0;
            for (int n = 0; n < 6000; ++n) {
                surface::LensRay ray;
                ray.pixel = 7, ray.index = unsigned(n);
                if (surface::lensSample(c, px, py, float(U(0, 0.99999)), float(U(0, 0.99999)), 0.0f, ray) == surface::CameraResult::Made) sum += ray.weight.y / 6000;
            }
            float much[3];
            v.dims(px, py, much);
            light = std::max(light, std::fabs(much[1] - sum));
        }
    }
    std::printf("worn %d turned %d rings %d behind %d\n", worn, turned, rings, behind);
    std::printf("steps %ld\n", steps);
    std::printf("spots %d dull %d wrong %d glowing %.4f least %.4f greatest %.4f without %.4f even %.4f\n", spots, dull, wrong, glowing / spots, least, greatest, without / spots, even);
    std::printf("lenses %d unmade %d missed %d brighter %d remade %d back %.5f near %.4f far %.4f through %.6f card %.6f light %.4f\n", lenses, unmade, missed, brighter,
                remade, back, near, far, through, card, light);
    // Another camera: as it was.
    rhea::View plain;
    surface::Camera c{};
    c.type = surface::CameraPerspective;
    c.rasterToCamera.m[0][0] = c.rasterToCamera.m[1][1] = 0.001f, c.rasterToCamera.m[2][2] = c.rasterToCamera.m[3][3] = 1;
    c.rasterToCamera.m[3][0] = -0.48f, c.rasterToCamera.m[3][1] = -0.27f;
    for (int i = 0; i < 4; ++i) c.cameraToRender.m[i][i] = 1;
    c.nearClip = 0.1f, c.farClip = 100;
    double x = 100.25, y = 50.5;
    float much[3] = {9, 9, 9};
    const bool made = plain.init(c, 960, 540);
    plain.bent(x, y), plain.straight(x, y);
    std::printf("plain %d same %d dims %d\n", made && !plain.lensView(), x == 100.25 && y == 50.5, plain.dims(5, 5, much) || much[0] != 9);
    return 0;
}
"""


class LensView(unittest.TestCase):
    @unittest.skipUnless(COMPILER.is_file(), 'needs the compiler in toolchain/')
    def test_as_the_lens_shows_it(self):
        env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            for name in ('view.h', 'lens_view.h', 'lens_glow.h', 'bvd.h'):  # (out of rhea/, for the header beside them to be SCAN)
                (folder / name).write_text((ROOT / 'rhea' / name).read_text(encoding='utf-8'), encoding='utf-8')
            (folder / 'scan.h').write_text(SCAN, encoding='utf-8')
            source, exe = folder / 'check.cpp', folder / 'check.exe'
            source.write_text(CHECK, encoding='utf-8')
            built = subprocess.run([str(COMPILER), '-std=c++17', '-O2', '-ffp-contract=off', '-w', '-I' + str(folder), '-I' + str(XPU2), '-I' + str(ROOT / 'vintage'),
                                    str(source), '-o', str(exe)], capture_output=True, text=True, env=env)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = subprocess.run([str(exe)], capture_output=True, text=True, env=env)
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        said = {name: float(value) for name, value in re.findall(r'(\w+) ([\d.e+-]+)', ran.stdout)}
        self.assertGreaterEqual(said['lenses'], 20, said)
        self.assertEqual((said['unmade'], said['missed'], said['brighter'], said['remade']), (0, 0, 0, 0), said)
        self.assertEqual((said['worn'], said['turned'], said['rings'], said['behind']), (0, 0, 0, 0), said)  # (haze, dust, a hood, a filter: the user's own camera has them)
        # A lamp's light beside it, through such a lens: a tenth of what the lens shows there without what it spreads, all of it with (its
        # own samples are 40,000 a place, and a tenth apart from place to place); and as much light as it brings to an evenly lit picture.
        self.assertEqual((said['dull'], said['spots'], said['wrong']), (0, 25, 0), said)
        # And made in steps, its cells added up elsewhere: the same picture to the last bit.
        self.assertEqual(said['steps'], 0, said)
        self.assertLess(said['without'], 0.15, said)
        self.assertLess(said['glowing'], 0.12, said)
        self.assertGreater(said['least'], 0.7, said)
        self.assertLess(said['greatest'], 1.45, said)
        self.assertLess(said['even'], 0.03, said)
        # In pixels of a picture 960 wide: there and back, and off the lens's own ray (a thing nearer than 3 m, and farther).
        self.assertLess(said['back'], 0.01, said)
        self.assertLess(said['near'], 1.0, said)
        self.assertLess(said['far'], 0.25, said)
        self.assertLess(said['through'], 0.05, said)  # (its ray goes through the point it has there)
        self.assertLess(said['card'], 0.001, said)
        self.assertLess(said['light'], 0.03, said)
        self.assertEqual((said['plain'], said['same'], said['dims']), (1, 1, 0), said)

    def test_every_ray_of_rheas_is_bent(self):
        """Each place a view's ray is made for a raster place, on the card and off it, takes the lens; no other camera's rays are touched."""
        card = (XPU2 / 'async_rhea.cu').read_text(encoding='utf-8')
        self.assertEqual((card.count('cameraSampleAt(*L.camera, x, y,'), card.count('cameraSampleAt('), card.count('rhealight::throughLens(L.s, x, y);')), (2, 2, 2))
        warp = (ROOT / 'rhea/object_warp.h').read_text(encoding='utf-8')
        self.assertEqual((warp.count('cameraSampleAt(*job_.camera, x, y,'), warp.count('cameraSampleAt('), warp.count('rl::throughLens(job_.s, x, y);')), (2, 2, 2))
        self.assertIn('cardLines && !nv.lensView() && cardLines(nv.chief()', warp)
        realtime = (ROOT / 'rhea/rhea_realtime.h').read_text(encoding='utf-8')
        self.assertNotIn('tracesLens', realtime)

    def test_the_lens_goes_out_of_what_is_learned_and_into_what_is_drawn(self):
        warp = (ROOT / 'rhea/object_warp.h').read_text(encoding='utf-8')
        self.assertIn('if (view.dims(x + 0.5, y + 0.5, much, true)) {', warp[warp.index('    void add(const View& view'):])  # (with what lands beside it)
        self.assertIn('throughGlass(nv, unsigned(i % w), unsigned(i / w), &color[i * 3]);', warp)
        self.assertIn('throughGlass(nv, x, unsigned(y), own.rgb);', warp)
        realtime = (ROOT / 'rhea/rhea_realtime.h').read_text(encoding='utf-8')
        light = realtime[realtime.index('    void lightOf(const cpu::Plan& b'):]
        self.assertIn('v.dims(double(i - y * w) + 0.5, double(y) + 0.5, much, true)', light)
        self.assertIn('/ much[c];', light)

    def test_realtime_goes_through_a_clean_glass_and_gets_its_glow_at_the_hand_over(self):
        """The user, 2026-12-30: "yes do the smooth glow in RT". A lamp's halo came as white specks, one ray in several hundred. In realtime
        alone, whoever draws the picture (Rhea, XPU2, or both in turn) and wherever it goes: the window, its display bytes, a denoised one,
        a file. A render's rays go as the lens turns them."""
        scene = (XPU2 / 'cpu_scene.h').read_text(encoding='utf-8')
        self.assertIn('plan.clearLens=glows&&plan.realtime&&plan.lens&&!plan.lens->clear.empty();', scene)
        self.assertIn('plan.camera.map=plan.lens->rays(plan.plainLens,plan.clearLens).data();', scene)
        self.assertIn('plan->lens->rays(plan->plainLens, plan->clearLens)', (XPU2 / 'async_gpu.h').read_text(encoding='utf-8'))
        # Rhea draws as XPU2 traces: none of it is in its pictures, which XPU2's are laid over and learned beside.
        self.assertNotIn('lens_glow', (ROOT / 'rhea/rhea_realtime.h').read_text(encoding='utf-8'))
        session = (XPU2 / 'xpu2_session.cc').read_text(encoding='utf-8')
        shared = session[session.index('class FadingShared {'):session.index('// Open Image Denoise on the processor, for a machine')]
        self.assertIn('if (!plan || !plan->clearLens || !plan->lens) return;', shared)
        self.assertIn('camera.map = plan->lens->rays(false).data();', shared)  # (the lens as it is)
        self.assertIn('if (!hazy) return publishAsIs(generation, key, width, height, row);', shared)
        self.assertEqual(shared.count('spreads(key, width, height, clean.data(), 3)'), 2)  # (a picture, and one that waits for room)
        self.assertIn('const bool spread = !painted && spreads(beauty, width, height, rgba, each);', shared)
        # (Such a picture is whole before any pixel of it goes to the screen.)
        self.assertIn('if (paints && rheaView.coloursLater && !shared.hazes()) {', (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8'))
        # Set with the plan, before its first picture: Rhea's, ahead of the frame, and the frame's own.
        self.assertEqual(session.count('shared.through(scene.plan.get());'), 2)
        early = session[session.index('auto rheaEarlyPhaseOne = [&](bool atOnce) -> bool {'):]
        self.assertLess(early.index('shared.through(scene.plan.get());'), early.index('rheaView.warpTo(*scene.plan)'))
        self.assertIn('liveId = id;\n                    shared.through(scene.plan.get());', session)
        self.assertLess(session.index('shared.finish(result.rgba, width, height);'), session.index('aov::writeOutputs(*scene.plan->aovs, result, width, height, warnings,'))
        # No picture goes round it.
        self.assertEqual(session.count('shared.publish('), 0)

    def test_moonlightiprs_realtime_has_it_too(self):
        """Marked by the kit while RT follows the scene; the film as its kernel puts a pixel on it (glassRay, cameraFrame)."""
        kit = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
        self.assertRegex((kit / 'panel.py').read_text(encoding='utf-8'), r"elif engine=='moonlightipr' and self\._following and not output:\n(?: +#.*\n| +from .*\n)* +scene=dict\(scene,_following=True\)")
        scene = (kit / 'moonlightipr_scene.py').read_text(encoding='utf-8')
        self.assertIn("(SCENE_GLOW if scene.get('_following') else 0)", scene)
        loader = (ROOT / 'moonlightipr/session/scene_loader.cpp').read_text(encoding='utf-8')
        self.assertEqual((re.search(r'SCENE_GLOW = (\d+)', scene).group(1), re.search(r'SCENE_GLOW = (\d+)', loader).group(1)), ('128', '128'))
        self.assertIn('settings.glow = lens && (head.flags & SCENE_GLOW) && !lens->clear.empty() ? lensOver(', loader)
        kernel = (ROOT / 'moonlightipr/src/device/kernel.cu').read_text(encoding='utf-8')
        self.assertIn('-lens.focal * across * (sx + params.cameraShift[0]), -lens.focal * up * (sy + params.cameraShift[1])', kernel)
        renderer = (ROOT / 'moonlightipr/src/renderer.cpp').read_text(encoding='utf-8')
        for line in ('scaleTo(u, halfHeight * float(params.width) / float(params.height));', 'scaleTo(v, halfHeight / aspect);',
                     'params.cameraShift[1] = camera.filmShift[1] * float(params.width) / float(params.height);'):
            self.assertIn(line, renderer)


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The dwVintageCamera's lens as XPU2 and MoonLightIPR trace it (vintage/lens_trace.h, lens_table.h): the same rays,
light and differentials as MoonRay's own (vintage/helios.h), in single precision."""
import importlib.util
import os
import pathlib
import re
import struct
import subprocess
import sys
import tempfile
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import entities, focus, moonlightipr_scene  # noqa: E402

XPU2 = ROOT / 'xpu2/interactive'
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'


def read(path):
    return (ROOT / path).read_text(encoding='utf-8')


def cut(text, start, end):
    """A piece of a source: from where start is in it to the first end after that, both kept."""
    at = text.index(start)
    return text[at:text.index(end, at) + len(end)]


def run(case, source, folders, *given):
    """A C++ program built and run by itself: what it printed. case: the test, which fails where it does."""
    env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
    with tempfile.TemporaryDirectory() as folder:
        path, exe = pathlib.Path(folder) / 'check.cpp', pathlib.Path(folder) / 'check.exe'
        path.write_text(source, encoding='utf-8')
        built = subprocess.run([str(COMPILER), '-std=c++17', '-O2', '-ffp-contract=off', '-Wall', '-Wextra'] + ['-I' + str(ROOT / f) for f in folders]
                               + [str(path), '-o', str(exe)], capture_output=True, text=True, env=env)
        case.assertEqual(built.returncode, 0, built.stderr[-3000:])
        ran = subprocess.run([str(exe)] + [str(g) for g in given], capture_output=True, text=True, env=env)
        case.assertEqual(ran.returncode, 0, ran.stdout)
        return ran.stdout


# Every lens helios.h has, and what goes in front of one, each sample traced twice with the same random numbers; then
# XPU2's camera (camera_core.h) against the plug-in's own ray (vintage_ray.inc), its matrices and all.
CHECK = r'''
#include <algorithm>
#include <cstdio>
#include <random>
#include <string>
#include <vector>
#include "camera_core.h"
#include "lens_table.h"
using namespace xpu2::interactive;

int wrong = 0;
double at(std::vector<double>& v, double part) {
    if (v.empty()) return 0;
    std::sort(v.begin(), v.end());
    return v[std::min(v.size() - 1, size_t(part * v.size()))];
}
double length(helios::V v) { return std::sqrt(v.dot(v)); }
helios::V exact(lenstrace::V v) { return {v.x, v.y, v.z}; }
helios::V exact(surface::V3 v) { return {v.x, v.y, v.z}; }

// How far the samples of a lens fall from helios.h's, and what is asked of them.
struct Tally {
    int samples = 0, apart = 0;  // apart: seen, stopped or given rays beside it by one of the two alone
    double light = 0, wanted = 0;
    std::vector<double> place, angle, weight, beside;
    void lit(const float* rgb, const double* want) {
        double worst = 0;
        for (int c = 0; c < 3; ++c)
            if (want[c] > 0 || rgb[c] > 0) worst = std::max(worst, std::fabs(rgb[c] - want[c]) / std::max(want[c], 1e-30));
        weight.push_back(worst);
    }
    void turned(helios::V main, helios::V aside, helios::V wantMain, helios::V wantAside) {
        const helios::V want = wantAside - wantMain, e = (aside - main) - want;
        beside.push_back(length(e) / std::max(length(want), 1e-30));
    }
    // The pupil's edge is found to 25 / 2^15 mm on the last surface: a sample whose last step goes the other way in
    // single precision is as far aside, a few thousandths of a millimetre at the front of the lens.
    void say(const std::string& name) {
        const double ratio = wanted > 0 ? light / wanted : 1;
        const bool good = apart <= samples / 200 && at(place, .5) < 5e-5 && at(place, .99) < 4e-3 && at(angle, .5) < 2e-6 &&
                          at(angle, .99) < 2e-5 && at(weight, .5) < 1e-6 && at(weight, .99) < 1e-3 && at(beside, .5) < 6e-3 &&
                          at(beside, .99) < 5e-2 && std::fabs(ratio - 1) < 2e-4 && (!samples || !weight.empty());
        wrong += !good;
        std::printf("%s %-40s of %5d apart %d | mm %.1e %.1e %.1e | angle %.1e %.1e | light %.1e %.1e, %.6f in all | beside %.1e %.1e\n",
                    good ? "  " : "!!", name.c_str(), samples, apart, at(place, .5), at(place, .99), at(place, 1), at(angle, .5), at(angle, .99),
                    at(weight, .5), at(weight, .99), ratio, at(beside, .5), at(beside, .99));
    }
};

struct Draws {  // helios.h's own numbers, for both to take the same turns
    uint32_t seed;
    void operator()(unsigned group, float* u) const {
        const uint32_t key = seed ^ (0x9e3779b9u * uint32_t(group - 1)), turn = group ? helios::mix(key ^ 0xc28e31a9u) : seed;
        float* to = u;
        if (group) *to++ = float(helios::uniform(helios::mix(key ^ 0x699a42efu)));
        for (int k = 0; k < 3; ++k) *to++ = float(helios::uniform(turn + k));
        for (int k = 0; k < 4; ++k) u[k] = std::min(u[k], 0x1.fffffep-1f);
    }
};

void compare(const std::string& name, const helios::Options& options, int samples, double width, double height) {
    helios::Lens lens;
    lens.setup(options);
    const auto table = lenstrace::Table::of(options, 1000, nullptr);
    const lenstrace::Lens& block = table->lens();
    std::mt19937 random(7 + options.model);
    std::uniform_real_distribution<double> any(0, 1);
    Tally t;
    for (int k = 0; k < samples; ++k) {
        const double x = (any(random) - .5) * width, y = (any(random) - .5) * height, u = any(random), v = any(random);
        const uint32_t pixel = random() & 0xffffff, index = random() & 1023;
        const auto want = lens.sample(x, y, u, v, pixel, index);
        lenstrace::Traced got;
        const double r = std::sqrt(v), turn = 2 * helios::pi * u;
        lenstrace::trace(block, float(x), float(y), float(r * std::cos(turn)), float(r * std::sin(turn)), lenstrace::bandOf(block, pixel, index),
                         Draws{helios::mix(pixel ^ helios::mix(index + 137))}, got);
        const double light = got.rgb[0] + got.rgb[1] + got.rgb[2], wanted = want.rgb[0] + want.rgb[1] + want.rgb[2];
        ++t.samples;
        if ((want.pupil > 0) != got.seen || (light > 0) != (wanted > 0)) {
            ++t.apart;
            continue;
        }
        t.light += light;
        t.wanted += wanted;
        if (!got.seen) continue;
        const helios::V d = exact(got.d).unit(), wantD = want.ray.d.unit();
        t.place.push_back(length(exact(got.p) - want.ray.p));
        t.angle.push_back(length(wantD.cross(d)));
        if (!(wanted > 0)) continue;
        t.lit(got.rgb, want.rgb);
        const auto wantAside = lens.differential(want, x + .01, y);
        lenstrace::V p, aside;
        const bool made = lenstrace::beside(block, got, float(x + .01), float(y), p, aside);
        if (made == (wantAside.d.x == want.ray.d.x && wantAside.d.y == want.ray.d.y && wantAside.d.z == want.ray.d.z)) ++t.apart;
        else if (made) t.turned(d, exact(aside).unit(), wantD, wantAside.d.unit());
    }
    t.say(name);
}

// VintageCamera::createDOFRay for a sample of the camera, and XPU2's.
void camera(const std::string& name, const helios::Options& options, double unit, bool moves, int samples) {
    helios::Lens lens;
    lens.setup(options);
    const auto table = lenstrace::Table::of(options, unit, nullptr);
    const float width = 960, height = 540, film = 36, focal = float(lens.focalLength());
    surface::Camera c{};
    c.type = surface::CameraPerspective;
    c.flags = surface::PerspectiveLens;
    c.map = table->words.data();
    c.dof = 1;
    c.lensRadius = float(focal / options.fstop / 2 / unit);
    c.focusDistance = float(options.focus / unit);
    c.nearClip = float(100 / unit);
    c.farClip = float(1e7 / unit);
    c.regionX = 3;
    c.regionY = 2;
    auto raster = [&](float wide) {
        surface::Matrix m{};
        m.m[0][0] = m.m[1][1] = wide / width / focal;
        m.m[2][2] = m.m[3][3] = 1;
        m.m[3][0] = -wide / 2 / focal;
        m.m[3][1] = -wide / 2 * height / width / focal;
        return m;
    };
    c.rasterToCamera = raster(film);
    c.rasterToCamera1 = raster(film * 1.02f);
    const float turn[4] = {0.9510565f, 0.1f, 0.2744f, 0.0957f};
    const float size = std::sqrt(turn[0] * turn[0] + turn[1] * turn[1] + turn[2] * turn[2] + turn[3] * turn[3]);
    float q[4], small[4] = {0.99995f, 0.0f, 0.0099998f, 0.0f};
    for (int k = 0; k < 4; ++k) q[k] = turn[k] / size;
    c.cameraToRender = surface::quaternionMatrix(q, {float(1200 / unit), float(1700 / unit), float(-900 / unit)});
    for (int k = 0; k < 4; ++k) c.closeToOpenRot[k] = small[k];
    c.closeToOpenTrans = {float(40 / unit), 0, float(-15 / unit)};
    c.motion = moves;
    std::mt19937 random(11);
    std::uniform_real_distribution<float> any(0, 1);
    Tally t;
    std::vector<double> clips;
    for (int k = 0; k < samples; ++k) {
        const float x = any(random) * (width - 4), y = any(random) * (height - 3), u = any(random), v = any(random), time = moves ? any(random) : 0;
        surface::LensRay got;
        got.pixel = random() & 0xffffff;
        got.index = random() & 1023;
        got.seed = 5;
        if (surface::cameraSample(c, x, y, u, v, time, got) != surface::CameraResult::Made) {
            ++wrong;
            continue;
        }
        // The plug-in's, from the numbers its base class hands it.
        const surface::Camera now = surface::cameraAtTime(c, time);
        float lx = u, ly = v;
        surface::toUnitDisk(lx, ly);
        lx *= c.lensRadius;
        ly *= c.lensRadius;
        const float sampleScale = 2.f * float(options.fstop) * float(unit) / float(lens.focalLength());
        const double lensU = std::atan2(ly, lx) / (2 * helios::pi), lensV = double(lx * lx + ly * ly) * sampleScale * sampleScale;
        auto place = [&](float px, float py) {
            const surface::V3 p = surface::transformH(now.rasterToCamera, {px, py, -1.f});
            return helios::V{lens.focalLength() * p.x / p.z, lens.focalLength() * p.y / p.z, 0};
        };
        const auto s = place(x + c.regionX, y + c.regionY), sx = place(x + c.regionX + 1, y + c.regionY), sy = place(x + c.regionX, y + c.regionY + 1);
        const auto main = lens.sample(s.x, s.y, lensU, lensV, got.pixel, got.index);
        const auto rx = lens.differential(main, sx.x, sx.y), ry = lens.differential(main, sy.x, sy.y);
        auto vec = [](helios::V w) { return surface::V3{float(w.x), float(w.y), float(w.z)}; };
        auto origin = [&](const helios::Ray& r) { return exact(surface::transformPoint(now.cameraToRender, surface::mul(vec(r.p), float(1 / unit)))); };
        auto direction = [&](const helios::Ray& r) { return exact(surface::vector(now.cameraToRender, vec(r.d))).unit(); };
        const double wanted = main.rgb[0] + main.rgb[1] + main.rgb[2], light = got.weight.x + got.weight.y + got.weight.z;
        ++t.samples;
        if ((light > 0) != (wanted > 0)) {
            ++t.apart;
            continue;
        }
        t.light += light;
        t.wanted += wanted;
        // The world's own rounding (a float's, metres from its origin) is in both.
        t.place.push_back(std::max(0.0, length(exact(got.ray.origin) - origin(main.ray)) * unit - 1e-3));
        t.angle.push_back(std::max(0.0, length(direction(main.ray).cross(exact(got.ray.direction).unit())) - 3e-7));
        const double tn = std::max(0., (-c.nearClip - main.ray.p.z / unit) / main.ray.d.z);
        const double tf = std::max(tn + 1e-6, (-c.farClip - main.ray.p.z / unit) / main.ray.d.z);
        clips.push_back(std::max(std::fabs(got.ray.nearT - tn) / std::max(tn, 1e-3), std::fabs(got.ray.farT - tf) / tf));
        if (!(wanted > 0)) continue;
        const float rgb[3] = {got.weight.x, got.weight.y, got.weight.z};
        t.lit(rgb, main.rgb);
        const helios::V d = exact(got.ray.direction), wantD = direction(main.ray);
        t.turned(d, exact(got.ray.dx), wantD, direction(rx));
        t.turned(d, exact(got.ray.dy), wantD, direction(ry));
        // Where the rays beside it start, from the sample's own.
        const helios::V o = exact(surface::vector(now.cameraToRender, vec((rx.p - main.ray.p) * (1 / unit))));
        t.beside.push_back(length(exact(got.ray.ox) - o) / std::max(length(o), 1e-30));
    }
    t.say(name);
    if (at(clips, 1) > 1e-4) {
        ++wrong;
        std::printf("!! its clip planes: %.1e\n", at(clips, 1));
    }
}

// A drag's steps (Table::rays): each ray the middle band's, its light in all three colours, whatever pixel and sample ask for it.
void together(const std::string& name, const helios::Options& options, int samples) {
    const auto table = lenstrace::Table::of(options, 1000, nullptr);
    const auto& rays = table->rays(true);
    const auto &parted = table->lens(), &whole = *reinterpret_cast<const lenstrace::Lens*>(rays.data());
    bool good = &table->rays(false) == &table->words && parted.bands == (options.dispersion ? 3 : 1) && whole.bands == 1 &&
                (options.dispersion ? rays.size() == table->words.size() : &rays == &table->words);
    std::mt19937 random(5);
    std::uniform_real_distribution<float> any(0, 1);
    int seen = 0, lit = 0, off = 0;
    for (int k = 0; k < samples; ++k) {
        const float x = (any(random) - .5f) * 36, y = (any(random) - .5f) * 24, r = std::sqrt(any(random)), turn = 6.2831853f * any(random);
        const uint32_t pixel = random(), index = random();
        const Draws draws{uint32_t(random())};
        const int band = lenstrace::bandOf(whole, pixel, index);
        lenstrace::Traced got, want;
        lenstrace::trace(whole, x, y, r * std::cos(turn), r * std::sin(turn), band, draws, got);
        lenstrace::trace(parted, x, y, r * std::cos(turn), r * std::sin(turn), options.dispersion ? 1 : 0, draws, want);
        const float third = options.dispersion ? 3.0f : 1.0f;
        off += band != 0 || got.seen != want.seen || std::fabs(got.rgb[1] * third - want.rgb[1]) > 1e-6f * want.rgb[1];
        if (!got.seen) continue;
        ++seen;
        off += length(exact(got.p) - exact(want.p)) > 0 || length(exact(got.d) - exact(want.d)) > 0;
        // The glass gives each colour the same; dust, haze and filters are each colour's own, and leave none out here.
        off += (got.rgb[0] > 0) != (got.rgb[1] > 0) || (got.rgb[2] > 0) != (got.rgb[1] > 0);
        if (!options.haze && !options.dust && !options.plateCount) off += got.rgb[0] != got.rgb[1] || got.rgb[2] != got.rgb[1];
        lit += got.rgb[1] > 0;
        lenstrace::V p, aside, wantP, wantAside;
        const bool made = lenstrace::beside(whole, got, x + .01f, y, p, aside), wanted = lenstrace::beside(parted, want, x + .01f, y, wantP, wantAside);
        off += made != wanted || (made && length(exact(aside) - exact(wantAside)) > 0);
    }
    good = good && !off && seen > samples / 2 && lit > samples / 2;
    wrong += !good;
    std::printf("%s all colours in a ray, %-34s of %5d seen %d, lit %d, off %d\n", good ? "  " : "!!", name.c_str(), samples, seen, lit, off);
}

int main() {
    const int lenses = int(sizeof(helios::profiles) / sizeof(helios::profiles[0]));
    for (int m = 0; m < lenses; ++m) {
        const auto& design = helios::profiles[m];
        const double width = design.fieldRadius > 30 ? 56 : 36, height = design.fieldRadius > 30 ? 56 : 24;
        helios::Options o;
        o.model = m;
        o.fstop = design.wide;
        o.focus = 2000;
        compare("lens " + std::to_string(m) + " wide open", o, 200, width, height);
        o.fstop = std::min(16., std::max(5.6, design.wide * 2));
        o.focus = 700;
        o.rotation = 13;
        o.dispersion = true;
        compare("lens " + std::to_string(m) + " stopped down, dispersion", o, 200, width, height);
    }
    helios::Options o;
    o.fstop = 2.8;
    o.focus = 3000;
    o.haze = .03;
    o.dust = .02;
    o.exposure = true;
    compare("haze, dust, a real exposure", o, 800, 36, 24);
    o.compensation = .8;
    compare("its falloff given back", o, 400, 36, 24);
    o.haze = o.dust = o.compensation = 0;
    o.plateCount = 1;
    o.plates[0].diffusion = .05;
    o.plates[0].diffusionProfile = 1;
    o.plates[0].transmission[1] = .7;
    compare("a thin diffusion sheet", o, 800, 36, 24);
    o.plateCount = 3;
    for (int i = 0; i < 3; ++i) {
        auto& plate = o.plates[i];
        plate.thickness = 2 + i;
        plate.spacing = 5;
        plate.reflection = .9;
        plate.ghosts = true;
        plate.diffusion = i == 1 ? 0 : .04;
        plate.diffusionProfile = i;
        plate.diameter = 60 + 10 * i;
        plate.depth = 3;
        plate.transmission[0] = .9;
        plate.transmission[2] = i == 2 ? 0 : .6;
    }
    o.hoodLength = 40;
    o.hoodRear = 85;
    o.hoodFront = 100;
    o.haze = .01;
    o.dispersion = true;
    compare("three glass filters, their rings, a hood", o, 1600, 36, 24);
    // A drag's steps through some of them.
    for (int m : {0, 7, lenses - 1}) {
        helios::Options quick;
        quick.model = m;
        quick.fstop = std::max(4., helios::profiles[m].wide);
        quick.focus = 900;
        together("lens " + std::to_string(m) + " without dispersion", quick, 300);
        quick.dispersion = true;
        together("lens " + std::to_string(m), quick, 600);
        quick.compensation = .8;
        together("lens " + std::to_string(m) + ", its falloff given back", quick, 600);
        quick.haze = .15;
        quick.dust = .1;
        quick.plateCount = 1;
        quick.plates[0].diffusion = .05;
        quick.plates[0].transmission[0] = .6;
        together("lens " + std::to_string(m) + ", dust, haze and a filter", quick, 600);
    }
    // Through the camera: nothing there that draws, as XPU2 draws from its own streams.
    helios::Options clean;
    clean.fstop = 2;
    clean.focus = 1500;
    clean.dispersion = true;
    camera("XPU2's camera, a scene in metres", clean, 1000, false, 400);
    camera("XPU2's camera moving, in centimetres", clean, 10, true, 400);
    clean.plateCount = 1;
    clean.plates[0].ghosts = false;
    clean.plates[0].thickness = 3;
    clean.plates[0].diameter = 58;
    clean.plates[0].transmission[2] = .5;
    camera("XPU2's camera, a glass filter in its ring", clean, 1000, false, 400);
    // XPU2's draws for dust and filters: even over the samples, and no group's another's.
    double mean[5][4] = {}, alike = 0;
    for (int k = 0; k < 4000; ++k) {
        float u[5][4];
        for (unsigned g = 0; g < 5; ++g) surface::LensDraws{{unsigned(k % 64), unsigned(k / 64), 5, 0}}(g, u[g]);
        for (int g = 0; g < 5; ++g)
            for (int i = 0; i < 4; ++i) {
                mean[g][i] += u[g][i] / 4000;
                wrong += !(u[g][i] >= 0 && u[g][i] < 1);
                for (int h = 0; h < g; ++h) alike += std::fabs(u[g][i] - u[h][i]) < 1e-6;
            }
    }
    for (auto& group : mean)
        for (double m : group) wrong += std::fabs(m - .5) > .03;
    wrong += alike > 4;
    std::printf("%d\n", wrong);
    return wrong != 0;
}
'''


class Arithmetic(unittest.TestCase):
    @unittest.skipUnless(COMPILER.is_file(), 'Native compiler required')
    def test_a_sample_is_moonrays(self):
        run(self, CHECK, ('xpu2/interactive', 'vintage'))

    def test_a_setting_more_stops_the_build(self):
        # lens_trace.h follows helios.h by hand: a term more there must not go untraced here in silence.
        table = read('vintage/lens_table.h')
        for held in ('sizeof(helios::Surface) == 5 * sizeof(double)', 'sizeof(helios::Plate) == 88', 'sizeof(helios::Options) == 440',
                     'int(Lens::MaxPlates) == helios::maxPlates'):
            self.assertIn(held, table)

    def test_the_card_is_given_no_variable_and_no_double(self):
        # A constant at namespace scope is a variable in every module that includes it; a double runs at 1/64 speed.
        code = re.sub(r'//[^\n]*', '', read('vintage/lens_trace.h'))
        self.assertNotRegex(code, r'(?m)^(static|inline|constexpr|const|extern)\b')
        self.assertNotIn('double', code)
        for number in re.findall(r'(?<![\w.])\d+\.\d*(?:[eE][-+]?\d+)?(?!\w)', code):
            self.fail(number + ' is a double')


# XPU2's own functions that fill its pictures on the way, cut out of its sources: a view of three smooth colours, sampled a ray
# or a few a pixel through a lens that gives each ray one of them, must come out in its colours.
PICTURES = r'''
#include <algorithm>
#include <atomic>
#include <cstdio>
#include <cstring>
#include <random>
#include <vector>
#include "lens_table.h"
#define X2_HD
using U32 = unsigned;
@PAIR@
@LEVEL@
namespace cpu {
template <class F> void parallelRange(size_t n, const F& f) {
    f(0, n / 3);
    f(n / 3, n);
}
}  // namespace cpu
struct Plan {
    U32 width, height;
    std::shared_ptr<const lenstrace::Table> lens;
    struct { const void* map; } camera;
    std::vector<U32> sampleBase;
    bool realtime;
};
struct Renderer {
    const Plan* plan_;
    bool fromTheFirst_ = true;
@FILL@
};

int main() {
    helios::Options o;
    o.dispersion = true;
    Plan plan{97, 61, lenstrace::Table::of(o, 1000, nullptr), {}, {}, false};
    plan.camera.map = plan.lens->words.data();
    const size_t pixels = size_t(plan.width) * plan.height;
    auto light = [&](size_t i, int c) {
        const float x = float(i % plan.width) / 97, y = float(i / plan.width) / 61;
        return c == 0 ? 1 + x : c == 1 ? .8f - .3f * y : .3f + .1f * x + .1f * y;
    };
    std::mt19937 random(2);
    std::vector<PictureLevel> levels;
    std::vector<unsigned char> there;
    int wrong = 0;
    // How many samples have each colour, against one after another.
    for (U32 pixel = 0; pixel < 2000; ++pixel)
        for (U32 n = 0, of[3], one[3] = {}; n < 40; ++n) {
            Renderer::coloursOf(plan.lens->lens(), pixel, n, of);
            for (int c = 0; c < 3; ++c) one[c] = 0;
            for (U32 k = 0; k < n; ++k) ++one[lenstrace::bandOf(plan.lens->lens(), pixel, pairPlace(pixel, k))];
            for (int c = 0; c < 3; ++c) wrong += of[c] != one[c];
        }
    // A sample a pixel; a sample in one pixel of each 4 x 4 (a drag's first pass); up to three of them, or none; and up to six,
    // where a pixel with four or more keeps what it has, up to half as much again of one colour, but not in realtime (the last
    // four), where every pixel's colours are weighed by their samples.
    for (int run = 0; run < 8; ++run) {
        const int kind = run % 4;
        plan.realtime = run > 3;
        std::vector<unsigned char> counts(pixels);
        for (size_t i = 0; i < pixels; ++i) counts[i] = kind == 0 ? 1 : kind == 1 ? !(i % plan.width % 4) && !(i / plan.width % 4) : random() % (kind == 2 ? 4 : 7);
        std::vector<float> rgba(pixels * 4, 7.0f);
        for (size_t i = 0; i < pixels; ++i) {
            float sum[3] = {};
            for (U32 k = 0; k < counts[i]; ++k) {
                const int band = lenstrace::bandOf(plan.lens->lens(), U32(i), pairPlace(U32(i), k));
                sum[band] += 3 * light(i, band);
            }
            for (int c = 0; c < 3; ++c) rgba[i * 4 + c] = counts[i] ? sum[c] / counts[i] : 0;
        }
        const std::vector<float> before = rgba;
        const bool done = Renderer{&plan}.joinColours(rgba.data(), 4, counts.data(), true, levels, there);
        float worst = 0;
        int touched = 0;
        for (size_t i = 0; i < pixels; ++i) {
            touched += rgba[i * 4 + 3] != 7;
            for (int c = 0; c < 3; ++c) {
                if (counts[i] >= 4 && !plan.realtime) touched += rgba[i * 4 + c] != before[i * 4 + c];
                else if (counts[i] >= 4) touched += std::fabs(rgba[i * 4 + c] / light(i, c) - 1) > 1e-5f;
                else worst = std::max(worst, std::fabs(rgba[i * 4 + c] / light(i, c) - 1));
            }
        }
        const bool good = done && !touched && worst < (kind == 3 && !plan.realtime ? .6f : kind == 1 ? .25f : .12f);
        wrong += !good;
        std::printf("%s kind %d%s: at most %.3f from its light, %d touched\n", good ? "  " : "!!", kind, plan.realtime ? ", realtime" : "", worst, touched);
        // The same, but for the pixels without a sample, where they are to stay as they were.
        std::vector<float> kept = before;
        wrong += !Renderer{&plan}.joinColours(kept.data(), 4, counts.data(), false, levels, there);
        for (size_t i = 0; i < pixels; ++i)
            for (int c = 0; c < 4; ++c) wrong += kept[i * 4 + c] != (counts[i] ? rgba : before)[i * 4 + c];
        // Nothing to join: all three colours in each ray (a drag's step), another camera, samples begun elsewhere.
        Plan other[3] = {plan, plan, plan};
        other[0].camera.map = plan.lens->rays(true).data();
        other[1].lens.reset();
        other[2].sampleBase.assign(pixels, 1);
        for (const Plan& p : other) {
            rgba = before;
            wrong += Renderer{&p}.joinColours(rgba.data(), 4, counts.data(), true, levels, there) || rgba != before;
        }
        if (plan.realtime) continue;
        std::vector<unsigned char> enough(pixels, 5);
        wrong += Renderer{&plan}.joinColours(rgba.data(), 4, enough.data(), true, levels, there) || rgba != before;
        wrong += Renderer{&plan, false}.joinColours(rgba.data(), 4, counts.data(), true, levels, there) || rgba != before;
    }
    // A pixel without a sample has its nearest's, whatever the lens; one with keeps its own.
    std::vector<unsigned char> covered(pixels, 0);
    std::vector<float> rgb(pixels * 3, 0.0f);
    for (size_t i : {size_t(5 * 97 + 8), size_t(20 * 97 + 28), size_t(50 * 97 + 90)})
        covered[i] = 200, rgb[i * 3] = float(i), rgb[i * 3 + 1] = 2, rgb[i * 3 + 2] = 3;
    Renderer::fillUncovered(rgb, covered, plan.width, plan.height, levels);
    wrong += rgb[(5 * 97 + 8) * 3] != 5 * 97 + 8 || rgb[(4 * 97 + 9) * 3] != 5 * 97 + 8 || rgb[(51 * 97 + 91) * 3] != 50 * 97 + 90;
    for (size_t i = 0; i < pixels; ++i) wrong += rgb[i * 3 + 1] != 2 || rgb[i * 3 + 2] != 3;
    std::printf("%d wrong\n", wrong);
    return wrong != 0;
}
'''


class Xpu2(unittest.TestCase):
    """The lens in XPU2: a program module of its own, for the scenes that have one (the path tracer's own takes everyone's
    graphics card 17 minutes to compile, each time it changes)."""

    def test_no_other_program_holds_it(self):
        self.assertIn('#if !defined(__CUDACC__) || defined(XPU2_LENS_MODULE)\n#define XPU2_LENS_TRACE 1\n', read('xpu2/interactive/camera_core.h'))
        self.assertEqual([p.name for p in XPU2.glob('*.cu') if 'XPU2_LENS_MODULE' in p.read_text(encoding='utf-8')], ['async_lens.cu'])
        build = read('xpu2/interactive/build_async.py')
        self.assertNotIn('vintage/', build[build.index('\nHEADERS = ('):build.index('LENS_HEADERS = (')].split('\n#')[0])
        self.assertIn("compile_ptx, source, out / 'lens', 'async_lens.cu', HEADERS + LENS_HEADERS", build)

    def test_it_is_built_staged_and_recorded(self):
        session = read('xpu2/interactive/build_session.py')
        self.assertEqual(session.count("'lens/async_lens.ptx'"), 2)  # beside the program, and in the record the kit reads
        self.assertIn('VintageCamera.so.proxy', session)

    def test_a_scene_without_one_never_compiles_it(self):
        gpu = read('xpu2/interactive/async_gpu.h')
        self.assertEqual(gpu.count('lensReady()'), 3)  # itself, a scene with such a camera, compiling ahead
        self.assertRegex(gpu, r'Program& plain = maps \? mappedReady\(\) : programs_\[0\];\s*if \(!lens\) return plain;')
        self.assertEqual(gpu.count('surface::tracesLens(plan->camera)'), 2)
        self.assertIn('lens && k == surface::CameraCallable', gpu)
        # Compile XPU2 Shaders takes it along, but no machine is told to compile again for want of it.
        session = read('xpu2/interactive/xpu2_session.cc')
        self.assertIn('lane->lensAhead();', session)
        self.assertNotIn('lens', re.search(r'for \(const std::string\* s : \{([^}]*)\}\) mix\(', session)[1])

    def test_every_camera_ray_of_a_path_takes_its_weight(self):
        integrator = read('xpu2/interactive/async_integrator.h')
        self.assertIn('stack[top++] = Pending{camera.origin, camera.direction, sampled.weight,', integrator)

    def test_every_setting_of_the_camera_is_read(self):
        # XPU2 leaves a scene to MoonRay for an attribute it does not know set to something else than its default.
        camera = read('native-port/camera/VintageCamera/attributes.cc')
        scene = read('xpu2/interactive/cpu_scene.h')
        known = scene[scene.index('{"VintageCamera",{"focal"'):scene.index('{"OrthographicCamera",{"film_width_aperture"')]
        for name in re.findall(r'declareAttribute<[^>]+>\(\s*"([^"]+)"', camera):
            self.assertIn('"' + name + '"', known, name)

    def test_a_drags_steps_have_all_colours_in_a_ray(self):
        # A step's picture has a ray or less a pixel (tests/test_xpu2_own_drags.py): one colour a ray was red, green and blue
        # dots. Said for each command, and for whichever way its plan is made: the camera moved, objects placed, all of it
        # prepared, or a finer scene taken in meanwhile. The release has the colours parted again, moved or not.
        scene, session = read('xpu2/interactive/cpu_scene.h'), read('xpu2/interactive/xpu2_session.cc')
        self.assertIn('plan.plainLens=together&&plan.realtime;', scene)
        self.assertIn('plan->realtime=g.realtime;lensRays(*plan,limits.plainLens);', scene)
        self.assertIn('scene.plainLens = rheaDragStep && envOn("XPU2_SESSION_STEP_PLAIN_LENS", true);', session)
        self.assertEqual(session.count('cpu::lensRays(*next, plainLens);'), 2)
        self.assertEqual(session.count('cpu::lensRays(*moved, scene.plainLens);'), 2)
        self.assertEqual(session.count('cpu::updateCamera('), 4)
        self.assertIn('limits.plainLens = plainLens;', session)
        again = cut(session, 'if (plan->lens && plan->plainLens && !plainLens) {', '\n            }')
        self.assertIn('changed = cameraOnly = true;', again)
        self.assertIn('plan->lens->rays(plan->plainLens, plan->clearLens)', read('xpu2/interactive/async_gpu.h'))

    @unittest.skipUnless(COMPILER.is_file(), 'Native compiler required')
    def test_the_first_pictures_have_all_colours(self):
        # The release's first samples, and any frame's: a ray has one colour, so that a pixel with a sample or two lacks the rest.
        render = read('xpu2/interactive/async_render.h')
        pieces = {'@PAIR@': cut(read('xpu2/interactive/async_integrator.h'), 'X2_HD inline U32 pairPlace(', '\n}\n'),
                  '@LEVEL@': cut(render, 'struct PictureLevel {', '\n};\n'),
                  '@FILL@': ''.join(cut(render, start, '\n    }\n') for start in ('    static void fillUncovered(', '    const lenstrace::Lens* partingLens(', '    static void coloursOf(',
                                    '    template <class Count>\n    bool joinColours(', '    template <U32 N, class Has>\n    static void fillFrom('))}
        source = PICTURES
        for name, piece in pieces.items():
            source = source.replace(name, piece)
        run(self, source, ('vintage',))
        # Of the picture on its way alone, the beauty by itself or with the frame's outputs (a film's); not of what is saved.
        self.assertIn('if (!joinColours(previewRgb.data(), 3, covered.data(), true, room.levels, room.scratch.colours)) fillUncovered(', render)
        self.assertIn('if (!whole) joinColours(r.rgba.data(), 4, r.counts.data(), false, s.levels, s.colours);', render)
        self.assertIn('fromTheFirst_ = !share || !o.sampleFirst;', render)
        # And of realtime's finished frame, where every pixel's colours are weighed.
        self.assertRegex(render, r'if \(plan_->realtime\) \{\n[^}]*joinColours\(result\.rgba\.data\(\), 4, result\.counts\.data\(\), false, levels, there\);\n')
        self.assertEqual(render.count('joinColours('), 4)
        self.assertEqual(read('xpu2/interactive/async_cpu.h').count('(unsigned char)std::min(count, 255u);'), 2)

    def test_rhea_draws_through_it_too(self):
        """From its pupil, bent (tests/test_rhea_lens_view.py holds it against the lens)."""
        self.assertNotIn('tracesLens', read('rhea/rhea_realtime.h'))
        self.assertIn('if (surface::tracesLens(c) && !throughLens()) return false;', read('rhea/view.h'))


# MoonLightIPR's own functions, cut out of its sources (@LOADER@, @KERNEL@) and built for a processor. The lens a packed
# scene holds, printed as its session reads it; then its kernel's rays through that lens, from a camera placed and turned,
# against helios.h's: where they start, which way they go, their light, and where the camera's clipping planes cut them.
MOONLIGHTIPR = r'''
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <iterator>
#include <random>
#include <stdexcept>
#include <string>
#include <vector>
#include "lens_table.h"
#define __forceinline__ inline
#define __device__
struct float3 {
    float x, y, z;
};
inline float3 make_float3(float x, float y, float z) { return {x, y, z}; }
using std::isfinite;
#include "vec.h"

struct Seed {
    const float* next;
};
ML_INLINE float rnd(Seed& seed) { return *seed.next++; }
struct {
    float cameraOrigin[3], cameraU[3], cameraV[3], cameraW[3], cameraShift[2];
    float cameraNear, cameraFar;
    unsigned cameraProjection, sample, lens;
    uintptr_t bokeh;
} params;
#define ML_LENS 1
@KERNEL@
@LOADER@

helios::V turned(const helios::V* axes, helios::V v) { return axes[0] * v.x + axes[1] * v.y + axes[2] * v.z; }
double length(helios::V v) { return std::sqrt(v.dot(v)); }
helios::V exact(float3 v) { return {v.x, v.y, v.z}; }

int main(int, char** given) {
    Reader in(given[1]);
    float unit = 0;
    helios::Options o = vintageLens(in, unit);
    std::printf("%d %.9g %.9g %.9g %.9g %.9g %.9g %.9g %.9g %.9g %.9g %d %d %d", o.model, unit, o.fstop, o.focus, o.haze, o.dust, o.rotation,
                o.compensation, o.hoodLength, o.hoodRear, o.hoodFront, o.exposure, o.dispersion, o.plateCount);
    for (int i = 0; i < o.plateCount; ++i) {
        const helios::Plate& p = o.plates[i];
        std::printf(" %.9g %.9g %.9g %.9g %.9g %.9g %.9g %.9g %.9g %d %d", p.diameter, p.depth, p.diffusion, p.thickness, p.spacing, p.reflection,
                    p.transmission[0], p.transmission[1], p.transmission[2], p.diffusionProfile, p.ghosts);
    }
    std::printf(" %d\n", in.finished());

    // Nothing that draws numbers of its own on the way: the kernel's are its path's, helios.h's a hash's.
    o.haze = o.dust = 0;
    for (helios::Plate& p : o.plates) {
        p.diffusion = 0;
        p.ghosts = false;
    }
    helios::Lens lens;
    lens.setup(o);
    const auto table = lenstrace::Table::of(o, unit, nullptr);
    const double width = 960, height = 540, film = 36, aspect = 1.25, shift[2] = {.1, -.2};
    helios::V back = helios::V{.3, .25, .9}.unit(), right = helios::V{0, 1, 0}.cross(back).unit(), up = back.cross(right);
    const helios::V axes[3] = {right, up, back}, eye = {1.2, 1.7, -.9};
    const double across = film / 2 / lens.focalLength(), high = across * height / width / aspect;
    auto set = [](float* to, helios::V v) { to[0] = float(v.x), to[1] = float(v.y), to[2] = float(v.z); };
    set(params.cameraOrigin, eye);
    set(params.cameraU, right * across);
    set(params.cameraV, up * high);
    set(params.cameraW, back * -1);
    params.cameraShift[0] = float(shift[0]);
    params.cameraShift[1] = float(shift[1]);
    params.cameraNear = .1f;
    params.cameraFar = 7;
    params.cameraProjection = 0;
    params.lens = 1;
    params.bokeh = reinterpret_cast<uintptr_t>(table->words.data());
    std::mt19937 random(3);
    std::uniform_real_distribution<float> any(0, 1);
    int apart = 0, seen = 0, wrong = 0;
    double light = 0, wanted = 0;
    for (int k = 0; k < 600; ++k) {
        const float sx = 2 * any(random) - 1, sy = 2 * any(random) - 1, drawn[2] = {any(random), any(random)};
        const unsigned pixel = random() & 0xffffff;
        params.sample = random() & 1023;
        const float3 pinhole = vec(9.0f);
        float3 origin = pinhole, direction = pinhole;
        Seed seed{drawn};
        const float3 rgb = glassRay(sx, sy, pixel, origin, direction, seed);
        const auto want = lens.sample(-film / 2 * (sx + shift[0]), -film / 2 * height / width / aspect * (sy + shift[1]), drawn[1], drawn[0], pixel,
                                      params.sample);
        const double sum = rgb.x + rgb.y + rgb.z, wantSum = want.rgb[0] + want.rgb[1] + want.rgb[2];
        wrong += seed.next != drawn + 2;
        if ((want.pupil > 0) != (origin.x != pinhole.x) || (sum > 0) != (wantSum > 0)) {
            ++apart;
            continue;
        }
        light += sum;
        wanted += wantSum;
        if (!(want.pupil > 0)) continue;
        ++seen;
        const helios::V p = want.ray.p * (1 / double(unit)), d = want.ray.d.unit(), from = eye + turned(axes, p), way = turned(axes, d);
        const bool placed = length(exact(origin) - from) < 5e-6 && length(way.cross(exact(direction))) < 2e-5;
        float reach = 1e16f;
        cameraClip(origin, direction, reach);
        const double tn = std::max(0., (-double(params.cameraNear) - p.z) / d.z), tf = std::max(tn, (-double(params.cameraFar) - p.z) / d.z);
        const bool clipped = length(exact(origin) - (from + way * tn)) < 1e-5 && std::fabs(reach - (tf - tn)) < 1e-4;
        if (!placed || !clipped) ++apart;
    }
    const bool good = !wrong && seen > 300 && apart <= 3 && std::fabs(light / wanted - 1) < 2e-4;
    std::printf("%d seen, %d apart, %d wrong, light %.6f\n", seen, apart, wrong, light / wanted);
    return !good;
}
'''


class MoonLightIPR(unittest.TestCase):
    """The lens in MoonLightIPR: a few kernels of their own, for the scenes seen through one."""
    KIT = 'kit/MoonRayForModo/python/moonray_modo/'
    IDENTITY = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]
    # Where a dwVintageCamera's lens is in a scene without a bokeh image or an interocular distance map: after the header.
    AT = 252

    def entity(self, kind='VintageCamera', name='Lens', **parameters):
        return {'identity': name.lower() + '9', 'name': name, 'class': kind, 'matrix': self.IDENTITY, 'parameters': parameters}

    def worn(self):
        """A camera whose every setting is its own, and the two filters in front of it, one of them not in the first place."""
        first = self.entity('VintageFilter', 'Fog', ring_diameter=71.0, mount_depth=4.0, diffusion=6.0, glass_thickness=3.0, glass_spacing=7.0,
                            reflection_scale=0.8, transmission=[0.9, 0.85, 0.6], diffusion_profile=2, ghosts=False)
        second = self.entity('VintageFilter', 'Sheet', diffusion=2.0, diffusion_profile=1)
        camera = self.entity(lens_model=1, dof_aperture=4.0, dof_focus_distance=2.5, lens_haze=3.0, lens_dust=2.0, iris_rotation=11.0,
                             vignette_compensation=40.0, hood_length=30.0, hood_rear_diameter=90.0, hood_front_diameter=110.0,
                             physical_exposure=True, lens_dispersion=True, front_filter='Fog', front_filter_3='sheet9', modo_render_camera=True)
        return camera, [camera, first, second]

    def scene(self, **parameters):
        camera, items = self.worn()
        camera['parameters'].update(parameters)
        return {'camera': {'identity': 'lens9', 'matrix': self.IDENTITY, 'focal_mm': 50.0, 'film_mm': 36.0}, 'materials': {'': {'color': [.5, .5, .5]}},
                'meshes': [{'name': 'Quad', 'identity': 'quad', 'vertices': [[-1, 0, -1], [1, 0, -1], [1, 0, 1], [-1, 0, 1]], 'faces': [[0, 3, 2, 1]]}],
                'lights': [], 'environments': [], 'entities': items}

    def held(self):
        camera, items = self.worn()
        said = []
        held = entities.vintage_lens(camera, items, said.append)
        self.assertEqual(said, [])
        return held

    @unittest.skipUnless(COMPILER.is_file(), 'Native compiler required')
    def test_its_reader_and_its_rays(self):
        kernel, loader = read('moonlightipr/src/device/kernel.cu'), read('moonlightipr/session/scene_loader.cpp')
        pieces = {'@KERNEL@': cut(kernel, 'ML_INLINE void cameraClip(', '\n}\n') + cut(kernel, 'struct LensDraws {', '\n#endif')[:-len('#endif')],
                  '@LOADER@': cut(loader, 'class Reader {', '\n};\n') + cut(loader, 'helios::Options vintageLens(', '\n}\n')}
        source = MOONLIGHTIPR
        for name, piece in pieces.items():
            source = source.replace(name, piece)
        held = self.held()
        with tempfile.TemporaryDirectory() as folder:
            packed = pathlib.Path(folder) / 'lens.bin'
            packed.write_bytes(moonlightipr_scene.vintage_lens({'vintage': held}))
            said = run(self, source, ('vintage', 'moonlightipr/src/device'), packed)
        wanted = [held['lens_model'], 1000, held['dof_aperture'], 1000 * held['dof_focus_distance'], held['lens_haze'] / 100, held['lens_dust'] / 100,
                  held['iris_rotation'], held['vignette_compensation'] / 100, held['hood_length'], held['hood_rear_diameter'],
                  held['hood_front_diameter'], held['physical_exposure'], held['lens_dispersion'], 2]
        for glass in held['filters']:
            wanted += [glass['ring_diameter'], glass['mount_depth'], glass['diffusion'] / 100, glass['glass_thickness'], glass['glass_spacing'],
                       glass['reflection_scale'], *glass['transmission'], glass['diffusion_profile'], glass['ghosts']]
        found = [float(v) for v in said.splitlines()[0].split()]
        self.assertEqual(len(found), len(wanted) + 1)
        for value, want in zip(found, wanted + [1]):  # 1: all of it read
            self.assertAlmostEqual(value, float(want), 5)

    def test_a_drags_steps_have_all_colours_in_a_ray(self):
        # One sample a pixel: as in XPU2's steps.
        loader, session = read('moonlightipr/session/scene_loader.cpp'), read('moonlightipr/session/moonlightipr_session.cpp')
        self.assertIn('&lens->rays((sceneFlags & SCENE_DRAG) != 0, settings.glow != nullptr)', loader)
        # The release's first picture waits for the three samples in which a pixel has all its colours, a quarter of a second at
        # most: the drag's last one stands until then. They come unpaced, after any edit.
        self.assertIn('settings.colours = lens && !drag && lens->lens().bands > 1 ? 3u : 1u;', loader)
        self.assertLess(session.index('afterDrag = lastSettings.drag && !settings.drag;'), session.index('            lastSettings = settings;'))
        self.assertIn('const uint32_t awaited = afterDrag ? settings.colours : 1u;', session)
        self.assertIn('if ((renderer.sampleCount() >= awaited || settled >= std::chrono::milliseconds(250)) && (!published', session)
        self.assertIn('renderer.sampleCount() - std::min(renderer.sampleCount(), settings.colours)', session)

    def test_every_setting_of_the_glass_reaches_it(self):
        # As MoonRay's camera reads them of itself and of each filter (vintage/vintage_ray.inc). The filters by their slots.
        glass = read('vintage/vintage_ray.inc')
        glass = glass[:glass.index('mLens.setup(options);')]
        own = set(re.findall(r'(?:value|flag)\("(\w+)"\)', glass)) | {'lens_model'}
        self.assertEqual(own - {'dof', 'bokeh'}, set(entities.VINTAGE_LENS))
        self.assertEqual(set(re.findall(r'fc\.getAttributeKey<[^>]+>\("(\w+)"\)', glass)), set(entities.VINTAGE_GLASS))
        self.assertEqual(re.findall(r'"(front_filter\w*)"', glass)[:4], list(entities.FRONT_FILTERS))
        for kind, keys in (('VintageCamera', entities.VINTAGE_LENS + entities.FRONT_FILTERS), ('VintageFilter', entities.VINTAGE_GLASS)):
            self.assertLessEqual(set(keys), set(entities.catalog()[kind]['attributes']))

    def test_a_scene_carries_it(self):
        payload, _, warnings = moonlightipr_scene.pack(self.scene(), 320, 180, 0.0)
        section = moonlightipr_scene.vintage_lens({'vintage': self.held()})
        self.assertEqual(payload[self.AT:self.AT + len(section)], section)
        self.assertEqual([w for w in warnings if 'Lens' in w], [])
        # Its glass not traced, or another camera: a nought, and what follows it as it is.
        for seen in (self.scene(dof=False), dict(self.scene(), entities=[])):
            plain = moonlightipr_scene.pack(seen, 320, 180, 0.0)[0]
            self.assertEqual(struct.unpack_from('<I', plain, self.AT), (0,))
            self.assertEqual(plain[self.AT + 4:], payload[self.AT + len(section):])

    def test_a_filter_that_is_not_there_is_said(self):
        _, _, warnings = moonlightipr_scene.pack(self.scene(front_filter_2='Gone'), 320, 180, 0.0)
        self.assertIn('MoonLightIPR leaves out the front filter Gone, which is not a *dwVintageFilter, of Lens.', warnings)

    def test_an_aperture_no_lens_has_is_brought_to_one(self):
        # As it is written for MoonRay, whose camera takes no other (entities.limits).
        for given, held in ((.5, 1.4), (4, 4.0), (45, 16.0)):
            camera, items = self.worn()
            camera['parameters']['dof_aperture'] = given
            self.assertEqual(entities.vintage_lens(camera, items, None)['dof_aperture'], held)

    def test_a_drafts_lines_are_drawn_from_its_glass(self):
        # A pinhole's lines, where the picture traced through the glass has its edges.
        scene = self.scene()
        packed = moonlightipr_scene.pack(dict(scene, _draft=2), 320, 180, 0.0)[0]
        self.assertEqual(struct.unpack_from('<I', packed, self.AT), (0,))
        eye = struct.unpack_from('<3f', packed, 104)
        glass = focus.through_glass(scene)['camera']['matrix'][12:15]
        self.assertLess(glass[2], -.03)
        for a, b in zip(eye, glass):
            self.assertAlmostEqual(a, b, 6)
        kernel = read('moonlightipr/src/device/kernel.cu')
        self.assertLess(kernel.index('if (params.draft == 2 ||'), kernel.index('if (params.lens) lensLight = glassRay('))

    def test_no_other_kernel_holds_it(self):
        # The other kernels stay as they are, compiled already on every user's graphics card: what is the lens's is behind
        # ML_LENS alone.
        kept, off = [], []
        for line in read('moonlightipr/src/device/kernel.cu').splitlines():
            word = line.strip()
            if re.match(r'#\s*if', word):
                off.append('lens' if word == '#if ML_LENS' else '')
            elif word.startswith('#else') and off[-1] == 'lens':
                off[-1] = ''
            elif word.startswith('#endif'):
                off.pop()
            elif 'lens' not in off:
                kept.append(re.sub(r'//.*', '', line))
        kept = '\n'.join(kept)
        self.assertIn('lensRay(origin, direction, seed);', kept)
        for its in ('lenstrace', 'glassRay', 'lensLight', 'lensMost', 'params.lens)', 'LENS_HD'):
            self.assertNotIn(its, kept)
        # Nor does the size of what every kernel is given change (its field was one of padding).
        shared = read('moonlightipr/src/device/shared.h')
        self.assertRegex(shared, r'DevicePtr bokeh;\s*unsigned bokehSize;\s*unsigned lens;\s*unsigned cameraProjection;')

    def test_the_kernels_there_are(self):
        spec = importlib.util.spec_from_file_location('variants', ROOT / 'tools/compile_moonlightipr_variants.py')
        variants = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(variants)
        # Always one that has every feature: it serves the scenes no other does, and tells the kit there are any.
        self.assertIn(variants.ALL - 1, variants.LENS)
        self.assertIn("GLASS_PROGRAM = '%s'" % variants.name(2 * variants.ALL - 1), read(self.KIT + 'moonlightipr_session.py'))
        self.assertEqual(variants.defines(4), ['-DML_FEATURES=4u'])
        self.assertEqual(variants.defines(variants.ALL + 4), ['-DML_FEATURES=4u', '-DML_LENS=1'])
        # The number the renderer looks for has the lens's beside the features.
        self.assertIn('const unsigned LENS_KERNEL = FEATURE_ALL + 1;', read('moonlightipr/src/renderer.cpp'))

    def test_a_moonlightipr_without_them_says_what_it_draws(self):
        source = read(self.KIT + 'moonlightipr_session.py')
        names = {'Path': pathlib.Path}
        exec(re.search(r"^GLASS_PROGRAM = .*$", source, re.M)[0] + '\n' + cut(source, 'def traces_glass(', '\n\n\n'), names)
        with tempfile.TemporaryDirectory() as folder:
            self.assertFalse(names['traces_glass'](folder))
            (pathlib.Path(folder) / names['GLASS_PROGRAM']).write_bytes(b'')
            self.assertTrue(names['traces_glass'](folder))
        self.assertFalse(names['traces_glass'](None))
        self.assertIn("if seen_through_vintage(request['snapshot']) and not traces_glass(request['directory']) and traced_vintage(request['snapshot']):", source)

    def test_a_pick_goes_the_way_its_picture_does(self):
        """Through the glass, as in every renderer's picture of it, but for one drawn by a MoonLightIPR that has no kernel for
        the lens, which is a thin one's at the film."""
        import textwrap
        from unittest.mock import patch
        names = {'__package__': 'moonray_modo', '__name__': 'moonray_modo.panel'}
        panel = read(self.KIT + 'panel.py')
        exec(textwrap.dedent(panel[panel.index('    def _picked_scene(self):'):panel.index('    def focus_at(self,point):')]), names)

        def picked(scene, moonlightipr, traces=None):
            renderer = types.SimpleNamespace(using_moonlightipr=moonlightipr, moonlightipr=types.SimpleNamespace(directory='its folder'))
            session = types.SimpleNamespace(traces_glass=lambda folder: folder == 'its folder' and traces)
            with patch.dict(sys.modules, {'moonray_modo.moonlightipr_session': session}):
                return names['_picked_scene'](types.SimpleNamespace(_asset_scene=scene, renderer=renderer))
        scene = self.scene()
        glass = focus.through_glass(scene)['camera']
        self.assertNotEqual(glass, scene['camera'])
        for moonlightipr, traces in ((False, None), (True, True)):
            self.assertEqual(picked(scene, moonlightipr, traces)['camera'], glass)
        self.assertIs(picked(scene, True, False), scene)
        plain = self.scene(dof=False)
        self.assertIs(picked(plain, True, False), plain)


if __name__ == '__main__':
    unittest.main()

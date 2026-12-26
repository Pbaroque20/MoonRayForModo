# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The dwVintageCamera's lens as XPU2 and MoonLightIPR trace it (vintage/lens_trace.h, lens_table.h): the same rays,
light and differentials as MoonRay's own (vintage/helios.h), in single precision."""
import os
import pathlib
import re
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
XPU2 = ROOT / 'xpu2/interactive'
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'


def read(path):
    return (ROOT / path).read_text(encoding='utf-8')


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
        env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
        with tempfile.TemporaryDirectory() as folder:
            source, exe = pathlib.Path(folder) / 'check.cpp', pathlib.Path(folder) / 'check.exe'
            source.write_text(CHECK, encoding='utf-8')
            built = subprocess.run([str(COMPILER), '-std=c++17', '-O2', '-ffp-contract=off', '-Wall', '-Wextra', '-I', str(ROOT / 'xpu2/interactive'),
                                    '-I', str(ROOT / 'vintage'), str(source), '-o', str(exe)], capture_output=True, text=True, env=env)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = subprocess.run([str(exe)], capture_output=True, text=True, env=env)
            self.assertEqual(ran.returncode, 0, ran.stdout)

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

    def test_rhea_leaves_it_to_xpu2_and_says_so(self):
        self.assertIn('if (surface::tracesLens(c)) return "the camera\'s vintage lens', read('rhea/rhea_realtime.h'))


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The light of what Rhea has not learned yet, by a few rays a point (xpu2/interactive/rhea_light_core.h, rhea/DESIGN.md 59): what the
rays bring is what the lamps give, as a mean; a shadow stands where it is; what a table is told stays by its place; the sun in an
environment's picture is found where it is (rhea/rough_sky.h); a lamp the camera sees stays in the picture (rhea/lamps_seen.h); and
the graphics card's program sends its rays from one place each."""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
XPU2 = ROOT / 'xpu2/interactive'
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
CHECK = r'''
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
static std::mt19937 at(20261230);
static float U(float a = 0, float b = 1) { return std::uniform_real_distribution<float>(a, b)(at); }
static float dot3(const V3& a, const V3& b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
static double lumOf(const double* c) { return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; }
static V3 way() {
    for (;;) {
        const V3 v{U(-1, 1), U(-1, 1), U(-1, 1)};
        const float d = dot3(v, v);
        if (d > 1e-3f && d < 1) return V3{v.x / std::sqrt(d), v.y / std::sqrt(d), v.z / std::sqrt(d)};
    }
}
static void frame(lights::Light& L, float scale) {
    V3 a, b;
    rl::across(L.direction, a, b);
    const V3 c = L.direction;
    L.local2Render[0] = V3{a.x * scale, a.y * scale, a.z * scale}, L.local2Render[1] = V3{b.x * scale, b.y * scale, b.z * scale}, L.local2Render[2] = V3{c.x * scale, c.y * scale, c.z * scale};
    L.render2LocalRot[0] = V3{a.x, b.x, c.x}, L.render2LocalRot[1] = V3{a.y, b.y, c.y}, L.render2LocalRot[2] = V3{a.z, b.z, c.z};
    for (int i = 0; i < 3; ++i) L.render2Local[i] = V3{L.render2LocalRot[i].x / scale, L.render2LocalRot[i].y / scale, L.render2LocalRot[i].z / scale};
    L.scale = scale, L.planeOffset = -dot3(L.direction, L.position);
}
static void sunLike(lights::Light& L, float half) {
    L.cosThetaMax = std::cos(half), L.versineThetaMax = 2 * std::sin(half / 2) * std::sin(half / 2), L.invArea = 1 / (6.28318531f * L.versineThetaMax);
}
static void ball(lights::Light& L, float radius) {
    L.radius = radius, L.radiusSq = radius * radius, L.rcpRadius = 1 / radius, L.invArea = 1 / (4 * 3.14159265f * radius * radius);
}
static lights::Light lamp(unsigned type) {
    lights::Light L{};
    L.type = type, L.radiance = V3{U(0.2f, 4), U(0.2f, 4), U(0.2f, 4)}, L.fallback = V3{1, 1, 1}, L.visibilityMask = ~0u, L.spread = 1.0f, L.lpeLabel = -1, L.uvScale[0] = L.uvScale[1] = 1;
    const V3 to = way();
    const float d = U(1.5f, 12);
    L.position = V3{to.x * d, to.y * d, to.z * d}, L.direction = way(), L.sidedness = lights::Regular;
    const float scale = type == lights::Rect || type == lights::Distant ? 1.0f : U(0.1f, 1.2f);
    frame(L, scale);
    if (type == lights::Distant) sunLike(L, U(0.002f, 0.4f));
    else if (type == lights::Rect) L.halfWidth = U(0.05f, 1.5f), L.halfHeight = U(0.05f, 1.5f), L.invArea = 1 / (4 * L.halfWidth * L.halfHeight), L.sidedness = unsigned(at() % 3);
    else if (type == lights::Disk) L.invArea = 1 / (3.14159265f * scale * scale), L.sidedness = unsigned(at() % 3);
    else if (type == lights::Sphere) ball(L, scale);
    else {
        L.localRadius = 1, L.localHalfHeight = U(0.3f, 3), L.radius = scale, L.rcpRadius = 1 / scale, L.radiusSq = scale * scale, L.actualHalfHeight = L.localHalfHeight * scale;
        L.invArea = 1 / (4 * 3.14159265f * L.radius * L.actualHalfHeight);
        L.axis = V3{L.local2Render[1].x / scale, L.local2Render[1].y / scale, L.local2Render[1].z / scale};
    }
    return L;
}
struct Lamps {  // what is asked of a device for lamps alone
    std::vector<lights::Light> all;
    const lights::Light& light(unsigned i) const { return all[i]; }
    unsigned lightSet(unsigned) const { return 0; }
    bool inSet(unsigned, unsigned i) const { return !(all[i].index & 0x80000000u); }
};
// What a lamp gives with nothing in its way, by many samples of the light's own.
static void truly(const lights::Light& L, const V3& p, const V3& n, double out[3]) {
    out[0] = out[1] = out[2] = 0;
    const int Side = 48;
    for (int a = 0; a < Side; ++a)
        for (int b = 0; b < Side; ++b) {
            const float r[3] = {(a + U()) / Side, (b + U()) / Side, U()};
            V3 wi;
            lights::Hit h{};
            float pdf = 0;
            if (!lights::sample(L, p, &n, r, wi, h)) continue;
            const V3 li = lights::eval(L, p, wi, h, pdf);
            const float c = dot3(n, wi);
            if (!(pdf > 0) || !(c > 0)) continue;
            const double k = c / (3.14159265358979 * pdf) / (Side * Side);
            out[0] += li.x * k, out[1] += li.y * k, out[2] += li.z * k;
        }
}
static void lampsAlone() {
    double lost = 0, all = 0;
    int wild = 0, count = 0;
    for (unsigned type : {unsigned(lights::Rect), unsigned(lights::Disk), unsigned(lights::Sphere), unsigned(lights::Distant), unsigned(lights::Cylinder)})
        for (int t = 0; t < 500; ++t) {
            const lights::Light L = lamp(type);
            const V3 p{0, 0, 0}, n = way();
            double is[3];
            truly(L, p, n, is);
            float said[3];
            const bool some = rl::lampAbout(L, p, n, said);
            const double lis = lumOf(is);
            all += lis;
            if (!(lis > 1e-6)) continue;
            ++count;
            if (!some) lost += lis;
            else wild += lis > 4 * rl::lum(said);
        }
    std::printf("lamps %d lost %.6f wild %d\n", count, lost / all, wild);
}
static void together() {
    double worst = 0, mean = 0;
    int scenes = 0;
    for (int t = 0; t < 30; ++t) {
        Lamps b;
        const int many = 1 + int(at() % 12);
        for (int i = 0; i < many; ++i) {
            const unsigned types[] = {lights::Rect, lights::Disk, lights::Sphere, lights::Distant, lights::Cylinder, lights::Sphere};
            b.all.push_back(lamp(types[at() % 6]));
            b.all.back().index = unsigned(i) | (at() % 8 == 0 ? 0x80000000u : 0u);  // (some not for this mesh)
        }
        rl::Settings s{};
        s.lights = unsigned(many), s.lamps = unsigned(many);
        const V3 n = way();
        if (t % 3 == 0) {  // (a sun in the environment beside them)
            s.sun.way = way(), s.sun.half = U(0.004f, 0.12f);
            for (int ch = 0; ch < 3; ++ch) s.sun.light[ch] = U(0.2f, 3);
        }
        double is[3] = {0, 0, 0}, sunIs[3] = {0, 0, 0};
        rl::Asking q;
        float sun[3] = {0, 0, 0};
        q.n = n;
        rl::lampsAbout(b, s, 0, t & 1 ? 2 : 0, q, sun);
        for (int i = 0; i < many; ++i) {
            double one[3];
            if (!b.inSet(0, unsigned(i))) continue;
            truly(b.all[size_t(i)], V3{0, 0, 0}, n, one);
            for (int ch = 0; ch < 3; ++ch) (rl::sunOf(q, unsigned(i)) ? sunIs : is)[ch] += one[ch];
        }
        if (s.sun.half > 0) {
            V3 a, c;
            rl::across(s.sun.way, a, c);
            double k = 0;
            const int Many = 40000;
            for (int m = 0; m < Many; ++m) {
                const double f = 6.283185307 * U(), d = s.sun.half * std::sqrt(U());
                const V3 w{float(s.sun.way.x + d * (std::cos(f) * a.x + std::sin(f) * c.x)), float(s.sun.way.y + d * (std::cos(f) * a.y + std::sin(f) * c.y)), float(s.sun.way.z + d * (std::cos(f) * a.z + std::sin(f) * c.z))};
                k += std::max(0.0f, dot3(n, w)) / std::sqrt(dot3(w, w)) / Many;
            }
            for (int ch = 0; ch < 3; ++ch) (rl::sunOf(q, s.lights) ? sunIs : is)[ch] += k * s.sun.light[ch];
        }
        const int rays = 1 + t % 4, Turns = 30000;
        double got[3] = {0, 0, 0}, gotSun[3] = {0, 0, 0};
        for (int k = 0; k < Turns; ++k) {
            rl::Asking a = q;
            a.sunRays = a.suns, a.lampRays = a.sum > 0 ? rays : 0;
            rl::Shadow j;
            while (rl::nextAsked(b, s, 12345u + unsigned(t) + unsigned(k >> 4) * 77u, unsigned(k), a, j))
                for (int ch = 0; ch < 3; ++ch) (j.sky ? gotSun : got)[ch] += j.light[ch] / (j.sky ? double(Turns) : double(Turns) * rays);
        }
        if (lumOf(is) > 1e-3) ++scenes, worst = std::max(worst, std::fabs(lumOf(got) / lumOf(is) - 1)), mean += lumOf(got) / lumOf(is);
        if (lumOf(sunIs) > 1e-3) worst = std::max(worst, std::fabs(lumOf(gotSun) / lumOf(sunIs) - 1));
    }
    std::printf("together %d mean %.4f worst %.4f\n", scenes, mean / scenes, worst);
}
// A floor with a square plate over it, under a plain sky, lamps and a sun.
struct Room {
    std::vector<lights::Light> all;
    float top = 1, half = 0.5f;  // the plate: its height, half its side
    const lights::Light& light(unsigned i) const { return all[i]; }
    unsigned lightSet(unsigned) const { return 0; }
    bool inSet(unsigned, unsigned) const { return true; }
    bool surfaceState(const resume::Hit&, const surface::Ray&, shade::State&) const { return false; }
    resume::Hit trace(const surface::Ray& r) const {
        resume::Hit h;
        float best = 1e30f;
        for (int k = 0; k < 2; ++k) {
            const float y = k ? top : 0.0f, t = (y - r.origin.y) / r.direction.y;
            if (!(t > 1e-4f) || !(t < best)) continue;
            const V3 p{r.origin.x + t * r.direction.x, y, r.origin.z + t * r.direction.z};
            if (k ? std::fabs(p.x) > half || std::fabs(p.z) > half : std::fabs(p.x) > 50 || std::fabs(p.z) > 50) continue;
            best = t, h.geom = unsigned(k), h.t = t, h.point = p, h.normal = V3{0, r.direction.y < 0 ? 1.0f : -1.0f, 0}, h.origin = V3{p.x, p.y + h.normal.y * 1e-4f, p.z};
        }
        return h;
    }
    bool visible(const V3& o, const V3& d, float, float far) const {
        surface::Ray r{};
        r.origin = o, r.direction = d;
        const resume::Hit h = trace(r);
        return h.geom == ~0u || h.t >= far;
    }
};
static void room() {
    Room b;
    const float l = std::sqrt(0.3f * 0.3f + 1 + 0.2f * 0.2f);
    lights::Light sun{}, one{}, two{};
    sun.type = lights::Distant, sun.radiance = V3{100, 100, 100}, sun.fallback = V3{1, 1, 1}, sun.visibilityMask = ~0u, sun.direction = V3{-0.3f / l, -1 / l, -0.2f / l};
    frame(sun, 1), sunLike(sun, 0.05f);
    for (lights::Light* L : {&one, &two}) L->type = lights::Sphere, L->sidedness = lights::Regular, L->fallback = V3{1, 1, 1}, L->visibilityMask = ~0u, L->spread = 1, L->direction = V3{0, 0, 1};
    one.radiance = V3{20, 20, 20}, one.position = V3{1.5f, 2.5f, 0}, frame(one, 0.3f), ball(one, 0.3f);
    two.radiance = V3{400, 400, 400}, two.position = V3{-2, 3, 1}, frame(two, 0.05f), ball(two, 0.05f);
    b.all = {sun, one, two};
    std::vector<float> sky(4 * 2 * 3, 0.5f);
    rl::Settings s{};
    s.lamps = 3, s.lights = 3, s.skies = 2, s.guessRays = 24, s.first = 1;
    for (int k = 0; k < 2; ++k) s.sky[k].rgb = sky.data(), s.sky[k].w = 4, s.sky[k].h = 2, s.sky[k].rough = k ? 1.0f : 0.1f;
    std::vector<rl::Told> told(1u << 16), before;
    unsigned used = 0;
    s.told = told.data(), s.tolds = unsigned(told.size()), s.toldUsed = &used, s.lampRays = 4, s.farRays = 4, s.grain = 1;
    // A camera over the floor looking down at it, W x W points a pixel apart.
    const int W = 64;
    const float eye = 6, wide = 4.0f / W;
    s.store.kind = 0, s.store.angle = wide / eye;
    const double m[4][4] = {{1, 0, 0, 0}, {0, 0, 1, 0}, {0, -1, 0, 0}, {0, 0, -eye, 1}};
    std::memcpy(s.store.toCamera, m, sizeof m);
    rl::lookFrom(s);
    auto camera = [&](int x, int y) {
        const V3 to{(x + 0.5f - W / 2) * wide, 0, (y + 0.5f - W / 2) * wide};
        const float d = std::sqrt(to.x * to.x + eye * eye + to.z * to.z);
        surface::Ray r{};
        r.origin = V3{0, eye, 0}, r.direction = V3{to.x / d, -eye / d, to.z / d}, r.farT = 1e30f, r.mask = 1;
        return r;
    };
    auto truth = [&](const V3& p, bool ofSun) {
        double sum = 0;
        const V3 n{0, 1, 0}, from{p.x, 1e-4f, p.z};
        const int Many = 600;
        for (unsigned i = ofSun ? 0u : 1u; i < (ofSun ? 1u : 3u); ++i)
            for (int k = 0; k < Many; ++k) {
                const float r[3] = {U(), U(), U()};
                V3 wi;
                lights::Hit h{};
                float pdf = 0;
                if (!lights::sample(b.all[i], p, &n, r, wi, h)) continue;
                const V3 li = lights::eval(b.all[i], p, wi, h, pdf);
                if (pdf > 0 && dot3(n, wi) > 0 && b.visible(from, wi, 0, h.distance * 0.999f)) sum += dot3(n, wi) * li.x / (3.14159265 * pdf) / Many;
            }
        return sum;
    };
    std::vector<rl::Own> own(W * W);
    auto steps = [&](int count) {
        for (int t = 0; t < count; ++t, ++s.turn)
            for (int y = 0; y < W; ++y)
                for (int x = 0; x < W; ++x) rl::ownOf(b, s, camera(x, y), rl::Ask{x + 0.5f, y + 0.5f, 0u}, own[size_t(y) * W + x]);
    };
    auto judge = [&](const char* name) {
        double err[2] = {0, 0}, is[2] = {0, 0}, got[2] = {0, 0};
        int count = 0, none = 0;
        for (int y = 1; y < W; y += 5)
            for (int x = 1; x < W; x += 5) {
                const surface::Ray r = camera(x, y);
                const resume::Hit hit = b.trace(r);
                if (hit.geom != 0) continue;
                rl::Place place;
                rl::placeAmong(s, hit, place);
                const rl::Own& o = own[size_t(y) * W + x];
                float part[3], whole[3];
                const float have = rl::shareOf(s, place, rl::SunKind, 0, 0x0u, 1, rl::SunOff, false, part);
                const double sunNow = o.sun[0] * (part[0] + (1 - have) * o.sunCame[0]);
                rl::shareOf(s, place, rl::LampKind, place.wide, 0x310u, 3, rl::LampOff, true, part);
                const double lampNow = o.lamps[0] * part[0], t0 = truth(hit.point, true), t1 = truth(hit.point, false);
                is[0] += t0, got[0] += sunNow, err[0] += (sunNow - t0) * (sunNow - t0);
                is[1] += t1, got[1] += lampNow, err[1] += (lampNow - t1) * (lampNow - t1);
                none += !rl::toldLight(b, s, hit, hit.normal, &o, whole) || std::fabs(whole[0] - sunNow - lampNow - 0.5) > 0.12;
                ++count;
            }
        std::printf("%s_places %d %s_none %d %s_sun %.4f %s_sun_off %.4f %s_lamps %.4f %s_lamps_off %.4f\n", name, count, name, none, name, got[0] / is[0], name,
                    std::sqrt(err[0] * count) / is[0], name, got[1] / is[1], name, std::sqrt(err[1] * count) / is[1]);
    };
    steps(1), judge("first");
    steps(15), judge("settled");
    // The plate moved: with nothing of the old table kept the shadow stands where it is now at once; with some of it, it trails.
    b.top = 1.6f, before = told;
    std::fill(told.begin(), told.end(), rl::Told{}), used = 0, s.keep = 0;
    steps(1), judge("moved");
    std::fill(told.begin(), told.end(), rl::Told{}), used = 0, s.keep = 0.5f, s.before = before.data();
    steps(1), judge("trail");
    steps(12), judge("after");
    std::printf("cubes %u\n", used);
}
// The same floor whose light stands (Settings::stood) while a lamp is moved: its cells hold the light of the lamp where it was and
// of all the others; the moved one's is told at both places. The plate's own shadows move with it, and nothing else changes.
static void changed() {
    at.seed(60);
    Room b;
    lights::Light fixed{}, lamp{};
    for (lights::Light* L : {&fixed, &lamp}) L->type = lights::Sphere, L->sidedness = lights::Regular, L->fallback = V3{1, 1, 1}, L->visibilityMask = ~0u, L->spread = 1, L->direction = V3{0, 0, 1};
    fixed.radiance = V3{20, 20, 20}, fixed.position = V3{1.5f, 2.5f, 0}, frame(fixed, 0.3f), ball(fixed, 0.3f);
    lamp.radiance = V3{400, 400, 400}, lamp.position = V3{-2, 3, 1}, frame(lamp, 0.05f), ball(lamp, 0.05f);
    const lights::Light was = lamp;
    b.all = {fixed, lamp};
    const int W = 64;
    const float eye = 6, wide = 4.0f / W;
    auto light = [&](const lights::Light& L, const V3& p, int many) {
        double sum = 0;
        const V3 n{0, 1, 0}, from{p.x, 1e-4f, p.z};
        for (int k = 0; k < many; ++k) {
            const float r[3] = {U(), U(), U()};
            V3 wi;
            lights::Hit h{};
            float pdf = 0;
            if (!lights::sample(L, p, &n, r, wi, h)) continue;
            const V3 li = lights::eval(L, p, wi, h, pdf);
            if (pdf > 0 && dot3(n, wi) > 0 && b.visible(from, wi, 0, h.distance * 0.999f)) sum += dot3(n, wi) * li.x / (3.14159265 * pdf) / many;
        }
        return sum;
    };
    // The store as it stood: a cell of two pixels' width each, the floor's light in it (0.5 of a sky besides).
    rl::Settings s{};
    s.lamps = 2, s.lights = 2, s.guessRays = 24, s.first = 1, s.diffuses = 0;
    s.store.kind = 0, s.store.angle = wide / eye, s.store.scale = 1, s.store.levels = 4;
    const double m[4][4] = {{1, 0, 0, 0}, {0, 0, 1, 0}, {0, -1, 0, 0}, {0, 0, -eye, 1}};
    std::memcpy(s.store.toCamera, m, sizeof m);
    rl::lookFrom(s);
    std::vector<rheastore::Entry> cells(1u << 15);
    const int level = rheastore::levelOf(wide * 1.0);
    const double size = std::ldexp(1.0, level);
    const double up[3] = {0, 1, 0};
    unsigned char bins[2];
    rheastore::binsOf(up, bins);
    for (int z = int(-2.4 / size); z < int(2.4 / size); ++z)
        for (int x = int(-2.4 / size); x < int(2.4 / size); ++x) {
            const V3 p{float((x + 0.5) * size), 0, float((z + 0.5) * size)};
            const float v = float(light(fixed, p, 24) + light(was, p, 24) + 0.5);
            for (int y = -1; y < 1; ++y) {
                unsigned long long i = rheastore::hashOf(x, y, z, level, bins[0], 0) & (cells.size() - 1);
                while (cells[i].full) i = (i + 1) & (cells.size() - 1);
                rheastore::Entry& e = cells[i];
                e.x = x, e.y = y, e.z = z, e.level = short(level), e.bin = bins[0], e.full = 1;
                for (int ch = 0; ch < 3; ++ch) e.v[ch] = v;
                e.v[rheastore::VW] = 1;
            }
        }
    s.stood = s.store, s.stood.slots = cells.data(), s.stood.mask = cells.size() - 1;
    std::vector<rl::Told> told(1u << 16), before, gone(1u << 16);
    unsigned used = 0, goneUsed = 0;
    s.told = told.data(), s.tolds = unsigned(told.size()), s.toldUsed = &used, s.lampRays = 4, s.farRays = 4, s.grain = 1;
    s.gone = &was, s.goneLamps = s.freshLamps = 1, s.goneAs[0] = s.fresh[0] = 1, s.goneTold = gone.data(), s.goneUsed = &goneUsed;
    std::vector<rl::Own> own(W * W);
    auto camera = [&](int x, int y) {
        const V3 to{(x + 0.5f - W / 2) * wide, 0, (y + 0.5f - W / 2) * wide};
        const float d = std::sqrt(to.x * to.x + eye * eye + to.z * to.z);
        surface::Ray r{};
        r.origin = V3{0, eye, 0}, r.direction = V3{to.x / d, -eye / d, to.z / d}, r.farT = 1e30f, r.mask = 1;
        return r;
    };
    auto step = [&](const char* name, float x) {
        b.all[1].position.x = x;
        before = told, s.before = before.data(), s.keep = 0.5f;
        std::fill(told.begin(), told.end(), rl::Told{}), used = 0, ++s.turn;
        for (int k = 0; k < W * W; ++k) rl::ownOf(b, s, camera(k % W, k / W), rl::Ask{k % W + 0.5f, k / W + 0.5f, 0u}, own[k]);
        double err = 0, is = 0, got = 0;
        int count = 0, missed = 0;
        for (int y = 1; y < W; y += 4)
            for (int x1 = 1; x1 < W; x1 += 4) {
                const resume::Hit hit = b.trace(camera(x1, y));
                if (hit.geom != 0) continue;
                const rl::Own& o = own[size_t(y) * W + x1];
                missed += (o.asked & (rl::HereAsked | rl::ChangeAsked)) != (rl::HereAsked | rl::ChangeAsked);
                float out[3];
                rl::changedLight(b, s, hit, hit.normal, &o, o.was, out);
                const double now = light(fixed, hit.point, 200) + light(b.all[1], hit.point, 200) + 0.5;
                is += now, got += out[1], err += (out[1] - now) * (out[1] - now), ++count;
            }
        std::printf("%s_points %d %s_missed %d %s_light %.4f %s_off %.4f\n", name, count, name, missed, name, got / is, name, std::sqrt(err * count) / is);
    };
    step("still", -2.0f), step("near", -1.8f), step("on", -1.4f), step("far", 1.0f), step("back", -2.0f);
    // A place seen in a mirror alone, nothing told of it: as much of the lamp comes now as came then.
    std::fill(told.begin(), told.end(), rl::Told{}), std::fill(gone.begin(), gone.end(), rl::Told{});
    b.all[1].position.x = -1.4f;
    resume::Hit hit = b.trace(camera(4, 4));
    const float stood[3] = {float(light(fixed, hit.point, 400) + light(was, hit.point, 400) + 0.5), 0, 0};
    float out[3];
    rl::changedLight(b, s, hit, hit.normal, nullptr, stood, out);
    std::printf("mirror %.4f\n", out[0] / (light(fixed, hit.point, 400) + light(b.all[1], hit.point, 400) + 0.5));
}
// A wall by an open court: left of its edge one ray in twenty finds the sky (100, so 5 as a mean), right of it, under the eaves, a
// sunlit wall (1 as a mean). Told by points five pixels apart, four rays each, and read a cube of 32 pixels or less from the edge.
static void eaves() {
    at.seed(1230);
    std::vector<rl::Told> told(1u << 18);
    unsigned used = 0;
    rl::Settings s{};
    s.told = told.data(), s.tolds = unsigned(told.size()), s.toldUsed = &used, s.farRays = 4;
    const auto place = [](double x, double y) {  // (the finest cubes are two pixels wide, and a place is in 65536ths of them)
        rl::Place o;
        o.at[0] = (long long)std::floor(x * 65536), o.at[1] = (long long)std::floor(y * 65536);
        return o;
    };
    for (int step = 0; step < 4; ++step)
        for (double y = 0; y < 1600; y += 2.5)
            for (double x = -128; x < 128; x += 2.5) {
                float sum[3] = {0, 0, 0}, square = 0;
                for (int k = 0; k < 4; ++k) {
                    const float v = x < 0 ? (U() < 0.05f ? 100.0f : 0.0f) : (U() < 0.05f ? 10.5f : 0.5f);
                    for (float& c : sum) c += v;
                    square += v * v;
                }
                for (int k = 0; k < rl::FarSizes; ++k) rl::toldAdd(s, place(x, y), rl::FarKind, 2 + 2 * k, 4, 0, square, sum, rl::FarKept);
            }
    const auto judge = [&](const char* name, double from, double to, double is) {
        double mean = 0, off = 0;
        int count = 0;
        for (double y = 32; y < 1568; y += 3.1)
            for (double x = from; x < to; x += 1.7) {
                float far[3];
                if (!rl::farOf(s, place(x, y), 0, far)) continue;
                mean += far[1] / is, off += (far[1] / is - 1) * (far[1] / is - 1), ++count;
            }
        std::printf("%s %.4f %s_off %.4f\n", name, mean / count, name, std::sqrt(off / count));
    };
    judge("eaves", 4, 16, 1), judge("edge", -16, -4, 5), judge("within", 70, 120, 1), judge("court", -120, -70, 5);
}
int main() {
    lampsAlone();
    together();
    room();
    eaves();
    changed();
}
'''

# Environments' pictures made here, each with its smaller copies as XPU2 has them, and the sun RoughSky says is in them. All that
# rough_sky.h takes of XPU2's scene are its lights, which PLAN gives it alone.
PLAN = '''#pragma once
#include "light_core.h"
#include <vector>
namespace xpu2::interactive::cpu { struct Plan { std::vector<lights::Light> lights; }; }
namespace rhea { namespace surface = xpu2::interactive::surface; }
'''
SKY = r'''
#include "rough_sky.h"
#include <cstdio>
using namespace xpu2::interactive;
using surface::V3;
using U = sample::U32;
static const double Pi = 3.14159265358979323846;
struct Sky {
    static constexpr U W = 2048, H = 1024;
    std::vector<float> pixels, cdf;
    std::vector<U> guide;
    std::vector<lights::Dist1D> dists;
    std::vector<lights::ImageLevel> levels;
    lights::Image im{};
    lights::Light light{};
    double given = 0;  // what the lamp painted in it gives a surface turned to it, over pi
    Sky(V3 way, double half, float bright) {
        light.type = lights::Env, light.radiance = {1, 1, 1}, light.fallback = {1, 1, 1}, light.scale = 1, light.filter = lights::FilterBilinearMipNearest;
        for (auto* m : {light.local2Render, light.render2Local, light.render2LocalRot}) m[0] = {1, 0, 0}, m[1] = {0, 1, 0}, m[2] = {0, 0, 1};
        light.log2TexelAngle = float(std::log2(Pi / H)), light.image = &im;
        pixels.resize(size_t(W) * H * 3);
        for (U y = 0; y < H; ++y)
            for (U x = 0; x < W; ++x)
                for (int c = 0; c < 3; ++c) pixels[(size_t(y) * W + x) * 3 + c] = 0.2f + 0.4f * float(y) / H + 0.1f * float(c) + 0.1f * std::sin(6.2831853f * x / W);
        level(0, W, H), im.width = W, im.height = H, im.pixels = pixels.data(), im.cdf = cdf.data(), im.dists = dists.data(), im.levels = levels.data(), im.levelCount = 1;
        V3 a, b;
        surface::normalize(surface::cross(std::fabs(way.y) < 0.9f ? V3{0, 1, 0} : V3{1, 0, 0}, way), a), b = surface::cross(way, a);
        std::vector<char> done(size_t(W) * H, 0);
        const int N = 1200;
        for (int j = 0; half > 0 && j < N; ++j)
            for (int i = 0; i < N; ++i) {
                const double t = std::tan(half), x = ((i + 0.5) / N * 2 - 1) * t, y = ((j + 0.5) / N * 2 - 1) * t;
                if (x * x + y * y > t * t) continue;
                V3 d{float(way.x + x * a.x + y * b.x), float(way.y + x * a.y + y * b.y), float(way.z + x * a.z + y * b.z)};
                surface::normalize(d, d);
                lights::Hit h{};
                if (!lights::intersectShapeHere(light, V3{0, 0, 0}, nullptr, d, 3.4e38f, h)) continue;
                const U px = std::min(W - 1, U(h.data0 * W)), py = std::min(H - 1, U(h.data1 * H));
                const size_t at = size_t(py) * W + px;
                if (done[at]) continue;
                done[at] = 1, given += (bright - pixels[at * 3 + 1]) * (2 * Pi / W) * (Pi / H) * std::sin((py + 0.5) / H * Pi) / Pi;
                for (int c = 0; c < 3; ++c) pixels[at * 3 + c] = bright;
            }
        for (U k = 1, w = W / 2, h = H / 2; h >= 8; ++k, w /= 2, h /= 2) {
            const size_t from = levels[k - 1].pixels;
            level(U(pixels.size()), w, h);
            for (U y = 0; y < h; ++y)
                for (U x = 0; x < w; ++x)
                    for (int c = 0; c < 3; ++c) {
                        float sum = 0;
                        for (int q = 0; q < 4; ++q) sum += pixels[from + (size_t(2 * y + (q >> 1)) * 2 * w + 2 * x + (q & 1)) * 3 + c];
                        pixels[levels[k].pixels + (size_t(y) * w + x) * 3 + c] = sum / 4;
                    }
        }
        im.pixels = pixels.data(), im.cdf = cdf.data(), im.dists = dists.data(), im.levels = levels.data(), im.levelCount = U(levels.size());
    }
    void level(U at, U w, U h) {
        const auto even = [&](U n) {
            const U from = U(cdf.size());
            for (U i = 0; i < n; ++i) cdf.push_back(float(i + 1));
            lights::Dist1D d{};
            d.offset = from, d.size = n, d.totalWeight = float(n), d.invTotalWeight = d.invSize = 1.0f / n;
            return d;
        };
        levels.push_back({w, h, at, U(dists.size())});
        const lights::Dist1D row = even(w), all = even(h);
        dists.insert(dists.end(), h, row), dists.push_back(all);
        if (pixels.size() < at + size_t(w) * h * 3) pixels.resize(at + size_t(w) * h * 3);
    }
};
int main() {
    const struct { const char* name; V3 way; double half; float bright; bool portal; } skies[] = {
        {"sun", {0.45f, 0.62f, -0.64f}, 0.27, 60000, false}, {"low", {-0.8f, 0.08f, 0.6f}, 1.2, 4000, false}, {"high", {0.02f, 0.999f, 0.01f}, 2.5, 900, false},
        {"none", {0, 1, 0}, 0, 0, false}, {"faint", {0.45f, 0.62f, -0.64f}, 0.27, 600, false}, {"portal", {0.45f, 0.62f, -0.64f}, 1.2, 4000, true}};
    for (const auto& s : skies) {
        V3 way;
        surface::normalize(s.way, way);
        Sky sky(way, s.half * Pi / 180, s.bright);
        sky.light.hasPortal = s.portal ? 1u : 0u;
        cpu::Plan plan;
        plan.lights.push_back(sky.light);
        rhea::RoughSky rough;
        rough.update(plan, 8, true);
        const auto& sun = rough.sun();
        std::printf("%s_half %.6g\n", s.name, sun.half * 180 / Pi);
        if (!(sun.half > 0)) continue;
        const double c = std::min(1.0, double(sun.way[0]) * way.x + double(sun.way[1]) * way.y + double(sun.way[2]) * way.z);
        int w = 0, h = 0;
        const float* bare = rough.bare(w, h);
        double most = 0;
        for (int i = 0; i < w * h * 3; ++i) most = std::max(most, double(bare[i]));
        std::printf("%s_off %.6g\n%s_light %.6g\n%s_bare %.6g\n", s.name, std::acos(c) * 180 / Pi, s.name, sun.light[1] / sky.given, s.name, most);
    }
    // A sky pulled round: what was made of it is turned with it, and is as one made anew of the sky as it stands.
    V3 way;
    surface::normalize(V3{0.45f, 0.62f, -0.64f}, way);
    Sky sky(way, 1.2 * Pi / 180, 4000);
    cpu::Plan plan;
    plan.lights.push_back(sky.light);
    rhea::RoughSky pulled;
    pulled.update(plan, 8, true);
    double off = 0, about = 0, sunOff = 0;
    for (const auto& by : {std::pair<double, double>{5, 0}, {140, 0}, {-75, 25}}) {
        const double a = by.first * Pi / 180, b = by.second * Pi / 180, ca = std::cos(a), sa = std::sin(a), cb = std::cos(b), sb = std::sin(b);
        lights::Light& l = plan.lights[0];
        // (Its axes, as an environment's record has them: cpu_scene.h fills in nothing else of where it stands.)
        l.local2Render[0] = {float(ca), 0, float(-sa)}, l.local2Render[1] = {float(sa * sb), float(cb), float(ca * sb)}, l.local2Render[2] = {float(sa * cb), float(-sb), float(ca * cb)};
        l.direction = l.local2Render[2];
        pulled.update(plan, 8, true);
        rhea::RoughSky anew;
        anew.update(plan, 8, true);
        for (int k = 0; k <= rhea::RoughSky::Levels; ++k) {
            int w = 0, h = 0, w2 = 0, h2 = 0;
            const float *x = k < rhea::RoughSky::Levels ? pulled.texels(k, w, h) : pulled.bare(w, h), *y = k < rhea::RoughSky::Levels ? anew.texels(k, w2, h2) : anew.bare(w2, h2);
            if (!x || !y || w != w2 || h != h2) return 2;
            double apart = 0, whole = 0;
            for (int i = 0; i < w * h * 3; ++i) apart += std::fabs(double(x[i]) - y[i]), whole += y[i];
            off = std::max(off, apart / whole);
            double sum = 0;
            for (int i = 0; i < w * h * 3; ++i) sum += x[i];
            about = std::max(about, std::fabs(sum / whole - 1));
        }
        const auto &p = pulled.sun(), &q = anew.sun();
        sunOff = std::max(sunOff, std::acos(std::min(1.0, double(p.way[0]) * q.way[0] + double(p.way[1]) * q.way[1] + double(p.way[2]) * q.way[2])) * 180 / Pi);
    }
    std::printf("pulled_turned %zu\npulled_off %.6g\npulled_mean %.6g\npulled_sun %.6g\n", pulled.turned, off, about, sunOff);
    plan.lights[0].radiance = {2, 2, 2};      // brighter: made anew
    pulled.update(plan, 8, true);
    std::printf("brighter_turned %zu\nbrighter_made %zu\n", pulled.turned, pulled.made);
}
'''


# Lamps before a camera at the origin that looks along -z: each pixel's light by lamps_seen.h against the lamp's own, looked at
# 144 times a pixel. (The lamps are CHECK's.)
SEEN = CHECK[:CHECK.index('static void lampsAlone')] + r'''
#include "lamps_seen.h"
struct Eye {
    enum Kind { Perspective, Orthographic, Directional };
    Kind kind = Perspective;
    unsigned w = 96, h = 64;
    double pixel = 1.2 / 96;
    bool ray(double x, double y, surface::Ray& r) const {
        const double a = (x - w / 2.0) * pixel, b = (h / 2.0 - y) * pixel, l = std::sqrt(a * a + b * b + 1);
        r = surface::Ray{};
        r.direction = V3{float(a / l), float(b / l), float(-1 / l)}, r.dx = r.dy = r.direction, r.farT = 3.4e38f, r.mask = 1;
        return true;
    }
    V3 camera(const V3& p) const { return p; }
    const double& lens() const { return pixel; }
    double depthOf(const V3& c) const { return -c.z; }
    bool lift(const V3& p, double& x, double& y, double& far) const {
        if (!(p.z < -1e-6f)) return false;
        x = p.x / -p.z / pixel + w / 2.0, y = h / 2.0 - p.y / -p.z / pixel, far = 1 / -p.z;
        return true;
    }
};
int main() {
    Eye eye;
    rhea::LampsSeen seen;
    const auto wide = [](const surface::Ray&) { return lights::NoFootprint; };
    const auto each = [](size_t count, const auto& of) { for (size_t k = 0; k < count; ++k) of(k); };
    int shown = 0, wrong = 0, behind = 0, unseen = 0;
    double worst = 0, all = 0;
    for (int t = 0; t < 60; ++t) {
        const unsigned types[] = {lights::Rect, lights::Disk, lights::Sphere, lights::Cylinder, lights::Rect};
        std::vector<lights::Light> one{lamp(types[t % 5])};
        lights::Light& L = one[0];
        const float z = -U(2, 12);
        L.position = V3{U(-0.7f, 0.7f) * -z, U(-0.5f, 0.5f) * -z, t % 7 == 0 ? -0.2f : z}, L.planeOffset = -dot3(L.direction, L.position);
        if (L.type == lights::Rect || L.type == lights::Disk) L.sidedness = lights::TwoSided;
        L.visibleInCamera = 1;
        eye.kind = t % 11 == 0 ? Eye::Directional : Eye::Perspective;
        seen.look(eye, one, eye.w, eye.h, wide, each);
        double sum[2] = {0, 0};
        for (unsigned y = 0; y < eye.h; ++y)
            for (unsigned x = 0; x < eye.w; ++x) {
                double is = 0, near = 1e30, far = 0;
                int hits = 0;
                for (int q = 0; q < 144; ++q) {
                    surface::Ray r;
                    lights::Hit m{};
                    eye.ray(x + (q % 12 + 0.5) / 12, y + (q / 12 + 0.5) / 12, r);
                    if (!lights::intersect(L, r.origin, nullptr, r.direction, 3.4028234663852886e+38f, m, false, true)) continue;
                    float pdf = 0;
                    is += lights::eval(L, r.origin, r.direction, m, pdf, lights::NoFootprint, true).x / 144, ++hits;
                    near = std::min(near, double(-r.direction.z * m.distance)), far = std::max(far, double(-r.direction.z * m.distance));
                }
                float over[3] = {1, 1, 1}, before[3] = {1, 1, 1};
                seen.over(x, y, 1e9f, over), seen.over(x, y, float(near * 0.999), before);
                const double got = over[0] - 1;
                sum[0] += is, sum[1] += got;
                if (hits) behind += before[0] != 1;
                const double off = std::fabs(got - is) / L.radiance.x;
                if (hits == 0 || hits == 144) wrong += off > (hits ? 0.02 : 1e-6);
                worst = std::max(worst, off);
            }
        if (sum[0] > 40 * L.radiance.x) ++shown, all = std::max(all, std::fabs(sum[1] / sum[0] - 1));
        L.visibleInCamera = 0;
        seen.look(eye, one, eye.w, eye.h, wide, each), unseen += seen.any();
    }
    // Kept while neither the camera nor a lamp has moved, and looked at anew once it is told to let them go.
    std::vector<lights::Light> one{lamp(lights::Rect)};
    one[0].position = V3{0, 0, -4}, one[0].visibleInCamera = 1, one[0].sidedness = lights::TwoSided;
    one[0].planeOffset = -dot3(one[0].direction, one[0].position);
    size_t looks[5];
    for (int k = 0; k < 5; ++k) {
        if (k == 2) one[0].position.x = 0.1f;
        if (k == 3) eye.pixel *= 1.01;
        if (k == 4) seen.forget();
        seen.look(eye, one, eye.w, eye.h, wide, each), looks[k] = seen.looked;
    }
    std::printf("shown %d wrong %d behind %d unseen %d worst %.4f all %.4f kept %d anew %d\n", shown, wrong, behind, unseen, worst, all,
                int(looks[1] - looks[0]), int(looks[4] - looks[1]));
    // One of several pulled: the others are kept as they were, and the picture is the one that lamps looked at anew give.
    std::vector<lights::Light> many;
    for (int k = 0; k < 4; ++k) {
        many.push_back(lamp(k == 3 ? lights::Sphere : lights::Rect));
        lights::Light& L = many.back();
        L.position = V3{-1.2f + 0.8f * k, 0.1f * k, -4}, L.visibleInCamera = 1, L.sidedness = lights::TwoSided, L.planeOffset = -dot3(L.direction, L.position);
    }
    rhea::LampsSeen chain;
    int apart = 0, lit = 0;
    for (int step = 0; step < 6; ++step) {
        many[3].position.x += 0.07f;
        if (step == 4) many[0].radiance.x *= 2;
        rhea::LampsSeen fresh;
        chain.look(eye, many, eye.w, eye.h, wide, each), fresh.look(eye, many, eye.w, eye.h, wide, each);
        for (unsigned y = 0; y < eye.h; ++y)
            for (unsigned x = 0; x < eye.w; ++x) {
                float a[3] = {0, 0, 0}, b[3] = {0, 0, 0};
                chain.over(x, y, 1e9f, a), fresh.over(x, y, 1e9f, b);
                apart += a[0] != b[0] || a[1] != b[1] || a[2] != b[2], lit += b[0] > 0;
            }
    }
    std::printf("apart %d lit %d held %d\n", apart, lit, int(chain.kept));
}
'''


def code(path):
    return re.sub(r'//[^\n]*', '', re.sub(r'/\*.*?\*/', '', Path(path).read_text(encoding='utf-8'), flags=re.S))


class Shadows(unittest.TestCase):
    @unittest.skipUnless(COMPILER.is_file(), 'needs the compiler in toolchain/')
    def test_against_the_lamps_themselves(self):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'shadows.cc', Path(folder) / 'shadows.exe'
            source.write_text(CHECK, encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
            made = subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-w', '-I' + str(XPU2), '-I' + str(ROOT / 'rhea'), str(source), '-o', str(program)],
                                  capture_output=True, text=True, env=env)
            self.assertEqual(made.returncode, 0, made.stderr[-2000:])
            said = subprocess.run([str(program)], capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(said.returncode, 0, said.stdout + said.stderr)
        found = {name: float(value) for name, value in re.findall(r'(\w+) ([\d.e+-]+)', said.stdout)}
        # What a lamp is said to give shares out the rays: it must not say nothing of one that shines, nor much too little of many.
        self.assertGreater(found['lamps'], 1000, said.stdout)
        self.assertLess(found['lost'], 1e-3, said.stdout)
        self.assertLess(found['wild'], found['lamps'] / 100, said.stdout)
        # Their rays' mean is what the lamps give, a sun in the environment among them.
        self.assertGreater(found['together'], 20, said.stdout)
        self.assertAlmostEqual(found['mean'], 1.0, delta=0.01, msg=said.stdout)
        self.assertLess(found['worst'], 0.04, said.stdout)
        # A plate's shadow on a floor, after one step and once settled.
        for when in ('first', 'settled', 'moved', 'trail', 'after'):
            self.assertGreater(found[when + '_places'], 100, said.stdout)
            self.assertEqual(found[when + '_none'], 0, said.stdout)
            for lamp in ('sun', 'lamps'):
                self.assertAlmostEqual(found['%s_%s' % (when, lamp)], 1.0, delta=0.03, msg=said.stdout)
                self.assertLess(found['%s_%s_off' % (when, lamp)], 0.15, said.stdout)
        self.assertLess(found['after_sun_off'], 0.03, said.stdout)
        # While a lamp is moved the light learned before stands but for it: unmoved, it is that very light; moved, the lamp's own
        # light and its shadows go with it, and what the others give stays.
        for when, off in (('still', 0.03), ('near', 0.05), ('on', 0.05), ('far', 0.06), ('back', 0.03)):
            self.assertEqual(found[when + '_missed'], 0, said.stdout)
            self.assertAlmostEqual(found[when + '_light'], 1.0, delta=0.02, msg=said.stdout)
            self.assertLess(found[when + '_off'], off, said.stdout)
        self.assertAlmostEqual(found['mirror'], 1.0, delta=0.05, msg=said.stdout)
        # Sponza's gallery had the light of the court it looks on, 41 % too much in the darkest third of the picture (1.70 here, and
        # 0.79 at the court's edge). Nor may the cure be seen as grain: 0.19 in the open court with all of the finest cubes' word.
        self.assertLess(found['eaves'], 1.5, said.stdout)
        self.assertAlmostEqual(found['edge'], 1.0, delta=0.15, msg=said.stdout)
        self.assertLess(found['within_off'], 0.07, said.stdout)
        self.assertLess(found['court_off'], 0.11, said.stdout)
        self.assertLess(found['cubes'], 2500, said.stdout)

    @unittest.skipUnless(COMPILER.is_file(), 'needs the compiler in toolchain/')
    def test_a_lamp_the_camera_sees(self):
        # XPU2 lays its light over the surface behind it; a drag's picture is of the surfaces alone, and a softbox before a backdrop
        # was gone from it while anything was pulled.
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'seen.cc', Path(folder) / 'seen.exe'
            source.write_text(SEEN, encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
            made = subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-w', '-I' + str(XPU2), '-I' + str(ROOT / 'rhea'), str(source), '-o', str(program)],
                                  capture_output=True, text=True, env=env)
            self.assertEqual(made.returncode, 0, made.stderr[-2000:])
            said = subprocess.run([str(program)], capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(said.returncode, 0, said.stdout + said.stderr)
        found = {name: float(value) for name, value in re.findall(r'(\w+) ([\d.e+-]+)', said.stdout)}
        self.assertGreater(found['shown'], 20, said.stdout)
        self.assertEqual((found['wrong'], found['behind'], found['unseen']), (0, 0, 0), said.stdout)
        self.assertEqual((found['apart'], found['held']), (0, 4 * 3 + 2), said.stdout)
        self.assertGreater(found['lit'], 1000, said.stdout)
        # (Beside one a few pixels large a pixel's part may be missed; the light of a larger one is all there.)
        self.assertLess(found['worst'], 0.4, said.stdout)
        self.assertLess(found['all'], 0.01, said.stdout)
        self.assertEqual((found['kept'], found['anew']), (0, 3), said.stdout)
        warp = code(ROOT / 'rhea/object_warp.h')
        self.assertIn('if (lampsSeen_.any() && p.w > 0) lampsSeen_.over(unsigned(i % w), unsigned(i / w), p.depth, &color[i * 3]);', warp)
        self.assertIn('if (own.kind == 1) lampsSeen_.over(x, unsigned(y), own.depth, own.rgb);', warp)

    @unittest.skipUnless(COMPILER.is_file(), 'needs the compiler in toolchain/')
    def test_the_sun_in_an_environment(self):
        # A quarter of the light of the user's Cobra comes from a spot of its picture a hundredth of a per cent as large.
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'sky.cc', Path(folder) / 'sky.exe'
            source.write_text(SKY, encoding='utf-8')
            (Path(folder) / 'async_cpu.h').write_text(PLAN, encoding='utf-8')
            # (Out of rhea/, for the header beside it to be PLAN.)
            (Path(folder) / 'rough_sky.h').write_text((ROOT / 'rhea/rough_sky.h').read_text(encoding='utf-8'), encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
            made = subprocess.run([str(COMPILER), '-std=c++17', '-O2', '-mavx', '-w', '-I' + folder, '-I' + str(XPU2), str(source), '-o', str(program)],
                                  capture_output=True, text=True, env=env)
            self.assertEqual(made.returncode, 0, made.stderr[-2000:])
            said = subprocess.run([str(program)], capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(said.returncode, 0, said.stdout + said.stderr)
        found = {name: float(value) for name, value in re.findall(r'(\w+) ([\d.e+-]+)', said.stdout)}
        for sky, half in (('sun', 0.27), ('low', 1.2), ('high', 2.5)):
            self.assertAlmostEqual(found[sky + '_half'], half, delta=0.15, msg=said.stdout)     # (a pixel is 0.18 degrees)
            self.assertLess(found[sky + '_off'], 0.1, said.stdout)
            self.assertAlmostEqual(found[sky + '_light'], 1.0, delta=0.05, msg=said.stdout)
            self.assertLess(found[sky + '_bare'], 1.0, said.stdout)     # the sky is under 1 but for its sun
        # The user, 2026-12-30: "see if you can make the environment hdri rotations also draggable instead of updating on release". Blurred anew
        # at each step of that, 0.2 s went by.
        self.assertEqual((found['pulled_turned'], found['brighter_turned'], found['brighter_made']), (3, 3, 5), said.stdout)
        self.assertLess(found['pulled_off'], 0.05, said.stdout)      # (the smallest map has 32 x 16 texels)
        self.assertLess(found['pulled_mean'], 0.02, said.stdout)
        self.assertLess(found['pulled_sun'], 0.2, said.stdout)
        # An even sky, one whose sun gives next to nothing, and one that shines through a portal alone have none.
        for sky in ('none', 'faint', 'portal'):
            self.assertEqual(found[sky + '_half'], 0, said.stdout)

    def test_one_place_a_program(self):
        # OptiX makes the code around each trace anew: the points' program and the one ahead of it have a loop each around one
        # trace, for the lamps' shadows another in each (tests/test_rhea_light.py: 35 places took over six minutes to compile).
        core = code(XPU2 / 'rhea_light_core.h')
        ahead, points = core.split('backend.trace(', 1)
        self.assertEqual((ahead.count('backend.visible('), points.count('backend.visible('), points.count('backend.trace(')), (1, 1, 1))
        # (And the outlines' rays, with the points; the one before them is the first hit of the rays ahead.)
        self.assertEqual(code(XPU2 / 'async_rhea.cu').count('backend.trace('), 2)
        # What a ray about the normal meets is looked up in the store at a few sizes, not at all of them: nothing found is the
        # longest there is to look for (a drag of Sponza's camera, 157 ms a step so, 145 to 152 with this, 149 without shadows).
        self.assertIn('cellNear(s, s.store, hit.point, hit.normal, ray.direction,', core)


if __name__ == '__main__':
    unittest.main()

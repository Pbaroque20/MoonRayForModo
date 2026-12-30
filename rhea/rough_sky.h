// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The environment as rough surfaces see it (rhea/DESIGN.md 50; ObjectWarp::Options::light): the scene's environment lights
// blurred by a reflection's own shape, GGX's, once for each of a few roughnesses, so that a rough metal's reflection of a
// studio's small bright lamps is one lookup, whole and smooth. (One blurred lookup along the mirror direction missed the
// lamps beside it, which GGX's long tails gather: a car's paint came out near black, 2026-12-23.) The view straight on is
// taken for every view, as realtime renderers do (Karis, "Real Shading in Unreal Engine 4", 2013: the split sum).
#pragma once

#include "async_cpu.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <thread>
#include <vector>
#ifdef __AVX__
#include <immintrin.h>
#endif

namespace rhea {

class RoughSky {
public:
    static constexpr int Levels = 6;
    double seconds = 0;  // the last making's, or turning's
    size_t made = 0;     // how many times
    size_t turned = 0;   // so many of them by turning what was made (update)

    bool any() const { return any_; }
    // A level's texels (three floats each), its size in w and h (rhea_light_core.h's SkyMap).
    const float* texels(int k, int& w, int& h) const { return w = map_[k].w, h = map_[k].h, map_[k].rgb.data(); }

    // A sun in it: a small spot that gives much of what a surface turned to it gets, as in a photographed sky. Its way, half
    // the angle it is seen under, and what it gives such a surface, over pi (half 0: none is there, or none was looked for).
    struct Sun {
        float way[3] = {0, 0, 0}, half = 0, light[3] = {0, 0, 0};
    };
    const Sun& sun() const { return sun_; }
    // The environment without that sun, for a surface as wide as can be (no texels: it has none).
    const float* bare(int& w, int& h) const { return w = bare_.w, h = bare_.h, sun_.half > 0 ? bare_.rgb.data() : nullptr; }

    // Made again where the environment lights are others than last time (their settings and pictures). apart: a sun in them
    // looked for (rhea_light_core.h asks for it like a lamp).
    void update(const xpu2::interactive::cpu::Plan& plan, unsigned threads, bool apart = false) {
        namespace L = xpu2::interactive::lights;
        std::uint64_t key = 1469598103934665603ull;
        auto mix = [&](const void* p, size_t n) {
            const unsigned char* b = static_cast<const unsigned char*>(p);
            for (size_t i = 0; i < n; ++i) key = (key ^ b[i]) * 1099511628211ull;
        };
        size_t skies = 0;
        for (const L::Light& l : plan.lights)
            if (l.type == L::Env) mix(&l, sizeof l), ++skies;
        if (key == key_ && skies == skies_ && apart == apart_) return;
        const auto began = std::chrono::steady_clock::now();
        const bool alike = any_ && apart == apart_ && skies == skies_;
        key_ = key, skies_ = skies, apart_ = apart, any_ = skies > 0;
        float turn[9];
        if (alike && turnedAlone(plan, turn)) turnBy(turn), ++turned;
        else if (any_) make(plan, std::max(1u, threads));
        ++made;
        seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
    }

    // The environment about a direction (unit length) for a surface this rough (0.2 to 1, held to that). False: none.
    bool at(const surface::V3& d, double rough, double out[3]) const {
        out[0] = out[1] = out[2] = 0;
        if (!any_) return false;
        const double r = std::clamp(rough, double(Rough[0]), double(Rough[Levels - 1]));
        int k = 0;
        while (k + 2 < Levels && r > Rough[k + 1]) ++k;
        const double t = std::clamp((r - Rough[k]) / (Rough[k + 1] - Rough[k]), 0.0, 1.0);
        const double u = 0.5 + std::atan2(double(d.x), -double(d.z)) / (2 * Pi), v = std::acos(std::clamp(double(d.y), -1.0, 1.0)) / Pi;
        double a[3], b[3];
        map_[k].at(u, v, a), map_[k + 1].at(u, v, b);
        for (int c = 0; c < 3; ++c) out[c] = a[c] + t * (b[c] - a[c]);
        return true;
    }
    static constexpr float Rough[Levels] = {0.2f, 0.3f, 0.4f, 0.55f, 0.75f, 1.0f};

private:
    static constexpr double Pi = 3.14159265358979323846;
    // The environment lights the maps were made of, and the maps as made. An environment's picture pulled round in Modo is the same lights
    // turned, all by one turn: what was made is turned with them, from what was made each time (blurring them anew takes 0.2 s, which each
    // step of the pull would wait for).
    std::vector<xpu2::interactive::lights::Light> from_;
    // A light without the way it stands.
    static xpu2::interactive::lights::Light rested(xpu2::interactive::lights::Light l) {
        const surface::V3 none{0, 0, 0};
        l.direction = l.axis = none, l.planeOffset = 0;
        for (int k = 0; k < 3; ++k) l.local2Render[k] = l.render2Local[k] = l.render2LocalRot[k] = none;
        return l;
    }
    // turn: the way that was seen where one looks now, three rows. False where more is another than one turn of all of them.
    bool turnedAlone(const xpu2::interactive::cpu::Plan& plan, float turn[9]) const {
        namespace L = xpu2::interactive::lights;
        size_t k = 0;
        for (const L::Light& l : plan.lights) {
            if (l.type != L::Env) continue;
            if (k >= from_.size()) return false;
            const L::Light was = from_[k], a = rested(was), b = rested(l);
            if (std::memcmp(&a, &b, sizeof a) != 0) return false;
            float own[9];  // (a way to the light's own space as it stands now, and back as it stood: its axes, all an environment has)
            for (int r = 0; r < 3; ++r)
                for (int c = 0; c < 3; ++c) {
                    float sum = 0;
                    for (int e = 0; e < 3; ++e) sum += part(was.local2Render[e], r) * part(l.local2Render[e], c);
                    own[3 * r + c] = sum;
                }
            for (int r = 0; r < 3; ++r)
                for (int c = 0; c < 3; ++c) {
                    float unit = 0;  // (a turn, and no more: its rows square to each other and one long)
                    for (int e = 0; e < 3; ++e) unit += own[3 * r + e] * own[3 * c + e];
                    if (std::fabs(unit - (r == c ? 1.0f : 0.0f)) > 1e-3f) return false;
                }
            for (int e = 0; e < 9; ++e)
                if (k && std::fabs(own[e] - turn[e]) > 1e-4f) return false;
            if (!k) std::copy(own, own + 9, turn);
            ++k;
        }
        return k > 0 && k == from_.size();
    }
    static float part(const surface::V3& v, int k) { return k == 0 ? v.x : k == 1 ? v.y : v.z; }
    void turnBy(const float turn[9]) {
        for (int k = 0; k <= Levels; ++k) {
            const Map& was = k < Levels ? made_[k] : madeBare_;
            Map& now = k < Levels ? map_[k] : bare_;
            now = was;
            if (was.rgb.empty()) continue;
            for (int j = 0; j < was.h; ++j)
                for (int i = 0; i < was.w; ++i) {
                    float d[3], o[3];
                    toward((i + 0.5) / was.w, (j + 0.5) / was.h, d);
                    for (int r = 0; r < 3; ++r) o[r] = turn[3 * r] * d[0] + turn[3 * r + 1] * d[1] + turn[3 * r + 2] * d[2];
                    double rgb[3];
                    was.at(0.5 + std::atan2(double(o[0]), -double(o[2])) / (2 * Pi), std::acos(std::clamp(double(o[1]), -1.0, 1.0)) / Pi, rgb);
                    for (int c = 0; c < 3; ++c) now.rgb[(size_t(j) * was.w + i) * 3 + c] = float(rgb[c]);
                }
        }
        sun_ = madeSun_;
        for (int c = 0; c < 3; ++c) sun_.way[c] = turn[c] * madeSun_.way[0] + turn[3 + c] * madeSun_.way[1] + turn[6 + c] * madeSun_.way[2];
    }
    struct Map {
        int w = 0, h = 0;
        std::vector<float> rgb;
        void at(double u, double v, double out[3]) const {
            const double x = u * w - 0.5, y = std::clamp(v * h - 0.5, 0.0, double(h - 1));
            const int x0 = int(std::floor(x)), y0 = std::min(int(y), h - 2);
            const double tx = x - x0, ty = y - y0;
            const int xa = ((x0 % w) + w) % w, xb = (xa + 1) % w;
            const float* p[4] = {&rgb[size_t(y0 * w + xa) * 3], &rgb[size_t(y0 * w + xb) * 3], &rgb[size_t((y0 + 1) * w + xa) * 3], &rgb[size_t((y0 + 1) * w + xb) * 3]};
            for (int c = 0; c < 3; ++c) out[c] = (1 - ty) * ((1 - tx) * p[0][c] + tx * p[1][c]) + ty * ((1 - tx) * p[2][c] + tx * p[3][c]);
        }
    };
    static void toward(double u, double v, float d[3]) {
        const double a = (u - 0.5) * 2 * Pi, b = v * Pi, s = std::sin(b);
        d[0] = float(s * std::sin(a)), d[1] = float(std::cos(b)), d[2] = float(-s * std::cos(a));
    }
    template <class F>
    static void rows(unsigned threads, int count, const F& f) {
        std::atomic<int> next{0};
        std::vector<std::thread> t;
        auto run = [&] {
            for (int j; (j = next.fetch_add(1)) < count;) f(j);
        };
        for (unsigned k = 1; k < std::min<unsigned>(threads, unsigned(count)); ++k) t.emplace_back(run);
        run();
        for (auto& x : t) x.join();
    }
    // The lights' own light over the sphere, a texel the mean of four lookups, and each texel's direction and share of it.
    struct Source {
        int w = 0, h = 0;
        std::vector<float> x, y, z, r, g, b, area;
    };
    static bool light(const xpu2::interactive::cpu::Plan& plan, const float d[3], float footprint, double out[3]) {
        namespace L = xpu2::interactive::lights;
        bool any = false;
        out[0] = out[1] = out[2] = 0;
        const surface::V3 dir{d[0], d[1], d[2]}, from{0, 0, 0};
        for (const L::Light& l : plan.lights) {
            if (l.type != L::Env) continue;
            L::Hit h{};
            if (!L::intersectShapeHere(l, from, nullptr, dir, 3.4e38f, h)) continue;
            float pdf = 0;
            const surface::V3 c = L::evalShapeHere(l, from, dir, h, pdf, footprint);
            if (!std::isfinite(c.x + c.y + c.z)) continue;
            out[0] += c.x, out[1] += c.y, out[2] += c.z, any = true;
        }
        return any;
    }
    static void source(const xpu2::interactive::cpu::Plan& plan, int w, int h, unsigned threads, Source& s) {
        s.w = w, s.h = h;
        const size_t n = size_t(w) * h;
        for (std::vector<float>* v : {&s.x, &s.y, &s.z, &s.r, &s.g, &s.b, &s.area}) v->assign(n, 0.0f);
        const float footprint = float(std::log2(Pi / (2.0 * h)));
        rows(threads, h, [&](int j) {
            for (int i = 0; i < w; ++i) {
                const size_t k = size_t(j) * w + i;
                double sum[3] = {0, 0, 0};
                for (int q = 0; q < 4; ++q) {
                    float d[3];
                    double c[3];
                    toward((i + 0.25 + 0.5 * (q & 1)) / w, (j + 0.25 + 0.5 * (q >> 1)) / h, d);
                    light(plan, d, footprint, c);
                    for (int e = 0; e < 3; ++e) sum[e] += 0.25 * c[e];
                }
                float d[3];
                toward((i + 0.5) / w, (j + 0.5) / h, d);
                s.x[k] = d[0], s.y[k] = d[1], s.z[k] = d[2], s.r[k] = float(sum[0]), s.g[k] = float(sum[1]), s.b[k] = float(sum[2]);
                s.area[k] = float(std::sin((j + 0.5) / h * Pi));
            }
        });
    }
    // GGX's half vectors about a direction (view, normal and mirror direction one), Smith's shadowing of the light's side: a
    // sum over the whole hemisphere, no samples, eight lanes at a time (GCC's own vectors: it did not make them of the plain
    // loop, 0.94 s of the first picture for the first two levels' half a billion terms).
    typedef float F8 __attribute__((vector_size(32), aligned(4), may_alias));
    static void gather(const Source& s, size_t n, const float d[3], float a2, double all[4]) {
        const F8 zero = {};
        F8 red = {}, green = {}, blue = {}, whole = {};
        auto at = [](const std::vector<float>& v, size_t q) -> const F8& { return *reinterpret_cast<const F8*>(v.data() + q); };
        for (size_t q = 0; q + 8 <= n; q += 8) {
            const F8 c = d[0] * at(s.x, q) + d[1] * at(s.y, q) + d[2] * at(s.z, q), up = c > zero ? c : zero;
            const F8 t = 0.5f * (1.0f + up) * (a2 - 1.0f) + 1.0f;
            F8 root = a2 + (1.0f - a2) * up * up;
#ifdef __AVX__
            root = F8(_mm256_sqrt_ps(__m256(root)));
#else
            for (int e = 0; e < 8; ++e) root[e] = std::sqrt(root[e]);
#endif
            const F8 weight = 2.0f * up * at(s.area, q) / ((up + root + 1e-9f) * (t * t));
            red += weight * at(s.r, q), green += weight * at(s.g, q), blue += weight * at(s.b, q), whole += weight;
        }
        for (int c = 0; c < 4; ++c) all[c] = 0;
        for (int e = 0; e < 8; ++e) all[0] += red[e], all[1] += green[e], all[2] += blue[e], all[3] += whole[e];
    }
    // Half of each side: the mean by the texels' shares of the sphere.
    static void halve(const Source& a, Source& b) {
        b.w = a.w / 2, b.h = a.h / 2;
        const size_t n = size_t(b.w) * b.h;
        for (std::vector<float>* v : {&b.x, &b.y, &b.z, &b.r, &b.g, &b.b, &b.area}) v->assign(n, 0.0f);
        for (int j = 0; j < b.h; ++j)
            for (int i = 0; i < b.w; ++i) {
                double sum[3] = {0, 0, 0}, all = 0;
                for (int q = 0; q < 4; ++q) {
                    const size_t k = size_t(2 * j + (q >> 1)) * a.w + size_t(2 * i + (q & 1));
                    sum[0] += double(a.area[k]) * a.r[k], sum[1] += double(a.area[k]) * a.g[k], sum[2] += double(a.area[k]) * a.b[k], all += a.area[k];
                }
                const size_t at = size_t(j) * b.w + i;
                float d[3];
                toward((i + 0.5) / b.w, (j + 0.5) / b.h, d);
                b.x[at] = d[0], b.y[at] = d[1], b.z[at] = d[2], b.r[at] = float(sum[0] / all), b.g[at] = float(sum[1] / all), b.b[at] = float(sum[2] / all);
                b.area[at] = float(all);
            }
    }
    // The sun of the lights' own light, looked for about the brightest place in it: what stands out over the light a little way
    // around it, within Reach of it, a tenth and a half or more of all a surface turned to it gets. Taken out of s.
    static constexpr double Reach = 8.0 * Pi / 180.0;
    static bool sunIn(const xpu2::interactive::cpu::Plan& plan, Source& s, Sun& o) {
        for (const auto& l : plan.lights)
            if (l.type == xpu2::interactive::lights::Env && l.hasPortal) return false;  // (it shines through its portal alone)
        auto lum = [](const double* c) { return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; };
        const size_t n = s.x.size();
        size_t peak = 0;
        double most = 0, all = 0, whole = 0;
        for (size_t k = 0; k < n; ++k) {
            const double c[3] = {s.r[k], s.g[k], s.b[k]}, l = lum(c);
            all += l * s.area[k], whole += s.area[k];
            if (l > most) most = l, peak = k;
        }
        if (!(most > 20 * all / whole)) return false;
        // Its neighbourhood looked at closely, on a plane before it.
        const surface::V3 at{s.x[peak], s.y[peak], s.z[peak]};
        surface::V3 a, b;
        if (!surface::normalize(surface::cross(std::fabs(at.y) < 0.9f ? surface::V3{0, 1, 0} : surface::V3{1, 0, 0}, at), a)) return false;
        b = surface::cross(at, a);
        constexpr int N = 128;
        const double reach = std::tan(1.5 * Reach), step = 2 * reach / N;
        const float footprint = float(std::log2(step));
        std::vector<double> seen(size_t(N) * N * 3, 0.0);
        double ring[3] = {0, 0, 0}, about = 0;
        auto place = [&](int i) { return (i + 0.5) * step - reach; };
        for (int j = 0; j < N; ++j)
            for (int i = 0; i < N; ++i) {
                const double x = place(i), y = place(j), far = std::atan(std::sqrt(x * x + y * y)), long1 = std::sqrt(1 + x * x + y * y);
                if (far > 1.5 * Reach) continue;
                const float d[3] = {float((at.x + x * a.x + y * b.x) / long1), float((at.y + x * a.y + y * b.y) / long1), float((at.z + x * a.z + y * b.z) / long1)};
                double* c = &seen[(size_t(j) * N + i) * 3];
                light(plan, d, footprint, c);
                if (far > Reach) ring[0] += c[0], ring[1] += c[1], ring[2] += c[2], about += 1;
            }
        for (double& v : ring) v /= std::max(about, 1.0);
        double flux[3] = {0, 0, 0}, sum = 0, mx = 0, my = 0, m2 = 0;
        for (int j = 0; j < N; ++j)
            for (int i = 0; i < N; ++i) {
                const double x = place(i), y = place(j), r2 = x * x + y * y;
                if (std::atan(std::sqrt(r2)) > Reach) continue;
                const double angle = step * step / std::pow(1 + r2, 1.5);
                double over[3];
                for (int c = 0; c < 3; ++c) over[c] = std::max(0.0, seen[(size_t(j) * N + i) * 3 + c] - ring[c]) * angle, flux[c] += over[c];
                const double l = lum(over);
                sum += l, mx += l * x, my += l * y, m2 += l * r2;
            }
        if (!(sum > 0)) return false;
        mx /= sum, my /= sum, m2 = m2 / sum - mx * mx - my * my;
        surface::V3 way{float(at.x + mx * a.x + my * b.x), float(at.y + mx * a.y + my * b.y), float(at.z + mx * a.z + my * b.z)};
        if (!surface::normalize(way, way)) return false;
        double facing = 0;
        for (size_t k = 0; k < n; ++k) {
            const double c[3] = {s.r[k], s.g[k], s.b[k]}, up = double(way.x) * s.x[k] + double(way.y) * s.y[k] + double(way.z) * s.z[k];
            if (up > 0) facing += up * lum(c) * s.area[k];
        }
        facing *= 4 * Pi / whole;  // (the areas are shares of the sphere)
        if (!(sum > 0.15 * facing)) return false;
        o.way[0] = way.x, o.way[1] = way.y, o.way[2] = way.z;
        o.half = float(std::clamp(std::sqrt(2 * std::max(m2, 0.0)), 0.2 * Pi / 180, Reach));
        for (int c = 0; c < 3; ++c) o.light[c] = float(flux[c] / Pi);
        const double inside = std::cos(Reach);
        for (size_t k = 0; k < n; ++k) {
            if (double(at.x) * s.x[k] + double(at.y) * s.y[k] + double(at.z) * s.z[k] < inside) continue;
            s.r[k] = std::min(s.r[k], float(ring[0])), s.g[k] = std::min(s.g[k], float(ring[1])), s.b[k] = std::min(s.b[k], float(ring[2]));
        }
        return true;
    }
    static void blur(const Source& s, float rough, int wide, unsigned threads, Map& m) {
        m.w = wide, m.h = wide / 2, m.rgb.assign(size_t(m.w) * m.h * 3, 0.0f);
        const float a = rough * rough, a2 = a * a;
        const size_t n = s.x.size();
        rows(threads, m.h, [&](int j) {
            for (int i = 0; i < m.w; ++i) {
                float d[3];
                toward((i + 0.5) / m.w, (j + 0.5) / m.h, d);
                double all[4];
                gather(s, n, d, a2, all);
                for (int c = 0; c < 3; ++c) m.rgb[(size_t(j) * m.w + i) * 3 + c] = all[3] > 0 ? float(all[c] / all[3]) : 0.0f;
            }
        });
    }
    void make(const xpu2::interactive::cpu::Plan& plan, unsigned threads) {
        Source fine, coarse;
        source(plan, 256, 128, threads, fine), halve(fine, coarse);
        const int wide[Levels] = {128, 128, 64, 64, 32, 32};
        for (int k = 0; k < Levels; ++k) blur(k < 2 ? fine : coarse, Rough[k], wide[k], threads, map_[k]);
        sun_ = Sun{};
        if (apart_ && sunIn(plan, fine, sun_)) halve(fine, coarse), blur(coarse, 0.5f, 64, threads, bare_);
        from_.clear();
        for (const auto& l : plan.lights)
            if (l.type == xpu2::interactive::lights::Env) from_.push_back(l);
        for (int k = 0; k < Levels; ++k) made_[k] = map_[k];
        madeBare_ = bare_, madeSun_ = sun_;
    }
    Map map_[Levels], bare_, made_[Levels], madeBare_;
    Sun sun_, madeSun_;
    std::uint64_t key_ = 0;
    size_t skies_ = 0;
    bool any_ = false, apart_ = false;
};

}  // namespace rhea

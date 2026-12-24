// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// What a surface does with light, read from its own material at a hit (rhea/DESIGN.md 50; ObjectWarp::Options::light): the
// share its diffuse lobes scatter, what it glows, what it mirrors (its sharp and its broad reflections apart, a clear coat
// over a metallic paint's flakes) and what it lets through, and the ways those go. The material as XPU2 shades it on the
// CPU (async_cpu.h), its textures and bumps in it, so a view's colours are the surface's own and not a cell's average.
#pragma once

#include "async_cpu.h"
#include "rhea_light_core.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>

namespace rhea {

struct Matter {
    // One of its reflections: how much light it gives back (rhea_light_core.h givenBack) and how rough they are
    // (the material's own roughness, 0 to 1).
    struct Mirror {
        double k[3] = {0, 0, 0};
        double rough = 0;
    };
    double diffuse[3] = {0, 0, 0};   // its diffuse lobes' albedo
    double emission[3] = {0, 0, 0};
    Mirror mirror[2];                // sharp and broad
    double through[3] = {0, 0, 0};   // what its transmitting lobes let through
    double throughRough = 0;
    surface::V3 back{0, 0, 0};       // the way a ray to it goes back (its mirror direction, unit length)
    surface::V3 on{0, 0, 0};         // the way it goes on through, bent; none: 0
    float presence = 1.0f;
    bool diffused = false;           // it has a diffuse colour at all: its light is the store's to give
    bool shaded = false;             // the backend's lobes are this hit's still (matterAt; until it shades another)
    bool hair = false;               // hair or fur: its light is all that is seen of it over its colour (hairColour)
    bool under = false;              // light goes in and comes out beside (skin): with no diffuse colour, the store has its colour as seen
};

inline double lum3d(const double* c) { return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; }

// A diffuse colour under this is none: black paint, metal, glass. Learning and a view ask the same of a surface.
constexpr double MatterDiffuse = 0.004;
// A reflection rougher than this is a broad one (Matter::mirror).
constexpr double MatterBroad = 0.25;

// Threads' time in backend.shade alone, one hit in 16 timed (the dump's line).
inline std::atomic<long long>& matterShadeNs() {
    static std::atomic<long long> ns{0};
    return ns;
}
// kept: the shading state its lobes were made with, for what is worked out from them next (ObjectWarp::glints).
inline bool matterAt(const xpu2::interactive::async::CpuBackend& backend, const surface::Ray& ray, const xpu2::interactive::resume::Hit& hit,
                     Matter& m, xpu2::interactive::shade::State* kept = nullptr) {
    namespace sh = xpu2::interactive::shade;
    m = Matter{};
    if (hit.geom == ~0u) return false;
    sh::State own;
    sh::State& st = kept ? *kept : own;
    st = sh::State{};
    // (A paint's flakes as the sheen all of them make: rhea_light_core.h materialOf.)
    const auto& plan = *backend.s.plan;
    const unsigned material = plan.meshes[hit.geom].material;
    st.pathType = material < plan.flaked.size() && plan.flaked[material] ? sh::PathIndirectGlossy : sh::PathPrimary;
    float presence = 1.0f;
    sh::Bsdf& bsdf = backend.bsdf();
    sh::reset(bsdf);
    static thread_local unsigned turn = 0;
    const bool timed = (++turn & 15u) == 0;
    const auto began = timed ? std::chrono::steady_clock::now() : std::chrono::steady_clock::time_point{};
    const auto made = backend.shade(hit, ray, st, bsdf, presence);
    if (timed) matterShadeNs().fetch_add(16 * std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now() - began).count(), std::memory_order_relaxed);
    if (made != xpu2::interactive::tex::Ready) return false;
    m.presence = std::clamp(presence, 0.0f, 1.0f);
    const float* e = &bsdf.selfEmission.x;
    for (int c = 0; c < 3; ++c) m.emission[c] = std::isfinite(e[c]) ? std::max(0.0f, e[c]) : 0.0;
    const sh::Slice slice{st.Ng, st.wo, sh::AllLobeTypes, false, true, st.entering};
    double most = 0, mostThrough = 0, weight[2] = {0, 0}, weightThrough = 0;
    float hair[3] = {1, 1, 1};
    sh::V3 n = st.N;
    for (std::uint32_t q = 0; q < bsdf.topCount; ++q) {
        const std::uint32_t record = bsdf.top[q];
        if (xpu2::interactive::rhealight::hairColour(bsdf, record, hair)) {
            m.hair = true;
            continue;
        }
        const sh::Lobe& lobe = sh::topLobe(bsdf, q);
        const bool mirrors = !(lobe.type & sh::Diffuse) && (lobe.type & sh::Reflection);
        float u = 0, v = 0;
        sh::lobeRoughness(bsdf, record, u, v);
        float wide = 0.5f * (std::clamp(u, 0.0f, 1.0f) + std::clamp(v, 0.0f, 1.0f));
        const sh::Color a = mirrors ? xpu2::interactive::rhealight::givenBack(bsdf, record, slice, wide) : sh::lobeAlbedo(bsdf, record, slice);
        if (!sh::finite3(a)) continue;
        const double k[3] = {std::max(0.0f, a.x), std::max(0.0f, a.y), std::max(0.0f, a.z)};
        if (lobe.type & sh::Diffuse) {
            for (int c = 0; c < 3; ++c) m.diffuse[c] += k[c];
            continue;
        }
        const double l = lum3d(k);
        if (!(l > 0)) continue;
        const double rough = wide;
        if ((lobe.type & sh::Transmission) && !(lobe.type & sh::Reflection)) {
            for (int c = 0; c < 3; ++c) m.through[c] += k[c];
            m.throughRough += l * rough, weightThrough += l;
            if (l > mostThrough) {
                // The way through the middle of the lobe (its first sample: no microfacet's turn).
                sh::V3 wi{0, 0, 0};
                float pdf = 0;
                sh::lobeSample(bsdf, record, slice, 1e-3f, 0.25f, wi, pdf);
                if (pdf > 0 && std::isfinite(wi.x + wi.y + wi.z)) m.on = wi, mostThrough = l;
            }
            continue;
        }
        const int part = xpu2::interactive::rhealight::partOf(bsdf, record, wide);
        for (int c = 0; c < 3; ++c) m.mirror[part].k[c] += k[c];
        m.mirror[part].rough += l * rough, weight[part] += l;
        if (l > most) n = sh::baseLobe(bsdf, record).frame.z, most = l;
    }
    for (int p = 0; p < 2; ++p)
        if (weight[p] > 0) m.mirror[p].rough /= weight[p];
    if (weightThrough > 0) m.throughRough /= weightThrough;
    if (m.hair)
        for (int c = 0; c < 3; ++c) m.diffuse[c] += hair[c];
    m.diffused = std::max({m.diffuse[0], m.diffuse[1], m.diffuse[2]}) > MatterDiffuse;
    m.under = bsdf.bssrdf.type != sh::BssrdfNone;
    // Back along the mirror direction of the strongest reflection's normal (a bump's), kept above the face itself.
    const double nl = std::sqrt(double(n.x) * n.x + double(n.y) * n.y + double(n.z) * n.z);
    if (nl > 0) {
        const double nn[3] = {n.x / nl, n.y / nl, n.z / nl}, wo[3] = {st.wo.x, st.wo.y, st.wo.z}, ng[3] = {st.Ng.x, st.Ng.y, st.Ng.z};
        const double c = nn[0] * wo[0] + nn[1] * wo[1] + nn[2] * wo[2];
        double r[3];
        for (int i = 0; i < 3; ++i) r[i] = 2 * c * nn[i] - wo[i];
        const double below = r[0] * ng[0] + r[1] * ng[1] + r[2] * ng[2];
        if (below < 0.01)
            for (int i = 0; i < 3; ++i) r[i] += (0.01 - below) * ng[i];
        const double rl = std::sqrt(r[0] * r[0] + r[1] * r[1] + r[2] * r[2]);
        if (rl > 0) m.back = surface::V3{float(r[0] / rl), float(r[1] / rl), float(r[2] / rl)};
    }
    m.shaded = true;
    return true;
}

// matterAt, or where the surface cannot be shaded whole its plain diffuse colour and glow.
inline void matterOf(const xpu2::interactive::async::CpuBackend& backend, const surface::Ray& ray, const xpu2::interactive::resume::Hit& hit, Matter& m,
                     xpu2::interactive::shade::State* kept = nullptr) {
    if (matterAt(backend, ray, hit, m, kept)) return;
    surface::Lambert l{};
    backend.material(hit, ray, l);
    m = Matter{};
    const float* a = &l.albedo.x;
    const float* e = &l.emission.x;
    for (int c = 0; c < 3; ++c) m.diffuse[c] = a[c], m.emission[c] = e[c];
    m.diffused = std::max({m.diffuse[0], m.diffuse[1], m.diffuse[2]}) > MatterDiffuse;
}

// How wide a reflection of this roughness spreads, as an angle from its middle (radians): GGX's median, twice its half
// vector's (its alpha the roughness squared).
inline double coneOf(double rough) { return 2.0 * std::atan(rough * rough); }

}  // namespace rhea

// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The materials that are one thing by the angle they are seen at (rhea_light_core.h ByAngle; rhea/DESIGN.md 56): each that has
// nothing to read at a hit is shaded here by its own code (shade_material.h) once an angle, from outside and from inside, and
// a hit on it is looked up in what came of it. Whether the angle is all there is to it is tried and not taken for granted: it
// is asked in several places, turned another way in each, and one that answers otherwise has no table, its hits shaded as
// ever; nor has a metal brushed one way.
#pragma once

#include "matter.h"
#include "virtual_surface.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <map>
#include <memory>
#include <vector>

namespace rhea {

struct AngleTables {
    using ByAngle = xpu2::interactive::rhealight::ByAngle;
    static constexpr int Angles = xpu2::interactive::rhealight::Angles, Entries = 2 * Angles;

    std::vector<ByAngle> tables;  // Entries a material
    std::vector<unsigned> of;     // a mesh's, counted from one (0: none)
    std::uint64_t made = 0;       // another number each time they are others
    unsigned asked = 0;           // how many materials had nothing to read (tables: those the angle is all there is to)
    double seconds = 0;           // the last making
    unsigned count() const { return unsigned(tables.size() / Entries); }

    // Whether a material's maps read nothing at a hit: it has none, or Modo's normal maps alone and those flat (each material of
    // a Shader Tree carries two, bumped or not). They stay maps for XPU2's own frames, as MoonRay has them: a normal that comes
    // of a map is bent where what it mirrors would lie below the surface (adaptNormal), a surface's own is not, and a windscreen
    // of strongly smoothed normals was 0.3% darker without. A table's places are level: there it is all one.
    static bool readsNothing(const std::vector<float>& pool, unsigned program) {
        namespace sh = xpu2::interactive::shade;
        if (program == sh::NoMapProgram) return true;
        auto word = [&](size_t at) {
            unsigned v;
            std::memcpy(&v, pool.data() + at, sizeof v);
            return v;
        };
        for (unsigned k = 0, count = word(program); k < count; ++k) {
            const size_t node = word(size_t(program) + 1 + k);
            sh::MapNodeHeader h;
            std::memcpy(&h, pool.data() + node, sizeof h);
            const float* n = pool.data() + node + sizeof h / sizeof(float) + X2_OFF(sh::MapModoNormalParams, input);
            if (h.kind != sh::MapModoNormal || h.bindingCount || n[0] != 0.0f || n[1] != 0.0f || !(n[2] > 0.0f)) return false;
        }
        return true;
    }

    // A plan's tables, made where it is another whose materials are others.
    void update(const xpu2::interactive::cpu::PlanView& plan, unsigned threads) {
        namespace sh = xpu2::interactive::shade;
        if (plan == from_.lock()) return;
        from_ = plan;
        const auto began = std::chrono::steady_clock::now();
        // A mesh's material and whether it stands open (its way through is thin geometry's then); none of those that need
        // more than the angle: hair, points, one with rounded edges.
        std::map<std::pair<unsigned, bool>, unsigned> kinds;
        std::vector<unsigned> kindOf(plan->meshes.size(), 0);
        for (size_t i = 0; i < plan->meshes.size(); ++i) {
            const auto& mesh = plan->meshes[i];
            if (!mesh.data || mesh.data->points || mesh.data->curveBasis || mesh.material >= plan->materialRecords.size()) continue;
            if (plan->rounds && i < plan->roundMeshGrid.size() && plan->roundMeshGrid[i] >= 0) continue;
            const sh::MaterialRecord& r = plan->materialRecords[mesh.material];
            if ((r.kind != sh::MatDwaBase && r.kind != sh::MatUsdPreviewSurface) || !readsNothing(plan->materialPool, r.maps)) continue;
            const std::pair<unsigned, bool> key{mesh.material, xpu2::interactive::cpu::openSurface(*mesh.data)};
            kindOf[i] = kinds.emplace(key, unsigned(kinds.size()) + 1).first->second;
        }
        // (A plan is made anew for a camera, a light, a mesh moved: its materials are the same then.)
        std::uint64_t mark = 14695981039346656037ull;
        auto add = [&](const void* p, size_t bytes) {
            const unsigned char* c = static_cast<const unsigned char*>(p);
            for (; bytes >= 8; bytes -= 8, c += 8) {
                std::uint64_t w;
                std::memcpy(&w, c, 8);
                mark = (mark ^ w) * 1099511628211ull, mark ^= mark >> 29;
            }
            for (; bytes; --bytes, ++c) mark = (mark ^ *c) * 1099511628211ull;
        };
        add(plan->materialPool.data(), plan->materialPool.size() * sizeof plan->materialPool[0]);
        add(plan->materialRecords.data(), plan->materialRecords.size() * sizeof plan->materialRecords[0]);
        add(kindOf.data(), kindOf.size() * sizeof kindOf[0]);
        add(plan->flaked.data(), plan->flaked.size());
        if (made && mark == mark_) return;
        mark_ = mark;
        std::vector<std::pair<unsigned, bool>> all(kinds.size());
        for (const auto& [key, number] : kinds) all[number - 1] = key;
        std::vector<ByAngle> work(all.size() * Entries);
        std::vector<char> good(all.size(), 0);
        parallel(threads, all.size(), [&](size_t k) { good[k] = make(*plan, all[k].first, all[k].second, &work[k * Entries]) ? 1 : 0; });
        std::vector<unsigned> place(all.size() + 1, 0);
        tables.clear();
        for (size_t k = 0; k < all.size(); ++k)
            if (good[k]) {
                tables.insert(tables.end(), work.begin() + std::ptrdiff_t(k * Entries), work.begin() + std::ptrdiff_t((k + 1) * Entries));
                place[k + 1] = count();
            }
        of.assign(plan->meshes.size(), 0);
        for (size_t i = 0; i < kindOf.size(); ++i) of[i] = place[kindOf[i]];
        asked = unsigned(all.size()), ++made;
        seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
    }

    // A hit's material looked up as the graphics card looks it up (rhea_light_core.h angled); false: it has no table.
    bool matter(const xpu2::interactive::async::CpuBackend& backend, const surface::Ray& ray, const xpu2::interactive::resume::Hit& hit, Matter& m,
                xpu2::interactive::shade::State* kept = nullptr) const {
        if (hit.geom >= of.size() || !of[hit.geom]) return false;
        xpu2::interactive::shade::State own;
        xpu2::interactive::shade::State& st = kept ? *kept : own;
        st = xpu2::interactive::shade::State{};
        if (!backend.surfaceState(hit, ray, st)) return false;
        xpu2::interactive::rhealight::Matter f;
        xpu2::interactive::rhealight::angleMatter(&tables[size_t(of[hit.geom] - 1) * Entries], st, f);
        m = Matter{};
        for (int ch = 0; ch < 3; ++ch) {
            m.diffuse[ch] = f.diffuse[ch], m.emission[ch] = f.emission[ch], m.through[ch] = f.through[ch];
            for (int q = 0; q < 2; ++q) m.mirror[q].k[ch] = f.mirror[q].k[ch];
        }
        for (int q = 0; q < 2; ++q) m.mirror[q].rough = f.mirror[q].rough;
        m.throughRough = f.throughRough, m.back = f.back, m.on = f.on, m.presence = f.presence;
        m.diffused = std::max({m.diffuse[0], m.diffuse[1], m.diffuse[2]}) > MatterDiffuse, m.under = f.under;
        return true;
    }

    // One material's table; false: the angle is not all there is to it.
    static bool make(const xpu2::interactive::cpu::Plan& plan, unsigned material, bool open, ByAngle* out) {
        namespace async = xpu2::interactive::async;
        namespace rl = xpu2::interactive::rhealight;
        namespace sh = xpu2::interactive::shade;
        using surface::V3;
        const sh::MaterialRecord& record = plan.materialRecords[material];
        const async::CpuBackend::HostTextures none{nullptr, 0};
        auto& room = async::CpuBackend::scratch();
        // Where it is asked: the way its face looks, how far about that its coordinates run and it is seen from, its place.
        struct Place {
            V3 n;
            float turned, from, s, t;
            V3 at;
        };
        static const Place Places[3] = {{{0.36f, 0.91f, 0.21f}, 0.3f, 1.1f, 0.31f, 0.72f, {0.4f, 1.3f, -2.1f}},
                                        {{-0.71f, 0.23f, 0.66f}, 2.2f, 4.6f, 3.87f, -1.18f, {-7.7f, 0.2f, 5.9f}},
                                        {{0.12f, -0.55f, -0.83f}, 4.9f, 0.2f, -0.44f, 8.05f, {21.0f, -3.4f, 0.6f}}};
        // In each it is seen from four ways a quarter of a right angle apart: how rough a reflection comes out is worked out
        // from four samples about its middle (givenBack), which lie as the lobe's own axes do, and those as chance has it.
        // At one spot a coated paint is a third rougher than at the next, seen at the same angle; here it is as rough as all
        // of them together.
        constexpr int Count = 3, Turns = 4;
        auto within = [](float lo, float hi, float share) { return hi - lo <= 0.02f + share * hi; };
        for (int side = 0; side < 2; ++side) {
            ByAngle* const table = out + side * Angles;
            float bends[Angles];
            for (int i = 0; i < Angles; ++i) {
                const float c = std::max(float(i) / float(Angles - 1), 0.004f), s = std::sqrt(std::max(0.0f, 1.0f - c * c));
                ByAngle& e = table[i];
                e = ByAngle{};
                e.presence = 0;
                // What it is told apart by: its diffuse colour, what it lets through, its glow, its presence; its reflections, and
                // how rough they are (each place's own, all its ways together).
                constexpr int Told = 6;
                float lo[Told], hi[Told], weight[3] = {0, 0, 0}, bend = 0, bent = 0;
                std::fill(lo, lo + Told, 1e30f), std::fill(hi, hi + Told, -1e30f);
                auto tell = [&](int q, float v) { lo[q] = std::min(lo[q], v), hi[q] = std::max(hi[q], v); };
                for (const Place& p : Places) {
                    V3 n, a, b;
                    if (!surface::normalize(p.n, n) || !rl::across(n, a, b)) return false;
                    auto about = [&](float by) { return rl::plus(rl::scaled(a, std::cos(by)), rl::scaled(b, std::sin(by))); };
                    float back = 0, rough = 0;  // this place's reflections, and how rough times how much
                    for (int turn = 0; turn < Turns; ++turn) {
                        const V3 way = about(p.from + 0.3926991f * float(turn));
                        sh::State st{};
                        st.P = p.at, st.N = st.Ng = n, st.wo = rl::plus(rl::scaled(n, c), rl::scaled(way, s));
                        st.dPds = about(p.turned), st.dPdt = surface::cross(n, st.dPds);
                        st.s = p.s, st.t = p.t, st.entering = side == 0, st.openSurface = open;
                        st.pathType = material < plan.flaked.size() && plan.flaked[material] ? sh::PathIndirectGlossy : sh::PathPrimary;
                        float presence = 1.0f;
                        sh::reset(room.bsdf);
                        if (sh::shadeMaterial(record, plan.materialPool.data(), st, none, room.bsdf, presence, room.dwaSlots, &room.glitter) != xpu2::interactive::tex::Ready)
                            return false;
                        for (unsigned l = 0; l < room.bsdf.recordCount; ++l) {  // (brushed one way: it looks another from the side)
                            const sh::Lobe& lobe = room.bsdf.records[l];
                            if (lobe.kind == sh::KindAnisoCookTorrance && lobe.ct.inputRoughness != lobe.ct.inputRoughnessV) return false;
                        }
                        rl::Matter m;
                        rl::matterFrom(room.bsdf, st, presence, m);
                        if (m.hair) return false;
                        const float each = 1.0f / float(Count * Turns), k[3] = {rl::lum(m.mirror[0].k), rl::lum(m.mirror[1].k), rl::lum(m.through)};
                        e.presence += each * m.presence, e.under |= m.under ? 1u : 0u;
                        for (int ch = 0; ch < 3; ++ch) {
                            e.diffuse[ch] += each * m.diffuse[ch], e.emission[ch] += each * m.emission[ch], e.through[ch] += each * m.through[ch];
                            for (int q = 0; q < 2; ++q) e.mirror[q][ch] += each * m.mirror[q].k[ch];
                        }
                        for (int q = 0; q < 2; ++q) e.mirror[q][3] += k[q] * m.mirror[q].rough, weight[q] += k[q], back += k[q], rough += k[q] * m.mirror[q].rough;
                        e.throughRough += k[2] * m.throughRough, weight[2] += k[2];
                        if (k[2] > 0.01f && s > 0.1f) {  // (straight down there is no telling how far it turns)
                            const V3 along = rl::plus(m.on, rl::scaled(n, -rl::along(m.on, n)));
                            const float far = std::sqrt(rl::along(along, along));
                            if (far > 1e-3f && -rl::along(along, way) < 0.9f * far) return false;  // (off to one side)
                            bend += k[2] * far / s, bent += k[2];
                        }
                        tell(0, rl::lum(m.diffuse)), tell(1, k[2]), tell(2, rl::lum(m.emission) / (1.0f + rl::lum(m.emission))), tell(3, m.presence);
                    }
                    tell(4, back / float(Turns));
                    if (back > 0.02f * float(Turns)) tell(5, rough / back);
                }
                if (i >= 4)  // (nearer the horizon a rough lobe's few samples fall on this side of it or that)
                    for (int q = 0; q < Told; ++q)
                        if (hi[q] > lo[q] && !within(lo[q], hi[q], 0.15f)) return false;
                for (int q = 0; q < 2; ++q) e.mirror[q][3] = weight[q] > 0 ? e.mirror[q][3] / weight[q] : 0.0f;
                e.throughRough = weight[2] > 0 ? e.throughRough / weight[2] : 0.0f;
                bends[i] = bent > 0 ? bend / bent : -1.0f;
            }
            // How far it turns where that was not to be seen: as at the nearest angle where it was.
            for (int i = 0; i < Angles; ++i)
                for (int d = 0; d < Angles; ++d) {
                    const float one = i >= d ? bends[i - d] : -1.0f, other = i + d < Angles ? bends[i + d] : -1.0f;
                    if (one < 0 && other < 0) continue;
                    table[i].bend = one >= 0 ? one : other;
                    break;
                }
        }
        return true;
    }

private:
    std::weak_ptr<const xpu2::interactive::cpu::Plan> from_;
    std::uint64_t mark_ = 0;
};

}  // namespace rhea

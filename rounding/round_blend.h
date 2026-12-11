// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
//
// Rounded edges where two rounding meshes meet (the SDF extension of round_core.h): Modo's Rounded Edge Width fillets
// the crease where separate meshes touch or cross, which no edge of either mesh holds. Each such pair has both meshes'
// signed distance fields baked over where they meet (booleans/sdf_bake.cpp, by the kit's round_edges.py), and the
// surface there is their smooth union: min(a, b) less a little where both are within the width k of each other,
//
//     F = min(a, b) - h^2 k / 4,  h = max(k - |a - b|, 0) / k,
//
// which fills the crease with a fillet about k wide and leaves each mesh as it is elsewhere. A renderer keeps the
// meshes and asks, of a hit on either of a pair near the other (blendHit): does the ray meet the filled crease first?
// Then the hit is there, with the union's normal.
#pragma once

#include "round_core.h"
// Its grids (sdfb::Grid): included already where a renderer compiles its headers by name (XPU2 under NVRTC).
#if !defined(SDFB_HD)
#include "../booleans/sdf_booleans.h"
#endif

namespace rnde {

// A pair of meshes that meet: their fields (the renderer's space), the width, and which surfaces they are (a
// renderer's own numbers, set as it reads the names).
struct Blend {
    sdfb::Grid a, b;
    float k = 0.0f;
    int first = -1, second = -1;
    // Each mesh's own rounding (round_core.h; nullptr where it has none, the renderer's addresses): its distance near a
    // rounded edge or corner is to the fillet, not the hard corner the baked field has, so the fill follows a rounded
    // edge down into the crease (it left a notch where a post's rounded edge met the slab).
    const Grid* roundA = nullptr;
    const Grid* roundB = nullptr;
    const Edge* edges = nullptr;
    const Corner* corners = nullptr;
    const unsigned* cells = nullptr;
    const unsigned* list = nullptr;
};

// A mesh's distance at p with its rounding: where p is in a convex rounded edge's wedge (square to the edge, between its
// faces' normals) or a rounded corner's cone, the distance to that fillet's cylinder or sphere; else the field's.
RNDE_HD inline float roundedDistance(const Grid* g, const Blend& bl, const float p[3], float hard) {
    if (!g || !g->edgeCount || !bl.cells) return hard;
    int c[3];
    for (int k = 0; k < 3; ++k) {
        const float f = (p[k] - g->lo[k]) / g->cell;
        if (!(f >= 0.0f) || f >= float(g->n[k])) return hard;
        c[k] = int(f);
    }
    const unsigned index = g->firstCell + (unsigned(c[2]) * g->n[1] + unsigned(c[1])) * g->n[0] + unsigned(c[0]);
    const unsigned start = bl.cells[index * 2], count = bl.cells[index * 2 + 1];
    float best = 1e30f;
    for (unsigned i = 0; i < count; ++i) {
        const unsigned entry = bl.list[start + i];
        if (entry & CornerBit) {
            const Corner& k = bl.corners[entry & ~CornerBit];
            const float q[3] = {p[0] - k.c[0], p[1] - k.c[1], p[2] - k.c[2]};
            if (inCone(k, q)) return sqrtf(dot3(q, q)) - k.radius;  // a corner's sphere is the surface in its cone
            continue;
        }
        const Edge& e = bl.edges[entry];
        if (!(e.convex > 0.5f)) continue;
        float ax[3] = {e.b[0] - e.a[0], e.b[1] - e.a[1], e.b[2] - e.a[2]};
        const float len = sqrtf(dot3(ax, ax));
        if (!(len > 0.0f)) continue;
        for (int a = 0; a < 3; ++a) ax[a] /= len;
        const float q[3] = {p[0] - e.c[0], p[1] - e.c[1], p[2] - e.c[2]};
        const float along = dot3(q, ax);
        if (along < 0.0f || along > len) continue;
        float r[3] = {q[0] - along * ax[0], q[1] - along * ax[1], q[2] - along * ax[2]};
        const float l = sqrtf(dot3(r, r));
        if (!(l > 0.0f)) continue;
        for (int a = 0; a < 3; ++a) r[a] /= l;
        const float cosPhi = dot3(e.n1, e.n2);
        if (dot3(r, e.n1) >= cosPhi - 1e-4f && dot3(r, e.n2) >= cosPhi - 1e-4f) best = fminf(best, l - e.radius);
    }
    return best < 1e29f ? best : hard;
}

RNDE_HD inline float blendField(const Blend& bl, const float p[3]) {
    float a = bl.a.at(p), b = bl.b.at(p);
    if (a < 1e29f) a = roundedDistance(bl.roundA, bl, p, a);
    if (b < 1e29f) b = roundedDistance(bl.roundB, bl, p, b);
    if (!(a < 1e29f) || !(b < 1e29f)) return 1e30f;
    const float h = fmaxf(bl.k - fabsf(a - b), 0.0f) / bl.k;
    return fminf(a, b) - h * h * bl.k * 0.25f;
}

// A hit at tHard on one of the pair: true where the ray meets the filled crease before it (tOut, nOut outward). Walked
// back from the hit over twice the width in steps of a twelfth of it, then narrowed down; a ray starting inside the
// fill (one leaving the fillet itself) looks for it only once it is out.
RNDE_HD RNDE_NOINLINE inline bool blendHit(const Blend& bl, const float o[3], const float d[3], float tHard, float& tOut, float nOut[3]) {
    if (!(bl.k > 0.0f)) return false;
    const float p[3] = {o[0] + tHard * d[0], o[1] + tHard * d[1], o[2] + tHard * d[2]};
    float a = bl.a.at(p), b = bl.b.at(p);
    if (a < 1e29f) a = roundedDistance(bl.roundA, bl, p, a);
    if (b < 1e29f) b = roundedDistance(bl.roundB, bl, p, b);
    // In the crease: the other within the width, enough that the fill stands off the surface (a grid's distances are
    // exact only so far, and only the bake's region has them: elsewhere the hard hit stands).
    if (!(a < 1e29f) || !(b < 1e29f)) return false;
    const float close = fmaxf(bl.k - fabsf(a - b), 0.0f) / bl.k;
    if (!(close > 0.1f)) return false;
    const float dl = sqrtf(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]);
    if (!(dl > 0.0f)) return false;
    const float start = fmaxf(tHard - 2.0f * bl.k / dl, 1e-6f * tHard);
    const int steps = 24;
    const float step = (tHard - start) / float(steps);
    if (!(step > 0.0f)) return false;
    bool out = false;
    float before = start;
    for (int i = 0; i <= steps; ++i) {
        const float t = start + step * float(i);
        const float q[3] = {o[0] + t * d[0], o[1] + t * d[1], o[2] + t * d[2]};
        const float f = blendField(bl, q);
        if (f > 0.0f) {
            out = true;
            before = t;
            continue;
        }
        if (!out) continue;
        float lo = before, hi = t;
        for (int k = 0; k < 20; ++k) {
            const float mid = 0.5f * (lo + hi);
            const float m[3] = {o[0] + mid * d[0], o[1] + mid * d[1], o[2] + mid * d[2]};
            if (blendField(bl, m) > 0.0f) lo = mid;
            else hi = mid;
        }
        if (!(hi < tHard - 1e-3f * bl.k / dl)) return false;  // the hard hit itself: nothing in front of it
        tOut = hi;
        const float at[3] = {o[0] + hi * d[0], o[1] + hi * d[1], o[2] + hi * d[2]};
        const float e = 0.05f * bl.k;
        float g[3], len = 0.0f;
        for (int c = 0; c < 3; ++c) {
            float up[3] = {at[0], at[1], at[2]}, down[3] = {at[0], at[1], at[2]};
            up[c] += e;
            down[c] -= e;
            const float fu = blendField(bl, up), fd = blendField(bl, down);
            if (!(fu < 1e29f) || !(fd < 1e29f)) return false;  // at the bake's edge: no normal to be had
            g[c] = fu - fd;
            len += g[c] * g[c];
        }
        len = sqrtf(len);
        if (!(len > 0.0f)) return false;
        for (int c = 0; c < 3; ++c) nOut[c] = g[c] / len;
        return true;
    }
    return false;
}

// The filled crease's outward normal at p, a point on it (blendHit's hit): false where p is not on the fill (a hit left
// as it was, or at the bake's edge).
RNDE_HD RNDE_NOINLINE inline bool blendNormal(const Blend& bl, const float p[3], float nOut[3]) {
    if (!(bl.k > 0.0f)) return false;
    float a = bl.a.at(p), b = bl.b.at(p);
    if (a < 1e29f) a = roundedDistance(bl.roundA, bl, p, a);
    if (b < 1e29f) b = roundedDistance(bl.roundB, bl, p, b);
    if (!(a < 1e29f) || !(b < 1e29f) || !(fmaxf(bl.k - fabsf(a - b), 0.0f) / bl.k > 0.1f)) return false;
    if (!(fabsf(blendField(bl, p)) < 0.02f * bl.k)) return false;
    const float e = 0.05f * bl.k;
    float g[3], len = 0.0f;
    for (int c = 0; c < 3; ++c) {
        float up[3] = {p[0], p[1], p[2]}, down[3] = {p[0], p[1], p[2]};
        up[c] += e;
        down[c] -= e;
        const float fu = blendField(bl, up), fd = blendField(bl, down);
        if (!(fu < 1e29f) || !(fd < 1e29f)) return false;
        g[c] = fu - fd;
        len += g[c] * g[c];
    }
    len = sqrtf(len);
    if (!(len > 0.0f)) return false;
    for (int c = 0; c < 3; ++c) nOut[c] = g[c] / len;
    return true;
}

#if !defined(__CUDACC__)
// The scene's blends (Scene::blends) with their fields loaded: in world space, or, given toWorld (three rows of x, y,
// z, offset: the renderer's space to the world's), in the renderer's. first and second are left for the renderer to set
// from names (its own surface numbers).
struct BlendSet {
    std::vector<std::shared_ptr<sdfb::GridFile>> files;
    std::vector<Blend> blends;
    std::vector<std::pair<std::string, std::string>> names;
    std::string error;

    bool load(const std::vector<BlendLine>& lines, const float* toWorld = nullptr) {
        std::unordered_map<std::string, std::shared_ptr<sdfb::GridFile>> opened;
        auto field = [&](const std::string& path) -> std::shared_ptr<sdfb::GridFile> {
            auto found = opened.find(path);
            if (found != opened.end()) return found->second;
            auto g = std::make_shared<sdfb::GridFile>();
            if (!g->load(path)) {
                error = g->error;
                return nullptr;
            }
            if (toWorld) {
                // world to grid after the renderer's space to world: rows = G * T (3x4 affine maps of column points).
                float rows[12];
                for (int r = 0; r < 3; ++r) {
                    for (int c = 0; c < 3; ++c)
                        rows[r * 4 + c] = g->grid.toGrid[r * 4] * toWorld[c] + g->grid.toGrid[r * 4 + 1] * toWorld[4 + c] +
                                          g->grid.toGrid[r * 4 + 2] * toWorld[8 + c];
                    rows[r * 4 + 3] = g->grid.toGrid[r * 4] * toWorld[3] + g->grid.toGrid[r * 4 + 1] * toWorld[7] +
                                      g->grid.toGrid[r * 4 + 2] * toWorld[11] + g->grid.toGrid[r * 4 + 3];
                }
                std::memcpy(g->grid.toGrid, rows, sizeof(rows));
            }
            files.push_back(g);
            opened[path] = g;
            return g;
        };
        for (const BlendLine& line : lines) {
            auto a = field(line.fieldFirst), b = field(line.fieldSecond);
            if (!a || !b) return false;
            Blend bl;
            bl.a = a->grid;
            bl.b = b->grid;
            bl.k = line.width;  // the fields' distances are the world's, and so is the width they are measured against
            blends.push_back(bl);
            names.emplace_back(line.first, line.second);
        }
        return true;
    }
};
#endif

}  // namespace rnde

// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Rounded edges in XPU2 (rounding/round_core.h, the kit's round_edges.py; MoonRay Source Override "Rounded edges from
// Modo's materials", MOONRAY_MODO_ROUND_EDGES), as virtual fillets: a ray's hit on a rounding mesh near a sharp edge is
// the fillet there (a cylinder along the edge, a sphere at a corner), and a ray through the corner a convex fillet cuts
// away passes on. Both lanes: hits that pass are refused as they are found (the CPU lane's Embree filter, the GPU lane's
// any-hit program), the nearest kept one is moved onto its fillet (onFillet), and its shading takes the fillet's normal
// (shadeFillet).
#pragma once
#include "../../rounding/round_core.h"
#include "../../rounding/round_blend.h"

// Compile-time measurement only (2026-12-10, the compile-time refactor; never set in a build that ships): each removes
// a feature's code from the GPU program, to time what it costs OptiX's compile. XPU2_MEASURE_NO_ROUNDS: rounded edges
// altogether; XPU2_MEASURE_NO_BLENDS: where rounding meshes meet; XPU2_MEASURE_NO_POCKET: rays from under a rim.

namespace xpu2 { namespace interactive { namespace roundedge {

// The tables: each mesh's grid among grids (-1: its edges do not round), and the grids' edges, corners, cells and lists.
struct Tables {
    const rnde::Grid* grids;
    const int* meshGrid;
    const rnde::Edge* edges;
    const rnde::Corner* corners;
    const unsigned* cells;
    const unsigned* list;
    unsigned meshCount;
    unsigned gridCount;
    // Where two rounding meshes meet (rounding/round_blend.h): first and second are mesh numbers (geom).
    const rnde::Blend* blends;
    unsigned blendCount;
};

X2_HD inline const rnde::Grid* gridOf(const Tables& t, unsigned geom) {
#ifdef XPU2_MEASURE_NO_ROUNDS
    return nullptr;
#endif
    if (!t.grids || geom >= t.meshCount) return nullptr;
    const int g = t.meshGrid[geom];
    return g < 0 ? nullptr : &t.grids[g];
}

// The rounded surface against a ray that met a rounding mesh at tHard: rnde::VirtualNone, VirtualHit (tOut, nOut) or
// VirtualPass.
X2_HD inline int fillet(const Tables& t, unsigned geom, const float o[3], const float d[3], float tHard, float& tOut, float nOut[3]) {
    const rnde::Grid* g = gridOf(t, geom);
    if (!g) return rnde::VirtualNone;
    return rnde::virtualHit(*g, t.edges, t.corners, t.cells, t.list, o, d, tHard, tOut, nOut);
}

// A hit moved to tv along its ray, onto a surface of outward normal there (onFillet, onPocket).
template <class Hit, class Ray>
X2_HD inline void moveOnto(const Ray& ray, Hit& h, float tv, const float normal[3]) {
    const float d[3] = {ray.direction.x, ray.direction.y, ray.direction.z};
    const float shift = tv - h.t;
    h.t = tv;
    h.point.x += shift * d[0], h.point.y += shift * d[1], h.point.z += shift * d[2];
    // The next rays leave from the fillet's side the ray came from, as from the face's (its offset kept).
    const float side = (normal[0] * d[0] + normal[1] * d[1] + normal[2] * d[2]) < 0.0f ? 1.0f : -1.0f;
    float off = 0.0f;
    {
        const float dx = h.origin.x - h.point.x + shift * d[0], dy = h.origin.y - h.point.y + shift * d[1], dz = h.origin.z - h.point.z + shift * d[2];
        off = sqrtf(dx * dx + dy * dy + dz * dz);
    }
    h.normal.x = side * normal[0], h.normal.y = side * normal[1], h.normal.z = side * normal[2];
    h.origin.x = h.point.x + off * h.normal.x, h.origin.y = h.point.y + off * h.normal.y, h.origin.z = h.point.z + off * h.normal.z;
    h.below.x = h.point.x - off * h.normal.x, h.below.y = h.point.y - off * h.normal.y, h.below.z = h.point.z - off * h.normal.z;
}

// A hit moved onto its fillet: its distance and point (resume::Hit's t and point; its origin and below, where the next
// rays start, off the fillet by the offset the hard hit had). The fillet's outward normal into normal, true where moved.
template <class Hit, class Ray>
X2_HD inline bool onFillet(const Tables& t, const Ray& ray, Hit& h, float normal[3]) {
    const float o[3] = {ray.origin.x, ray.origin.y, ray.origin.z}, d[3] = {ray.direction.x, ray.direction.y, ray.direction.z};
    float tv;
    if (fillet(t, h.geom, o, d, h.t, tv, normal) != rnde::VirtualHit) {
#if defined(XPU2_MEASURE_NO_ROUNDS) || defined(XPU2_MEASURE_NO_BLENDS)
        return false;
#endif
        // Else the filled crease where it meets another rounding mesh, in front of the hit.
        bool met = false;
        for (unsigned b = 0; b < t.blendCount && !met; ++b)
            if ((t.blends[b].first == int(h.geom) || t.blends[b].second == int(h.geom)))
                met = rnde::blendHit(t.blends[b], o, d, h.t, tv, normal);
        if (!met) return false;
    }
    moveOnto(ray, h, tv, normal);
    return true;
}

// A ray from a corner a convex fillet cuts away (the floor under a rounded bottom edge): where it enters the rounded
// mesh before until, or a negative distance (rnde::pocketHit over every grid).
X2_HD inline float pocketDistance(const Tables& t, const float o[3], const float d[3], float until) {
#if defined(XPU2_MEASURE_NO_ROUNDS) || defined(XPU2_MEASURE_NO_POCKET)
    return -1.0f;
#endif
    if (!t.grids) return -1.0f;
    const float near0 = 1e-5f * (1.0f + fabsf(o[0]) + fabsf(o[1]) + fabsf(o[2]));
    float best = -1.0f;
    for (unsigned g = 0; g < t.gridCount; ++g) {
        if (!rnde::nearRounding(t.grids[g], t.cells, o)) continue;
        const float tp = rnde::pocketHit(t.grids[g], t.edges, t.corners, t.cells, t.list, o, d, near0, until);
        if (tp > 0.0f && (best < 0.0f || tp < best)) best = tp;
    }
    return best;
}

// under, the rounding mesh's own face behind the fillet (a trace that keeps the cut-away corners), moved to the fillet at
// tp where the ray enters it: its surface the mesh's, at the fillet's place and normal. false where under is not a
// rounding mesh's.
template <class Hit, class Ray>
X2_HD inline bool onPocket(const Tables& t, const Ray& ray, Hit& under, float tp) {
    const rnde::Grid* g = gridOf(t, under.geom);
    if (!g) return false;
    const float d[3] = {ray.direction.x, ray.direction.y, ray.direction.z};
    const float p[3] = {ray.origin.x + tp * d[0], ray.origin.y + tp * d[1], ray.origin.z + tp * d[2]};
    float normal[3];
    if (!rnde::filletNormal(*g, t.edges, t.corners, t.cells, t.list, p, normal)) normal[0] = -d[0], normal[1] = -d[1], normal[2] = -d[2];
    moveOnto(ray, under, tp, normal);
    return true;
}

// A shadow ray that starts in a corner a convex fillet cuts away (the floor under a rounded bottom edge, which the
// camera sees through it) and meets the fillet before distance: inside the hard mesh already, so its faces say nothing.
X2_HD inline bool pocketBlocks(const Tables& t, const float o[3], const float d[3], float distance) {
#if defined(XPU2_MEASURE_NO_ROUNDS) || defined(XPU2_MEASURE_NO_POCKET)
    return false;
#endif
    if (!t.grids) return false;
    const float near0 = 1e-5f * (1.0f + fabsf(o[0]) + fabsf(o[1]) + fabsf(o[2]));
    for (unsigned g = 0; g < t.gridCount; ++g)
        if (rnde::nearRounding(t.grids[g], t.cells, o) && rnde::pocketBlocks(t.grids[g], t.edges, t.corners, t.cells, t.list, o, d, near0, distance)) return true;
    return false;
}

// A hit's shading on a fillet: the state's normals the fillet's (st.P on it: onFillet moved the hit), on the side the
// ray is on, as the state has it.
template <class State>
X2_HD inline void shadeFillet(const Tables& t, unsigned geom, const float rayDir[3], State& st) {
    const rnde::Grid* g = gridOf(t, geom);
    const float p[3] = {st.P.x, st.P.y, st.P.z};
    float n[3];
    int edge = -1;
    bool found = g && rnde::filletNormal(*g, t.edges, t.corners, t.cells, t.list, p, n, &edge);
#if !defined(XPU2_MEASURE_NO_ROUNDS) && !defined(XPU2_MEASURE_NO_BLENDS)
    for (unsigned b = 0; b < t.blendCount && !found; ++b)
        if (t.blends[b].first == int(geom) || t.blends[b].second == int(geom)) found = rnde::blendNormal(t.blends[b], p, n);
#endif
    if (!found) return;
    const bool entering = n[0] * rayDir[0] + n[1] * rayDir[1] + n[2] * rayDir[2] < 0.0f;
    const float s = entering ? 1.0f : -1.0f;
    st.entering = entering;
    // A smoothed face's shading normal at the hit (its geometric and shading normals as the triangle gave them, before
    // they are the fillet's): its smoothing carried across the fillet (rnde::smoothedFillet), so it meets each face's
    // shading normal at its tangent line.
    float shading[3] = {s * n[0], s * n[1], s * n[2]};
    if (edge >= 0) {
        float ng[3] = {st.Ng.x, st.Ng.y, st.Ng.z}, ns[3] = {st.N.x, st.N.y, st.N.z};
        if (ns[0] * ng[0] + ns[1] * ng[1] + ns[2] * ng[2] < 0.0f) ns[0] = -ns[0], ns[1] = -ns[1], ns[2] = -ns[2];
        float dev[3] = {ns[0] - ng[0], ns[1] - ng[1], ns[2] - ng[2]};
        if (ng[0] * shading[0] + ng[1] * shading[1] + ng[2] * shading[2] < 0.0f) dev[0] = -dev[0], dev[1] = -dev[1], dev[2] = -dev[2];
        rnde::smoothedFillet(t.edges[edge], n, s, ng, dev, shading);
    }
    st.Ng.x = s * n[0], st.Ng.y = s * n[1], st.Ng.z = s * n[2];
    st.N.x = shading[0], st.N.y = shading[1], st.N.z = shading[2];
}

}}}  // namespace xpu2::interactive::roundedge

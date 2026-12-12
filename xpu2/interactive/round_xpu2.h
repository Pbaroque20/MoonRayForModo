// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Rounded edges in XPU2 (rounding/round_core.h, the kit's round_edges.py; MoonRay Source Override "Rounded edges",
// MOONRAY_MODO_ROUND_EDGES), as shading (the user's choice, 2026-12-12: perceptual, cheap, for textures and n-gons): a
// ray's hit on a rounding mesh stays where it is; near a sharp edge its normals turn as across the edge's fillet (a
// corner's ball), the turn added to the shading normal it has (its smoothing, its bump). The rays leaving it on the
// turned side start clear of the hard corner (liftHit, the hit's side normal and origin), which would else shadow the
// face turned from a light past its edge. Nothing is cut away: no filter, no any-hit, no pocket, in either lane.
#pragma once
#include "../../rounding/round_core.h"
#include "../../rounding/round_blend.h"  // its tables still travel with the scene (cpu_scene.h, async_gpu.h): unused

// Compile-time measurement only (2026-12-10, the compile-time refactor; never set in a build that ships): each removes
// a feature's code from the GPU program, to time what it costs OptiX's compile. XPU2_MEASURE_NO_ROUNDS: rounded edges
// altogether.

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
};

X2_HD inline const rnde::Grid* gridOf(const Tables& t, unsigned geom) {
#ifdef XPU2_MEASURE_NO_ROUNDS
    return nullptr;
#endif
    if (!t.grids || geom >= t.meshCount) return nullptr;
    const int g = t.meshGrid[geom];
    return g < 0 ? nullptr : &t.grids[g];
}

// A hit near a sharp edge of a rounding mesh: where the rays leaving it start (resume::Hit's normal, origin and below).
// Its side normal (towards the ray) turned as its shading will be (shadeTurn reads it back), so that a ray towards a
// light past the edge leaves from the turned side; the start on that side out along it to the plane through the edge
// (rnde::liftPast), clear of the hard corner, and the hit's own offset off the surface (float) beyond; the start under
// the surface (below, for rays into it) as it was. true where turned. The bend is worked out here once a hit, in one
// place of the GPU program (the user, 2026-12-12: OptiX compiles each copy again).
template <class Hit, class Ray>
X2_HD inline bool liftHit(const Tables& t, const Ray& ray, Hit& h) {
    // Highlights Only: the hit as it is (the face's side and starts); shadeTurn turns its reflections' normal alone.
    const rnde::Grid* grid = gridOf(t, h.geom);
    if (!grid || (grid->flags & rnde::GridHighlightsOnly)) return false;
    const float p[3] = {h.point.x, h.point.y, h.point.z}, g[3] = {h.normal.x, h.normal.y, h.normal.z};
    float turn[3], lift = 0.0f;
    if (!rnde::bend(*grid, t.edges, t.corners, t.cells, t.list, p, g, turn, lift)) return false;
    const float wo[3] = {-ray.direction.x, -ray.direction.y, -ray.direction.z};
    float n[3] = {g[0], g[1], g[2]};
    rnde::turned(n, turn, wo);
    const float dx = h.origin.x - h.point.x, dy = h.origin.y - h.point.y, dz = h.origin.z - h.point.z;
    const float out = lift + sqrtf(dx * dx + dy * dy + dz * dz);
    h.normal.x = n[0], h.normal.y = n[1], h.normal.z = n[2];
    h.origin.x = h.point.x + out * n[0], h.origin.y = h.point.y + out * n[1], h.origin.z = h.point.z + out * n[2];
    return true;
}

// A hit's shading near a sharp edge of a rounding mesh: its geometric normal (which picks a ray's side and culls) the
// side normal liftHit turned (Hit::normal), and its shading normal (its smoothing kept) turned by as much; which side it
// was met from (st.entering) as the hard face has it. The turn is liftHit's, read back from the hit: the bend is worked
// out once a hit, in one place of the GPU program (the user, 2026-12-12: OptiX compiles each copy again).
// Highlights Only (rnde::GridHighlightsOnly, which liftHit leaves alone): the turn worked out here, once, and given to
// the shading normal alone, which the reflections are lit by; the geometric normal, the hit's ray starts and the
// diffuse (State::modoRoundDelta, shade_dwabase.h) keep the face's own.
template <class Hit, class State>
X2_HD inline void shadeTurn(const Tables& t, const Hit& h, State& st) {
    const rnde::Grid* grid = gridOf(t, h.geom);
    if (!grid) return;
    // A hit without its normal (a sliver resume::geometryHit could not orient): as it is.
    if (!(h.normal.x * h.normal.x + h.normal.y * h.normal.y + h.normal.z * h.normal.z > 0.5f)) return;
    float ns[3] = {st.N.x, st.N.y, st.N.z};
    if (ns[0] * st.Ng.x + ns[1] * st.Ng.y + ns[2] * st.Ng.z < 0.0f) ns[0] = -ns[0], ns[1] = -ns[1], ns[2] = -ns[2];
    float turn[3];
    const bool highlights = (grid->flags & rnde::GridHighlightsOnly) != 0;
    if (highlights) {
        // st.Ng faces the ray here (hitState): the turn for that side.
        const float p[3] = {st.P.x, st.P.y, st.P.z}, g[3] = {st.Ng.x, st.Ng.y, st.Ng.z};
        float lift = 0.0f;
        if (!rnde::bend(*grid, t.edges, t.corners, t.cells, t.list, p, g, turn, lift)) return;
    } else {
        // st.Ng faces the ray here (hitState), as Hit::normal does: what liftHit turned it by.
        turn[0] = h.normal.x - st.Ng.x, turn[1] = h.normal.y - st.Ng.y, turn[2] = h.normal.z - st.Ng.z;
    }
    if (turn[0] * turn[0] + turn[1] * turn[1] + turn[2] * turn[2] < 1e-10f) return;  // not near an edge: as it was
    float m[3] = {ns[0] + turn[0], ns[1] + turn[1], ns[2] + turn[2]};
    const float l = sqrtf(m[0] * m[0] + m[1] * m[1] + m[2] * m[2]);
    if (!(l > 0.0f)) return;
    st.N.x = m[0] / l, st.N.y = m[1] / l, st.N.z = m[2] / l;
    if (highlights) {
        st.modoRoundDelta.x = st.N.x - ns[0], st.modoRoundDelta.y = st.N.y - ns[1], st.modoRoundDelta.z = st.N.z - ns[2];
    } else {
        st.Ng.x = h.normal.x, st.Ng.y = h.normal.y, st.Ng.z = h.normal.z;
    }
}

}}}  // namespace xpu2::interactive::roundedge

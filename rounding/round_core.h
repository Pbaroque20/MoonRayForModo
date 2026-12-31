// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
//
// Rounded edges (an object's MoonRay tab: Rounded Edge Width), shared by MoonRay, XPU2 and MoonLightIPR, on the CPU and
// the GPU, as shading (the user's choice, 2026-12-12: perceptual, cheap, for textures and n-gons). As in Modo, the mesh
// is left as it is: near a sharp edge the normals turn as across a circular fillet between the two faces, half the
// faces' angle at the edge itself and none at the width's end, so the edge catches the light as a rounded one does;
// near a corner of three convex edges, as across a ball. The rays leaving such a hit on its turned side start clear of
// the hard corner (bend's lift).
//
// The kit (kit round_edges.py) finds each rounding mesh's sharp edges and writes them as text (Scene::read):
//
//   mesh <name> <lines>                                     a mesh, then its edges and corners
//   through                                                 its materials let light through (MoonRay keeps its hits)
//   highlights                                              its rounded edges in its highlights only (GridHighlightsOnly)
//   e ax ay az bx by bz n1x n1y n1z n2x n2y n2z width cx cy cz radius convex
//                                                           an edge's ends, its faces' outward normals, its width, its
//                                                           fillet's axis point beside a, radius and whether convex
//   m max may maz mbx mby mbz                               the last edge's end planes, where it meets another of an
//                                                           outline at a slant (mitred), else square
//   k vx vy vz cx cy cz radius n1(3) n2(3) n3(3) width       a corner where three convex rounding edges meet: its point,
//                                                           its sphere's centre and radius, its three faces' normals
//
// in world space. Each engine reads the text, places it in its own space and builds a Grid per mesh: the edges each
// cell of a uniform grid over the mesh is within the width of. At a hit, bend() takes the edges of its cell and turns
// the normal, once a hit (not inlined: one copy in a GPU program).
#pragma once

#if defined(__CUDACC__)
#define RNDE_HD __host__ __device__
// bend (and round_blend.h's walks): compiled once, not copied into every place that may call them (a GPU compiler
// inlines device functions; XPU2's main module took 33 minutes with the old walks inlined).
#define RNDE_NOINLINE __noinline__
#else
#define RNDE_HD
#define RNDE_NOINLINE
#include <algorithm>
#include <charconv>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <sstream>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>
#endif

namespace rnde {

struct Edge {
    float a[3], b[3];    // its ends
    float n1[3], n2[3];  // its faces' outward normals
    float width;         // how far from the edge the rounding reaches along each face
    float c[3];          // its fillet's axis, beside a (below a convex edge's faces, above a concave one's)
    float radius;        // its fillet's radius: width / tan(half the faces' angle)
    float convex;        // 1 convex (the fillet cuts the corner away), 0 concave (it fills the corner in)
    // Where its rounding ends at each end: the plane through a (and b) with these normals, pointing into the edge. Square
    // to the edge where it ends alone; where it meets the next edge of a curved outline (the kit's "m" line), the plane
    // halfway between the two, so that their fillets meet there without a gap or an overlap (the user's nGon scene,
    // 2026-12-12: tight rounded corners of short edges, the rounding wider than they are, streaked and notched).
    float ma[3], mb[3];
};

// Whether p is between the edge's end planes (Edge::ma, mb).
RNDE_HD inline bool withinEnds(const Edge& e, const float p[3]) {
    const float pa[3] = {p[0] - e.a[0], p[1] - e.a[1], p[2] - e.a[2]}, pb[3] = {p[0] - e.b[0], p[1] - e.b[1], p[2] - e.b[2]};
    return pa[0] * e.ma[0] + pa[1] * e.ma[1] + pa[2] * e.ma[2] >= 0.0f && pb[0] * e.mb[0] + pb[1] * e.mb[1] + pb[2] * e.mb[2] >= 0.0f;
}

// A corner where three convex rounding edges meet: rounded as a sphere tangent to its three faces (where the edges'
// cylinders alone left a ridged corner), over the cone its faces' normals span about the sphere's centre.
struct Corner {
    float v[3], c[3];    // the mesh's corner, and its sphere's centre
    float radius, width;
    float n[9];          // its three faces' outward normals
};
constexpr unsigned CornerBit = 0x80000000u;  // a cell list's entry that is a corner (its index below the bit)

// A mesh's edges by place: cells of `cell` along each axis from `lo`, each listing the edges within the width of it.
struct Grid {
    float lo[3] = {0, 0, 0};
    float cell = 1.0f;
    unsigned n[3] = {0, 0, 0};
    unsigned firstCell = 0;  // its cells' entries in the scene's cell table: n[0]*n[1]*n[2] of (start, count)
    unsigned edgeCount = 0;
    unsigned flags = 0;      // GridHighlightsOnly
};

// A mesh whose rounded edges show in its highlights only (the kit's 'highlights' line, the object's MoonRay tab: the
// user, 2026-12-12): the turn goes to the reflections (specular, coat), and the diffuse keeps the face's own normal, so
// the edges catch the light as fillets do and never darken.
constexpr unsigned GridHighlightsOnly = 1u;

RNDE_HD inline float dot3(const float a[3], const float b[3]) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }


// Whether q (from a corner's centre) is in the cone of its faces' normals: q = b1 n1 + b2 n2 + b3 n3 with b >= 0.
RNDE_HD inline bool inCone(const Corner& k, const float q[3]) {
    const float* a = k.n;
    const float* b = k.n + 3;
    const float* c = k.n + 6;
    const float det = a[0] * (b[1] * c[2] - b[2] * c[1]) - b[0] * (a[1] * c[2] - a[2] * c[1]) + c[0] * (a[1] * b[2] - a[2] * b[1]);
    if (!(fabsf(det) > 1e-8f)) return false;
    // Cramer's rule, each coordinate the determinant with q in its column.
    const float b1 = (q[0] * (b[1] * c[2] - b[2] * c[1]) - b[0] * (q[1] * c[2] - q[2] * c[1]) + c[0] * (q[1] * b[2] - q[2] * b[1])) / det;
    const float b2 = (a[0] * (q[1] * c[2] - q[2] * c[1]) - q[0] * (a[1] * c[2] - a[2] * c[1]) + c[0] * (a[1] * q[2] - a[2] * q[1])) / det;
    const float b3 = (a[0] * (b[1] * q[2] - b[2] * q[1]) - b[0] * (a[1] * q[2] - a[2] * q[1]) + q[0] * (a[1] * b[2] - a[2] * b[1])) / det;
    const float slack = -1e-4f * (fabsf(b1) + fabsf(b2) + fabsf(b3));
    return b1 >= slack && b2 >= slack && b3 >= slack;
}

// Whether p is in a corner's reach: in its cone, closest its point.
RNDE_HD inline bool inCornerZone(const Corner& k, const float p[3]) {
    const float pv[3] = {p[0] - k.v[0], p[1] - k.v[1], p[2] - k.v[2]};
    if (dot3(pv, pv) > 4.0f * (k.radius + k.width) * (k.radius + k.width)) return false;
    const float q[3] = {p[0] - k.c[0], p[1] - k.c[1], p[2] - k.c[2]};
    return inCone(k, q);
}

// ---- Rounded edges as shading (the user's choice, 2026-12-12: "perceptual correctness ... cheap techniques ... as long
// as it works for textures and ngons"). A hit stays on the mesh as it is; near a sharp edge its shading normal turns as
// across a circular fillet tangent to both faces at the width, by the edge's fillet (Edge::c, radius, convex: the
// normal from the fillet's axis to the point, convex; from the point to the axis, concave), and near a corner of three
// convex edges as across its ball (Corner::c). Where edges are closer than the width (features smaller than the
// rounding), their turns add up: the normal is never more than slightly off, and nothing is cut away, so no hole, shard
// or seam can show. The silhouette stays the mesh's. Rays leaving such a hit on its turned side start clear of the hard
// corner (bend's lift): the face turned from a light past its edge would else be shadowed by its own corner (a dark
// band along every edge). UVs and every texture are the hit's own; n-gons are only their edges (the kit's, from the
// polygons), not their triangles.

// How far a ray leaving p on the side of nb (the turned normal) starts out along nb, clear of the convex wedge whose edge
// runs through apex (the point of its line nearest p) or the corner at apex: every point of a convex wedge or corner is
// at or behind the plane through its apex square to a normal between its faces' (nb is one), so a ray that leaves that
// plane on nb's side never enters it. p, on a face, is behind the plane by -dot(p - apex, nb): about a fifth of the
// width at most on a square edge, two fifths at a cube's corner, the width on a knife edge; never below the face across
// the edge (a box's bottom edge on a floor starts its rays above the floor). A concave edge's p is in front of its
// plane already. A ray from the plane on nb's side moves off it, so none grazes the wedge; the renderer's own offset off
// a surface keeps it there in float (no margin here: along a normal turned down, one dipped below such a floor).
RNDE_HD inline float liftPast(const float p[3], const float apex[3], const float nb[3]) {
    const float d[3] = {p[0] - apex[0], p[1] - apex[1], p[2] - apex[2]};
    return -dot3(d, nb);
}

// One edge's turn at p, on the edge's face along ng (as the hit has it: towards the ray, or as wound): its fillet's
// normal there less the face's, for ng's side, added to turn. false where p is not on that face within the width of the
// edge (between its end planes, on the face's side of the edge: not across a slot from it, not on another face).
RNDE_HD inline bool edgeBend(const Edge& e, const float p[3], const float ng[3], float turn[3]) {
    float ax[3] = {e.b[0] - e.a[0], e.b[1] - e.a[1], e.b[2] - e.a[2]};
    const float len = sqrtf(dot3(ax, ax));
    if (!(len > 0.0f)) return false;
    for (int k = 0; k < 3; ++k) ax[k] /= len;
    if (!withinEnds(e, p)) return false;
    // Its face along ng, either way (a hit met from inside has ng the face's normal turned back): the turn for ng's side.
    const float d1 = dot3(e.n1, ng), d2 = dot3(e.n2, ng);
    const bool first = fabsf(d1) >= fabsf(d2);
    const float* nThis = first ? e.n1 : e.n2;
    const float along = first ? d1 : d2;
    if (fabsf(along) < 0.5f) return false;  // neither of its faces
    const float side = along > 0.0f ? 1.0f : -1.0f;
    const float pa[3] = {p[0] - e.a[0], p[1] - e.a[1], p[2] - e.a[2]};
    if (fabsf(dot3(pa, nThis)) > 0.02f * e.width + 1e-6f) return false;  // off the face's plane: another face
    const float s = dot3(pa, ax);
    const float u[3] = {pa[0] - s * ax[0], pa[1] - s * ax[1], pa[2] - s * ax[2]};
    if (!(dot3(u, u) < e.width * e.width)) return false;
    // Into the face from the edge: towards the fillet's axis, which is in from both faces.
    const float ca[3] = {e.c[0] - e.a[0], e.c[1] - e.a[1], e.c[2] - e.a[2]};
    const float cs = dot3(ca, ax), ch = dot3(ca, nThis);
    const float into[3] = {ca[0] - cs * ax[0] - ch * nThis[0], ca[1] - cs * ax[1] - ch * nThis[1], ca[2] - cs * ax[2] - ch * nThis[2]};
    if (dot3(u, into) < 0.0f) return false;  // across the edge from this face (the far side of a slot)
    const float q[3] = {p[0] - e.c[0], p[1] - e.c[1], p[2] - e.c[2]};
    const float lengthwise = dot3(q, ax);
    const float r[3] = {q[0] - lengthwise * ax[0], q[1] - lengthwise * ax[1], q[2] - lengthwise * ax[2]};
    const float l = sqrtf(dot3(r, r));
    if (!(l > 0.0f)) return false;
    const float sgn = e.convex > 0.5f ? 1.0f : -1.0f;
    for (int k = 0; k < 3; ++k) turn[k] += side * (sgn * r[k] / l - nThis[k]);
    return true;
}

// A corner's turn at p, on its face along ng (either way, as edgeBend), within its cone: its ball's normal there less the
// face's, for ng's side.
RNDE_HD inline bool cornerBend(const Corner& k, const float p[3], const float ng[3], float turn[3]) {
    if (!inCornerZone(k, p)) return false;
    int f = 0;
    for (int i = 1; i < 3; ++i)
        if (fabsf(dot3(k.n + 3 * i, ng)) > fabsf(dot3(k.n + 3 * f, ng))) f = i;
    const float* nThis = k.n + 3 * f;
    const float along = dot3(nThis, ng);
    if (fabsf(along) < 0.5f) return false;
    const float side = along > 0.0f ? 1.0f : -1.0f;
    const float pv[3] = {p[0] - k.v[0], p[1] - k.v[1], p[2] - k.v[2]};
    if (fabsf(dot3(pv, nThis)) > 0.02f * k.width + 1e-6f) return false;
    const float q[3] = {p[0] - k.c[0], p[1] - k.c[1], p[2] - k.c[2]};
    const float l = sqrtf(dot3(q, q));
    if (!(l > 0.0f)) return false;
    for (int i = 0; i < 3; ++i) turn[i] += side * (q[i] / l - nThis[i]);
    return true;
}

// The turn at a hit p of a rounding mesh whose geometric normal there is ng (as the hit has it: towards the ray, or as
// wound): added to its shading normal on ng's side (and normalized), the rounded shading. A corner's ball where p is in
// its cone, else the sum of the edges' turns. false where none turns it. lift: how far out along the turned geometric
// normal (ng plus turn, normalized) rays leaving on its side start (liftPast; 0 where none need to). Not inlined: one
// copy in a GPU program however many places call it (OptiX compiles each inlined copy again; the user, 2026-12-12: the
// GPU's compile time).
RNDE_HD RNDE_NOINLINE inline bool bend(const Grid& g, const Edge* edges, const Corner* corners, const unsigned* cells, const unsigned* list,
                         const float p[3], const float ng[3], float turn[3], float& lift) {
    turn[0] = turn[1] = turn[2] = 0.0f;
    lift = 0.0f;
    if (!g.edgeCount) return false;
    int c[3];
    for (int k = 0; k < 3; ++k) {
        const float f = (p[k] - g.lo[k]) / g.cell;
        if (!(f >= 0.0f) || f >= float(g.n[k])) return false;
        c[k] = int(f);
    }
    const unsigned index = g.firstCell + (unsigned(c[2]) * g.n[1] + unsigned(c[1])) * g.n[0] + unsigned(c[0]);
    const unsigned start = cells[index * 2], count = cells[index * 2 + 1];
    for (unsigned i = 0; i < count; ++i) {
        const unsigned entry = list[start + i];
        if ((entry & CornerBit) && cornerBend(corners[entry & ~CornerBit], p, ng, turn)) {
            const Corner& k = corners[entry & ~CornerBit];
            float nb[3] = {ng[0] + turn[0], ng[1] + turn[1], ng[2] + turn[2]};
            const float l = sqrtf(dot3(nb, nb));
            if (l > 0.0f) {
                for (int i = 0; i < 3; ++i) nb[i] /= l;
                lift = fmaxf(0.0f, liftPast(p, k.v, nb));
            }
            return true;
        }
    }
    // Each edge's turn on its own, then summed. Two edges of an outline that meet at a point (mitred: their end planes
    // are one) both take a point on that plane: the one p is deeper in keeps it (a point exactly between two edges of a
    // 48-sided cap was turned twice, 61 degrees where 35 was right).
    constexpr int Most = 16;
    unsigned met[Most];
    float turns[Most][3];
    int n = 0;
    for (unsigned i = 0; i < count && n < Most; ++i) {
        const unsigned entry = list[start + i];
        if (entry & CornerBit) continue;
        float one[3] = {0.0f, 0.0f, 0.0f};
        if (!edgeBend(edges[entry], p, ng, one)) continue;
        met[n] = entry;
        turns[n][0] = one[0], turns[n][1] = one[1], turns[n][2] = one[2];
        ++n;
    }
    bool dropped[Most] = {};
    for (int i = 0; i < n; ++i)
        for (int j = i + 1; j < n; ++j) {
            if (dropped[i] || dropped[j]) continue;
            const Edge& a = edges[met[i]];
            const Edge& b = edges[met[j]];
            // Their shared point, and how deep p is past it into each (along each's end plane there).
            const float* ends[2][2] = {{a.a, a.ma}, {a.b, a.mb}};
            const float* others[2][2] = {{b.a, b.ma}, {b.b, b.mb}};
            for (auto& e : ends)
                for (auto& o : others) {
                    if (e[0][0] != o[0][0] || e[0][1] != o[0][1] || e[0][2] != o[0][2]) continue;
                    // One plane, faced from either side (Edge::ma, mb face into their edge): a mitre. Square ends at a
                    // corner both turn the point (their turns add up there, as the corner's).
                    if (dot3(e[1], o[1]) > -0.99f) continue;
                    const float d[3] = {p[0] - e[0][0], p[1] - e[0][1], p[2] - e[0][2]};
                    (dot3(d, e[1]) >= dot3(d, o[1]) ? dropped[j] : dropped[i]) = true;
                }
        }
    bool any = false;
    for (int i = 0; i < n; ++i)
        if (!dropped[i]) {
            for (int k = 0; k < 3; ++k) turn[k] += turns[i][k];
            any = true;
        }
    if (!any) return false;
    // Clear of every edge that turned it (each wedge's plane through the point of its line nearest p).
    float nb[3] = {ng[0] + turn[0], ng[1] + turn[1], ng[2] + turn[2]};
    const float l = sqrtf(dot3(nb, nb));
    if (!(l > 0.0f)) return true;
    for (int k = 0; k < 3; ++k) nb[k] /= l;
    for (int i = 0; i < n; ++i) {
        if (dropped[i]) continue;
        const Edge& e = edges[met[i]];
        float ax[3] = {e.b[0] - e.a[0], e.b[1] - e.a[1], e.b[2] - e.a[2]};
        const float len = sqrtf(dot3(ax, ax));
        if (!(len > 0.0f)) continue;
        const float s = ((p[0] - e.a[0]) * ax[0] + (p[1] - e.a[1]) * ax[1] + (p[2] - e.a[2]) * ax[2]) / (len * len);
        const float apex[3] = {e.a[0] + s * ax[0], e.a[1] + s * ax[1], e.a[2] + s * ax[2]};
        lift = fmaxf(lift, liftPast(p, apex, nb));
    }
    return true;
}

// n plus turn, normalized, and kept facing wo (towards where the ray came from) by a little: a turned normal never
// shows its back at a grazing view (the bend is turned back just enough).
RNDE_HD inline void turned(float n[3], const float turn[3], const float wo[3]) {
    float m[3] = {n[0] + turn[0], n[1] + turn[1], n[2] + turn[2]};
    float l = sqrtf(dot3(m, m));
    if (!(l > 0.0f)) return;
    for (int k = 0; k < 3; ++k) m[k] /= l;
    const float facing = dot3(m, wo);
    if (facing < 0.05f) {
        for (int k = 0; k < 3; ++k) m[k] += (0.05f - facing) * wo[k];
        l = sqrtf(dot3(m, m));
        if (!(l > 0.0f)) return;
        for (int k = 0; k < 3; ++k) m[k] /= l;
    }
    n[0] = m[0], n[1] = m[1], n[2] = m[2];
}

#if !defined(__CUDACC__)
// The kit's text read, and each mesh's grid built: edges, grids, the cell table and its edge lists, flat for a GPU.
// Where two rounding meshes meet (round_blend.h): their names, the width, and their fields' files.
struct BlendLine {
    std::string first, second, fieldFirst, fieldSecond;
    float width = 0.0f;
};

// The kit's text word by word: a scene's edges are millions of characters, and through a stream an engine's 9,382 took a second at each
// reading (the user's CAD scene, 2026-12-31).
struct Words {
    const char *at, *end;
    explicit Words(const std::string& text) : at(text.data()), end(text.data() + text.size()) {}
    bool operator()(std::string& word) {
        while (at < end && (*at == ' ' || *at == '\n' || *at == '\r' || *at == '\t')) ++at;
        const char* const from = at;
        while (at < end && !(*at == ' ' || *at == '\n' || *at == '\r' || *at == '\t')) ++at;
        word.assign(from, at);
        return from != at;
    }
    template <class T>
    bool operator()(T& number) {
        while (at < end && (*at == ' ' || *at == '\n' || *at == '\r' || *at == '\t')) ++at;
        if (at < end && *at == '+') ++at;
        const auto found = std::from_chars(at, end, number);
        if (found.ec != std::errc() || (found.ptr < end && !(*found.ptr == ' ' || *found.ptr == '\n' || *found.ptr == '\r' || *found.ptr == '\t'))) return false;
        at = found.ptr;
        return std::isfinite(double(number));
    }
};

struct Scene {
    std::vector<BlendLine> blends;
    std::vector<Edge> edges;
    std::vector<Corner> corners;
    std::vector<Grid> grids;
    std::unordered_map<std::string, unsigned> byName;  // mesh name -> its grid
    // The rounding meshes whose materials let light through (glass, transparency, subsurface: the kit's 'through' line):
    // a renderer that starts every ray of a hit from one point (MoonRay) keeps their hits on the surface, for the light
    // that goes in starts there. Their rounded side's rays are clear of the corner where each ray has its own start.
    std::unordered_set<std::string> through;
    // The rounding meshes whose rounded edges show in their highlights only (the kit's 'highlights' line): their grids'
    // GridHighlightsOnly.
    std::unordered_set<std::string> highlights;
    std::vector<unsigned> cells, list;
    std::string error;

    // rows (row major, 3x4, the 4th column the offset): world -> the engine's space, applied to points; the normals by
    // its 3x3 (no shear or uneven scale expected), the widths by its mean scale.
    bool read(const std::string& text, const float* rows = nullptr) {
        Words in(text);
        std::string word, name;
        unsigned left = 0;
        std::vector<Edge> mine;
        std::vector<Corner> mineCorners;
        auto finish = [&]() {
            if (name.empty()) return;
            build(name, mine, mineCorners);
            mine.clear();
            mineCorners.clear();
            name.clear();
        };
        while (in(word)) {
            if (word == "mesh") {
                finish();
                if (!in(name) || !in(left)) return fail("bad mesh line");
            } else if (word == "e") {
                if (name.empty() || !left) return fail("edge outside a mesh");
                Edge e;
                float v[18];
                for (float& f : v)
                    if (!in(f)) return fail("bad edge in " + name);
                float scale = 1.0f;
                if (rows) {
                    place(rows, v, e.a);
                    place(rows, v + 3, e.b);
                    turnBy(rows, v + 6, e.n1);
                    turnBy(rows, v + 9, e.n2);
                    place(rows, v + 13, e.c);
                    scale = std::cbrt(std::fabs(rows[0] * (rows[5] * rows[10] - rows[6] * rows[9]) - rows[1] * (rows[4] * rows[10] - rows[6] * rows[8]) +
                                                rows[2] * (rows[4] * rows[9] - rows[5] * rows[8])));
                } else {
                    for (int k = 0; k < 3; ++k) e.a[k] = v[k], e.b[k] = v[3 + k], e.n1[k] = v[6 + k], e.n2[k] = v[9 + k], e.c[k] = v[13 + k];
                }
                if (!(v[12] > 0.0f)) return fail("bad width in " + name);
                e.width = v[12] * scale;
                e.radius = v[16] * scale;
                e.convex = v[17] > 0.5f ? 1.0f : 0.0f;
                // Square ends (withinEnds) unless an "m" line follows.
                {
                    float ax[3] = {e.b[0] - e.a[0], e.b[1] - e.a[1], e.b[2] - e.a[2]};
                    const float l = std::sqrt(ax[0] * ax[0] + ax[1] * ax[1] + ax[2] * ax[2]);
                    for (int k = 0; k < 3; ++k) ax[k] = l > 0.0f ? ax[k] / l : 0.0f, e.ma[k] = ax[k], e.mb[k] = -ax[k];
                }
                mine.push_back(e);
                --left;
            } else if (word == "through") {
                if (name.empty()) return fail("'through' outside a mesh");
                through.insert(name);
            } else if (word == "highlights") {
                if (name.empty()) return fail("'highlights' outside a mesh");
                highlights.insert(name);
            } else if (word == "m") {
                // The last edge's end planes (Edge::ma, mb): their normals, in the kit's space (as the edge's normals).
                if (mine.empty()) return fail("end planes with no edge in " + name);
                float v[6];
                for (float& f : v)
                    if (!in(f)) return fail("bad end planes in " + name);
                Edge& e = mine.back();
                if (rows) turnBy(rows, v, e.ma), turnBy(rows, v + 3, e.mb);
                else for (int k = 0; k < 3; ++k) e.ma[k] = v[k], e.mb[k] = v[3 + k];
                for (float* m : {e.ma, e.mb}) {
                    const float l = std::sqrt(m[0] * m[0] + m[1] * m[1] + m[2] * m[2]);
                    if (!(l > 0.0f)) return fail("bad end planes in " + name);
                    for (int k = 0; k < 3; ++k) m[k] /= l;
                }
            } else if (word == "k") {
                if (name.empty() || !left) return fail("corner outside a mesh");
                Corner k;
                float v[17];
                for (float& f : v)
                    if (!in(f)) return fail("bad corner in " + name);
                float scale = 1.0f;
                if (rows) {
                    place(rows, v, k.v);
                    place(rows, v + 3, k.c);
                    for (int i = 0; i < 3; ++i) turnBy(rows, v + 7 + 3 * i, k.n + 3 * i);
                    scale = std::cbrt(std::fabs(rows[0] * (rows[5] * rows[10] - rows[6] * rows[9]) - rows[1] * (rows[4] * rows[10] - rows[6] * rows[8]) +
                                                rows[2] * (rows[4] * rows[9] - rows[5] * rows[8])));
                } else {
                    for (int i = 0; i < 3; ++i) k.v[i] = v[i], k.c[i] = v[3 + i];
                    for (int i = 0; i < 9; ++i) k.n[i] = v[7 + i];
                }
                if (!(v[6] > 0.0f) || !(v[16] > 0.0f)) return fail("bad corner radius in " + name);
                k.radius = v[6] * scale;
                k.width = v[16] * scale;
                mineCorners.push_back(k);
                --left;
            } else if (word == "blend") {
                finish();
                BlendLine b;
                if (!in(b.first) || !in(b.second) || !in(b.width) || !in(b.fieldFirst) || !in(b.fieldSecond) || !(b.width > 0.0f)) return fail("bad blend line");
                for (std::string* path : {&b.fieldFirst, &b.fieldSecond})
                    for (size_t at; (at = path->find("%20")) != std::string::npos;) path->replace(at, 3, " ");
                blends.push_back(b);
            } else {
                return fail("unknown line '" + word + "'");
            }
        }
        finish();
        return true;
    }

private:
    bool fail(const std::string& why) {
        error = why;
        return false;
    }
    static void place(const float* r, const float* v, float* out) {
        for (int k = 0; k < 3; ++k) out[k] = r[k * 4] * v[0] + r[k * 4 + 1] * v[1] + r[k * 4 + 2] * v[2] + r[k * 4 + 3];
    }
    static void turnBy(const float* r, const float* v, float* out) {
        for (int k = 0; k < 3; ++k) out[k] = r[k * 4] * v[0] + r[k * 4 + 1] * v[1] + r[k * 4 + 2] * v[2];
        const float l = std::sqrt(out[0] * out[0] + out[1] * out[1] + out[2] * out[2]);
        if (l > 0.0f)
            for (int k = 0; k < 3; ++k) out[k] /= l;
    }
    void build(const std::string& name, const std::vector<Edge>& mine, const std::vector<Corner>& mineCorners) {
        Grid g;
        if (mine.empty()) return;
        float lo[3] = {1e30f, 1e30f, 1e30f}, hi[3] = {-1e30f, -1e30f, -1e30f}, widest = 0.0f;
        for (const Edge& e : mine) {
            for (int k = 0; k < 3; ++k) {
                lo[k] = std::fmin(lo[k], std::fmin(e.a[k], e.b[k]));
                hi[k] = std::fmax(hi[k], std::fmax(e.a[k], e.b[k]));
            }
            widest = std::fmax(widest, e.width);
        }
        for (int k = 0; k < 3; ++k) lo[k] -= widest, hi[k] += widest;
        // Cells of the width at least, no more than 128 along the longest side, nor 2M in all.
        const float longest = std::fmax(hi[0] - lo[0], std::fmax(hi[1] - lo[1], hi[2] - lo[2]));
        float cell = std::fmax(widest, longest / 128.0f);
        for (;;) {
            size_t total = 1;
            for (int k = 0; k < 3; ++k) total *= size_t(std::ceil((hi[k] - lo[k]) / cell)) + 1;
            if (total <= (size_t(1) << 21)) break;
            cell *= 1.25f;
        }
        for (int k = 0; k < 3; ++k) g.lo[k] = lo[k], g.n[k] = unsigned(std::ceil((hi[k] - lo[k]) / cell)) + 1;
        g.cell = cell;
        g.firstCell = unsigned(cells.size() / 2);
        g.edgeCount = unsigned(mine.size());
        const size_t count = size_t(g.n[0]) * g.n[1] * g.n[2];
        std::vector<std::vector<unsigned>> in(count);
        const unsigned first = unsigned(edges.size());
        for (unsigned i = 0; i < mine.size(); ++i) {
            const Edge& e = mine[i];
            int c0[3], c1[3];
            for (int k = 0; k < 3; ++k) {
                c0[k] = std::max(0, int(std::floor((std::fmin(e.a[k], e.b[k]) - e.width - g.lo[k]) / cell)));
                c1[k] = std::min(int(g.n[k]) - 1, int(std::floor((std::fmax(e.a[k], e.b[k]) + e.width - g.lo[k]) / cell)));
            }
            for (int z = c0[2]; z <= c1[2]; ++z)
                for (int y = c0[1]; y <= c1[1]; ++y)
                    for (int x = c0[0]; x <= c1[0]; ++x) in[(size_t(z) * g.n[1] + y) * g.n[0] + x].push_back(first + i);
        }
        edges.insert(edges.end(), mine.begin(), mine.end());
        // Corners, in the cells about their spheres' reach.
        for (const Corner& k : mineCorners) {
            const unsigned index = unsigned(corners.size()) | CornerBit;
            const float r = 2.0f * (k.radius + k.width);
            int c0[3], c1[3];
            for (int a = 0; a < 3; ++a) {
                c0[a] = std::max(0, int(std::floor((k.v[a] - r - g.lo[a]) / cell)));
                c1[a] = std::min(int(g.n[a]) - 1, int(std::floor((k.v[a] + r - g.lo[a]) / cell)));
            }
            for (int z = c0[2]; z <= c1[2]; ++z)
                for (int y = c0[1]; y <= c1[1]; ++y)
                    for (int x = c0[0]; x <= c1[0]; ++x) in[(size_t(z) * g.n[1] + y) * g.n[0] + x].push_back(index);
            corners.push_back(k);
        }
        for (const auto& here : in) {
            cells.push_back(unsigned(list.size()));
            cells.push_back(unsigned(here.size()));
            list.insert(list.end(), here.begin(), here.end());
        }
        if (highlights.count(name)) g.flags |= GridHighlightsOnly;
        byName[name] = unsigned(grids.size());
        grids.push_back(g);
    }
};
#endif

}  // namespace rnde

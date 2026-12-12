// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
//
// Rounded edges (Modo's materials: Rounded Edge Width, Rounded Edge Angle, Round Same Surface Only), shared by MoonRay,
// XPU2 and MoonLightIPR, on the CPU and the GPU. As in Modo, the mesh is left as it is: closest a sharp edge the shading
// normal turns as across a circular fillet between the two faces, half the faces' angle at the edge itself and none
// at the width's end, so the edge catches the light as a rounded one does.
//
// The kit (kit round_edges.py) finds each rounding mesh's sharp edges (faces meeting beyond the angle; with Same
// Surface Only, none between two materials) and writes them as text (Scene::read):
//
//   mesh <name> <lines>                                     a mesh, then its edges and corners
//   e ax ay az bx by bz n1x n1y n1z n2x n2y n2z width cx cy cz radius convex
//                                                           an edge's ends, its faces' outward normals, its width, its
//                                                           fillet's axis point beside a, radius and whether convex
//   k vx vy vz cx cy cz radius n1(3) n2(3) n3(3) width       a corner where three convex rounding edges meet: its point,
//                                                           its sphere's centre and radius, its three faces' normals
//
// in world space. Each engine reads the text, places it in its own space and builds a Grid per mesh: the edges each
// cell of a uniform grid over the mesh is within the width of. At a hit, apply() takes the edges of its cell and turns
// the normal.
#pragma once

#if defined(__CUDACC__)
#define RNDE_HD __host__ __device__
// The walks (pocketHit, blendHit): compiled once, not copied into every trace that may call them (a GPU compiler
// inlines device functions; XPU2's main module took 33 minutes with them inlined).
#define RNDE_NOINLINE __noinline__
#else
#define RNDE_HD
#define RNDE_NOINLINE
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <sstream>
#include <string>
#include <unordered_map>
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
};

RNDE_HD inline float dot3(const float a[3], const float b[3]) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }

// One edge's turn at p on the face whose normal is closest to ng: the normal the fillet has there, less ng, added to
// `turn`. false where p is not within the edge's width on a face of it.
RNDE_HD inline bool edgeTurn(const Edge& e, const float p[3], const float ng[3], float turn[3]) {
    const float d[3] = {e.b[0] - e.a[0], e.b[1] - e.a[1], e.b[2] - e.a[2]};
    const float len2 = dot3(d, d);
    if (!(len2 > 0.0f)) return false;
    const float ap[3] = {p[0] - e.a[0], p[1] - e.a[1], p[2] - e.a[2]};
    const float s = dot3(ap, d) / len2;
    if (s < 0.0f || s > 1.0f) return false;
    // Across the edge from it to p, on p's face.
    float u[3] = {ap[0] - s * d[0], ap[1] - s * d[1], ap[2] - s * d[2]};
    const float x = sqrtf(dot3(u, u));
    if (!(x < e.width)) return false;
    // p's face: the one whose normal is ng's; the other is across the edge.
    const bool first = dot3(e.n1, ng) >= dot3(e.n2, ng);
    const float* nThis = first ? e.n1 : e.n2;
    const float* nOther = first ? e.n2 : e.n1;
    if (dot3(nThis, ng) < 0.5f) return false;  // a hit on neither face (another sheet through the edge)
    const float cosPhi = fminf(1.0f, fmaxf(-1.0f, dot3(nThis, nOther)));
    const float phi = acosf(cosPhi);
    if (!(phi > 1e-4f)) return false;
    // Into the face, away from the edge (p on the edge itself: along the face, from the other face's side).
    float t[3];
    if (x > 1e-7f * e.width) {
        t[0] = u[0] / x, t[1] = u[1] / x, t[2] = u[2] / x;
    } else {
        const float c[3] = {d[1] * nThis[2] - d[2] * nThis[1], d[2] * nThis[0] - d[0] * nThis[2], d[0] * nThis[1] - d[1] * nThis[0]};
        const float l = sqrtf(dot3(c, c));
        const float sgn = dot3(c, nOther) > 0.0f ? -1.0f : 1.0f;
        t[0] = sgn * c[0] / l, t[1] = sgn * c[1] / l, t[2] = sgn * c[2] / l;
    }
    // Convex where the other face turns away from this one's normal side: its normal leans out of this face's run.
    const bool convex = dot3(nOther, t) < 0.0f;
    // The fillet tangent to both faces at the width from the edge: its radius, and its centre below (convex) or above
    // (concave) the tangent point. The normal there is from the centre to p (convex) or from p to the centre: half the
    // faces' angle at the edge, none at the width.
    const float radius = e.width / tanf(0.5f * phi);
    const float side = convex ? -1.0f : 1.0f;
    float to[3];
    for (int k = 0; k < 3; ++k) {
        const float centre = p[k] + (e.width - x) * t[k] + side * radius * nThis[k];
        to[k] = convex ? p[k] - centre : centre - p[k];
    }
    const float l = sqrtf(dot3(to, to));
    if (!(l > 0.0f)) return false;
    for (int k = 0; k < 3; ++k) turn[k] += to[k] / l - nThis[k];
    return true;
}

// The normal turned at p: n (the shading normal) plus the turns of the edges closest p (ng the geometric normal, outward
// as the mesh is wound). Where none is closest, n as it is. cells: (start, count) pairs; list: edge indices. reach, where
// given: the widest width among the edges that turned it, which rays leaving p past the square corner must clear
// (the corner a fillet would have cut away; without that, the half of each fillet on a face turned from a light was
// shadowed by the mesh's own corner, a dark band along every edge).
RNDE_HD inline bool apply(const Grid& g, const Edge* edges, const unsigned* cells, const unsigned* list, const float p[3],
                          const float ng[3], float n[3], float* reach = nullptr) {
    if (!g.edgeCount) return false;
    int c[3];
    for (int k = 0; k < 3; ++k) {
        const float f = (p[k] - g.lo[k]) / g.cell;
        if (!(f >= 0.0f) || f >= float(g.n[k])) return false;
        c[k] = int(f);
    }
    const unsigned index = g.firstCell + (unsigned(c[2]) * g.n[1] + unsigned(c[1])) * g.n[0] + unsigned(c[0]);
    const unsigned start = cells[index * 2], count = cells[index * 2 + 1];
    float turn[3] = {0, 0, 0};
    bool any = false;
    float widest = 0.0f;
    for (unsigned i = 0; i < count; ++i)
        if (!(list[start + i] & CornerBit) && edgeTurn(edges[list[start + i]], p, ng, turn))
            any = true, widest = fmaxf(widest, edges[list[start + i]].width);
    if (reach) *reach = widest;
    if (!any) return false;
    float m[3] = {n[0] + turn[0], n[1] + turn[1], n[2] + turn[2]};
    const float l = sqrtf(dot3(m, m));
    if (!(l > 0.0f)) return false;
    n[0] = m[0] / l, n[1] = m[1] / l, n[2] = m[2] / l;
    return true;
}

// ---- Virtual fillets (the user, 2026-12-09: "the rays are still hitting the hard edges... those meshes that have rounded
// edges should be virtualized"). A ray's hit on the hard mesh within the width of a sharp edge is measured against the
// fillet there, a cylinder along the edge tangent to both faces at the width: a convex edge's cuts the corner away, a
// concave edge's fills it in. The mesh itself is left as it is; any polygons will do, only edges and their faces count.

enum : int { VirtualNone = 0, VirtualHit = 1, VirtualPass = 2 };

// The fillet's cylinder against the ray o + t d: its roots, each kept where the point is on the fillet's arc (between
// the two faces' tangent lines, along the edge). out: up to two distances, n: the surface's outward normal at each.
RNDE_HD inline int cylinderHits(const Edge& e, const float o[3], const float d[3], float ts[2], float ns[6]) {
    float ax[3] = {e.b[0] - e.a[0], e.b[1] - e.a[1], e.b[2] - e.a[2]};
    const float len = sqrtf(dot3(ax, ax));
    if (!(len > 0.0f) || !(e.radius > 0.0f)) return 0;
    for (int k = 0; k < 3; ++k) ax[k] /= len;
    const float oc[3] = {o[0] - e.c[0], o[1] - e.c[1], o[2] - e.c[2]};
    const float dd = dot3(d, ax), od = dot3(oc, ax);
    const float dp[3] = {d[0] - dd * ax[0], d[1] - dd * ax[1], d[2] - dd * ax[2]};
    const float op[3] = {oc[0] - od * ax[0], oc[1] - od * ax[1], oc[2] - od * ax[2]};
    const float A = dot3(dp, dp), B = 2.0f * dot3(op, dp), C = dot3(op, op) - e.radius * e.radius;
    const float disc = B * B - 4.0f * A * C;
    if (!(A > 0.0f) || disc < 0.0f) return 0;
    const float root = sqrtf(disc);
    const float roots[2] = {(-B - root) / (2.0f * A), (-B + root) / (2.0f * A)};
    const float cosPhi = fminf(1.0f, fmaxf(-1.0f, dot3(e.n1, e.n2)));
    int found = 0;
    for (float tt : roots) {
        const float q[3] = {oc[0] + tt * d[0], oc[1] + tt * d[1], oc[2] + tt * d[2]};
        const float along = dot3(q, ax);
        const float w[3] = {o[0] + tt * d[0], o[1] + tt * d[1], o[2] + tt * d[2]};
        if (!withinEnds(e, w)) continue;
        float r[3] = {q[0] - along * ax[0], q[1] - along * ax[1], q[2] - along * ax[2]};
        const float l = sqrtf(dot3(r, r));
        if (!(l > 0.0f)) continue;
        for (int k = 0; k < 3; ++k) r[k] /= l;
        // On the arc: the outward normal (convex: from the axis; concave: toward it) between the two faces' normals.
        const float s = e.convex > 0.5f ? 1.0f : -1.0f;
        const float n[3] = {s * r[0], s * r[1], s * r[2]};
        if (dot3(n, e.n1) < cosPhi - 1e-4f || dot3(n, e.n2) < cosPhi - 1e-4f) continue;
        ts[found] = tt;
        for (int k = 0; k < 3; ++k) ns[found * 3 + k] = n[k];
        ++found;
    }
    return found;
}

// Whether p lies on one of the edge's faces within its width of the edge: where the hard mesh is not the surface.
RNDE_HD inline bool inEdgeZone(const Edge& e, const float p[3]) {
    float ax[3] = {e.b[0] - e.a[0], e.b[1] - e.a[1], e.b[2] - e.a[2]};
    const float len = sqrtf(dot3(ax, ax));
    if (!(len > 0.0f)) return false;
    for (int k = 0; k < 3; ++k) ax[k] /= len;
    const float ap[3] = {p[0] - e.a[0], p[1] - e.a[1], p[2] - e.a[2]};
    const float s = dot3(ap, ax);
    if (!withinEnds(e, p)) return false;
    const float u[3] = {ap[0] - s * ax[0], ap[1] - s * ax[1], ap[2] - s * ax[2]};
    const float x2 = dot3(u, u);
    if (!(x2 < e.width * e.width)) return false;
    const float off = fminf(fabsf(dot3(u, e.n1)), fabsf(dot3(u, e.n2)));
    return off <= 1e-3f * e.width + 1e-6f;
}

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

// A hard hit at tHard on a mesh with these sharp edges and corners: VirtualNone (the hit as it is), VirtualHit (the rounded
// surface at tOut, outward normal nOut) or VirtualPass (no surface there: the ray goes on).
//
// The rounded surface closest edges and corners is in pieces: each convex edge's cylinder on its arc, outside every corner's
// cone; each corner's sphere in its cone; each concave edge's cylinder, which stands in front of the faces. Where the hard
// hit is in one of their zones (the corner a fillet cuts away), the ray meets the nearest piece past it, or none, and
// passes; a concave piece met before the hard hit is met first.
RNDE_HD RNDE_NOINLINE inline int virtualHit(const Grid& g, const Edge* edges, const Corner* corners, const unsigned* cells, const unsigned* list,
                              const float o[3], const float d[3], float tHard, float& tOut, float nOut[3]) {
    if (!g.edgeCount) return VirtualNone;
    const float p[3] = {o[0] + tHard * d[0], o[1] + tHard * d[1], o[2] + tHard * d[2]};
    int c[3];
    for (int k = 0; k < 3; ++k) {
        const float f = (p[k] - g.lo[k]) / g.cell;
        if (!(f >= 0.0f) || f >= float(g.n[k])) return VirtualNone;
        c[k] = int(f);
    }
    const unsigned index = g.firstCell + (unsigned(c[2]) * g.n[1] + unsigned(c[1])) * g.n[0] + unsigned(c[0]);
    const unsigned start = cells[index * 2], count = cells[index * 2 + 1];
    // First the cheap part: whether the hit is in a fillet's zone, and whether a concave edge is near. Where neither, the
    // answer is the hit as it is whatever the pieces' intersections (only a concave piece is met before the hard hit, and
    // a convex one only matters in a zone): most hits on a rounding mesh, its faces away from their edges.
    bool zone = false, concave = false;
    for (unsigned i = 0; i < count && !(zone && concave); ++i) {
        const unsigned entry = list[start + i];
        if (entry & CornerBit) {
            if (!zone && inCornerZone(corners[entry & ~CornerBit], p)) zone = true;
            continue;
        }
        const Edge& e = edges[entry];
        if (!(e.convex > 0.5f)) concave = true;
        if (!zone && inEdgeZone(e, p)) zone = true;
    }
    if (!zone && !concave) return VirtualNone;
    const float slack = 1e-6f * (1.0f + fabsf(tHard));
    float closest = 3.402823466e+38f, front = -1.0f;  // the nearest piece past the hard hit; the nearest concave one before it
    float closestN[3] = {0, 0, 0}, frontN[3] = {0, 0, 0};
    for (unsigned i = 0; i < count; ++i) {
        const unsigned entry = list[start + i];
        if (entry & CornerBit) {
            const Corner& k = corners[entry & ~CornerBit];
            const float oc[3] = {o[0] - k.c[0], o[1] - k.c[1], o[2] - k.c[2]};
            const float A = dot3(d, d), B = 2.0f * dot3(oc, d), C = dot3(oc, oc) - k.radius * k.radius;
            const float disc = B * B - 4.0f * A * C;
            if (!(A > 0.0f) || disc < 0.0f) continue;
            const float root = sqrtf(disc);
            const float roots[2] = {(-B - root) / (2.0f * A), (-B + root) / (2.0f * A)};
            for (float tt : roots) {
                const float q[3] = {oc[0] + tt * d[0], oc[1] + tt * d[1], oc[2] + tt * d[2]};
                if (tt >= tHard - slack && tt < closest && inCone(k, q)) {
                    closest = tt;
                    for (int a = 0; a < 3; ++a) closestN[a] = q[a] / k.radius;
                }
            }
            continue;
        }
        const Edge& e = edges[entry];
        float ts[2], ns[6];
        const int hits = cylinderHits(e, o, d, ts, ns);
        for (int h = 0; h < hits; ++h) {
            const float tt = ts[h];
            const float q[3] = {o[0] + tt * d[0], o[1] + tt * d[1], o[2] + tt * d[2]};
            // A corner's sphere is the surface in its cone.
            bool cornered = false;
            for (unsigned j = 0; j < count && !cornered; ++j)
                if (list[start + j] & CornerBit) cornered = inCornerZone(corners[list[start + j] & ~CornerBit], q);
            if (cornered) continue;
            if (e.convex > 0.5f) {
                if (tt >= tHard - slack && tt < closest) {
                    closest = tt;
                    for (int a = 0; a < 3; ++a) closestN[a] = ns[h * 3 + a];
                }
            } else if (tt > 0.0f && tt <= tHard + slack && (front < 0.0f || tt < front)) {
                front = tt;
                for (int a = 0; a < 3; ++a) frontN[a] = ns[h * 3 + a];
            }
        }
    }
    if (front >= 0.0f) {
        tOut = front;
        for (int a = 0; a < 3; ++a) nOut[a] = frontN[a];
        return VirtualHit;
    }
    if (!zone) return VirtualNone;
    if (closest < 3.402823466e+38f) {
        tOut = closest;
        for (int a = 0; a < 3; ++a) nOut[a] = closestN[a];
        return VirtualHit;
    }
    return VirtualPass;
}

// The rounded surface's outward normal at p, a point on it (virtualHit's hit): the piece p lies on, sphere or cylinder,
// within a thousandth of the width. false where p is on none (a hit left on the hard mesh).
RNDE_HD RNDE_NOINLINE inline bool filletNormal(const Grid& g, const Edge* edges, const Corner* corners, const unsigned* cells, const unsigned* list,
                                 const float p[3], float nOut[3], int* edgeOut = nullptr) {
    if (edgeOut) *edgeOut = -1;  // the edge whose fillet p is on (-1: a corner's sphere, or none)
    if (!g.edgeCount) return false;
    int c[3];
    for (int k = 0; k < 3; ++k) {
        const float f = (p[k] - g.lo[k]) / g.cell;
        if (!(f >= 0.0f) || f >= float(g.n[k])) return false;
        c[k] = int(f);
    }
    const unsigned index = g.firstCell + (unsigned(c[2]) * g.n[1] + unsigned(c[1])) * g.n[0] + unsigned(c[0]);
    const unsigned start = cells[index * 2], count = cells[index * 2 + 1];
    float best = 3.402823466e+38f;
    for (unsigned i = 0; i < count; ++i) {
        const unsigned entry = list[start + i];
        if (entry & CornerBit) {
            const Corner& k = corners[entry & ~CornerBit];
            const float q[3] = {p[0] - k.c[0], p[1] - k.c[1], p[2] - k.c[2]};
            const float l = sqrtf(dot3(q, q));
            const float err = fabsf(l - k.radius);
            if (err < 1e-3f * k.width && err < best && l > 0.0f && inCone(k, q)) {
                best = err;
                for (int a = 0; a < 3; ++a) nOut[a] = q[a] / l;
                if (edgeOut) *edgeOut = -1;
            }
            continue;
        }
        const Edge& e = edges[entry];
        float ax[3] = {e.b[0] - e.a[0], e.b[1] - e.a[1], e.b[2] - e.a[2]};
        const float len = sqrtf(dot3(ax, ax));
        if (!(len > 0.0f)) continue;
        for (int a = 0; a < 3; ++a) ax[a] /= len;
        const float q[3] = {p[0] - e.c[0], p[1] - e.c[1], p[2] - e.c[2]};
        const float along = dot3(q, ax);
        if (!withinEnds(e, p)) continue;
        float r[3] = {q[0] - along * ax[0], q[1] - along * ax[1], q[2] - along * ax[2]};
        const float l = sqrtf(dot3(r, r));
        const float err = fabsf(l - e.radius);
        if (!(l > 0.0f) || !(err < 1e-3f * e.width) || !(err < best)) continue;
        const float sgn = e.convex > 0.5f ? 1.0f / l : -1.0f / l;
        const float n[3] = {sgn * r[0], sgn * r[1], sgn * r[2]};
        const float cosPhi = dot3(e.n1, e.n2);
        if (dot3(n, e.n1) < cosPhi - 1e-4f || dot3(n, e.n2) < cosPhi - 1e-4f) continue;
        best = err;
        for (int a = 0; a < 3; ++a) nOut[a] = n[a];
        if (edgeOut) *edgeOut = int(entry);
    }
    return best < 3.402823466e+38f;
}

// A fillet's shading normal where its mesh is smoothed (the user, 2026-12-10: "the fillets don't match the normals of
// its tangents"): a smoothed face's shading normal is not its flat one near an edge its smoothing angle takes in, while
// the fillet met it with the flat one, a crease at each tangent line. The face's smoothing there, dev (its shading normal
// less its geometric one at the hit, both on the side the ray is on, as faceNg), is added to the fillet's own normal:
// all of it at the hit face's tangent, turning across the fillet into the other face's, taken as its mirror across the
// edge's bisecting plane (a smoothed edge bends both faces' normals toward each other alike). n: the fillet's outward
// normal (filletNormal), side: 1 or -1 for the side the ray is on. out: the shading normal on that side, unit.
RNDE_HD inline void smoothedFillet(const Edge& e, const float n[3], float side, const float faceNg[3], const float dev[3], float out[3]) {
    // An unsmoothed face (its shading normal its flat one): the fillet's own normal, as it was, to the last bit.
    if (dev[0] == 0.0f && dev[1] == 0.0f && dev[2] == 0.0f) {
        for (int a = 0; a < 3; ++a) out[a] = side * n[a];
        return;
    }
    const bool firstIsHit = fabsf(dot3(faceNg, e.n1)) >= fabsf(dot3(faceNg, e.n2));
    const float* nA = firstIsHit ? e.n1 : e.n2;
    const float* nB = firstIsHit ? e.n2 : e.n1;
    const float total = acosf(fminf(1.0f, fmaxf(-1.0f, dot3(nA, nB))));
    // How far across the fillet from the hit face's tangent (0) to the other's (1), by its normal's turn.
    const float w = total > 1e-4f ? fminf(1.0f, fmaxf(0.0f, acosf(fminf(1.0f, fmaxf(-1.0f, dot3(n, nA)))) / total)) : 0.0f;
    float m[3] = {nA[0] - nB[0], nA[1] - nB[1], nA[2] - nB[2]};
    const float ml = sqrtf(dot3(m, m));
    float devB[3] = {dev[0], dev[1], dev[2]};
    if (ml > 1e-6f) {
        for (int a = 0; a < 3; ++a) m[a] /= ml;
        const float k = 2.0f * dot3(dev, m);
        for (int a = 0; a < 3; ++a) devB[a] = dev[a] - k * m[a];
    }
    for (int a = 0; a < 3; ++a) out[a] = side * n[a] + (1.0f - w) * dev[a] + w * devB[a];
    const float l = sqrtf(dot3(out, out));
    if (!(l > 0.0f)) {
        for (int a = 0; a < 3; ++a) out[a] = side * n[a];
        return;
    }
    for (int a = 0; a < 3; ++a) out[a] /= l;
}

// Whether p is in a cell of g that lists edges or corners: where it is not, it is in no cut-away corner (inPocket's own
// first test). Inline, for the rays that ask before calling pocketHit (most are far from every rounding mesh).
RNDE_HD inline bool nearRounding(const Grid& g, const unsigned* cells, const float p[3]) {
    if (!g.edgeCount) return false;
    int c[3];
    for (int k = 0; k < 3; ++k) {
        const float f = (p[k] - g.lo[k]) / g.cell;
        if (!(f >= 0.0f) || f >= float(g.n[k])) return false;
        c[k] = int(f);
    }
    const unsigned index = g.firstCell + (unsigned(c[2]) * g.n[1] + unsigned(c[1])) * g.n[0] + unsigned(c[0]);
    return cells[index * 2 + 1] != 0u;
}

// Whether p lies in the corner a convex fillet cuts away (inside the hard mesh, outside the rounded one), near an edge
// (behind both its faces, in its fillet's wedge, farther from the axis than the radius) or a corner (behind its three
// faces, in its cone, outside its sphere).
RNDE_HD inline bool inPocket(const Grid& g, const Edge* edges, const Corner* corners, const unsigned* cells, const unsigned* list,
                             const float p[3], unsigned& start, unsigned& count) {
    count = 0;
    if (!g.edgeCount) return false;
    int c[3];
    for (int k = 0; k < 3; ++k) {
        const float f = (p[k] - g.lo[k]) / g.cell;
        if (!(f >= 0.0f) || f >= float(g.n[k])) return false;
        c[k] = int(f);
    }
    const unsigned index = g.firstCell + (unsigned(c[2]) * g.n[1] + unsigned(c[1])) * g.n[0] + unsigned(c[0]);
    start = cells[index * 2], count = cells[index * 2 + 1];
    for (unsigned i = 0; i < count; ++i) {
        const unsigned entry = list[start + i];
        if (entry & CornerBit) {
            const Corner& k = corners[entry & ~CornerBit];
            const float q[3] = {p[0] - k.c[0], p[1] - k.c[1], p[2] - k.c[2]};
            const float pv[3] = {p[0] - k.v[0], p[1] - k.v[1], p[2] - k.v[2]};
            if (dot3(q, q) > k.radius * k.radius && inCone(k, q) && dot3(pv, k.n) <= 0.0f && dot3(pv, k.n + 3) <= 0.0f &&
                dot3(pv, k.n + 6) <= 0.0f)
                return true;
            continue;
        }
        const Edge& e = edges[entry];
        if (!(e.convex > 0.5f)) continue;
        const float pa[3] = {p[0] - e.a[0], p[1] - e.a[1], p[2] - e.a[2]};
        if (dot3(pa, e.n1) > 0.0f || dot3(pa, e.n2) > 0.0f) continue;  // outside the hard mesh
        float ax[3] = {e.b[0] - e.a[0], e.b[1] - e.a[1], e.b[2] - e.a[2]};
        const float len = sqrtf(dot3(ax, ax));
        if (!(len > 0.0f)) continue;
        for (int a = 0; a < 3; ++a) ax[a] /= len;
        const float q[3] = {p[0] - e.c[0], p[1] - e.c[1], p[2] - e.c[2]};
        const float along = dot3(q, ax);
        if (!withinEnds(e, p)) continue;
        float r[3] = {q[0] - along * ax[0], q[1] - along * ax[1], q[2] - along * ax[2]};
        const float l = sqrtf(dot3(r, r));
        if (!(l > e.radius)) continue;  // inside the fillet: the rounded mesh itself
        for (int a = 0; a < 3; ++a) r[a] /= l;
        const float cosPhi = dot3(e.n1, e.n2);
        if (dot3(r, e.n1) >= cosPhi - 1e-4f && dot3(r, e.n2) >= cosPhi - 1e-4f) return true;
    }
    return false;
}

// Whether p, behind every face near it (start, count: a cut-away corner's list), is the rounded mesh: in no cut-away
// corner. false where p is out of the hard mesh there.
RNDE_HD inline bool solidNear(const Grid& g, const Edge* edges, const Corner* corners, const unsigned* cells, const unsigned* list,
                              unsigned start, unsigned count, const float q[3], bool& outside) {
    outside = false;
    for (unsigned j = 0; j < count; ++j) {
        const unsigned entry = list[start + j];
        if (entry & CornerBit) {
            const Corner& k = corners[entry & ~CornerBit];
            const float qv[3] = {q[0] - k.v[0], q[1] - k.v[1], q[2] - k.v[2]};
            if (dot3(qv, k.n) > 0.0f || dot3(qv, k.n + 3) > 0.0f || dot3(qv, k.n + 6) > 0.0f) outside = true;
        } else {
            const Edge& e = edges[entry];
            if (!(e.convex > 0.5f)) continue;
            const float qa[3] = {q[0] - e.a[0], q[1] - e.a[1], q[2] - e.a[2]};
            if (dot3(qa, e.n1) > 0.0f || dot3(qa, e.n2) > 0.0f) outside = true;
        }
        if (outside) return false;
    }
    unsigned s2, c2;
    return !inPocket(g, edges, corners, cells, list, q, s2, c2);
}

// A ray starting at o in a cut-away corner (inPocket): where it enters the rounded mesh before tMax, or a negative
// distance where it does not (it leaves the hard mesh first). What a hard mesh's faces cannot say, for the ray is
// already inside them: a ray from the floor under a rounded bottom edge, which the camera now sees, meets the fillet
// above it. What is solid decides, not which piece is met: the pieces split a corner between its sphere and its edges'
// fillets along a cone, and a ray along that seam met neither. Walked over the first few widths, then narrowed down.
RNDE_HD RNDE_NOINLINE inline float pocketHit(const Grid& g, const Edge* edges, const Corner* corners, const unsigned* cells, const unsigned* list,
                               const float o[3], const float d[3], float tMin, float tMax) {
    unsigned start, count;
    if (!inPocket(g, edges, corners, cells, list, o, start, count)) return -1.0f;
    float reach = 0.0f;
    for (unsigned i = 0; i < count; ++i) {
        const unsigned entry = list[start + i];
        const float size = entry & CornerBit ? corners[entry & ~CornerBit].radius + corners[entry & ~CornerBit].width
                                             : edges[entry].radius + edges[entry].width;
        reach = fmaxf(reach, size);
    }
    const float dl = sqrtf(dot3(d, d));
    if (!(dl > 0.0f) || !(reach > 0.0f)) return -1.0f;
    const float span = fminf(tMax, 3.0f * reach / dl);
    const int steps = 64;
    float before = tMin;
    for (int i = 1; i <= steps; ++i) {
        const float tt = tMin + (span - tMin) * float(i) / float(steps);
        if (!(tt < tMax)) break;
        const float q[3] = {o[0] + tt * d[0], o[1] + tt * d[1], o[2] + tt * d[2]};
        bool outside;
        if (solidNear(g, edges, corners, cells, list, start, count, q, outside)) {
            float lo = before, hi = tt;
            for (int k = 0; k < 20; ++k) {
                const float mid = 0.5f * (lo + hi);
                const float m[3] = {o[0] + mid * d[0], o[1] + mid * d[1], o[2] + mid * d[2]};
                bool out2;
                if (solidNear(g, edges, corners, cells, list, start, count, m, out2)) hi = mid;
                else lo = mid;
            }
            return hi;
        }
        if (outside) return -1.0f;  // out of the hard mesh: past the rounded one too
        before = tt;
    }
    return -1.0f;
}

RNDE_HD inline bool pocketBlocks(const Grid& g, const Edge* edges, const Corner* corners, const unsigned* cells, const unsigned* list,
                                 const float o[3], const float d[3], float tMin, float tMax) {
    return pocketHit(g, edges, corners, cells, list, o, d, tMin, tMax) > 0.0f;
}

#if !defined(__CUDACC__)
// The kit's text read, and each mesh's grid built: edges, grids, the cell table and its edge lists, flat for a GPU.
// Where two rounding meshes meet (round_blend.h): their names, the width, and their fields' files.
struct BlendLine {
    std::string first, second, fieldFirst, fieldSecond;
    float width = 0.0f;
};

struct Scene {
    std::vector<BlendLine> blends;
    std::vector<Edge> edges;
    std::vector<Corner> corners;
    std::vector<Grid> grids;
    std::unordered_map<std::string, unsigned> byName;  // mesh name -> its grid
    std::vector<unsigned> cells, list;
    std::string error;

    // rows (row major, 3x4, the 4th column the offset): world -> the engine's space, applied to points; the normals by
    // its 3x3 (no shear or uneven scale expected), the widths by its mean scale.
    bool read(const std::string& text, const float* rows = nullptr) {
        std::istringstream in(text);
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
        while (in >> word) {
            if (word == "mesh") {
                finish();
                if (!(in >> name >> left)) return fail("bad mesh line");
            } else if (word == "e") {
                if (name.empty() || !left) return fail("edge outside a mesh");
                Edge e;
                float v[18];
                for (float& f : v)
                    if (!(in >> f)) return fail("bad edge in " + name);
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
            } else if (word == "m") {
                // The last edge's end planes (Edge::ma, mb): their normals, in the kit's space (as the edge's normals).
                if (mine.empty()) return fail("end planes with no edge in " + name);
                float v[6];
                for (float& f : v)
                    if (!(in >> f)) return fail("bad end planes in " + name);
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
                    if (!(in >> f)) return fail("bad corner in " + name);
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
                if (!(in >> b.first >> b.second >> b.width >> b.fieldFirst >> b.fieldSecond) || !(b.width > 0.0f)) return fail("bad blend line");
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
        byName[name] = unsigned(grids.size());
        grids.push_back(g);
    }
};
#endif

}  // namespace rnde

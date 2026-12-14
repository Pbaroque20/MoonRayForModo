// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
//
// A mesh's signed distance field on a grid, for render booleans (booleans/sdf_booleans.h): the field of a Render
// Boolean's own mesh (Use Surface), and of each mesh a cutter cuts over the cutter's reach (its cut faces' inside).
//
//   sdf_bake <mesh.mmsh> <out.msdf> <cells along the longest side> [minx miny minz maxx maxy maxz]
//
// The mesh: "MMSH1", vertex and triangle counts (uint32), the vertices (3 floats each, world space), the triangles (3
// uint32 each). The region: the mesh's bounds with three cells around them, or the box given. Inside or out by the
// crossings of each grid row along X with the triangles (a watertight mesh: an odd count before a point is inside);
// within three cells of a triangle the exact distance to the nearest one, beyond it three cells. Negative inside.
// Written as sdf_booleans.h's GridFile reads it. With "cap" first: a primitive cutter's cut faces, exactly (below); with
// "serve", the same for as long as the kit runs, its meshes kept made ready (below).
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <functional>
#include <io.h>
#include <map>
#include <string>
#include <vector>

struct V {
    double x, y, z;
};
static V sub(V a, V b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
static double dot(V a, V b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
static V add(V a, V b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
static V mul(V a, double s) { return {a.x * s, a.y * s, a.z * s}; }

// The closest point of triangle abc to p (Ericson, Real-Time Collision Detection 5.1.5), as its squared distance.
static double distance2(V p, V a, V b, V c) {
    const V ab = sub(b, a), ac = sub(c, a), ap = sub(p, a);
    const double d1 = dot(ab, ap), d2 = dot(ac, ap);
    if (d1 <= 0 && d2 <= 0) return dot(ap, ap);
    const V bp = sub(p, b);
    const double d3 = dot(ab, bp), d4 = dot(ac, bp);
    if (d3 >= 0 && d4 <= d3) return dot(bp, bp);
    const double vc = d1 * d4 - d3 * d2;
    if (vc <= 0 && d1 >= 0 && d3 <= 0) {
        const V q = add(a, mul(ab, d1 / (d1 - d3)));
        const V d = sub(p, q);
        return dot(d, d);
    }
    const V cp = sub(p, c);
    const double d5 = dot(ab, cp), d6 = dot(ac, cp);
    if (d6 >= 0 && d5 <= d6) return dot(cp, cp);
    const double vb = d5 * d2 - d1 * d6;
    if (vb <= 0 && d2 >= 0 && d6 <= 0) {
        const V q = add(a, mul(ac, d2 / (d2 - d6)));
        const V d = sub(p, q);
        return dot(d, d);
    }
    const double va = d3 * d6 - d5 * d4;
    if (va <= 0 && (d4 - d3) >= 0 && (d5 - d6) >= 0) {
        const V q = add(b, mul(sub(c, b), (d4 - d3) / ((d4 - d3) + (d5 - d6))));
        const V d = sub(p, q);
        return dot(d, d);
    }
    const double denom = 1.0 / (va + vb + vc);
    const V q = add(a, add(mul(ab, vb * denom), mul(ac, vc * denom)));
    const V d = sub(p, q);
    return dot(d, d);
}

// A mesh as the kit writes it ("MMSH1"), from memory; false where the bytes are not one.
static bool parseMesh(const char* data, size_t size, std::vector<V>& v, std::vector<uint32_t>& tri) {
    uint32_t nv = 0, nt = 0;
    if (size < 13 || std::memcmp(data, "MMSH1", 5)) return false;
    std::memcpy(&nv, data + 5, 4);
    std::memcpy(&nt, data + 9, 4);
    if (size != 13 + size_t(nv) * 12 + size_t(nt) * 12) return false;
    std::vector<float> vf(size_t(nv) * 3);
    tri.assign(size_t(nt) * 3, 0);
    std::memcpy(vf.data(), data + 13, vf.size() * 4);
    std::memcpy(tri.data(), data + 13 + vf.size() * 4, tri.size() * 4);
    v.resize(nv);
    for (uint32_t i = 0; i < nv; ++i) v[i] = {vf[i * 3], vf[i * 3 + 1], vf[i * 3 + 2]};
    for (uint32_t t : tri)
        if (t >= nv) return false;
    return true;
}

static bool readFile(const char* path, std::vector<char>& bytes) {
    FILE* f = std::fopen(path, "rb");
    if (!f) return false;
    std::fseek(f, 0, SEEK_END);
    const long size = std::ftell(f);
    std::fseek(f, 0, SEEK_SET);
    bytes.resize(size > 0 ? size_t(size) : 0);
    const bool read = size >= 0 && std::fread(bytes.data(), 1, bytes.size(), f) == bytes.size();
    std::fclose(f);
    return read;
}

// A mesh as the kit writes it ("MMSH1"); false where the file is not one.
static bool readMesh(const char* path, std::vector<V>& v, std::vector<uint32_t>& tri) {
    std::vector<char> bytes;
    return readFile(path, bytes) && parseMesh(bytes.data(), bytes.size(), v, tri);
}

// ---- Cut faces ---------------------------------------------------------------------------------------------------
//
//   sdf_bake cap <mesh.mmsh> <cutter.mpol> <out.mcap>
//
// A primitive cutter's surface as planar convex polygons ("MPOL1", the cutter's centre (3 floats), the polygon count,
// then for each its corner count and corners, 3 floats each, world space). Written: the part of each polygon inside the
// mesh, facing into the cutter ("MCAP1", vertex and triangle counts, the vertices, the triangles, and for each triangle
// the polygon it is of). This is a cut face's exact shape: the grid of the mesh's field (above) rounded its corners and
// thin walls by its cells, which looked like a subdivided surface (a user, 2026-12-13).
//
// Each polygon's plane cuts the mesh's triangles into segments; inside is where a line across the plane, coming from
// far off, has crossed an odd number of them (as the grid's rows decide inside). The plane is swept across in slabs
// between the segments' ends: in each slab the segments that cross it in order, inside between the first and second,
// the third and fourth, and so on. A band is held from slab to slab while the same two segments bound it, then clipped
// to the polygon and cut into triangles. Where bands meet at a slab's side, each has a corner at every point another
// has there, so that the triangles meet edge to edge (no gap a ray could slip through).
namespace cap {

struct P2 {
    double x, y;
};
static double cross2(P2 a, P2 b, P2 c) { return (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x); }
static bool before(P2 a, P2 b) { return a.x < b.x || (a.x == b.x && a.y < b.y); }

struct Seg {
    double x0, y0, x1, y1;  // x0 < x1
    int owner = 0;          // the mesh it is of: 0 the one cut, 1 on those that win where they overlap it, -1 none
};
// Where a segment is at x: its own ends exactly there, so that what meets at an end meets at the same point.
static double yAt(const Seg& s, double x) {
    if (x == s.x0) return s.y0;
    if (x == s.x1) return s.y1;
    return s.y0 + (s.y1 - s.y0) * ((x - s.x0) / (s.x1 - s.x0));
}

struct Brick {
    V lo{1e300, 1e300, 1e300}, hi{-1e300, -1e300, -1e300};
    std::vector<uint32_t> tris;
};

struct Polygon {
    std::vector<V> p;
};

// A mesh as the sweep reads it: its points, triangles, each point's welded twin, its triangles in bricks, and its
// bounds; all in its own space.
struct MeshSet {
    std::vector<V> v;
    std::vector<uint32_t> tri, weld;
    std::vector<Brick> bricks;
    V lo{0, 0, 0}, hi{0, 0, 0};
};

// A mesh where it stands: its own space to the world's, a 3x4 matrix by rows (world = m * (x, y, z, 1)). The cutter
// stays in world space and each mesh is read through its matrix, so that a mesh moved keeps what was made ready of it
// (its welds and bricks), and only the cut is worked out again (the user, 2026-12-13: "cut in the mesh's own space").
struct Placed {
    const MeshSet* mesh = nullptr;
    double m[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};
    V world(V q) const {
        return {m[0] * q.x + m[1] * q.y + m[2] * q.z + m[3], m[4] * q.x + m[5] * q.y + m[6] * q.z + m[7], m[8] * q.x + m[9] * q.y + m[10] * q.z + m[11]};
    }
    // A form on world space (d . world(q)) as one on the mesh's own: d . A q = (A^T d) . q.
    V form(V d) const {
        return {m[0] * d.x + m[4] * d.y + m[8] * d.z, m[1] * d.x + m[5] * d.y + m[9] * d.z, m[2] * d.x + m[6] * d.y + m[10] * d.z};
    }
    V origin() const { return {m[3], m[7], m[11]}; }
    // A box of its own space (centre c, half sizes e) as one around it in world space.
    void box(V c, V e, V& wc, V& we) const {
        wc = world(c);
        we = {std::fabs(m[0]) * e.x + std::fabs(m[1]) * e.y + std::fabs(m[2]) * e.z, std::fabs(m[4]) * e.x + std::fabs(m[5]) * e.y + std::fabs(m[6]) * e.z,
              std::fabs(m[8]) * e.x + std::fabs(m[9]) * e.y + std::fabs(m[10]) * e.z};
    }
};

struct Out {
    std::vector<float> vertices;
    std::vector<uint32_t> triangles;
};

// A polygon (CCW) clipped to the left of the line a -> b. A side's crossing is worked out from its two ends in one
// order, whichever way the polygon runs along it, so that two pieces sharing that side cross it at one point.
static std::vector<P2> clip(const std::vector<P2>& in, P2 a, P2 b) {
    std::vector<P2> out;
    const size_t n = in.size();
    for (size_t i = 0; i < n; ++i) {
        const P2 p = in[i], q = in[(i + 1) % n];
        const double dp = cross2(a, b, p), dq = cross2(a, b, q);
        if (dp >= 0) out.push_back(p);
        if ((dp >= 0) != (dq >= 0)) {
            P2 s = p, e = q;
            double ds = dp, de = dq;
            if (before(e, s)) std::swap(s, e), std::swap(ds, de);
            const double t = ds / (ds - de);
            out.push_back({s.x + (e.x - s.x) * t, s.y + (e.y - s.y) * t});
        }
    }
    return out;
}

// The part of a polygon (world space) inside meshes[0] and outside every other mesh given (those that win where they
// overlap it). The plane and its sweep are the world's; each mesh's triangles are read in its own space through its
// matrix (Placed), their crossings of the plane taken onto it by linear forms.
static void cutPolygon(const Polygon& poly, V centre, const std::vector<Placed>& meshes, Out& out) {
    // A polygon that nowhere reaches the mesh cut has nothing inside it.
    {
        V plo{1e300, 1e300, 1e300}, phi{-1e300, -1e300, -1e300};
        for (const V& q : poly.p)
            plo = {std::min(plo.x, q.x), std::min(plo.y, q.y), std::min(plo.z, q.z)}, phi = {std::max(phi.x, q.x), std::max(phi.y, q.y), std::max(phi.z, q.z)};
        const MeshSet& cut = *meshes[0].mesh;
        V mc, me;
        meshes[0].box(mul(add(cut.lo, cut.hi), 0.5), mul(sub(cut.hi, cut.lo), 0.5), mc, me);
        const double slack = 1e-9 * (1 + std::fabs(mc.x) + std::fabs(mc.y) + std::fabs(mc.z) + me.x + me.y + me.z);
        if (plo.x > mc.x + me.x + slack || phi.x < mc.x - me.x - slack || plo.y > mc.y + me.y + slack || phi.y < mc.y - me.y - slack ||
            plo.z > mc.z + me.z + slack || phi.z < mc.z - me.z - slack)
            return;
    }
    // Its plane: the normal by Newell's sum, turned away from the cutter's centre (outward), and two axes across it.
    std::vector<V> p;
    for (const V& q : poly.p)
        if (p.empty() || dot(sub(q, p.back()), sub(q, p.back())) > 0) p.push_back(q);
    while (p.size() > 1 && dot(sub(p.front(), p.back()), sub(p.front(), p.back())) == 0) p.pop_back();
    if (p.size() < 3) return;
    V n{0, 0, 0}, o{0, 0, 0};
    for (size_t i = 0; i < p.size(); ++i) {
        const V a = p[i], b = p[(i + 1) % p.size()];
        n = add(n, {(a.y - b.y) * (a.z + b.z), (a.z - b.z) * (a.x + b.x), (a.x - b.x) * (a.y + b.y)});
        o = add(o, a);
    }
    o = mul(o, 1.0 / p.size());
    const double length = std::sqrt(dot(n, n));
    if (!(length > 0)) return;
    n = mul(n, 1 / length);
    if (dot(n, sub(o, centre)) < 0) n = mul(n, -1);
    const V axes[3] = {{1, 0, 0}, {0, 1, 0}, {0, 0, 1}};
    V a = axes[0];
    for (const V& c : axes)
        if (std::fabs(dot(c, n)) < std::fabs(dot(a, n))) a = c;
    V u = sub(a, mul(n, dot(a, n)));
    u = mul(u, 1 / std::sqrt(dot(u, u)));
    const V w{n.y * u.z - n.z * u.y, n.z * u.x - n.x * u.z, n.x * u.y - n.y * u.x};  // n x u: u, w run anticlockwise seen from outside
    auto flat = [&](V q) { return P2{dot(sub(q, o), u), dot(sub(q, o), w)}; };
    std::vector<P2> shape;
    for (const V& q : p) shape.push_back(flat(q));
    double area = 0;
    for (size_t i = 0; i < shape.size(); ++i) area += shape[i].x * shape[(i + 1) % shape.size()].y - shape[(i + 1) % shape.size()].x * shape[i].y;
    if (area < 0) std::reverse(shape.begin(), shape.end());
    if (!(std::fabs(area) > 0)) return;
    double X0 = 1e300, X1 = -1e300, Y1 = -1e300;
    for (const P2& q : shape) X0 = std::min(X0, q.x), X1 = std::max(X1, q.x), Y1 = std::max(Y1, q.y);

    // Each mesh's triangles across the plane, as segments; those beside the polygon or above it change nothing.
    std::vector<Seg> segs;
    for (int owner = 0; owner < int(meshes.size()); ++owner) {
    const Placed& placed = meshes[owner];
    const std::vector<V>& v = placed.mesh->v;
    const std::vector<uint32_t>& tri = placed.mesh->tri;
    const std::vector<uint32_t>& weld = placed.mesh->weld;
    // The plane's height, and the two axes across it, as forms on the mesh's own space.
    const V at = sub(placed.origin(), o);
    const V N = placed.form(n), U = placed.form(u), W = placed.form(w);
    const double dn = dot(n, at), du = dot(u, at), dw = dot(w, at);
    for (const Brick& b : placed.mesh->bricks) {
        V c, e;
        placed.box(mul(add(b.lo, b.hi), 0.5), mul(sub(b.hi, b.lo), 0.5), c, e);
        if (std::fabs(dot(n, sub(c, o))) > std::fabs(n.x) * e.x + std::fabs(n.y) * e.y + std::fabs(n.z) * e.z) continue;
        const double cu = dot(u, sub(c, o)), ru = std::fabs(u.x) * e.x + std::fabs(u.y) * e.y + std::fabs(u.z) * e.z;
        if (cu + ru < X0 || cu - ru > X1) continue;
        const double cw = dot(w, sub(c, o)), rw = std::fabs(w.x) * e.x + std::fabs(w.y) * e.y + std::fabs(w.z) * e.z;
        if (cw - rw > Y1) continue;
        for (uint32_t t : b.tris) {
            const uint32_t id[3] = {tri[t * 3], tri[t * 3 + 1], tri[t * 3 + 2]};
            double s[3];
            for (int k = 0; k < 3; ++k) s[k] = dot(N, v[id[k]]) + dn;
            const bool up[3] = {s[0] >= 0, s[1] >= 0, s[2] >= 0};
            if (up[0] == up[1] && up[1] == up[2]) continue;
            P2 ends[2];
            int found = 0;
            for (int k = 0; k < 3 && found < 2; ++k) {
                int i = k, j = (k + 1) % 3;
                if (up[i] == up[j]) continue;
                // One edge, worked out from its ends in one order whichever triangle it is of.
                if (weld[id[j]] < weld[id[i]]) std::swap(i, j);
                const double f = s[i] / (s[i] - s[j]);
                const V q = add(v[id[i]], mul(sub(v[id[j]], v[id[i]]), f));
                ends[found++] = {dot(U, q) + du, dot(W, q) + dw};
            }
            if (found < 2 || ends[0].x == ends[1].x) continue;  // along the sweep: it bounds no slab
            if (ends[1].x < ends[0].x) std::swap(ends[0], ends[1]);
            if (ends[1].x <= X0 || ends[0].x >= X1 || std::min(ends[0].y, ends[1].y) > Y1) continue;
            segs.push_back({ends[0].x, ends[0].y, ends[1].x, ends[1].y, owner});
        }
    }
    }
    // Nothing of the mesh cut across the polygon: nothing of the polygon is inside it.
    if (std::none_of(segs.begin(), segs.end(), [](const Seg& s) { return s.owner == 0; })) return;
    // Every end inside the polygon's span is where a slab begins; the points at each, for the bands' corners.
    std::vector<double> xs{X0, X1};
    std::vector<std::pair<double, double>> points;
    for (const Seg& s : segs) {
        points.push_back({s.x0, s.y0});
        points.push_back({s.x1, s.y1});
        if (s.x0 > X0 && s.x0 < X1) xs.push_back(s.x0);
        if (s.x1 > X0 && s.x1 < X1) xs.push_back(s.x1);
    }
    std::sort(xs.begin(), xs.end());
    xs.erase(std::unique(xs.begin(), xs.end()), xs.end());
    std::sort(points.begin(), points.end());
    std::vector<uint32_t> order(segs.size());
    for (uint32_t i = 0; i < order.size(); ++i) order[i] = i;
    std::sort(order.begin(), order.end(), [&](uint32_t l, uint32_t r) { return segs[l].x0 < segs[r].x0; });
    // Those wholly above the polygon were left out: a band inside past the topmost segment runs on above the polygon,
    // and is closed by a line above them all (the polygon clips it).
    double top = Y1;
    for (const Seg& s : segs) top = std::max(top, std::max(s.y0, s.y1));
    top += 1 + std::fabs(top);
    const uint32_t above = uint32_t(segs.size());
    segs.push_back({X0, top, X1, top, -1});

    std::map<std::pair<double, double>, uint32_t> shared;  // a corner's point -> its vertex
    auto vertex = [&](P2 q) {
        auto found = shared.find({q.x, q.y});
        if (found != shared.end()) return found->second;
        const V r = add(o, add(mul(u, q.x), mul(w, q.y)));
        const uint32_t index = uint32_t(out.vertices.size() / 3);
        out.vertices.insert(out.vertices.end(), {float(r.x), float(r.y), float(r.z)});
        shared.emplace(std::make_pair(q.x, q.y), index);
        return index;
    };
    auto emit = [&](const Seg& lower, const Seg& upper, double x0, double x1) {
        // The band's corners anticlockwise, with the points other bands have on its two sides.
        std::vector<P2> band{{x0, yAt(lower, x0)}, {x1, yAt(lower, x1)}};
        const double r0 = yAt(lower, x1), r1 = yAt(upper, x1);
        for (auto it = std::upper_bound(points.begin(), points.end(), std::make_pair(x1, r0));
             it != points.end() && it->first == x1 && it->second < r1; ++it)
            band.push_back({x1, it->second});
        band.push_back({x1, r1});
        band.push_back({x0, yAt(upper, x0)});
        const double l0 = yAt(lower, x0), l1 = yAt(upper, x0);
        std::vector<P2> left;
        for (auto it = std::upper_bound(points.begin(), points.end(), std::make_pair(x0, l0));
             it != points.end() && it->first == x0 && it->second < l1; ++it)
            left.push_back({x0, it->second});
        band.insert(band.end(), left.rbegin(), left.rend());
        for (size_t i = 0; i < shape.size() && band.size() >= 3; ++i) band = clip(band, shape[i], shape[(i + 1) % shape.size()]);
        std::vector<P2> r;
        for (const P2& q : band)
            if (r.empty() || q.x != r.back().x || q.y != r.back().y) r.push_back(q);
        while (r.size() > 1 && r.front().x == r.back().x && r.front().y == r.back().y) r.pop_back();
        if (r.size() < 3) return;
        double twice = 0;
        for (size_t i = 0; i < r.size(); ++i) twice += r[i].x * r[(i + 1) % r.size()].y - r[(i + 1) % r.size()].x * r[i].y;
        if (!(twice > 0)) return;
        // A fan from a corner, or, where corners lie along a side (the points other bands have there), from the middle,
        // so that each piece of such a side is a triangle's edge. Wound to face into the cutter.
        bool along = false;
        for (size_t i = 0; i < r.size() && !along; ++i) {
            const P2 a = r[(i + r.size() - 1) % r.size()], b = r[i], c = r[(i + 1) % r.size()];
            const double scale = std::hypot(b.x - a.x, b.y - a.y) * std::hypot(c.x - b.x, c.y - b.y);
            along = std::fabs(cross2(a, b, c)) <= 1e-12 * scale;
        }
        if (along) {
            P2 middle{0, 0};
            for (const P2& q : r) middle.x += q.x / r.size(), middle.y += q.y / r.size();
            const uint32_t m = vertex(middle);
            for (size_t i = 0; i < r.size(); ++i) {
                const P2 a = r[i], b = r[(i + 1) % r.size()];
                if (cross2(middle, a, b) > 0) out.triangles.insert(out.triangles.end(), {m, vertex(b), vertex(a)});
            }
        } else {
            const uint32_t first = vertex(r[0]);
            for (size_t i = 1; i + 1 < r.size(); ++i) out.triangles.insert(out.triangles.end(), {first, vertex(r[i + 1]), vertex(r[i])});
        }
    };

    std::map<std::pair<uint32_t, uint32_t>, double> open;  // bands held: (lower, upper) -> where each began
    std::vector<uint32_t> active;
    size_t next = 0;
    std::function<void(double, double, int)> slab = [&](double xa, double xb, int depth) {
        const double xm = 0.5 * (xa + xb);
        std::vector<std::pair<double, uint32_t>> at;
        for (uint32_t s : active)
            if (segs[s].x0 <= xa && segs[s].x1 >= xb) at.push_back({yAt(segs[s], xm), s});
        std::sort(at.begin(), at.end());
        at.push_back({top, above});
        // Two that cross inside the slab (a mesh's outline and one that overlaps it): the slab is split where they cross.
        if (depth < 6) {
            std::vector<double> splits;
            for (size_t i = 0; i + 1 < at.size(); ++i) {
                const Seg &l = segs[at[i].second], &h = segs[at[i + 1].second];
                const double da = yAt(h, xa) - yAt(l, xa), db = yAt(h, xb) - yAt(l, xb);
                if ((da < 0) != (db < 0) && da != db) {
                    const double x = xa + (xb - xa) * (da / (da - db));
                    if (x > xa && x < xb) splits.push_back(x);
                }
            }
            if (!splits.empty()) {
                std::sort(splits.begin(), splits.end());
                splits.erase(std::unique(splits.begin(), splits.end()), splits.end());
                double from = xa;
                for (double x : splits) slab(from, x, depth + 1), from = x;
                slab(from, xb, depth + 1);
                return;
            }
        }
        // Up the slab from below: each segment crossed turns its mesh's inside over; a band is kept where it is inside the
        // mesh cut (meshes[0]) and outside every mesh that wins over it.
        std::map<std::pair<uint32_t, uint32_t>, double> now;
        std::vector<char> inside(meshes.size(), 0);
        for (size_t i = 0; i + 1 < at.size(); ++i) {
            const int owner = segs[at[i].second].owner;
            if (owner >= 0) inside[owner] ^= 1;
            bool kept = inside[0] != 0;
            for (size_t k = 1; kept && k < inside.size(); ++k) kept = !inside[k];
            if (kept) now[{at[i].second, at[i + 1].second}] = xa;
        }
        for (auto it = open.begin(); it != open.end();) {
            if (!now.count(it->first)) {
                emit(segs[it->first.first], segs[it->first.second], it->second, xa);
                it = open.erase(it);
            } else {
                ++it;
            }
        }
        for (const auto& [key, x] : now) open.emplace(key, x);
    };
    for (size_t k = 0; k + 1 < xs.size(); ++k) {
        const double xa = xs[k], xb = xs[k + 1];
        while (next < order.size() && segs[order[next]].x0 <= xa) active.push_back(order[next++]);
        active.erase(std::remove_if(active.begin(), active.end(), [&](uint32_t s) { return segs[s].x1 <= xa; }), active.end());
        slab(xa, xb, 0);
    }
    for (const auto& [key, x] : open) emit(segs[key.first], segs[key.second], x, xs.back());
}

// A mesh made ready for the sweep: its welded points and its triangles in bricks.
static void prepare(MeshSet& mesh) {
    const std::vector<V>& v = mesh.v;
    const std::vector<uint32_t>& tri = mesh.tri;
    // Points at one place taken as one, so that an edge two triangles share is worked out alike for both.
    std::vector<uint32_t>& weld = mesh.weld;
    weld.assign(v.size(), 0);
    std::vector<uint32_t> sorted(v.size());
    for (uint32_t i = 0; i < sorted.size(); ++i) sorted[i] = i;
    auto less = [&](uint32_t l, uint32_t r) {
        if (v[l].x != v[r].x) return v[l].x < v[r].x;
        if (v[l].y != v[r].y) return v[l].y < v[r].y;
        if (v[l].z != v[r].z) return v[l].z < v[r].z;
        return l < r;
    };
    std::sort(sorted.begin(), sorted.end(), less);
    for (size_t i = 0; i < sorted.size(); ++i) {
        const bool same = i && v[sorted[i]].x == v[sorted[i - 1]].x && v[sorted[i]].y == v[sorted[i - 1]].y && v[sorted[i]].z == v[sorted[i - 1]].z;
        weld[sorted[i]] = same ? weld[sorted[i - 1]] : sorted[i];
    }
    // The triangles in bricks (each by its middle), each brick's box around all of its own.
    const size_t nt = tri.size() / 3;
    V lo{1e300, 1e300, 1e300}, hi{-1e300, -1e300, -1e300};
    for (const V& q : v) lo = {std::min(lo.x, q.x), std::min(lo.y, q.y), std::min(lo.z, q.z)}, hi = {std::max(hi.x, q.x), std::max(hi.y, q.y), std::max(hi.z, q.z)};
    if (v.empty()) lo = hi = {0, 0, 0};
    mesh.lo = lo;
    mesh.hi = hi;
    const int nb = std::max(1, std::min(32, int(std::cbrt(double(nt) / 128.0))));
    std::vector<Brick> grid(size_t(nb) * nb * nb);
    const V span{std::max(hi.x - lo.x, 1e-30), std::max(hi.y - lo.y, 1e-30), std::max(hi.z - lo.z, 1e-30)};
    for (uint32_t t = 0; t < nt; ++t) {
        const V a = v[tri[t * 3]], b = v[tri[t * 3 + 1]], d = v[tri[t * 3 + 2]];
        const V tl{std::min({a.x, b.x, d.x}), std::min({a.y, b.y, d.y}), std::min({a.z, b.z, d.z})};
        const V th{std::max({a.x, b.x, d.x}), std::max({a.y, b.y, d.y}), std::max({a.z, b.z, d.z})};
        const V m = mul(add(tl, th), 0.5);
        auto cell = [&](double x, double l, double s) { return std::max(0, std::min(nb - 1, int((x - l) / s * nb))); };
        Brick& b0 = grid[(size_t(cell(m.z, lo.z, span.z)) * nb + cell(m.y, lo.y, span.y)) * nb + cell(m.x, lo.x, span.x)];
        b0.tris.push_back(t);
        b0.lo = {std::min(b0.lo.x, tl.x), std::min(b0.lo.y, tl.y), std::min(b0.lo.z, tl.z)};
        b0.hi = {std::max(b0.hi.x, th.x), std::max(b0.hi.y, th.y), std::max(b0.hi.z, th.z)};
    }
    for (Brick& b : grid)
        if (!b.tris.empty()) mesh.bricks.push_back(std::move(b));
}

// A cutter's polygons ("MPOL1", above) from memory, at p, which it moves past them; false where they are not.
static bool parsePolygons(const char*& p, const char* end, V& centre, std::vector<Polygon>& polys) {
    float c[3];
    uint32_t np = 0;
    if (end - p < 21 || std::memcmp(p, "MPOL1", 5)) return false;
    std::memcpy(c, p + 5, 12);
    std::memcpy(&np, p + 17, 4);
    p += 21;
    polys.assign(np, {});
    for (Polygon& poly : polys) {
        uint32_t k = 0;
        if (end - p < 4) return false;
        std::memcpy(&k, p, 4);
        p += 4;
        if (k > 1000000 || size_t(end - p) < size_t(k) * 12) return false;
        std::vector<float> q(size_t(k) * 3);
        std::memcpy(q.data(), p, q.size() * 4);
        p += q.size() * 4;
        for (uint32_t i = 0; i < k; ++i) poly.p.push_back({q[i * 3], q[i * 3 + 1], q[i * 3 + 2]});
    }
    centre = {c[0], c[1], c[2]};
    return true;
}

// How a curved cutter's cut face is shaded (the kit's _cap_normal): each polygon's kind (0 flat, 1 sphere, 2 cylinder,
// 3 cone), the cutter's radius, height and segments, and its world-to-own matrix (the kit's: rows, a point a row
// vector, translation last). Worked out here: the kit took 16 of a cutter move's 18 s doing it a corner at a time.
struct Shading {
    std::vector<uint8_t> kind;
    double radius = 0, height = 0;
    uint32_t segments = 96;
    double toLocal[16] = {};
};

// A normal at each corner of the cut face's triangles, facing into the cutter: the curved surface's own where the
// triangle is of a curved polygon, the triangle's own where it is of a flat one (3 floats a corner).
static std::vector<float> normalsOf(const std::vector<float>& vertices, const std::vector<uint32_t>& triangles,
                                    const std::vector<uint32_t>& of, const Shading& how) {
    std::vector<float> normals;
    normals.reserve(triangles.size() * 3);
    const double* m = how.toLocal;
    auto corner = [&](uint32_t i) { return V{vertices[i * 3], vertices[i * 3 + 1], vertices[i * 3 + 2]}; };
    auto put = [&](V n) {
        const double length = std::sqrt(dot(n, n));
        n = length > 0 ? mul(n, 1 / length) : n;
        normals.insert(normals.end(), {float(n.x), float(n.y), float(n.z)});
    };
    for (size_t t = 0; t < of.size(); ++t) {
        const uint32_t polygon = of[t];
        const uint8_t kind = polygon < how.kind.size() ? how.kind[polygon] : 0;
        if (kind == 0) {
            const V a = corner(triangles[t * 3]), b = corner(triangles[t * 3 + 1]), c = corner(triangles[t * 3 + 2]);
            const V e = sub(b, a), f = sub(c, a);
            const V n{e.y * f.z - e.z * f.y, e.z * f.x - e.x * f.z, e.x * f.y - e.y * f.x};
            for (int k = 0; k < 3; ++k) put(n);
            continue;
        }
        for (int k = 0; k < 3; ++k) {
            const V w = corner(triangles[t * 3 + k]);
            const V q{w.x * m[0] + w.y * m[4] + w.z * m[8] + m[12], w.x * m[1] + w.y * m[5] + w.z * m[9] + m[13], w.x * m[2] + w.y * m[6] + w.z * m[10] + m[14]};
            V local = q;
            if (kind == 2) {
                local = {q.x, 0, q.z};
            } else if (kind == 3) {
                const double rho = std::hypot(q.x, q.z), slope = how.radius / std::max(how.height, 1e-12);
                if (rho <= 1e-9 * std::max(how.radius, 1e-12)) {
                    const double a = 2 * 3.14159265358979323846 * (polygon + 0.5) / std::max(how.segments, 1u);  // the tip: the side's middle
                    local = {std::cos(a), slope, std::sin(a)};
                } else {
                    local = {q.x / rho, slope, q.z / rho};
                }
            }
            // Into world space by the inverse transpose, turned to face into the cutter.
            put({-(local.x * m[0] + local.y * m[1] + local.z * m[2]), -(local.x * m[4] + local.y * m[5] + local.z * m[6]),
                 -(local.x * m[8] + local.y * m[9] + local.z * m[10])});
        }
    }
    return normals;
}

// The cut face of meshes[0] by the polygons, outside the others ("MCAP1", above); with how != nullptr its normals after
// it (normalsOf); with stats, then its area and bounds (7 doubles: the kit ranks overlapping faces by them).
static std::string cut(const std::vector<Polygon>& polys, V centre, const std::vector<Placed>& meshes, const Shading* how = nullptr,
                       bool stats = false) {
    std::vector<Out> outs(polys.size());
#pragma omp parallel for schedule(dynamic)
    for (int i = 0; i < int(polys.size()); ++i) cutPolygon(polys[i], centre, meshes, outs[i]);
    std::vector<float> vertices;
    std::vector<uint32_t> triangles, of;
    for (uint32_t i = 0; i < outs.size(); ++i) {
        const uint32_t base = uint32_t(vertices.size() / 3);
        const std::vector<float>& v = outs[i].vertices;
        vertices.insert(vertices.end(), v.begin(), v.end());
        for (size_t t = 0; t + 2 < outs[i].triangles.size(); t += 3) {
            // A triangle of no area in single precision (XPU2's surface::normalize of its edges' cross product) left
            // out: a face of such slivers alone, where a part only grazes the cutter, sent XPU2's scene to MoonRay
            // ("no triangle of any area").
            const uint32_t* c = &outs[i].triangles[t];
            const float ax = v[c[0] * 3], ay = v[c[0] * 3 + 1], az = v[c[0] * 3 + 2];
            const float ex = v[c[1] * 3] - ax, ey = v[c[1] * 3 + 1] - ay, ez = v[c[1] * 3 + 2] - az;
            const float fx = v[c[2] * 3] - ax, fy = v[c[2] * 3 + 1] - ay, fz = v[c[2] * 3 + 2] - az;
            const float nx = ey * fz - ez * fy, ny = ez * fx - ex * fz, nz = ex * fy - ey * fx;
            const float l = nx * nx + ny * ny + nz * nz;
            if (!std::isfinite(l) || l <= 0) continue;
            triangles.insert(triangles.end(), {base + c[0], base + c[1], base + c[2]});
            of.push_back(i);
        }
    }
    const uint32_t counts[2] = {uint32_t(vertices.size() / 3), uint32_t(triangles.size() / 3)};
    std::string bytes("MCAP1", 5);
    bytes.append(reinterpret_cast<const char*>(counts), 8);
    bytes.append(reinterpret_cast<const char*>(vertices.data()), vertices.size() * 4);
    bytes.append(reinterpret_cast<const char*>(triangles.data()), triangles.size() * 4);
    bytes.append(reinterpret_cast<const char*>(of.data()), of.size() * 4);
    if (how) {
        const std::vector<float> normals = normalsOf(vertices, triangles, of, *how);
        bytes.append(reinterpret_cast<const char*>(normals.data()), normals.size() * 4);
    }
    if (stats) {
        double numbers[7] = {0, 0, 0, 0, 0, 0, 0};
        auto corner = [&](uint32_t i) { return V{vertices[i * 3], vertices[i * 3 + 1], vertices[i * 3 + 2]}; };
        for (size_t t = 0; t < triangles.size(); t += 3) {
            const V a = corner(triangles[t]), e = sub(corner(triangles[t + 1]), a), f = sub(corner(triangles[t + 2]), a);
            const V n{e.y * f.z - e.z * f.y, e.z * f.x - e.x * f.z, e.x * f.y - e.y * f.x};
            numbers[0] += 0.5 * std::sqrt(dot(n, n));
        }
        if (!vertices.empty()) {
            V lo{1e300, 1e300, 1e300}, hi{-1e300, -1e300, -1e300};
            for (size_t i = 0; i < vertices.size() / 3; ++i) {
                const V q = corner(uint32_t(i));
                lo = {std::min(lo.x, q.x), std::min(lo.y, q.y), std::min(lo.z, q.z)}, hi = {std::max(hi.x, q.x), std::max(hi.y, q.y), std::max(hi.z, q.z)};
            }
            const double box[6] = {lo.x, lo.y, lo.z, hi.x, hi.y, hi.z};
            std::memcpy(numbers + 1, box, sizeof box);
        }
        bytes.append(reinterpret_cast<const char*>(numbers), sizeof numbers);
    }
    return bytes;
}

static int run(int argc, char** argv) {
    if (argc < 5) {
        std::fprintf(stderr, "usage: sdf_bake cap mesh.mmsh cutter.mpol out.mcap [winner.mmsh ...]\n");
        return 2;
    }
    // The mesh cut, then those that win over it where they overlap it (the kit's choice: the smaller cut section); all
    // in world space.
    std::vector<MeshSet> meshes(1 + size_t(argc - 5));
    if (!readMesh(argv[2], meshes[0].v, meshes[0].tri)) return 1;
    for (int i = 5; i < argc; ++i)
        if (!readMesh(argv[i], meshes[i - 4].v, meshes[i - 4].tri)) return 1;
    std::vector<char> shape;
    if (!readFile(argv[3], shape)) return 1;
    const char* p = shape.data();
    V centre;
    std::vector<Polygon> polys;
    if (!parsePolygons(p, shape.data() + shape.size(), centre, polys)) return 1;
    std::vector<Placed> placed(meshes.size());
    for (size_t i = 0; i < meshes.size(); ++i) prepare(meshes[i]), placed[i].mesh = &meshes[i];
    const std::string bytes = cut(polys, centre, placed);
    FILE* o = std::fopen(argv[4], "wb");
    if (!o) return 1;
    std::fwrite(bytes.data(), 1, bytes.size(), o);
    std::fclose(o);
    uint32_t counts[2];
    std::memcpy(counts, bytes.data() + 5, 8);
    std::printf("%u %u\n", counts[0], counts[1]);
    return 0;
}

// ---- Serving the kit ---------------------------------------------------------------------------------------------
//
//   sdf_bake serve
//
// For as long as the kit runs (its pipe stays open): each mesh sent once and kept made ready (welded, in bricks) in its
// own space, and cut as often as asked, wherever it and the cutter stand. A cut face was worked out from the mesh in
// world space, written out, read back and made ready again by a process of its own at each move: 4 to 8 s a part moved
// and 15 to 18 s a cutter moved on 3.2 M triangles (the user, 2026-12-13: "update live while dragging").
//
// Requests on the standard input, each a code of four bytes, a length (uint64) and that many bytes; each answered on
// the standard output the same way:
//   LOAD  uint32 handle, then a mesh ("MMSH1", its own space)        -> "OK  "
//   DROP  uint32 handle                                              -> "OK  "
//   CAP   a cutter ("MPOL1", world space), uint32 count, then for each mesh its uint32 handle and 12 doubles (its matrix
//         by rows, its own space to the world's): the mesh cut first, then those that win over it -> "MCAP" (MCAP1).
//         Then, for a curved cutter, "NRM1", uint32 count and each polygon's kind (a byte), radius and height (doubles),
//         segments (uint32) and the world-to-own matrix (16 doubles, the kit's) -> "MCPN": MCAP1 and its normals
//         (Shading, normalsOf). Either answer ends with the face's area and bounds (7 doubles).
// Anything amiss -> "ERR " and a message.
static bool readAll(void* to, size_t n) { return std::fread(to, 1, n, stdin) == n; }

static void answer(const char* code, const std::string& bytes) {
    const uint64_t n = bytes.size();
    std::fwrite(code, 1, 4, stdout);
    std::fwrite(&n, 8, 1, stdout);
    if (n) std::fwrite(bytes.data(), 1, n, stdout);
    std::fflush(stdout);
}

static int serve() {
    _setmode(_fileno(stdin), _O_BINARY);
    _setmode(_fileno(stdout), _O_BINARY);
    std::map<uint32_t, MeshSet> kept;
    for (;;) {
        char code[4];
        uint64_t n = 0;
        if (!readAll(code, 4) || !readAll(&n, 8)) return 0;  // the kit has gone
        std::vector<char> payload(static_cast<size_t>(n));
        if (n && !readAll(payload.data(), size_t(n))) return 0;
        const char* p = payload.data();
        const char* end = p + payload.size();
        uint32_t handle = 0;
        if (!std::memcmp(code, "LOAD", 4) || !std::memcmp(code, "DROP", 4)) {
            if (payload.size() < 4) {
                answer("ERR ", "short request");
                continue;
            }
            std::memcpy(&handle, p, 4);
            if (!std::memcmp(code, "DROP", 4)) {
                kept.erase(handle);
                answer("OK  ", "");
                continue;
            }
            MeshSet mesh;
            if (!parseMesh(p + 4, payload.size() - 4, mesh.v, mesh.tri)) {
                kept.erase(handle);
                answer("ERR ", "not a mesh");
                continue;
            }
            prepare(mesh);
            kept[handle] = std::move(mesh);
            answer("OK  ", "");
        } else if (!std::memcmp(code, "CAP ", 4)) {
            V centre;
            std::vector<Polygon> polys;
            uint32_t count = 0;
            if (!parsePolygons(p, end, centre, polys) || end - p < 4) {
                answer("ERR ", "not a cutter");
                continue;
            }
            std::memcpy(&count, p, 4);
            p += 4;
            std::vector<Placed> placed(count);
            bool known = count > 0 && size_t(end - p) >= size_t(count) * (4 + 96);
            for (uint32_t i = 0; known && i < count; ++i) {
                std::memcpy(&handle, p, 4);
                std::memcpy(placed[i].m, p + 4, 96);
                p += 100;
                const auto found = kept.find(handle);
                known = found != kept.end();
                if (known) placed[i].mesh = &found->second;
            }
            if (!known) {
                answer("ERR ", "a mesh not sent");
                continue;
            }
            if (p == end) {
                answer("MCAP", cut(polys, centre, placed, nullptr, true));
                continue;
            }
            Shading how;
            uint32_t kinds = 0;
            if (end - p < 8 || std::memcmp(p, "NRM1", 4)) {
                answer("ERR ", "not a shading");
                continue;
            }
            std::memcpy(&kinds, p + 4, 4);
            p += 8;
            if (kinds != polys.size() || size_t(end - p) != size_t(kinds) + 16 + 4 + 128) {
                answer("ERR ", "not a shading");
                continue;
            }
            how.kind.assign(reinterpret_cast<const uint8_t*>(p), reinterpret_cast<const uint8_t*>(p) + kinds);
            p += kinds;
            std::memcpy(&how.radius, p, 8);
            std::memcpy(&how.height, p + 8, 8);
            std::memcpy(&how.segments, p + 16, 4);
            std::memcpy(how.toLocal, p + 20, 128);
            answer("MCPN", cut(polys, centre, placed, &how, true));
        } else {
            answer("ERR ", "unknown request");
        }
    }
}

}  // namespace cap

int main(int argc, char** argv) {
    if (argc >= 2 && std::strcmp(argv[1], "cap") == 0) return cap::run(argc, argv);
    if (argc >= 2 && std::strcmp(argv[1], "serve") == 0) return cap::serve();
    if (argc < 4) {
        std::fprintf(stderr, "usage: sdf_bake mesh.mmsh out.msdf cells [minx miny minz maxx maxy maxz]\n"
                             "       sdf_bake cap mesh.mmsh cutter.mpol out.mcap [winner.mmsh ...]\n"
                             "       sdf_bake serve\n");
        return 2;
    }
    std::vector<V> v;
    std::vector<uint32_t> tri;
    if (!readMesh(argv[1], v, tri)) return 1;
    const uint32_t nt = uint32_t(tri.size() / 3);
    const int cells = std::max(4, std::min(1024, std::atoi(argv[3])));
    V lo{1e300, 1e300, 1e300}, hi{-1e300, -1e300, -1e300};
    for (const V& p : v) lo = {std::min(lo.x, p.x), std::min(lo.y, p.y), std::min(lo.z, p.z)}, hi = {std::max(hi.x, p.x), std::max(hi.y, p.y), std::max(hi.z, p.z)};
    if (argc >= 10) lo = {std::atof(argv[4]), std::atof(argv[5]), std::atof(argv[6])}, hi = {std::atof(argv[7]), std::atof(argv[8]), std::atof(argv[9])};
    const double longest = std::max({hi.x - lo.x, hi.y - lo.y, hi.z - lo.z, 1e-9});
    const double h = longest / cells;
    const int band = 3;
    if (argc < 10) lo = sub(lo, {band * h, band * h, band * h}), hi = add(hi, {band * h, band * h, band * h});
    const int n[3] = {int(std::ceil((hi.x - lo.x) / h)) + 1, int(std::ceil((hi.y - lo.y) / h)) + 1, int(std::ceil((hi.z - lo.z) / h)) + 1};
    const size_t count = size_t(n[0]) * n[1] * n[2];
    auto at = [&](int i, int j, int k) { return V{lo.x + i * h, lo.y + j * h, lo.z + k * h}; };
    std::vector<float> dist(count, float(band * h));
    // Near each triangle, the distance to it.
    for (uint32_t t = 0; t < nt; ++t) {
        const V a = v[tri[t * 3]], b = v[tri[t * 3 + 1]], c = v[tri[t * 3 + 2]];
        const V tl{std::min({a.x, b.x, c.x}), std::min({a.y, b.y, c.y}), std::min({a.z, b.z, c.z})};
        const V th{std::max({a.x, b.x, c.x}), std::max({a.y, b.y, c.y}), std::max({a.z, b.z, c.z})};
        const int i0 = std::max(0, int(std::floor((tl.x - lo.x) / h)) - band), i1 = std::min(n[0] - 1, int(std::ceil((th.x - lo.x) / h)) + band);
        const int j0 = std::max(0, int(std::floor((tl.y - lo.y) / h)) - band), j1 = std::min(n[1] - 1, int(std::ceil((th.y - lo.y) / h)) + band);
        const int k0 = std::max(0, int(std::floor((tl.z - lo.z) / h)) - band), k1 = std::min(n[2] - 1, int(std::ceil((th.z - lo.z) / h)) + band);
        for (int k = k0; k <= k1; ++k)
            for (int j = j0; j <= j1; ++j)
                for (int i = i0; i <= i1; ++i) {
                    float& d = dist[(size_t(k) * n[1] + j) * n[0] + i];
                    const float e = float(std::sqrt(distance2(at(i, j, k), a, b, c)));
                    if (e < d) d = e;
                }
    }
    // Inside or out: each row along X, the X where it crosses each triangle, an odd count before a point inside. The
    // row is nudged off the grid by a tiny fraction of a cell so that it does not run along an edge.
    std::vector<std::vector<uint32_t>> rows(size_t(n[1]) * n[2]);
    for (uint32_t t = 0; t < nt; ++t) {
        const V a = v[tri[t * 3]], b = v[tri[t * 3 + 1]], c = v[tri[t * 3 + 2]];
        const int j0 = std::max(0, int(std::floor((std::min({a.y, b.y, c.y}) - lo.y) / h))), j1 = std::min(n[1] - 1, int(std::ceil((std::max({a.y, b.y, c.y}) - lo.y) / h)));
        const int k0 = std::max(0, int(std::floor((std::min({a.z, b.z, c.z}) - lo.z) / h))), k1 = std::min(n[2] - 1, int(std::ceil((std::max({a.z, b.z, c.z}) - lo.z) / h)));
        for (int k = k0; k <= k1; ++k)
            for (int j = j0; j <= j1; ++j) rows[size_t(k) * n[1] + j].push_back(t);
    }
#pragma omp parallel for schedule(dynamic)
    for (int r = 0; r < n[1] * n[2]; ++r) {
        const int j = r % n[1], k = r / n[1];
        const double y = lo.y + j * h + 1.234567e-4 * h, z = lo.z + k * h + 2.345678e-4 * h;
        std::vector<double> xs;
        for (uint32_t t : rows[r]) {
            const V a = v[tri[t * 3]], b = v[tri[t * 3 + 1]], c = v[tri[t * 3 + 2]];
            // Where the line (y, z) meets the triangle's shadow on the YZ plane: barycentric there.
            const double d = (b.y - a.y) * (c.z - a.z) - (c.y - a.y) * (b.z - a.z);
            if (std::fabs(d) < 1e-30) continue;
            const double u = ((y - a.y) * (c.z - a.z) - (c.y - a.y) * (z - a.z)) / d;
            const double w = ((b.y - a.y) * (z - a.z) - (y - a.y) * (b.z - a.z)) / d;
            if (u < 0 || w < 0 || u + w > 1) continue;
            xs.push_back(a.x + u * (b.x - a.x) + w * (c.x - a.x));
        }
        std::sort(xs.begin(), xs.end());
        size_t next = 0;
        bool inside = false;
        for (int i = 0; i < n[0]; ++i) {
            const double x = lo.x + i * h;
            while (next < xs.size() && xs[next] < x) inside = !inside, ++next;
            float& d = dist[(size_t(k) * n[1] + j) * n[0] + i];
            if (inside) d = -d;
        }
    }
    FILE* o = std::fopen(argv[2], "wb");
    if (!o) return 1;
    const uint32_t un[3] = {uint32_t(n[0]), uint32_t(n[1]), uint32_t(n[2])};
    const float toGrid[12] = {float(1 / h), 0, 0, float(-lo.x / h), 0, float(1 / h), 0, float(-lo.y / h), 0, 0, float(1 / h), float(-lo.z / h)};
    std::fwrite("MSDF1", 1, 5, o);
    std::fwrite(un, 4, 3, o);
    std::fwrite(toGrid, 4, 12, o);
    std::fwrite(dist.data(), 4, dist.size(), o);
    std::fclose(o);
    std::printf("%d %d %d\n", n[0], n[1], n[2]);
    return 0;
}

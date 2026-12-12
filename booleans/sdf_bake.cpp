// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
//
// A mesh's signed distance field on a grid, for render booleans (booleans/sdf_booleans.h): the field of a Render
// Boolean's own mesh (Use Surface), and of each mesh a cutter cuts over the cutter's reach (its cut faces' inside).
//
//   sdf_bake <mesh.mmsh> <out.msdf> <cells along the longest side> [minx miny minz maxx maxy maxz]
//   sdf_bake --batch <jobs.txt>
//   sdf_bake --meet <jobs.txt>   (where two meshes come within a reach of each other: see meetBatch)
//   sdf_bake --fillet <jobs.txt> (geometric fillets where two meshes cross: see filletBatch)
//
// A batch: one bake a line, its arguments as above separated by tabs (paths may hold spaces), baked side by side on
// every processor thread, as many at once as half the free memory holds by each grid's size (rounded edges where
// meshes meet asked for a hundred bakes one program at a time in the user's Hyundai, 2026-12-11, three minutes).
// Prints each line's result: "ok <line>" or "failed <line>".
//
// The mesh: "MMSH1", vertex and triangle counts (uint32), the vertices (3 floats each, world space), the triangles (3
// uint32 each). The region: the mesh's bounds with three cells around them, or the box given. Inside or out by the
// crossings of each grid row along X with the triangles (a watertight mesh: an odd count before a point is inside);
// within three cells of a triangle the exact distance to the nearest one, beyond it three cells. Negative inside.
// Written as sdf_booleans.h's GridFile reads it.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include <atomic>
#include <condition_variable>
#include <fstream>
#include <map>
#include <unordered_map>
#include <mutex>
#include <string>
#include <thread>
#include <omp.h>
#if defined(_WIN32)
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#endif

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

static int bakeOne(int argc, char** argv) {
    if (argc < 4) {
        std::fprintf(stderr, "usage: sdf_bake mesh.mmsh out.msdf cells [minx miny minz maxx maxy maxz]\n");
        return 2;
    }
    FILE* f = std::fopen(argv[1], "rb");
    if (!f) return 1;
    char magic[5];
    uint32_t nv = 0, nt = 0;
    if (std::fread(magic, 1, 5, f) != 5 || std::memcmp(magic, "MMSH1", 5) || std::fread(&nv, 4, 1, f) != 1 || std::fread(&nt, 4, 1, f) != 1) return 1;
    std::vector<float> vf(size_t(nv) * 3);
    std::vector<uint32_t> tri(size_t(nt) * 3);
    if (std::fread(vf.data(), 4, vf.size(), f) != vf.size() || std::fread(tri.data(), 4, tri.size(), f) != tri.size()) return 1;
    std::fclose(f);
    std::vector<V> v(nv);
    for (uint32_t i = 0; i < nv; ++i) v[i] = {vf[i * 3], vf[i * 3 + 1], vf[i * 3 + 2]};
    for (uint32_t t : tri)
        if (t >= nv) return 1;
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

// What a bake's grid will take, in bytes: from its region and cells where given, else its cells on every side (an
// upper bound: a mesh's own bounds, three cells about them).
static double gridBytes(const std::vector<std::string>& a) {
    const int cells = a.size() > 2 ? std::max(4, std::min(1024, std::atoi(a[2].c_str()))) : 1024;
    if (a.size() < 9) return 4.0 * std::pow(cells + 7.0, 3.0);
    double e[3];
    for (int k = 0; k < 3; ++k) e[k] = std::fabs(std::atof(a[6 + k].c_str()) - std::atof(a[3 + k].c_str()));
    const double longest = std::max({e[0], e[1], e[2], 1e-9}), h = longest / cells;
    return 4.0 * (e[0] / h + 2) * (e[1] / h + 2) * (e[2] / h + 2);
}

static double freeBytes() {
#if defined(_WIN32)
    MEMORYSTATUSEX m{};
    m.dwLength = sizeof(m);
    if (GlobalMemoryStatusEx(&m)) return double(m.ullAvailPhys);
#endif
    return 8.0 * (1ull << 30);
}

// ---- Where two meshes meet: sdf_bake --meet <jobs.txt> ------------------------------------------------------------
// Each line: mesh A, mesh B (.mmsh, tab separated) and a reach. Prints, a line each in order, "meet minx miny minz maxx
// maxy maxz", the box about the triangles of each that come within the reach of the other (exactly: the distance
// between two triangles, crossing ones none), or "none". Rounded edges where meshes meet baked the overlap of the two
// meshes' bounds; in a car every panel's bounds overlap the body's, so a hundred grids of hundreds of megabytes were
// baked for pairs that mostly never touch (the user's Hyundai, 2026-12-11).
struct Mesh {
    std::vector<V> v;
    std::vector<uint32_t> tri;
    bool ok = false;
};
static Mesh loadMesh(const std::string& path) {
    Mesh m;
    FILE* f = std::fopen(path.c_str(), "rb");
    if (!f) return m;
    char magic[5];
    uint32_t nv = 0, nt = 0;
    bool good = std::fread(magic, 1, 5, f) == 5 && !std::memcmp(magic, "MMSH1", 5) && std::fread(&nv, 4, 1, f) == 1 && std::fread(&nt, 4, 1, f) == 1;
    std::vector<float> vf;
    if (good) {
        vf.resize(size_t(nv) * 3);
        m.tri.resize(size_t(nt) * 3);
        good = std::fread(vf.data(), 4, vf.size(), f) == vf.size() && std::fread(m.tri.data(), 4, m.tri.size(), f) == m.tri.size();
    }
    std::fclose(f);
    if (!good) return m;
    m.v.resize(nv);
    for (uint32_t i = 0; i < nv; ++i) m.v[i] = {vf[i * 3], vf[i * 3 + 1], vf[i * 3 + 2]};
    for (uint32_t t : m.tri)
        if (t >= nv) return m;
    m.ok = true;
    return m;
}
static V cross(V a, V b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
static double clamp01(double x) { return x < 0 ? 0 : x > 1 ? 1 : x; }
// Squared distance between segments pq and rs (Ericson 5.1.9).
static double segments2(V p1, V q1, V p2, V q2) {
    const V d1 = sub(q1, p1), d2 = sub(q2, p2), r = sub(p1, p2);
    const double a = dot(d1, d1), e = dot(d2, d2), f = dot(d2, r);
    double s = 0, t = 0;
    if (a <= 1e-30 && e <= 1e-30) return dot(r, r);
    if (a <= 1e-30) t = clamp01(f / e);
    else {
        const double c = dot(d1, r);
        if (e <= 1e-30) s = clamp01(-c / a);
        else {
            const double b = dot(d1, d2), denom = a * e - b * b;
            s = denom > 1e-30 ? clamp01((b * f - c * e) / denom) : 0.0;
            t = (b * s + f) / e;
            if (t < 0) t = 0, s = clamp01(-c / a);
            else if (t > 1) t = 1, s = clamp01((b - c) / a);
        }
    }
    const V d = sub(add(p1, mul(d1, s)), add(p2, mul(d2, t)));
    return dot(d, d);
}
// Does segment pq cross triangle abc?
static bool crosses(V p, V q, V a, V b, V c) {
    const V n = cross(sub(b, a), sub(c, a));
    const double dp = dot(n, sub(p, a)), dq = dot(n, sub(q, a));
    if ((dp > 0 && dq > 0) || (dp < 0 && dq < 0) || dp == dq) return false;
    const V x = add(p, mul(sub(q, p), dp / (dp - dq)));
    const V e0 = cross(sub(b, a), sub(x, a)), e1 = cross(sub(c, b), sub(x, b)), e2 = cross(sub(a, c), sub(x, c));
    return dot(e0, n) >= 0 && dot(e1, n) >= 0 && dot(e2, n) >= 0;
}
static double triangles2(const V* t, const V* u) {
    for (int i = 0; i < 3; ++i)
        if (crosses(t[i], t[(i + 1) % 3], u[0], u[1], u[2]) || crosses(u[i], u[(i + 1) % 3], t[0], t[1], t[2])) return 0.0;
    double best = 1e300;
    for (int i = 0; i < 3; ++i) {
        best = std::min({best, distance2(t[i], u[0], u[1], u[2]), distance2(u[i], t[0], t[1], t[2])});
        for (int j = 0; j < 3; ++j) best = std::min(best, segments2(t[i], t[(i + 1) % 3], u[j], u[(j + 1) % 3]));
    }
    return best;
}
static std::string meetOne(const Mesh& A, const Mesh& B, double reach) {
    auto bounds = [](const Mesh& m, V& lo, V& hi) {
        lo = {1e300, 1e300, 1e300}, hi = {-1e300, -1e300, -1e300};
        for (const V& p : m.v) lo = {std::min(lo.x, p.x), std::min(lo.y, p.y), std::min(lo.z, p.z)}, hi = {std::max(hi.x, p.x), std::max(hi.y, p.y), std::max(hi.z, p.z)};
    };
    V alo, ahi, blo, bhi;
    bounds(A, alo, ahi), bounds(B, blo, bhi);
    // Only where each is within reach of the other's bounds.
    const V lo{std::max(alo.x, blo.x) - reach, std::max(alo.y, blo.y) - reach, std::max(alo.z, blo.z) - reach};
    const V hi{std::min(ahi.x, bhi.x) + reach, std::min(ahi.y, bhi.y) + reach, std::min(ahi.z, bhi.z) + reach};
    if (lo.x > hi.x || lo.y > hi.y || lo.z > hi.z) return "none";
    const double extent = std::max({hi.x - lo.x, hi.y - lo.y, hi.z - lo.z, 1e-9});
    const double cell = std::max(reach, extent / 256.0);
    const int n[3] = {int((hi.x - lo.x) / cell) + 1, int((hi.y - lo.y) / cell) + 1, int((hi.z - lo.z) / cell) + 1};
    struct Box { int i0, i1, j0, j1, k0, k1; };
    auto boxOf = [&](const Mesh& m, uint32_t t, Box& b) {
        const V a = m.v[m.tri[t * 3]], c = m.v[m.tri[t * 3 + 1]], d = m.v[m.tri[t * 3 + 2]];
        const double x0 = std::min({a.x, c.x, d.x}) - reach, x1 = std::max({a.x, c.x, d.x}) + reach;
        const double y0 = std::min({a.y, c.y, d.y}) - reach, y1 = std::max({a.y, c.y, d.y}) + reach;
        const double z0 = std::min({a.z, c.z, d.z}) - reach, z1 = std::max({a.z, c.z, d.z}) + reach;
        if (x1 < lo.x || x0 > hi.x || y1 < lo.y || y0 > hi.y || z1 < lo.z || z0 > hi.z) return false;
        b = {std::max(0, int((x0 - lo.x) / cell)), std::min(n[0] - 1, int((x1 - lo.x) / cell)), std::max(0, int((y0 - lo.y) / cell)),
             std::min(n[1] - 1, int((y1 - lo.y) / cell)), std::max(0, int((z0 - lo.z) / cell)), std::min(n[2] - 1, int((z1 - lo.z) / cell))};
        return true;
    };
    std::unordered_map<uint64_t, std::vector<uint32_t>> grid;
    const uint32_t nb = uint32_t(B.tri.size() / 3);
    for (uint32_t t = 0; t < nb; ++t) {
        Box b;
        if (!boxOf(B, t, b)) continue;
        for (int k = b.k0; k <= b.k1; ++k)
            for (int j = b.j0; j <= b.j1; ++j)
                for (int i = b.i0; i <= b.i1; ++i) grid[(uint64_t(k) * n[1] + j) * n[0] + i].push_back(t);
    }
    if (grid.empty()) return "none";
    std::vector<uint32_t> seen(nb, ~0u);
    std::vector<char> nearB(nb, 0);
    V mlo{1e300, 1e300, 1e300}, mhi{-1e300, -1e300, -1e300};
    auto grow = [&](const Mesh& m, uint32_t t) {
        for (int c = 0; c < 3; ++c) {
            const V p = m.v[m.tri[t * 3 + c]];
            mlo = {std::min(mlo.x, p.x), std::min(mlo.y, p.y), std::min(mlo.z, p.z)}, mhi = {std::max(mhi.x, p.x), std::max(mhi.y, p.y), std::max(mhi.z, p.z)};
        }
    };
    const double reach2 = reach * reach;
    bool any = false;
    const uint32_t na = uint32_t(A.tri.size() / 3);
    for (uint32_t t = 0; t < na; ++t) {
        Box b;
        if (!boxOf(A, t, b)) continue;
        const V ta[3] = {A.v[A.tri[t * 3]], A.v[A.tri[t * 3 + 1]], A.v[A.tri[t * 3 + 2]]};
        bool touching = false;
        for (int k = b.k0; k <= b.k1; ++k)
            for (int j = b.j0; j <= b.j1; ++j)
                for (int i = b.i0; i <= b.i1; ++i) {
                    auto found = grid.find((uint64_t(k) * n[1] + j) * n[0] + i);
                    if (found == grid.end()) continue;
                    for (uint32_t u : found->second) {
                        if (seen[u] == t) continue;
                        seen[u] = t;
                        if (nearB[u] && touching) continue;
                        const V tb[3] = {B.v[B.tri[u * 3]], B.v[B.tri[u * 3 + 1]], B.v[B.tri[u * 3 + 2]]};
                        if (triangles2(ta, tb) <= reach2) {
                            touching = true;
                            if (!nearB[u]) nearB[u] = 1, grow(B, u);
                        }
                    }
                }
        if (touching) any = true, grow(A, t);
    }
    if (!any) return "none";
    char line[256];
    std::snprintf(line, sizeof(line), "meet %.9g %.9g %.9g %.9g %.9g %.9g", mlo.x, mlo.y, mlo.z, mhi.x, mhi.y, mhi.z);
    return line;
}
static int meetBatch(const char* list) {
    std::ifstream in(list);
    if (!in) return 1;
    std::vector<std::vector<std::string>> jobs;
    std::map<std::string, Mesh> meshes;
    for (std::string line; std::getline(in, line);) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (line.empty()) continue;
        std::vector<std::string> fields;
        size_t at = 0;
        for (size_t tab; (tab = line.find('\t', at)) != std::string::npos; at = tab + 1) fields.push_back(line.substr(at, tab - at));
        fields.push_back(line.substr(at));
        if (fields.size() < 3) return 1;
        meshes[fields[0]], meshes[fields[1]];
        jobs.push_back(fields);
    }
    std::vector<std::string> paths;
    for (auto& m : meshes) paths.push_back(m.first);
#pragma omp parallel for schedule(dynamic)
    for (int i = 0; i < int(paths.size()); ++i) meshes[paths[i]] = loadMesh(paths[i]);  // the keys exist: no rehash
    std::vector<std::string> result(jobs.size());
#pragma omp parallel for schedule(dynamic)
    for (int i = 0; i < int(jobs.size()); ++i) {
        const Mesh& a = meshes.at(jobs[i][0]);
        const Mesh& b = meshes.at(jobs[i][1]);
        result[i] = a.ok && b.ok ? meetOne(a, b, std::atof(jobs[i][2].c_str())) : "failed";
    }
    for (auto& r : result) std::printf("%s\n", r.c_str());
    return 0;
}

// ---- Geometric fillets where two meshes cross: sdf_bake --fillet <jobs.txt> --------------------------------------
// Each line: mesh A, mesh B (.mmsh), the fillet's radius and the file to write (tab separated). Where A's and B's
// triangles cross, the curve they cross along; along it a ball of the radius rolled in the valley outside both (where
// each one's outward normal points), touching each surface, and the strip of the ball's surface between the two touches
// as quads: their normals the two surfaces' own where they touch, turning between. Written as
//   "MFIL1", vertex count, quad count (uint32), the vertices (3 floats), their normals (3 floats), the quads (4 uint32),
//   then per quad its side (uint8: 0 A, 1 B) and the triangle of that side it touches (uint32),
// or with no quads where they do not cross. Prints "ok <quads>" or "failed" a line each. Rounded edges where meshes meet
// were a distance grid baked for each mesh over their meeting, read by every ray near it; a fillet is geometry once.
struct Hit {
    V p;
    double s, t;  // barycentric of the closest point (p = a + s (b - a) + t (c - a))
};
static Hit closest(V p, V a, V b, V c) {
    const V ab = sub(b, a), ac = sub(c, a), ap = sub(p, a);
    const double d1 = dot(ab, ap), d2 = dot(ac, ap);
    if (d1 <= 0 && d2 <= 0) return {a, 0, 0};
    const V bp = sub(p, b);
    const double d3 = dot(ab, bp), d4 = dot(ac, bp);
    if (d3 >= 0 && d4 <= d3) return {b, 1, 0};
    const double vc = d1 * d4 - d3 * d2;
    if (vc <= 0 && d1 >= 0 && d3 <= 0) {
        const double v = d1 / (d1 - d3);
        return {add(a, mul(ab, v)), v, 0};
    }
    const V cp = sub(p, c);
    const double d5 = dot(ab, cp), d6 = dot(ac, cp);
    if (d6 >= 0 && d5 <= d6) return {c, 0, 1};
    const double vb = d5 * d2 - d1 * d6;
    if (vb <= 0 && d2 >= 0 && d6 <= 0) {
        const double w = d2 / (d2 - d6);
        return {add(a, mul(ac, w)), 0, w};
    }
    const double va = d3 * d6 - d5 * d4;
    if (va <= 0 && (d4 - d3) >= 0 && (d5 - d6) >= 0) {
        const double w = (d4 - d3) / ((d4 - d3) + (d5 - d6));
        return {add(b, mul(sub(c, b), w)), 1 - w, w};
    }
    const double denom = 1.0 / (va + vb + vc), v = vb * denom, w = vc * denom;
    return {add(a, add(mul(ab, v), mul(ac, w))), v, w};
}
static V unit(V v) {
    const double l = std::sqrt(dot(v, v));
    return l > 1e-30 ? mul(v, 1.0 / l) : V{0, 0, 1};
}
// A mesh with its vertex normals (area weighted: the shading Modo gives a smooth mesh) and a grid of its triangles.
struct Shaped {
    const Mesh* m;
    std::vector<V> n;
    V lo, hi;
    double cell;
    int dim[3];
    std::unordered_map<uint64_t, std::vector<uint32_t>> grid;
    void make(const Mesh& mesh, V glo, V ghi, double c) {
        m = &mesh, lo = glo, hi = ghi, cell = c;
        for (int k = 0; k < 3; ++k) dim[k] = int(((&hi.x)[k] - (&lo.x)[k]) / cell) + 1;
        const uint32_t nt = uint32_t(mesh.tri.size() / 3);
        // Each triangle corner's normal: the faces about its point within the smoothing angle of its own (40 degrees,
        // Modo's default), area weighted, so that hard edges stay hard (a cube's corners averaged over three faces
        // turned its fillets inward).
        std::vector<V> face(nt);
        std::vector<std::vector<uint32_t>> about(mesh.v.size());
        for (uint32_t t = 0; t < nt; ++t) {
            const uint32_t* i = &mesh.tri[t * 3];
            face[t] = cross(sub(mesh.v[i[1]], mesh.v[i[0]]), sub(mesh.v[i[2]], mesh.v[i[0]]));
            for (int c3 = 0; c3 < 3; ++c3) about[i[c3]].push_back(t);
        }
        const double smoothing = std::cos(40.0 * 3.14159265358979323846 / 180.0);
        n.assign(mesh.tri.size(), V{0, 0, 0});
        for (uint32_t t = 0; t < nt; ++t) {
            const V own = unit(face[t]);
            for (int c3 = 0; c3 < 3; ++c3) {
                V sum{0, 0, 0};
                for (uint32_t u : about[mesh.tri[t * 3 + c3]])
                    if (u == t || dot(unit(face[u]), own) >= smoothing) sum = add(sum, face[u]);
                n[t * 3 + c3] = sum;
            }
        }
        for (uint32_t t = 0; t < nt; ++t) {
            int b[6];
            if (!cells(t, 0.0, b)) continue;
            for (int z = b[4]; z <= b[5]; ++z)
                for (int y = b[2]; y <= b[3]; ++y)
                    for (int x = b[0]; x <= b[1]; ++x) grid[key(x, y, z)].push_back(t);
        }
        // Outward: a closed mesh wound inside out (its volume negative) has its normals turned, so that the fillet
        // fills the valley outside it and not inside.
        double volume = 0;
        for (uint32_t t = 0; t < nt; ++t) {
            const uint32_t* i = &mesh.tri[t * 3];
            volume += dot(mesh.v[i[0]], cross(mesh.v[i[1]], mesh.v[i[2]]));
        }
        // Only a closed mesh (each edge two triangles') has a volume to go by; an open one keeps its winding.
        std::unordered_map<uint64_t, int> edges;
        for (uint32_t t = 0; t < nt; ++t)
            for (int e = 0; e < 3; ++e) {
                const uint64_t a = mesh.tri[t * 3 + e], b = mesh.tri[t * 3 + (e + 1) % 3];
                ++edges[std::min(a, b) << 32 | std::max(a, b)];
            }
        bool closed = !edges.empty();
        for (auto& e : edges) closed = closed && e.second == 2;
        const double sign = closed && volume < 0 ? -1.0 : 1.0;
        for (V& v : n) v = mul(unit(v), sign);
    }
    uint64_t key(int x, int y, int z) const { return (uint64_t(z) * dim[1] + y) * dim[0] + x; }
    bool box(V a, V b, double grow, int* out) const {
        const double l[3] = {a.x - grow, a.y - grow, a.z - grow}, h[3] = {b.x + grow, b.y + grow, b.z + grow};
        for (int k = 0; k < 3; ++k) {
            if (h[k] < (&lo.x)[k] || l[k] > (&hi.x)[k]) return false;
            out[2 * k] = std::max(0, int((l[k] - (&lo.x)[k]) / cell));
            out[2 * k + 1] = std::min(dim[k] - 1, int((h[k] - (&lo.x)[k]) / cell));
        }
        return true;
    }
    bool cells(uint32_t t, double grow, int* out) const {
        const V a = m->v[m->tri[t * 3]], b = m->v[m->tri[t * 3 + 1]], c = m->v[m->tri[t * 3 + 2]];
        return box({std::min({a.x, b.x, c.x}), std::min({a.y, b.y, c.y}), std::min({a.z, b.z, c.z})},
                   {std::max({a.x, b.x, c.x}), std::max({a.y, b.y, c.y}), std::max({a.z, b.z, c.z})}, grow, out);
    }
    V normal(uint32_t t, double s, double w) const {
        const V* c = &n[t * 3];
        return unit(add(mul(c[0], 1 - s - w), add(mul(c[1], s), mul(c[2], w))));
    }
    // The nearest point of the mesh to p within reach, its triangle and normal there; false if none is.
    bool nearest(V p, double reach, V& at, uint32_t& tri, V& nrm) const {
        int b[6];
        if (!box(p, p, reach, b)) return false;
        double best = reach * reach;
        bool found = false;
        for (int z = b[4]; z <= b[5]; ++z)
            for (int y = b[2]; y <= b[3]; ++y)
                for (int x = b[0]; x <= b[1]; ++x) {
                    auto f = grid.find(key(x, y, z));
                    if (f == grid.end()) continue;
                    for (uint32_t t : f->second) {
                        const Hit h = closest(p, m->v[m->tri[t * 3]], m->v[m->tri[t * 3 + 1]], m->v[m->tri[t * 3 + 2]]);
                        const V d = sub(h.p, p);
                        if (dot(d, d) < best) best = dot(d, d), found = true, at = h.p, tri = t, nrm = normal(t, h.s, h.t);
                    }
                }
        return found;
    }
};
// Where segment pq crosses triangle abc: the point, true if it does.
static bool crossing(V p, V q, V a, V b, V c, V& x) {
    const V n = cross(sub(b, a), sub(c, a));
    const double dp = dot(n, sub(p, a)), dq = dot(n, sub(q, a));
    if ((dp > 0 && dq > 0) || (dp < 0 && dq < 0) || dp == dq) return false;
    x = add(p, mul(sub(q, p), dp / (dp - dq)));
    // Inside by its barycentric coordinates, a hair past the edges: a crossing on an edge two triangles share is
    // otherwise lost to both by rounding, and the curve breaks there (two crossing spheres fell into 2-5 point pieces).
    const V e0 = cross(sub(b, a), sub(x, a)), e1 = cross(sub(c, b), sub(x, b)), e2 = cross(sub(a, c), sub(x, c));
    const double tolerance = -1e-9 * dot(n, n);
    return dot(e0, n) >= tolerance && dot(e1, n) >= tolerance && dot(e2, n) >= tolerance;
}
struct Strip {
    std::vector<float> v, n;
    std::vector<uint32_t> quads, tris;
    std::vector<uint8_t> sides;
};
// Each mesh's own rounded edges (its MoonRay tab): their width and the angle past which an edge rounds (round_core.h).
struct Rounding {
    double width = 0, angle = 40.0 * 3.14159265358979323846 / 180.0;
};
static bool filletOne(const Mesh& A, const Mesh& B, double r, Strip& out, Rounding roundA = {}, Rounding roundB = {}) {
    auto bounds = [](const Mesh& m, V& lo, V& hi) {
        lo = {1e300, 1e300, 1e300}, hi = {-1e300, -1e300, -1e300};
        for (const V& p : m.v) lo = {std::min(lo.x, p.x), std::min(lo.y, p.y), std::min(lo.z, p.z)}, hi = {std::max(hi.x, p.x), std::max(hi.y, p.y), std::max(hi.z, p.z)};
    };
    V alo, ahi, blo, bhi;
    bounds(A, alo, ahi), bounds(B, blo, bhi);
    const double pad = 3 * r;
    const V lo{std::max(alo.x, blo.x) - pad, std::max(alo.y, blo.y) - pad, std::max(alo.z, blo.z) - pad};
    const V hi{std::min(ahi.x, bhi.x) + pad, std::min(ahi.y, bhi.y) + pad, std::min(ahi.z, bhi.z) + pad};
    if (lo.x > hi.x || lo.y > hi.y || lo.z > hi.z) return true;
    const double extent = std::max({hi.x - lo.x, hi.y - lo.y, hi.z - lo.z, 1e-9});
    const double cell = std::max(r, extent / 256.0);
    Shaped sa, sb;
    sa.make(A, lo, hi, cell), sb.make(B, lo, hi, cell);
    // The crossing segments, each with the triangles it lies on.
    struct Seg { V p, q; uint32_t ta, tb; };
    std::vector<Seg> segs;
    std::vector<uint32_t> seen(B.tri.size() / 3, ~0u);
    const uint32_t na = uint32_t(A.tri.size() / 3);
    for (uint32_t t = 0; t < na; ++t) {
        int b[6];
        if (!sa.cells(t, 0.0, b)) continue;
        const V ta[3] = {A.v[A.tri[t * 3]], A.v[A.tri[t * 3 + 1]], A.v[A.tri[t * 3 + 2]]};
        for (int z = b[4]; z <= b[5]; ++z)
            for (int y = b[2]; y <= b[3]; ++y)
                for (int x = b[0]; x <= b[1]; ++x) {
                    auto f = sb.grid.find(sb.key(x, y, z));
                    if (f == sb.grid.end()) continue;
                    for (uint32_t u : f->second) {
                        if (seen[u] == t) continue;
                        seen[u] = t;
                        const V tb[3] = {B.v[B.tri[u * 3]], B.v[B.tri[u * 3 + 1]], B.v[B.tri[u * 3 + 2]]};
                        V pts[6];
                        int k = 0;
                        for (int e = 0; e < 3 && k < 6; ++e) {
                            V x0;
                            if (crossing(ta[e], ta[(e + 1) % 3], tb[0], tb[1], tb[2], x0)) pts[k++] = x0;
                            if (crossing(tb[e], tb[(e + 1) % 3], ta[0], ta[1], ta[2], x0)) pts[k++] = x0;
                        }
                        if (k < 2) continue;
                        // The two points furthest apart: the segment's ends.
                        int i0 = 0, i1 = 1;
                        double spread = -1;
                        for (int i = 0; i < k; ++i)
                            for (int j = i + 1; j < k; ++j) {
                                const V d = sub(pts[i], pts[j]);
                                if (dot(d, d) > spread) spread = dot(d, d), i0 = i, i1 = j;
                            }
                        if (spread <= 1e-24) continue;
                        segs.push_back({pts[i0], pts[i1], t, u});
                    }
                }
    }
    if (segs.empty()) return true;
    // Chained into curves by their ends (welded within a millionth of the meeting's size).
    const double weld = extent * 1e-6;
    auto endKey = [&](V p) {
        const int64_t x = int64_t(std::floor((p.x - lo.x) / weld)), y = int64_t(std::floor((p.y - lo.y) / weld)), z = int64_t(std::floor((p.z - lo.z) / weld));
        return (uint64_t(x) * 73856093ull) ^ (uint64_t(y) * 19349663ull) ^ (uint64_t(z) * 83492791ull);
    };
    std::unordered_map<uint64_t, std::vector<std::pair<uint32_t, int>>> ends;
    for (uint32_t i = 0; i < segs.size(); ++i) ends[endKey(segs[i].p)].push_back({i, 0}), ends[endKey(segs[i].q)].push_back({i, 1});
    std::vector<char> used(segs.size(), 0);
    // Each curve: its points, and the crossing segment from each point to the next (its two triangles).
    std::vector<std::vector<V>> curves;
    std::vector<std::vector<uint32_t>> curveSegs;
    auto nextFrom = [&](V p) -> std::pair<int, int> {
        auto f = ends.find(endKey(p));
        if (f == ends.end()) return {-1, 0};
        for (auto& e : f->second)
            if (!used[e.first]) return {int(e.first), e.second};
        return {-1, 0};
    };
    for (uint32_t s0 = 0; s0 < segs.size(); ++s0) {
        if (used[s0]) continue;
        used[s0] = 1;
        std::vector<V> forward{segs[s0].q}, backward{segs[s0].p};
        std::vector<uint32_t> forwardSegs{s0}, backwardSegs;
        for (int way = 0; way < 2; ++way) {
            std::vector<V>& side = way ? backward : forward;
            std::vector<uint32_t>& sideSegs = way ? backwardSegs : forwardSegs;
            for (;;) {
                auto [i, end] = nextFrom(side.back());
                if (i < 0) break;
                used[i] = 1;
                side.push_back(end == 0 ? segs[i].q : segs[i].p);
                sideSegs.push_back(uint32_t(i));
            }
        }
        std::vector<V> curve(backward.rbegin(), backward.rend());
        curve.insert(curve.end(), forward.begin(), forward.end());
        std::vector<uint32_t> along(backwardSegs.rbegin(), backwardSegs.rend());
        along.insert(along.end(), forwardSegs.begin(), forwardSegs.end());
        curves.push_back(curve);
        curveSegs.push_back(along);
    }
    // Each curve resampled every half radius; at each sample the rolling ball and the strip's row of points.
    const int arc = 8;
    for (size_t ci = 0; ci < curves.size(); ++ci) {
        std::vector<V> curve = curves[ci];
        std::vector<uint32_t> along = curveSegs[ci];
        // A closed curve begun halfway along its longest segment, furthest from any corner, so that every corner is
        // turned (and its rounding followed) as any other, and the seam is not within a corner's reach.
        if (curve.size() > 3 && dot(sub(curve.front(), curve.back()), sub(curve.front(), curve.back())) <= 4 * weld * weld) {
            const size_t m = curve.size() - 1;  // points, the last the first again
            size_t longest = 0;
            double best = -1;
            for (size_t k = 0; k < m; ++k) {
                const V d = sub(curve[k + 1], curve[k]);
                if (dot(d, d) > best) best = dot(d, d), longest = k;
            }
            const V mid = mul(add(curve[longest], curve[longest + 1]), 0.5);
            std::vector<V> turned{mid};
            std::vector<uint32_t> turnedSegs;
            for (size_t k = 1; k <= m; ++k) {
                const size_t at = (longest + k) % m;
                turned.push_back(curve[at]);
                turnedSegs.push_back(along[(longest + k - 1) % m]);
            }
            turned.push_back(mid);
            turnedSegs.push_back(along[longest]);
            curve.swap(turned), along.swap(turnedSegs);
        }
        // Each sample: its place, the two triangles it lies on and each surface's normal there (on the very triangles the
        // curve crosses on: a nearest triangle can be the wrong one where faces meet flush).
        // exactA/exactB: on that mesh's own rounded edge (a corner it rounds): its normal there is the rounding's, and the
        // ball's touch on it is not moved onto its hard faces (the corner they make is cut away when it renders).
        struct Sample { V p; uint32_t ta, tb; V na, nb; bool exactA = false, exactB = false; };
        std::vector<Sample> samples;
        auto at = [&](V p, uint32_t seg) {
            const Seg& on = segs[seg];
            const Hit ha = closest(p, A.v[A.tri[on.ta * 3]], A.v[A.tri[on.ta * 3 + 1]], A.v[A.tri[on.ta * 3 + 2]]);
            const Hit hb = closest(p, B.v[B.tri[on.tb * 3]], B.v[B.tri[on.tb * 3 + 1]], B.v[B.tri[on.tb * 3 + 2]]);
            return Sample{p, on.ta, on.tb, sa.normal(on.ta, ha.s, ha.t), sb.normal(on.tb, hb.s, hb.t), false, false};
        };
        samples.push_back(at(curve[0], along[0]));
        double carried = 0;
        const double sharp = std::cos(15.0 * 3.14159265358979323846 / 180.0);
        size_t sinceCorner = 0;  // samples before this are a corner's: not trimmed again
        for (size_t i = 1; i < curve.size(); ++i) {
            const V d = sub(curve[i], curve[i - 1]);
            const double len = std::sqrt(dot(d, d));
            double step = 0.5 * r - carried;
            while (step < len) samples.push_back(at(add(curve[i - 1], mul(d, step / len)), along[i - 1])), step += 0.5 * r;
            carried = len - (step - 0.5 * r);
            // A sharp turn (the crease going round a corner of either mesh): a row at the corner on each side, and between
            // them the ball rolled round the corner, each surface's normal turning from one side's to the other's.
            if (i + 1 < curve.size() && len > 0) {
                const V d2 = sub(curve[i + 1], curve[i]);
                if (dot(d2, d2) > 0 && dot(unit(d), unit(d2)) < sharp) {
                    const Sample before = at(curve[i], along[i - 1]), after = at(curve[i], along[i]);
                    const double turn = std::acos(std::max(-1.0, std::min({1.0, dot(before.na, after.na), dot(before.nb, after.nb)})));
                    const int steps = std::max(1, int(std::ceil(turn / (10.0 * 3.14159265358979323846 / 180.0))));
                    // The corner is an edge of one mesh (the one whose normal turns), and that mesh rounds it: the crease
                    // follows the rounding round the corner, an arc of the rounding's radius in place of the hard point,
                    // and the straight runs on either side stop where the rounding begins (else the fillet stands out
                    // where the corner is cut away: the dark wedge at the post's corner, 2026-12-11).
                    const double turnA = std::acos(std::max(-1.0, std::min(1.0, dot(before.na, after.na))));
                    const double turnB = std::acos(std::max(-1.0, std::min(1.0, dot(before.nb, after.nb))));
                    const bool onB = turnB >= turnA;
                    const double phi = onB ? turnB : turnA;
                    const Rounding& own = onB ? roundB : roundA;
                    if (own.width > 0 && phi > own.angle && phi < 3.0) {
                        const V n1 = onB ? before.nb : before.na, n2 = onB ? after.nb : after.na;
                        const double rho = own.width * std::tan(0.5 * phi), dn = dot(n1, n2);
                        const bool convex = dot(n1, unit(d2)) < 0;
                        const V toAxis = mul(add(n1, n2), (convex ? -rho : rho) / (1 + dn));
                        // Back off the run in: its samples within the rounding's reach of the corner.
                        while (samples.size() > sinceCorner + 1 && std::sqrt(dot(sub(samples.back().p, curve[i]), sub(samples.back().p, curve[i]))) < own.width)
                            samples.pop_back();
                        const Shaped& other = onB ? sa : sb;
                        const int arcSteps = std::max(2, int(std::ceil(phi / (10.0 * 3.14159265358979323846 / 180.0))));
                        for (int k = 0; k <= arcSteps; ++k) {
                            const double f = double(k) / arcSteps;
                            const V n = unit(add(mul(n1, std::sin((1 - f) * phi) / std::sin(phi)), mul(n2, std::sin(f * phi) / std::sin(phi))));
                            V q = add(curve[i], add(toAxis, mul(n, convex ? rho : -rho)));
                            // On the other mesh's surface (the crease lies on it), with its normal there.
                            V on, nOther;
                            uint32_t tri;
                            const Sample& side = f < 0.5 ? before : after;
                            Sample row{q, side.ta, side.tb, side.na, side.nb, false, false};
                            if (other.nearest(q, 2 * own.width + r, on, tri, nOther)) row.p = on, (onB ? row.ta : row.tb) = tri, (onB ? row.na : row.nb) = nOther;
                            if (onB) row.nb = n, row.exactB = true;
                            else row.na = n, row.exactA = true;
                            samples.push_back(row);
                        }
                        // The run out starts where the rounding ends.
                        carried = 0.5 * r - own.width;
                        sinceCorner = samples.size();
                        continue;
                    }
                    samples.push_back(before);
                    for (int k = 1; k < steps; ++k) {
                        const double f = double(k) / steps;
                        const Sample& side = f < 0.5 ? before : after;
                        samples.push_back(Sample{curve[i], side.ta, side.tb, unit(add(mul(before.na, 1 - f), mul(after.na, f))),
                                                 unit(add(mul(before.nb, 1 - f), mul(after.nb, f)))});
                    }
                    samples.push_back(after);
                    carried = 0;
                    sinceCorner = samples.size();
                }
            }
        }
        if (samples.size() < 2 || dot(sub(samples.back().p, curve.back()), sub(samples.back().p, curve.back())) > 1e-24) samples.push_back(at(curve.back(), along.back()));
        const bool closed = curve.size() > 2 && dot(sub(curve.front(), curve.back()), sub(curve.front(), curve.back())) <= 4 * weld * weld;
        if (closed) samples.pop_back();
        std::vector<int> rowStart(samples.size(), -1);
        std::vector<uint32_t> rowTa(samples.size()), rowTb(samples.size());
        for (size_t s = 0; s < samples.size(); ++s) {
            const uint32_t ta = samples[s].ta, tb = samples[s].tb;
            const V na_ = samples[s].na, nb_ = samples[s].nb;
            const double d = dot(na_, nb_);
            if (d < -0.9) continue;  // folded back on each other: no valley to fill
            if (d > std::cos(5.0 * 3.14159265358979323846 / 180.0)) continue;  // flush (as one surface): no crease to fill
            const V c = add(samples[s].p, mul(add(na_, nb_), r / (1 + d)));
            // Where the ball touches each surface, onto the surface itself (a curved one is not its tangent plane).
            V ta3, tb3, nA, nB;
            uint32_t tta, ttb;
            if (samples[s].exactA || !sa.nearest(sub(c, mul(na_, r)), 2 * r, ta3, tta, nA)) ta3 = sub(c, mul(na_, r)), nA = na_, tta = ta;
            if (samples[s].exactB || !sb.nearest(sub(c, mul(nb_, r)), 2 * r, tb3, ttb, nB)) tb3 = sub(c, mul(nb_, r)), nB = nb_, ttb = tb;
            const V arcA = sub(c, mul(na_, r)), arcB = sub(c, mul(nb_, r));
            const V fixA = sub(ta3, arcA), fixB = sub(tb3, arcB);
            // The ball touches each surface where it is (a quarter radius at most): else it does not fit there, as where
            // one mesh's edge lies in the other's face, flush, with no valley between them.
            if (dot(fixA, fixA) > 0.0625 * r * r || dot(fixB, fixB) > 0.0625 * r * r) continue;
            const double angle = std::acos(std::max(-1.0, std::min(1.0, d)));
            rowStart[s] = int(out.v.size() / 3);
            rowTa[s] = tta, rowTb[s] = ttb;
            for (int k = 0; k <= arc; ++k) {
                const double f = double(k) / arc;
                V dir;
                if (angle < 1e-6) dir = na_;
                else dir = unit(add(mul(na_, std::sin((1 - f) * angle) / std::sin(angle)), mul(nb_, std::sin(f * angle) / std::sin(angle))));
                const V x = add(sub(c, mul(dir, r)), add(mul(fixA, 1 - f), mul(fixB, f)));
                const V nrm = k == 0 ? nA : k == arc ? nB : dir;
                out.v.insert(out.v.end(), {float(x.x), float(x.y), float(x.z)});
                out.n.insert(out.n.end(), {float(nrm.x), float(nrm.y), float(nrm.z)});
            }
        }
        const size_t rows = samples.size();
        for (size_t s = 0; s + (closed ? 0 : 1) < rows; ++s) {
            const size_t t = (s + 1) % rows;
            if (rowStart[s] < 0 || rowStart[t] < 0) continue;
            for (int k = 0; k < arc; ++k) {
                uint32_t q[4] = {uint32_t(rowStart[s] + k), uint32_t(rowStart[t] + k), uint32_t(rowStart[t] + k + 1), uint32_t(rowStart[s] + k + 1)};
                // Wound so that its face points along its normals (into the valley's air).
                auto P = [&](uint32_t i) { return V{out.v[i * 3], out.v[i * 3 + 1], out.v[i * 3 + 2]}; };
                auto N = [&](uint32_t i) { return V{out.n[i * 3], out.n[i * 3 + 1], out.n[i * 3 + 2]}; };
                const V face = cross(sub(P(q[2]), P(q[0])), sub(P(q[3]), P(q[1])));
                if (dot(face, add(add(N(q[0]), N(q[1])), add(N(q[2]), N(q[3])))) < 0) std::swap(q[1], q[3]);
                out.quads.insert(out.quads.end(), q, q + 4);
                const bool sideB = 2 * k + 1 > arc;
                out.sides.push_back(sideB ? 1 : 0);
                out.tris.push_back(sideB ? rowTb[s] : rowTa[s]);
            }
        }
    }
    return true;
}
static int filletBatch(const char* list) {
    std::ifstream in(list);
    if (!in) return 1;
    std::vector<std::vector<std::string>> jobs;
    std::map<std::string, Mesh> meshes;
    for (std::string line; std::getline(in, line);) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (line.empty()) continue;
        std::vector<std::string> fields;
        size_t at = 0;
        for (size_t tab; (tab = line.find('\t', at)) != std::string::npos; at = tab + 1) fields.push_back(line.substr(at, tab - at));
        fields.push_back(line.substr(at));
        if (fields.size() < 4) return 1;
        meshes[fields[0]], meshes[fields[1]];
        jobs.push_back(fields);
    }
    std::vector<std::string> paths;
    for (auto& m : meshes) paths.push_back(m.first);
#pragma omp parallel for schedule(dynamic)
    for (int i = 0; i < int(paths.size()); ++i) meshes[paths[i]] = loadMesh(paths[i]);
    std::vector<std::string> result(jobs.size());
#pragma omp parallel for schedule(dynamic)
    for (int i = 0; i < int(jobs.size()); ++i) {
        const Mesh& a = meshes.at(jobs[i][0]);
        const Mesh& b = meshes.at(jobs[i][1]);
        Strip s;
        const double radius = std::atof(jobs[i][2].c_str());
        // B puffed out by a hair (a fiftieth of the radius) along its points' normals: where it only touches A, a face of
        // it lying flush on A's, it then crosses A along the edge of where they touch, which is where the crease is (the
        // user's n-gon scene: one mesh set flush against another's side). Where they truly cross the curve moves by the
        // hair alone.
        Mesh puffed = b;
        if (b.ok) {
            std::vector<V> normals(b.v.size(), V{0, 0, 0});
            for (size_t t = 0; t + 2 < b.tri.size(); t += 3) {
                const V f = cross(sub(b.v[b.tri[t + 1]], b.v[b.tri[t]]), sub(b.v[b.tri[t + 2]], b.v[b.tri[t]]));
                for (int c = 0; c < 3; ++c) normals[b.tri[t + c]] = add(normals[b.tri[t + c]], unit(f));
            }
            double volume = 0;
            for (size_t t = 0; t + 2 < b.tri.size(); t += 3) volume += dot(b.v[b.tri[t]], cross(b.v[b.tri[t + 1]], b.v[b.tri[t + 2]]));
            const double hair = (volume < 0 ? -0.02 : 0.02) * radius;
            for (size_t v = 0; v < b.v.size(); ++v) puffed.v[v] = add(b.v[v], mul(unit(normals[v]), hair));
        }
        // Each mesh's own rounding, where the line gives it: width A, width B, angle A, angle B (degrees).
        Rounding roundA, roundB;
        if (jobs[i].size() >= 6) roundA.width = std::atof(jobs[i][4].c_str()), roundB.width = std::atof(jobs[i][5].c_str());
        if (jobs[i].size() >= 8) roundA.angle = std::atof(jobs[i][6].c_str()) * 3.14159265358979323846 / 180.0, roundB.angle = std::atof(jobs[i][7].c_str()) * 3.14159265358979323846 / 180.0;
        if (!a.ok || !b.ok || !filletOne(a, puffed, radius, s, roundA, roundB)) {
            result[i] = "failed";
            continue;
        }
        FILE* o = std::fopen(jobs[i][3].c_str(), "wb");
        if (!o) {
            result[i] = "failed";
            continue;
        }
        const uint32_t counts[2] = {uint32_t(s.v.size() / 3), uint32_t(s.quads.size() / 4)};
        std::fwrite("MFIL1", 1, 5, o);
        std::fwrite(counts, 4, 2, o);
        std::fwrite(s.v.data(), 4, s.v.size(), o);
        std::fwrite(s.n.data(), 4, s.n.size(), o);
        std::fwrite(s.quads.data(), 4, s.quads.size(), o);
        std::fwrite(s.sides.data(), 1, s.sides.size(), o);
        std::fwrite(s.tris.data(), 4, s.tris.size(), o);
        std::fclose(o);
        result[i] = "ok " + std::to_string(counts[1]);
    }
    for (auto& r : result) std::printf("%s\n", r.c_str());
    return 0;
}

int main(int argc, char** argv) {
    if (argc >= 3 && !std::strcmp(argv[1], "--fillet")) return filletBatch(argv[2]);
    if (argc >= 3 && !std::strcmp(argv[1], "--meet")) return meetBatch(argv[2]);
    if (argc < 3 || std::strcmp(argv[1], "--batch") != 0) return bakeOne(argc, argv);
    std::ifstream in(argv[2]);
    if (!in) return 1;
    std::vector<std::vector<std::string>> jobs;
    for (std::string line; std::getline(in, line);) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (line.empty()) continue;
        std::vector<std::string> fields;
        size_t at = 0;
        for (size_t tab; (tab = line.find('\t', at)) != std::string::npos; at = tab + 1) fields.push_back(line.substr(at, tab - at));
        fields.push_back(line.substr(at));
        jobs.push_back(fields);
    }
    // The biggest first, so that the last to finish are small; at most half the free memory in grids at once.
    std::vector<size_t> order(jobs.size());
    for (size_t i = 0; i < order.size(); ++i) order[i] = i;
    std::vector<double> bytes(jobs.size());
    for (size_t i = 0; i < jobs.size(); ++i) bytes[i] = gridBytes(jobs[i]);
    std::sort(order.begin(), order.end(), [&](size_t x, size_t y) { return bytes[x] > bytes[y]; });
    const double budget = std::max(256.0 * (1 << 20), 0.5 * freeBytes());
    const unsigned workers = std::max(1u, std::min<unsigned>(std::thread::hardware_concurrency(), unsigned(jobs.size())));
    std::mutex lock;
    std::condition_variable room;
    double inUse = 0.0;
    std::atomic<size_t> next{0};
    std::vector<int> result(jobs.size(), 1);
    auto work = [&]() {
        omp_set_num_threads(1);  // the threads are the batch's; a bake alone uses them all (bakeOne's own loop)
        for (size_t k; (k = next++) < order.size();) {
            const size_t i = order[k];
            const double need = std::min(bytes[i], budget);
            {
                std::unique_lock<std::mutex> held(lock);
                room.wait(held, [&] { return inUse == 0.0 || inUse + need <= budget; });
                inUse += need;
            }
            std::vector<char*> args;
            args.push_back(argv[0]);
            for (auto& f : jobs[i]) args.push_back(const_cast<char*>(f.c_str()));
            result[i] = bakeOne(int(args.size()), args.data());
            {
                std::lock_guard<std::mutex> held(lock);
                inUse -= need;
            }
            room.notify_all();
        }
    };
    std::vector<std::thread> threads;
    for (unsigned w = 0; w < workers; ++w) threads.emplace_back(work);
    for (auto& t : threads) t.join();
    int failed = 0;
    for (size_t i = 0; i < jobs.size(); ++i) {
        std::printf("%s %zu\n", result[i] == 0 ? "ok" : "failed", i);
        failed += result[i] != 0;
    }
    return failed ? 3 : 0;
}

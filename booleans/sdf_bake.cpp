// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
//
// A mesh's signed distance field on a grid, for render booleans (booleans/sdf_booleans.h): the field of a Render
// Boolean's own mesh (Use Surface), and of each mesh a cutter cuts over the cutter's reach (its cut faces' inside).
//
//   sdf_bake <mesh.mmsh> <out.msdf> <cells along the longest side> [minx miny minz maxx maxy maxz]
//   sdf_bake --batch <jobs.txt>
//   sdf_bake --meet <jobs.txt>   (where two meshes come within a reach of each other: see meetBatch)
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

int main(int argc, char** argv) {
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

// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
//
// A mesh's signed distance field on a grid, for render booleans (booleans/sdf_booleans.h): the field of a Render
// Boolean's own mesh (Use Surface), and of each mesh a cutter cuts over the cutter's reach (its cut faces' inside).
//
//   sdf_bake <mesh.mmsh> <out.msdf> <cells along the longest side> [minx miny minz maxx maxy maxz]
//   sdf_bake --batch <jobs.txt>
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

int main(int argc, char** argv) {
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

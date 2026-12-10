// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// XPU2's path guiding (the user, 2026-12-09: "go ahead with path guiding"): where light comes from, learned from the
// paths XPU2 traces, and part of a diffuse lobe's bounces drawn from it.
//
// The learning: space in cells (keyOf: larger away from the camera; a surface's two faces learn apart), each cell a map
// of 256 directions (sixteen bands of equal height in z, sixteen of equal angle about it: equal solid angles, 4 pi / 256
// each). A diffuse bounce's direction adds to its cell's map the light that came back along it (what its path gathered
// after it, over the path's throughput to it) over the chance it was drawn with: each direction's sum an estimate of the
// light from that direction whichever way it was drawn, so the map does not feed on its own picks.
//
// The map a bounce draws from is prepared by the cell itself, not by each bounce (prepare): when its samples reach
// minimum, and four times as many each time after, the light it learned softened over neighbouring directions, times the
// cosine to the cell's own normal (the mean of its vertices'), as a running distribution, into the one of its two
// tables not in use, which is then the one in use. Prepared at every vertex, the map cost a CPU frame 35 s of its 43.
//
// The use: a diffuse lobe's sample is the lobe's own (1 - share) or the map's (share, Table::share as far as the cell
// has learned), and its weight f / pdf takes the pdf of both together (one-sample MIS, the balance heuristic): unbiased
// whatever the map holds. A light sample's weight against the lobe takes the same pdf. A vertex reads the table in use
// once (readMap) and draws and weighs by it alone; the cell's next preparation writes the other, and the one after this
// table again, far apart (four times the samples), so a vertex's table does not change under it.
//
// Both devices: the GPU's table in its memory (GpuLane), the CPU's in the plan's (cpu::Plan::guide). Their sums by
// atomic adds, so a frame with guiding is the same picture on average, not the same bits, from one run to the next.
#pragma once
// Whether path guiding is built (async_integrator.h): off since 2026-12-09.
#ifndef XPU2_PATH_GUIDING
#define XPU2_PATH_GUIDING 0
#endif
#if !defined(__CUDACC_RTC__)
#include <math.h>
#endif
#ifdef __CUDACC__
#define GUIDE_HD __host__ __device__
#else
#define GUIDE_HD
#endif
namespace xpu2::interactive::guide {
using GU32 = unsigned int;
using GU64 = unsigned long long;
// 16 x 16 directions (each about 0.05 steradians): with 8 x 8 a small bright source (a sunlit patch seen across a room,
// about 0.1 sr) filled half a bin at most, and guiding gained 4 to 6% however its cells and share were set; with 16 x 16,
// 13 to 14%.
constexpr GU32 Bands = 16, Turns = 16, Bins = Bands * Turns;
constexpr float Pi = 3.14159265358979323846f;
constexpr float BinSolidAngle = 4.0f * Pi / float(Bins);
// A cell: its key (0: free), how many samples it learned from, the preparation's lock and which of its two tables is in
// use (version: 0 none yet; else version & 1), each table's share, its vertices' normals summed, its directions' sums,
// and its two tables (running distributions).
struct Cell {
    GU64 key;
    GU32 samples, lock, version, pad;
    float share[2];
    float normal[3], pad2;
    float sum[Bins];
    float cdf[2][Bins];
};
// The table as the integrator sees it (mixed::Config::guide): none where cells is null.
struct Table {
    Cell* cells = nullptr;
    GU32 mask = 0;          // cells' count less one (a power of two)
    float cellSize = 0.1f;  // a cell's side over its distance from the camera (a power of two near it)
    float share = 0.5f;     // the map's share of a guided lobe's samples, a cell that has learned much
    // The samples a cell learns from before it is used (a power of two). With 32 the maps were mostly empty bins and a
    // few spikes, and the first try in a window-lit room was 4% noisier.
    GU32 minimum = 256;
    GU32 learn = 1, use = 1;
};
// A cell's map as a vertex reads it: the table in use and its share of the vertex's guided samples.
struct Map {
    const float* cdf = nullptr;
    float share = 0.0f;
    bool on = false;
};

GUIDE_HD inline GU32 atomicAddU(GU32* p, GU32 v) {
#if defined(__CUDACC__)
    return atomicAdd(p, v);
#else
    return __atomic_fetch_add(p, v, __ATOMIC_RELAXED);
#endif
}
GUIDE_HD inline void atomicAddF(float* p, float v) {
#if defined(__CUDACC__)
    atomicAdd(p, v);
#else
    GU32* q = reinterpret_cast<GU32*>(p);
    GU32 old = __atomic_load_n(q, __ATOMIC_RELAXED);
    for (;;) {
        float was;
        __builtin_memcpy(&was, &old, 4);
        const float now = was + v;
        GU32 next;
        __builtin_memcpy(&next, &now, 4);
        if (__atomic_compare_exchange_n(q, &old, next, true, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) return;
    }
#endif
}
GUIDE_HD inline GU64 casU64(GU64* p, GU64 expected, GU64 desired) {
#if defined(__CUDACC__)
    return atomicCAS(p, expected, desired);
#else
    __atomic_compare_exchange_n(p, &expected, desired, false, __ATOMIC_RELAXED, __ATOMIC_RELAXED);
    return expected;
#endif
}
GUIDE_HD inline GU64 loadU64(const GU64* p) {
#if defined(__CUDACC__)
    return *reinterpret_cast<const volatile GU64*>(p);
#else
    return __atomic_load_n(p, __ATOMIC_RELAXED);
#endif
}

// A point's cell key: the cell's size (a power of two near cellSize times its distance from the camera, eye: as Rhea's
// cells, fine near the camera, coarse far off), its grid coordinates at that size and the side its normal faces most,
// mixed into 64 bits (two cells' keys alike about one in 2^64 a pair).
GUIDE_HD inline GU64 keyOf(const Table& t, const float eye[3], float px, float py, float pz, float nx, float ny, float nz) {
    const float dx = px - eye[0], dy = py - eye[1], dz = pz - eye[2];
    const float distance = sqrtf(dx * dx + dy * dy + dz * dz);
    int level;
    frexpf(fmaxf(distance * t.cellSize, 1.0e-6f), &level);
    const float inv = ldexpf(1.0f, -level);
    const long long x = (long long)floorf(px * inv), y = (long long)floorf(py * inv), z = (long long)floorf(pz * inv);
    const float ax = fabsf(nx), ay = fabsf(ny), az = fabsf(nz);
    const GU32 side = ax >= ay && ax >= az ? (nx >= 0 ? 0u : 1u) : ay >= az ? (ny >= 0 ? 2u : 3u) : (nz >= 0 ? 4u : 5u);
    GU64 k = GU64(x) * 0x9E3779B97F4A7C15ull;
    k ^= GU64(y) * 0xC2B2AE3D27D4EB4Full + (k << 6) + (k >> 2);
    k ^= GU64(z) * 0x165667B19E3779F9ull + (k << 6) + (k >> 2);
    k ^= (GU64(unsigned(level + 128)) * 8ull + side) * 0x27D4EB2F165667C5ull + (k << 6) + (k >> 2);
    return k ? k : 1ull;  // never 0, a free cell's
}
GUIDE_HD inline GU32 hashOf(GU64 k) {
    k ^= k >> 33;
    k *= 0xff51afd7ed558ccdull;
    k ^= k >> 33;
    k *= 0xc4ceb9fe1a85ec53ull;
    k ^= k >> 33;
    return GU32(k);
}
// The cell of a key: found, or taken where free (insert), within 16 probes; ~0u where none.
GUIDE_HD inline GU32 cellOf(const Table& t, GU64 key, bool insert) {
    GU32 at = hashOf(key) & t.mask;
    for (GU32 probe = 0; probe < 16; ++probe, at = (at + 1) & t.mask) {
        const GU64 k = loadU64(&t.cells[at].key);
        if (k == key) return at;
        if (k != 0) continue;
        if (!insert) return ~0u;
        const GU64 was = casU64(&t.cells[at].key, 0ull, key);
        if (was == 0ull || was == key) return at;
    }
    return ~0u;
}
// A direction's bin: z's band, then the angle about z.
GUIDE_HD inline GU32 binOf(float x, float y, float z) {
    float u = (z + 1.0f) * 0.5f;
    u = u < 0.0f ? 0.0f : u;
    GU32 band = GU32(u * float(Bands));
    band = band < Bands ? band : Bands - 1;
    float phi = atan2f(y, x);
    if (phi < 0.0f) phi += 2.0f * Pi;
    GU32 turn = GU32(phi * (float(Turns) / (2.0f * Pi)));
    turn = turn < Turns ? turn : Turns - 1;
    return band * Turns + turn;
}
GUIDE_HD inline GU32 casU32(GU32* p, GU32 expected, GU32 desired) {
#if defined(__CUDACC__)
    return atomicCAS(p, expected, desired);
#else
    __atomic_compare_exchange_n(p, &expected, desired, false, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED);
    return expected;
#endif
}
GUIDE_HD inline float loadF(const float* p) { return *reinterpret_cast<const volatile float*>(p); }
GUIDE_HD inline GU32 loadU(const GU32* p) {
#if defined(__CUDACC__)
    return *reinterpret_cast<const volatile GU32*>(p);
#else
    return __atomic_load_n(p, __ATOMIC_ACQUIRE);
#endif
}
// What a cell's preparation wrote, seen by every vertex before the new version is (a release).
GUIDE_HD inline void publish(GU32* p, GU32 v) {
#if defined(__CUDACC__)
    __threadfence();
    *reinterpret_cast<volatile GU32*>(p) = v;
#else
    __atomic_store_n(p, v, __ATOMIC_RELEASE);
#endif
}

// The cell's map prepared from what it has learned (learned: its samples then), into the table not in use.
GUIDE_HD inline void prepare(const Table& t, Cell& c, GU32 learned) {
    const GU32 version = loadU(&c.version), into = (version + 1) & 1u;
    float nx = loadF(&c.normal[0]), ny = loadF(&c.normal[1]), nz = loadF(&c.normal[2]);
    const float length = sqrtf(nx * nx + ny * ny + nz * nz);
    if (!(length > 0.0f)) return;
    nx /= length, ny /= length, nz /= length;
    // The normal's part across each turn's middle (the cosine's, but for the band's own height).
    float across[Turns];
    for (GU32 turn = 0; turn < Turns; ++turn) {
        const float phi = 2.0f * Pi * (float(turn) + 0.5f) / float(Turns);
        across[turn] = cosf(phi) * nx + sinf(phi) * ny;
    }
    float* out = c.cdf[into];
    auto at = [&](GU32 band, GU32 turn) {
        const float s = loadF(&c.sum[band * Turns + turn]);
        return s > 0.0f && s < 3.0e38f ? s : 0.0f;
    };
    // Each direction's light softened with its four neighbours' (half its own, an eighth each; around z the angle wraps,
    // at the poles a band is its own neighbour), times the cosine of the bin's middle (a bin the horizon cuts keeps a
    // little): a diffuse lobe's light is the incident light times that cosine, so the map draws where it counts.
    float total = 0.0f;
    for (GU32 band = 0; band < Bands; ++band) {
        const float z = -1.0f + 2.0f * (float(band) + 0.5f) / float(Bands), r = sqrtf(fmaxf(0.0f, 1.0f - z * z));
        const GU32 down = band ? band - 1 : band, up = band + 1 < Bands ? band + 1 : band;
        for (GU32 turn = 0; turn < Turns; ++turn) {
            const float cosine = r * across[turn] + z * nz;
            const float facing = fmaxf(cosine, 0.0f) + (cosine > -0.4f ? 0.05f : 0.0f);
            const float soft = 0.5f * at(band, turn) +
                               0.125f * (at(down, turn) + at(up, turn) + at(band, (turn + Turns - 1) % Turns) + at(band, (turn + 1) % Turns));
            out[band * Turns + turn] = soft * facing;
            total += soft * facing;
        }
    }
    if (!(total > 0.0f) || !(total < 3.0e38f)) return;
    float run = 0.0f;
    for (GU32 b = 0; b < Bins; ++b) {
        run += out[b] / total;
        out[b] = run;
    }
    out[Bins - 1] = 1.0f;
    c.share[into] = t.share * float(learned) / (float(learned) + float(t.minimum));
    publish(&c.version, version + 1);
}
// A vertex's normal (the side the path is on) into its cell's mean, while the cell is young.
GUIDE_HD inline void noteNormal(const Table& t, GU32 cell, float nx, float ny, float nz) {
    if (!t.learn || cell == ~0u) return;
    Cell& c = t.cells[cell];
    if (loadU(&c.samples) >= 16u * t.minimum) return;
    atomicAddF(&c.normal[0], nx);
    atomicAddF(&c.normal[1], ny);
    atomicAddF(&c.normal[2], nz);
}
// A cell's map as a vertex reads it: the table in use, where the cell has one.
GUIDE_HD inline void readMap(const Table& t, GU32 cell, Map& m) {
    m.on = false;
    m.share = 0.0f;
    m.cdf = nullptr;
    if (!t.use || cell == ~0u) return;
    const Cell& c = t.cells[cell];
    const GU32 version = loadU(&c.version);
    if (!version) return;
    m.cdf = c.cdf[version & 1u];
    m.share = loadF(&c.share[version & 1u]);
    m.on = m.share > 0.0f;
}
GUIDE_HD inline float binChance(const Map& m, GU32 b) { return b == 0 ? loadF(&m.cdf[0]) : loadF(&m.cdf[b]) - loadF(&m.cdf[b - 1]); }
// The map's density at a direction (per solid angle).
GUIDE_HD inline float pdf(const Map& m, float x, float y, float z) {
    if (!m.on) return 0.0f;
    return binChance(m, binOf(x, y, z)) / BinSolidAngle;
}
// A direction drawn from the map (r1 picks the bin, by a binary search, and, reused within it, z; r2 the angle), and its
// density.
GUIDE_HD inline float sample(const Map& m, float r1, float r2, float& x, float& y, float& z) {
    GU32 lo = 0, hi = Bins - 1;
    while (lo < hi) {
        const GU32 mid = (lo + hi) / 2;
        if (r1 < loadF(&m.cdf[mid])) hi = mid;
        else lo = mid + 1;
    }
    const GU32 b = lo;
    const float below = b == 0 ? 0.0f : loadF(&m.cdf[b - 1]), chance = loadF(&m.cdf[b]) - below;
    float u = chance > 0.0f ? (r1 - below) / chance : 0.5f;
    u = u < 0.0f ? 0.0f : u > 0.99999994f ? 0.99999994f : u;
    const GU32 band = b / Turns, turn = b % Turns;
    z = -1.0f + 2.0f * (float(band) + u) / float(Bands);
    z = z < -1.0f ? -1.0f : z > 1.0f ? 1.0f : z;
    const float phi = 2.0f * Pi * (float(turn) + r2) / float(Turns);
    const float s = sqrtf(fmaxf(0.0f, 1.0f - z * z));
    x = s * cosf(phi);
    y = s * sinf(phi);
    return chance / BinSolidAngle;
}
// A direction's light learned into a cell: value is the light that came back along it over the chance it was drawn
// with (its luminance; capped, so one stray path does not take over a cell). The sample that brings the cell to
// minimum, or four, sixteen... times it, prepares its map (one at a time: a preparation under way is not waited for).
GUIDE_HD inline void learn(const Table& t, GU32 cell, GU32 bin, float value) {
    if (!t.learn || cell == ~0u || bin >= Bins) return;
    if (!(value >= 0.0f)) return;
    value = value < 1.0e6f ? value : 1.0e6f;
    Cell& c = t.cells[cell];
    if (value > 0.0f) atomicAddF(&c.sum[bin], value);
    const GU32 n = atomicAddU(&c.samples, 1u) + 1u;
    if (!t.minimum || n < t.minimum || n % t.minimum) return;
    const GU32 q = n / t.minimum;
    if ((q & (q - 1u)) || !(q & 0x55555555u)) return;  // 1, 4, 16, 64... times minimum
    if (casU32(&c.lock, 0u, 1u) != 0u) return;
    prepare(t, c, n);
    publish(&c.lock, 0u);
}
}  // namespace xpu2::interactive::guide
#if !defined(__CUDACC__)
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <mutex>
#include <vector>
namespace xpu2::interactive::guide {
// The CPU's table (cpu::Plan::guide), shared by the plans made from one: cleared when a plan other than the last asks
// for it (a camera move's, which moves render space; the GPU lane clears its own as it takes a configuration).
struct Host {
    // For tuning: XPU2_SESSION_GUIDE_CELL (cellSize), XPU2_SESSION_GUIDE_SHARE (share), XPU2_SESSION_GUIDE_MINIMUM;
    // XPU2_SESSION_GUIDE_STATS=1 prints the CPU table's state as it goes (a CPU lane's frame).
    explicit Host(GU32 count) : cells(count) {
        settings.mask = count - 1;
        if (const char* e = std::getenv("XPU2_SESSION_GUIDE_CELL")) settings.cellSize = float(std::atof(e));
        if (const char* e = std::getenv("XPU2_SESSION_GUIDE_SHARE")) settings.share = float(std::atof(e));
        if (const char* e = std::getenv("XPU2_SESSION_GUIDE_MINIMUM")) settings.minimum = GU32(std::atoi(e));
        const char* e = std::getenv("XPU2_SESSION_GUIDE_STATS");
        stats = e && e[0] == '1';
    }
    ~Host() { report(); }
    // The table's cells: how many, how many learned enough to be used, their samples, and how far their maps lean
    // (the largest bin's share of its cell's sum: 1/64 even, 1 all one way).
    void report() const {
        if (!stats) return;
        size_t used = 0, ready = 0;
        double samples = 0, lean = 0;
        for (const Cell& c : cells) {
            if (!c.key) continue;
            ++used;
            samples += c.samples;
            if (c.samples < settings.minimum) continue;
            ++ready;
            float total = 0, most = 0;
            for (GU32 b = 0; b < Bins; ++b) total += c.sum[b], most = std::max(most, c.sum[b]);
            if (total > 0) lean += most / total;
        }
        std::printf("MoonRay XPU2 path guiding: %zu cells of %zu, %zu used (%u samples or more), %.0f samples a cell, the largest "
                    "direction %.3f of a used cell's light\n",
                    used, cells.size(), ready, settings.minimum, used ? samples / used : 0.0, ready ? lean / ready : 0.0);
    }
    Table forPlan(const void* plan) {
        std::lock_guard<std::mutex> lock(mutex);
        if (owner != plan) {
            report();
            std::fill(cells.begin(), cells.end(), Cell{});
            owner = plan;
        }
        Table t = settings;
        t.cells = cells.data();
        return t;
    }
    std::vector<Cell> cells;
    Table settings;
    std::mutex mutex;
    const void* owner = nullptr;
    bool stats = false;
};
}  // namespace xpu2::interactive::guide
#endif

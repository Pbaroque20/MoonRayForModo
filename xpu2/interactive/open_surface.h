// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The two halves of cpu_scene.h's openSurface (whether a mesh is a sheet with a border, refracting as thin geometry): what
// its triangles enclose, and whether an edge borders one of them alone. A posed subdivision surface asks both of a million
// triangles before its picture: the first is one pass over them and settles most bodies, the second sorts the edges by
// their vertices in arrays (hash maps of both took 0.4 s of a dragon's pose). tests/test_xpu2_open_surface.py holds them
// against the maps' answers.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <vector>

namespace openmesh {

// A sheet, not a solid with a hole (a glass ball open at its poles, a room missing a wall): what it encloses about its
// vertices' middle, against its area^1.5, under 0.04 (a flat sheet 0, a strip curved 30 degrees 0.02, a ball 0.094).
template <class V, class T>
bool sheet(const std::vector<V>& positions, const std::vector<T>& triangles) {
    double c[3] = {0, 0, 0};
    for (const auto& p : positions) c[0] += p.x, c[1] += p.y, c[2] += p.z;
    for (double& x : c) x /= double(positions.size());
    double volume = 0, area = 0;
    for (const auto& t : triangles) {
        if (t.a >= positions.size() || t.b >= positions.size() || t.c >= positions.size()) continue;
        const V &A = positions[t.a], &B = positions[t.b], &C = positions[t.c];
        const double a[3] = {A.x - c[0], A.y - c[1], A.z - c[2]}, b[3] = {B.x - c[0], B.y - c[1], B.z - c[2]}, d[3] = {C.x - c[0], C.y - c[1], C.z - c[2]};
        volume += (a[0] * (b[1] * d[2] - b[2] * d[1]) + a[1] * (b[2] * d[0] - b[0] * d[2]) + a[2] * (b[0] * d[1] - b[1] * d[0])) / 6.0;
        const double e[3] = {b[0] - a[0], b[1] - a[1], b[2] - a[2]}, f[3] = {d[0] - a[0], d[1] - a[1], d[2] - a[2]};
        const double x = e[1] * f[2] - e[2] * f[1], y = e[2] * f[0] - e[0] * f[2], z = e[0] * f[1] - e[1] * f[0];
        area += 0.5 * std::sqrt(x * x + y * y + z * z);
    }
    return area > 0 && std::fabs(volume) < 0.04 * area * std::sqrt(area);
}

// Whether an edge borders one triangle alone, vertices told apart by place (their coordinates' bits), so that one split at
// a UV seam or a hard edge opens nothing; a triangle without three places has no edge.
template <class V, class T>
bool border(const std::vector<V>& positions, const std::vector<T>& triangles) {
    const size_t n = positions.size();
    // Each vertex's place: the first vertex found there (an open-addressed table, half full at most).
    size_t slots = 16;
    while (slots < 2 * n) slots *= 2;
    std::vector<uint32_t> table(slots, ~0u), place(n);
    const auto bits = [&](size_t i, uint32_t* k) { std::memcpy(k, &positions[i].x, 4), std::memcpy(k + 1, &positions[i].y, 4), std::memcpy(k + 2, &positions[i].z, 4); };
    for (size_t i = 0; i < n; ++i) {
        uint32_t k[3], other[3];
        bits(i, k);
        uint64_t h = uint64_t(k[0]) * 0x9E3779B97F4A7C15ull ^ uint64_t(k[1]) * 0xC2B2AE3D27D4EB4Full ^ uint64_t(k[2]) * 0x165667B19E3779F9ull;
        for (size_t s = size_t(h ^ (h >> 29)) & (slots - 1);; s = (s + 1) & (slots - 1)) {
            if (table[s] == ~0u) {
                place[i] = table[s] = uint32_t(i);
                break;
            }
            bits(table[s], other);
            if (k[0] == other[0] && k[1] == other[1] && k[2] == other[2]) {
                place[i] = table[s];
                break;
            }
        }
    }
    // Every triangle's edges, by the lesser of their two places: counted, laid out one place after another, and each
    // place's looked through for one that is there once.
    const auto edges = [&](const auto& each) {
        for (const auto& t : triangles) {
            if (t.a >= n || t.b >= n || t.c >= n) continue;
            const uint32_t v[3] = {place[t.a], place[t.b], place[t.c]};
            if (v[0] == v[1] || v[1] == v[2] || v[0] == v[2]) continue;
            for (int e = 0; e < 3; ++e) each(std::min(v[e], v[(e + 1) % 3]), std::max(v[e], v[(e + 1) % 3]));
        }
    };
    std::vector<size_t> first(n + 1, 0);
    edges([&](uint32_t a, uint32_t) { ++first[a + 1]; });
    for (size_t i = 0; i < n; ++i) first[i + 1] += first[i];
    std::vector<uint32_t> ends(first[n]);
    std::vector<size_t> at(first.begin(), first.end() - 1);
    edges([&](uint32_t a, uint32_t b) { ends[at[a]++] = b; });
    for (size_t i = 0; i < n; ++i) {
        uint32_t *from = ends.data() + first[i], *to = ends.data() + first[i + 1];
        std::sort(from, to);
        while (from < to) {
            uint32_t* next = from + 1;
            while (next < to && *next == *from) ++next;
            if (next == from + 1) return true;
            from = next;
        }
    }
    return false;
}

}  // namespace openmesh

// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Hair and fur on a skin that bends: a joint pulled turns the skin, and the strands grown on it stand where they stood, for growing them anew takes
// Modo seconds. So each strand is held by the place it grows from (Roots): the triangle of the skin that is nearest to it, where on that, and where
// its points lie in the three directions the triangle has. With the skin in another pose it stands in the same place on the same triangle and turns
// with it, as long and as curled as it was. Plain arithmetic on plain numbers: XPU2 (pose_recipe.h) and MoonLightIPR (session/scene_loader.cpp) both
// take their strands by it, and their graphics programs say the same of a point (async_pose.cu, picture.cu).
#pragma once
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <vector>

namespace strand_roots {

struct F3 {
    float x = 0, y = 0, z = 0;
};
inline F3 at(const float* p, size_t i, size_t stride) { return {p[i * stride], p[i * stride + 1], p[i * stride + 2]}; }
inline F3 minus(F3 a, F3 b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
inline F3 plus(F3 a, F3 b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
inline F3 times(F3 a, float s) { return {a.x * s, a.y * s, a.z * s}; }
inline float dot(F3 a, F3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
inline F3 cross(F3 a, F3 b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }

// The three directions of a triangle, each one long: along its first side, across that in its plane, and out of it. False where it has none.
struct Frame {
    F3 along, across, out;
};
inline bool frameOf(F3 a, F3 b, F3 c, Frame& f) {
    const F3 side = minus(b, a), out = cross(side, minus(c, a));
    const float l = std::sqrt(dot(side, side)), n = std::sqrt(dot(out, out));
    if (!(l > 0) || !(n > 0) || !std::isfinite(n)) return false;
    f.along = times(side, 1.0f / l), f.out = times(out, 1.0f / n), f.across = cross(f.out, f.along);
    return true;
}

struct Roots {
    std::vector<unsigned> corners;  // three vertices of the skin a strand
    std::vector<float> where;       // and how much its root has of the second and the third of them
    std::vector<unsigned> strand;   // which strand each point is of
    std::vector<float> local;       // where it lies from the root, along the triangle's three directions
    float reach = 0;                // the farthest any point lies from its root
    size_t strands() const { return where.size() / 2; }
    size_t points() const { return strand.size(); }
};

// The place of a triangle that is nearest to p: how much of its second and third corner (Ericson, Real-Time Collision Detection, 5.1.5).
inline void nearestOn(F3 p, F3 a, F3 b, F3 c, float& v, float& w) {
    const F3 ab = minus(b, a), ac = minus(c, a), ap = minus(p, a);
    const float d1 = dot(ab, ap), d2 = dot(ac, ap);
    v = w = 0;
    if (d1 <= 0 && d2 <= 0) return;
    const F3 bp = minus(p, b);
    const float d3 = dot(ab, bp), d4 = dot(ac, bp);
    if (d3 >= 0 && d4 <= d3) { v = 1; return; }
    const float vc = d1 * d4 - d3 * d2;
    if (vc <= 0 && d1 >= 0 && d3 <= 0) { v = d1 / (d1 - d3); return; }
    const F3 cp = minus(p, c);
    const float d5 = dot(ab, cp), d6 = dot(ac, cp);
    if (d6 >= 0 && d5 <= d6) { w = 1; return; }
    const float vb = d5 * d2 - d1 * d6;
    if (vb <= 0 && d2 >= 0 && d6 <= 0) { w = d2 / (d2 - d6); return; }
    const float va = d3 * d6 - d5 * d4;
    if (va <= 0 && d4 - d3 >= 0 && d5 - d6 >= 0) { w = (d4 - d3) / ((d4 - d3) + (d5 - d6)), v = 1 - w; return; }
    const float all = 1.0f / (va + vb + vc);
    v = vb * all, w = vc * all;
}

// The strands (counts: how many points each has, one after another; stride: numbers a point) on a skin (three numbers a vertex, three vertices a
// triangle) as both are now. Empty where they have no points or the skin no triangle.
inline Roots rootsOf(const float* points, size_t stride, const std::vector<unsigned>& counts, const float* skin, size_t vertices, const unsigned* triangles, size_t triangleCount) {
    Roots made;
    size_t all = 0;
    for (unsigned n : counts) all += n;
    if (!all || !vertices || !triangleCount) return made;
    // The skin's vertices in cells, about two of them to one that has any: those of the triangles that have an area, for a strand is to turn with one.
    F3 low = at(skin, triangles[0], 3), high = low;
    std::vector<unsigned char> used(vertices, 0);
    for (size_t t = 0; t < triangleCount; ++t) {
        const unsigned* v = triangles + 3 * t;
        Frame f;
        if (!frameOf(at(skin, v[0], 3), at(skin, v[1], 3), at(skin, v[2], 3), f)) continue;
        for (int k = 0; k < 3; ++k) {
            const F3 p = at(skin, v[k], 3);
            used[v[k]] = 1;
            low = {std::min(low.x, p.x), std::min(low.y, p.y), std::min(low.z, p.z)}, high = {std::max(high.x, p.x), std::max(high.y, p.y), std::max(high.z, p.z)};
        }
    }
    size_t many = 0;
    for (unsigned char u : used) many += u;
    if (!many) return made;
    const F3 size = minus(high, low);
    const float longest = std::max({size.x, size.y, size.z, 1e-20f});
    // (A skin is a sheet: its vertices fill the cells of a surface, not of the box.)
    const int fine = int(std::clamp(std::sqrt(double(many) / 4.0), 1.0, 220.0));
    const float cell = longest / float(fine);
    const int nx = int(size.x / cell) + 1, ny = int(size.y / cell) + 1, nz = int(size.z / cell) + 1;
    const auto one = [&](float v, float from, int n) { return std::clamp(int((v - from) / cell), 0, n - 1); };
    const auto cellOf = [&](F3 p) { return (size_t(one(p.z, low.z, nz)) * ny + size_t(one(p.y, low.y, ny))) * nx + size_t(one(p.x, low.x, nx)); };
    std::vector<unsigned> first(size_t(nx) * ny * nz + 1, 0), held(many);
    for (size_t v = 0; v < vertices; ++v)
        if (used[v]) ++first[cellOf(at(skin, v, 3)) + 1];
    for (size_t c = 0; c + 1 < first.size(); ++c) first[c + 1] += first[c];
    {
        std::vector<unsigned> next(first.begin(), first.end() - 1);
        for (size_t v = 0; v < vertices; ++v)
            if (used[v]) held[next[cellOf(at(skin, v, 3))]++] = unsigned(v);
    }
    // Each strand's nearest vertex: its own cell, and the shells about it until none that is farther out can be nearer.
    std::vector<unsigned> nearest(counts.size(), 0), start(counts.size(), 0);
    size_t from = 0;
    for (size_t s = 0; s < counts.size(); from += counts[s++]) {
        start[s] = unsigned(from);
        if (!counts[s]) continue;
        const F3 p = at(points, from, stride);
        const int cx = one(p.x, low.x, nx), cy = one(p.y, low.y, ny), cz = one(p.z, low.z, nz);
        float best = INFINITY;
        // (How far outside the cells the root itself stands comes on top of each shell.)
        for (int ring = 0; ring <= std::max({nx, ny, nz}); ++ring) {
            if (best < INFINITY && float(ring - 1) * cell > std::sqrt(best)) break;
            for (int z = std::max(0, cz - ring); z <= std::min(nz - 1, cz + ring); ++z)
                for (int y = std::max(0, cy - ring); y <= std::min(ny - 1, cy + ring); ++y)
                    for (int x = std::max(0, cx - ring); x <= std::min(nx - 1, cx + ring); ++x) {
                        if (std::max({std::abs(x - cx), std::abs(y - cy), std::abs(z - cz)}) != ring) continue;
                        const size_t c = (size_t(z) * ny + y) * nx + x;
                        for (unsigned k = first[c]; k < first[c + 1]; ++k) {
                            const F3 d = minus(at(skin, held[k], 3), p);
                            if (const float far = dot(d, d); far < best) best = far, nearest[s] = held[k];
                        }
                    }
        }
    }
    // The triangles about those vertices, and of each strand's the one that is nearest.
    std::vector<unsigned> about(vertices + 1, 0), of;
    std::fill(used.begin(), used.end(), 0);
    for (size_t s = 0; s < counts.size(); ++s) used[nearest[s]] = 1;
    for (size_t t = 0; t < triangleCount; ++t)
        for (int k = 0; k < 3; ++k)
            if (used[triangles[3 * t + k]]) ++about[triangles[3 * t + k] + 1];
    for (size_t v = 0; v < vertices; ++v) about[v + 1] += about[v];
    of.resize(about[vertices]);
    {
        std::vector<unsigned> next(about.begin(), about.end() - 1);
        for (size_t t = 0; t < triangleCount; ++t)
            for (int k = 0; k < 3; ++k)
                if (used[triangles[3 * t + k]]) of[next[triangles[3 * t + k]]++] = unsigned(t);
    }
    made.corners.resize(3 * counts.size()), made.where.resize(2 * counts.size()), made.strand.resize(all), made.local.resize(3 * all);
    float far = 0;
    for (size_t s = 0; s < counts.size(); ++s) {
        Frame kept;
        F3 root;
        float best = INFINITY;
        const F3 p = counts[s] ? at(points, start[s], stride) : low;
        for (unsigned k = about[nearest[s]]; k < about[nearest[s] + 1]; ++k) {
            const unsigned* v = triangles + 3 * size_t(of[k]);
            const F3 a = at(skin, v[0], 3), b = at(skin, v[1], 3), c = at(skin, v[2], 3);
            Frame f;
            if (!frameOf(a, b, c, f)) continue;
            float second = 0, third = 0;
            nearestOn(p, a, b, c, second, third);
            const F3 on = plus(a, plus(times(minus(b, a), second), times(minus(c, a), third))), d = minus(p, on);
            if (const float apart = dot(d, d); apart < best) {
                best = apart, kept = f, root = on;
                std::copy(v, v + 3, &made.corners[3 * s]), made.where[2 * s] = second, made.where[2 * s + 1] = third;
            }
        }
        for (unsigned k = 0; k < counts[s]; ++k) {
            const size_t i = size_t(start[s]) + k;
            const F3 d = minus(at(points, i, stride), root);
            made.strand[i] = unsigned(s);
            made.local[3 * i] = dot(d, kept.along), made.local[3 * i + 1] = dot(d, kept.across), made.local[3 * i + 2] = dot(d, kept.out);
            far = std::max(far, dot(d, d));
        }
    }
    made.reach = std::sqrt(far);
    return made;
}

// A point of them with the skin in another pose (three numbers a vertex).
inline F3 posed(const Roots& r, size_t i, const float* skin) {
    const size_t s = r.strand[i];
    const F3 a = at(skin, r.corners[3 * s], 3), b = at(skin, r.corners[3 * s + 1], 3), c = at(skin, r.corners[3 * s + 2], 3);
    Frame f;
    if (!frameOf(a, b, c, f)) f = Frame{{1, 0, 0}, {0, 1, 0}, {0, 0, 1}};
    const F3 root = plus(a, plus(times(minus(b, a), r.where[2 * s]), times(minus(c, a), r.where[2 * s + 1])));
    return plus(root, plus(plus(times(f.along, r.local[3 * i]), times(f.across, r.local[3 * i + 1])), times(f.out, r.local[3 * i + 2])));
}

}  // namespace strand_roots

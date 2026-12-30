// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The normal Modo gives a polygon's corner (ILxPoint::Normal), worked out without asking it. Modo makes a table of all of a mesh's
// polygons at its first normal, on one thread, and holds threads up that ask for several meshes' at once: 4 of the 6 seconds a hall
// of 2.4 million polygons took to read.
//
// Its rule, found by comparison (Modo 16.1; tools/probe_cl_own_normals.py) for materials as Modo makes them, whatever their
// Smoothing Angle: Smoothing 100 %, no weighting, the "fast" normals, creased by angle. A polygon goes by the topmost material of the
// Shader Tree that is for it:
//  - a corner's normal is the plain sum of polygons' normals, each one long whatever the polygon's size, made one long;
//  - of all the polygons at the point, where they go by one material and each is within its angle of the first there (not of each
//    other: the first by its place in the mesh);
//  - of those within the angle of the corner's own polygon anywhere else, whatever they go by themselves;
//  - straight up where they sum to nothing (a polygon without an area).
// Which edges they share is nothing to it. Meshes with anything else to say about their normals are left to Modo (Mesh::decide).
#pragma once
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <vector>

namespace smoothing {

struct Normals {
    std::vector<double> least;                  // the cosine of each material's Smoothing Angle
    std::vector<std::int64_t> begins;           // where each polygon's corners start, and after the last where they end
    std::vector<std::int32_t> corners;          // the points they are
    std::vector<double> flat;                   // each polygon's own normal
    std::vector<std::int32_t> material;         // which it goes by
    std::vector<std::int64_t> first;            // where each point's polygons start
    std::vector<std::int32_t> about;            // them, in the mesh's order
    std::vector<double> whole;                  // the normal of a point that has one for all its corners, or three zeros

    double between(std::int32_t a, std::int32_t b) const {
        const double* p = &flat[std::size_t(a) * 3];
        const double* q = &flat[std::size_t(b) * 3];
        return p[0] * q[0] + p[1] * q[1] + p[2] * q[2];
    }
    static bool unit(double* v) {
        const double length = std::sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);
        if (!(length > 1e-30)) return false;
        for (int c = 0; c < 3; ++c) v[c] /= length;
        return true;
    }
    // Once begins and corners are filled in: which polygons are at each point.
    void gather(std::size_t points) {
        first.assign(points + 1, 0);
        for (const std::int32_t point : corners) ++first[std::size_t(point) + 1];
        for (std::size_t p = 0; p < points; ++p) first[p + 1] += first[p];
        about.resize(corners.size());
        std::vector<std::int64_t> next(first.begin(), first.end() - 1);
        for (std::size_t f = 0; f + 1 < begins.size(); ++f)
            for (std::int64_t c = begins[f]; c < begins[f + 1]; ++c) about[std::size_t(next[std::size_t(corners[std::size_t(c)])]++)] = std::int32_t(f);
        whole.assign(points * 3, 0.0);
    }
    // The points from one up to another, each by itself.
    void points(int from, int to) {
        for (int p = from; p < to; ++p) {
            const std::int64_t begin = first[std::size_t(p)], end = first[std::size_t(p) + 1];
            if (begin == end) continue;
            const std::int32_t one = about[std::size_t(begin)];
            const double limit = least[std::size_t(material[std::size_t(one)])];
            double sum[3] = {0, 0, 0};
            bool all = true;
            for (std::int64_t i = begin; all && i < end; ++i) {
                const std::int32_t each = about[std::size_t(i)];
                all = each == one || (material[std::size_t(each)] == material[std::size_t(one)] && between(one, each) >= limit);
                for (int c = 0; c < 3; ++c) sum[c] += flat[std::size_t(each) * 3 + c];
            }
            if (all && unit(sum)) for (int c = 0; c < 3; ++c) whole[std::size_t(p) * 3 + c] = sum[c];
        }
    }
    // The normal of a polygon's corner, the point it is.
    void at(std::int32_t polygon, std::int32_t point, double* out) const {
        const double* one = &whole[std::size_t(point) * 3];
        if (one[0] != 0 || one[1] != 0 || one[2] != 0) { for (int c = 0; c < 3; ++c) out[c] = one[c]; return; }
        const double limit = least[std::size_t(material[std::size_t(polygon)])];
        double sum[3] = {0, 0, 0};
        for (std::int64_t i = first[std::size_t(point)]; i < first[std::size_t(point) + 1]; ++i) {
            const std::int32_t each = about[std::size_t(i)];
            if (each == polygon || between(polygon, each) >= limit) for (int c = 0; c < 3; ++c) sum[c] += flat[std::size_t(each) * 3 + c];
        }
        const bool made = unit(sum);
        for (int c = 0; c < 3; ++c) out[c] = made ? sum[c] : c == 1 ? 1 : 0;
    }
};

}  // namespace smoothing

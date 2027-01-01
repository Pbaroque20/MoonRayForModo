// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// A mesh given another pose on the graphics card (pose_recipe.h has the same for the processor, number by number): two plain CUDA kernels, the
// first the patches' points of the cage's, the second the surface's vertices of those. The processor took 22 ms a step over a dragon of a million
// vertices, and what it had made, 48 bytes a vertex, went over the bus after it.
#include "pose_abi.h"
using namespace xpu2::interactive;

struct F3 {
    float x, y, z;
};
static __device__ __forceinline__ F3 at3(const float* p, unsigned i) { return {p[3 * i], p[3 * i + 1], p[3 * i + 2]}; }
static __device__ __forceinline__ void put3(float* p, unsigned i, F3 v) { p[3 * i] = v.x, p[3 * i + 1] = v.y, p[3 * i + 2] = v.z; }
static __device__ __forceinline__ F3 plus(F3 a, F3 b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
static __device__ __forceinline__ F3 times(F3 a, float s) { return {a.x * s, a.y * s, a.z * s}; }
static __device__ __forceinline__ F3 cross(F3 a, F3 b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
static __device__ __forceinline__ float longOf(F3 a) { return sqrtf(a.x * a.x + a.y * a.y + a.z * a.z); }
static __device__ __forceinline__ bool unit(F3 c, F3& to) {
    to = times(c, 1.0f / longOf(c));
    return isfinite(to.x) && isfinite(to.y) && isfinite(to.z);
}

extern "C" __global__ void posePoints(PoseArgs a) {
    const unsigned i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= a.pointCount) return;
    F3 sum{0, 0, 0};
    if (i < a.cageCount) sum = at3(a.cage, i);
    else
        for (unsigned k = a.mixFirst[i - a.cageCount], end = a.mixFirst[i - a.cageCount + 1]; k < end; ++k) sum = plus(sum, times(at3(a.cage, a.mixOf[k]), a.mixWeight[k]));
    reinterpret_cast<float4*>(a.points)[i] = make_float4(sum.x, sum.y, sum.z, 0.0f);
}

// (strand_roots::posed, for a strand's point.)
extern "C" __global__ void poseStrands(StrandArgs a) {
    const unsigned i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= a.count) return;
    const unsigned s = a.strand[i], *v = a.corners + 3 * size_t(s);
    const F3 p = at3(a.skin, v[0]), q = at3(a.skin, v[1]), r = at3(a.skin, v[2]);
    const F3 side = plus(q, times(p, -1.0f)), other = plus(r, times(p, -1.0f));
    F3 along{1, 0, 0}, out{0, 0, 1};
    if (!unit(side, along) || !unit(cross(side, other), out)) along = {1, 0, 0}, out = {0, 0, 1};
    const F3 across = cross(out, along);
    const float *w = a.where + 2 * size_t(s), *l = a.local + 3 * size_t(i);
    const F3 to = plus(plus(p, plus(times(side, w[0]), times(other, w[1]))), plus(plus(times(along, l[0]), times(across, l[1])), times(out, l[2])));
    reinterpret_cast<float4*>(a.points)[i] = make_float4(to.x, to.y, to.z, a.rest[4 * size_t(i) + 3]);
}
extern "C" __global__ void poseBoxes(StrandArgs a) {
    const unsigned i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= a.spanCount) return;
    const float4* p = reinterpret_cast<const float4*>(a.points) + a.spans[3 * size_t(i)];
    float* to = a.boxes + 6 * size_t(i);
    for (int k = 0; k < 3; ++k) to[k] = 3.402823466e+38f, to[3 + k] = -3.402823466e+38f;
    for (unsigned j = 0; j < a.perSpan; ++j) {
        const float q[3] = {p[j].x, p[j].y, p[j].z};
        for (int k = 0; k < 3; ++k) to[k] = fminf(to[k], q[k] - p[j].w), to[3 + k] = fmaxf(to[3 + k], q[k] + p[j].w);
    }
}

extern "C" __global__ void poseVertices(PoseArgs a) {
    constexpr unsigned Points = 20, Row = 8 * Points + 2;  // (X2_SUBD_ROW)
    const unsigned i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= a.vertexCount || a.vertexPatch[i] == ~0u) return;
    const unsigned* of = a.patches + size_t(a.vertexPatch[i]) * Points;
    const float* w = a.rows + size_t(a.vertexRow[i]) * Row;
    F3 c[Points], at{0, 0, 0}, u{0, 0, 0}, v{0, 0, 0};
    for (unsigned k = 0; k < Points; ++k) {
        const float4 p = reinterpret_cast<const float4*>(a.points)[of[k]];
        c[k] = {p.x, p.y, p.z};
        at = plus(at, times(c[k], w[k])), u = plus(u, times(c[k], w[Points + k])), v = plus(v, times(c[k], w[2 * Points + k]));
    }
    F3 normal = cross(u, v);
    const float length = longOf(normal);
    if (length > 1e-5f * (longOf(u) + longOf(v))) normal = times(normal, 1.0f / length);
    else {
        // (Directions that all but coincide, by MoonRay's rule: pose_recipe.h, coinciding.)
        F3 s[5];
        for (unsigned m = 0; m < 5; ++m) {
            s[m] = {0, 0, 0};
            for (unsigned k = 0; k < Points; ++k) s[m] = plus(s[m], times(c[k], w[(3 + m) * Points + k]));
        }
        const F3 byU = plus(cross(s[0], v), cross(u, s[1])), byV = plus(cross(s[1], v), cross(u, s[2]));
        const bool told = unit(plus(times(byU, w[8 * Points]), times(byV, w[8 * Points + 1])), normal);
        u = s[3], v = s[4];
        if (!told && !unit(cross(u, v), normal)) u = {1, 0, 0}, v = {0, 1, 0}, normal = {0, 0, 1};
    }
    if (a.lifts) {
        // Displaced: moved out of that place, along the directions there, by as much as ever, and facing as it did in them (PoseRecipe::alongOf, by).
        const float* l = a.lifts + 8 * size_t(i);
        F3 along = plus(u, times(normal, -(u.x * normal.x + u.y * normal.y + u.z * normal.z)));
        const float flat = longOf(along);
        if (flat > 1e-20f) along = times(along, 1.0f / flat);
        else unit(cross(normal, fabsf(normal.x) < 0.9f ? F3{1, 0, 0} : F3{0, 1, 0}), along);
        const F3 across = cross(normal, along);
        put3(a.positions, i, plus(at, plus(plus(times(along, l[0]), times(across, l[1])), times(normal, l[2]))));
        if (a.normals) put3(a.normals, i, plus(plus(times(along, l[3]), times(across, l[4])), times(normal, l[5])));
        if (a.dpds && a.dpdt && a.ways) {
            const float* y = a.ways + 4 * size_t(i);
            put3(a.dpds, i, plus(plus(times(u, y[0]), times(v, y[1])), times(normal, l[6])));
            put3(a.dpdt, i, plus(plus(times(u, y[2]), times(v, y[3])), times(normal, l[7])));
        }
        return;
    }
    put3(a.positions, i, at);
    if (a.normals) put3(a.normals, i, times(normal, a.side));
    if (a.dpds && a.dpdt && a.ways) {
        const float* y = a.ways + 4 * size_t(i);
        put3(a.dpds, i, plus(times(u, y[0]), times(v, y[1])));
        put3(a.dpdt, i, plus(times(u, y[2]), times(v, y[3])));
    }
}

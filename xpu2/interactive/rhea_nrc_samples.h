// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Rhea's neural radiance cache's training samples (rhea/DESIGN.md 54, rhea/nrc/rhea_nrc.h): XPU2's path vertices with
// what the network takes in (rhea_nrc.h's inputs, each in [0, 1]) and the light leaving them towards where the path
// came from. Both lanes write them into one buffer (atomics); a spatial hash keeps a share of them (keep out of 1024),
// so a frame's samples cover the picture rather than its first tiles. Training data only: no exactness asked of it.
#pragma once

#ifndef RHEA_HD
#ifdef __CUDACC__
#define RHEA_HD __host__ __device__
#else
#define RHEA_HD
#endif
#endif

#ifndef __CUDACC_RTC__  // NVRTC has its maths built in, and no headers
#include <math.h>
#endif

namespace xpu2 {
namespace interactive {
namespace rheanrc {

constexpr int Inputs = 14;  // RHEA_NRC_INPUTS
struct Sample {
    float in[Inputs];
    float L[3];
};
// Where samples go: data (capacity of them), count (atomic; past capacity, left out), the scene's bounds (positions in
// [0, 1]: (p - lo) * inv), and the share kept (out of 1024).
struct Sink {
    Sample* data = nullptr;
    unsigned capacity = 0;
    unsigned* count = nullptr;
    float lo[3] = {0, 0, 0}, inv[3] = {1, 1, 1};
    unsigned keep = 1024;
};

RHEA_HD inline unsigned bitsOf(float f) {
    union {
        float f;
        unsigned u;
    } x;
    x.f = f;
    return x.u;
}
// Whether a vertex at p is among those kept (a hash of its place: the same place kept or not every time).
RHEA_HD inline bool kept(const Sink& s, const float p[3]) {
    if (s.keep >= 1024) return true;
    unsigned h = bitsOf(p[0]) * 0x9E3779B1u ^ bitsOf(p[1]) * 0x85EBCA77u ^ bitsOf(p[2]) * 0xC2B2AE3Du;
    h ^= h >> 15, h *= 0x2C1B3C6Du, h ^= h >> 12;
    return (h & 1023u) < s.keep;
}
// A direction (unit) as two numbers in [0, 1]: theta / pi, phi / 2pi.
RHEA_HD inline void spherical(const float d[3], float& u, float& v) {
    const float z = d[2] < -1.0f ? -1.0f : d[2] > 1.0f ? 1.0f : d[2];
    u = acosf(z) * 0.31830988618f;
    v = atan2f(d[1], d[0]) * 0.15915494309f + 0.5f;
}
RHEA_HD inline float unit(float x) { return x < 0.0f ? 0.0f : x > 1.0f ? 1.0f : x; }
// The inputs at a vertex: p its place, toViewer the unit direction back along the path, n its shading normal (unit),
// roughness, and its diffuse and specular albedos.
RHEA_HD inline void inputs(const Sink& s, const float p[3], const float toViewer[3], const float n[3], float roughness,
                           const float diffuse[3], const float specular[3], float in[Inputs]) {
    for (int k = 0; k < 3; ++k) in[k] = unit((p[k] - s.lo[k]) * s.inv[k]);
    spherical(toViewer, in[3], in[4]);
    spherical(n, in[5], in[6]);
    in[7] = unit(roughness);
    for (int k = 0; k < 3; ++k) in[8 + k] = unit(diffuse[k]), in[11 + k] = unit(specular[k]);
}
RHEA_HD inline void push(const Sink& s, const Sample& q) {
    if (!s.data || !s.count) return;
#ifdef __CUDA_ARCH__
    const unsigned at = atomicAdd(s.count, 1u);
#else
    const unsigned at = __atomic_fetch_add(s.count, 1u, __ATOMIC_RELAXED);
#endif
    if (at < s.capacity) s.data[at] = q;
}

}  // namespace rheanrc
}  // namespace interactive
}  // namespace xpu2

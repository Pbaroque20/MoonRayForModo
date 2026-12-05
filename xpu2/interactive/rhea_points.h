// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Rhea's SHaRC-style learning (rhea/DESIGN.md 49; XPU2_SESSION_RHEA_SHARC): XPU2's path vertices past the first hit,
// recorded by the path tracer on both lanes (async_integrator.h, Radiance::points) while it renders as ever, each the
// light leaving the vertex toward the vertex before it (what the rest of the path brought back, over the throughput that
// reached it), its place, its normal and its object; taken into Rhea's store each pass (ObjectStore::addPoints), so that
// surfaces the camera has not faced (behind it, around corners) are learned as SHaRC's spatial hash radiance cache learns
// every vertex. The pictures XPU2 renders do not change: the records are a side output.
//
// (No standard headers: NVRTC compiles it.)
#pragma once

namespace xpu2 {
namespace interactive {
namespace rheapoints {

// A vertex's record (40 bytes): its place (trace space), its unit normal (any side: the store turns it toward the
// camera), the light leaving it toward the vertex before, its object (the hit's geometry plus one, as Rhea's pixels' obj).
struct Point {
    float p[3];
    float n[3];
    float L[3];
    unsigned obj;
};

// Where a lane's samples append their records: data with room for capacity, count the records made so far (an
// atomic counter: a record past capacity is dropped, count still counted, so the lane can tell how many were lost).
struct Sink {
    Point* data;
    unsigned capacity;
    unsigned* count;
};

#if defined(__CUDACC__) || defined(__CUDACC_RTC__)
__host__ __device__
#endif
inline void push(const Sink& s, const Point& q) {
    if (!s.data || !s.count) return;
#if defined(__CUDA_ARCH__)
    const unsigned at = atomicAdd(s.count, 1u);
#else
    const unsigned at = __atomic_fetch_add(s.count, 1u, __ATOMIC_RELAXED);
#endif
    if (at < s.capacity) s.data[at] = q;
}

// The vertices a sample keeps open at once (its path's vertices past the first, up to this depth).
constexpr unsigned MaxOpen = 8;

}  // namespace rheapoints
}  // namespace interactive
}  // namespace xpu2

// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
//
// An iridescent cloud's depth (dwIridescentCloud; the user, 2026-12-16: iridescent clouds from the Mie table, the
// droplets' size by depth into the cloud). A cloud's newest droplets, at its edges, are small and alike; deeper in they
// have grown. Each size scatters its own corona, rings wide for small droplets and narrow for large ones, so where the
// size changes smoothly across the cloud the corona's colours change with it: iridescence.
//
// The kit works the depth out from the cloud's VDB (vdb_preview.depth_block): a coarse block, each cell's distance
// from the cloud's outside in the grid's own units, and the rows that take a point of the scene into the block's unit
// cube. MoonRay's RainVolume, XPU2 and MoonLightIPR read it alike: cloudShare gives how far a point's droplets are from
// the edge's size (0) to the core's (1), which picks the phase among the cloud's sizes. Smooth (trilinear), so the
// colours are: by the density alone, a noisy cloud's sizes changed at every step along a ray and their rings averaged
// out to white.
#pragma once

#include "rainbow_phase.h"

namespace rainbow {

struct CloudDepth {
    const float* cells = nullptr;  // n[0] * n[1] * n[2] depths, x fastest (stride floats a cell)
    int n[3] = {0, 0, 0};
    int stride = 1;                // XPU2's dense grids hold three floats a cell
    float toLocal[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};  // the scene's space to the block's unit cube, 3x4 rows
    float coreDepth = 1.0f;        // the depth at which the droplets reach the core's size (the cells' units)
};

// How far the droplets at p (the scene's space) are from the edge's size to the core's: 0 to 1. 1 (the core's)
// without a block.
RAINBOW_HD inline float cloudShare(const CloudDepth& c, const float p[3]) {
    if (!c.cells || c.n[0] < 1 || c.n[1] < 1 || c.n[2] < 1 || !(c.coreDepth > 0.0f)) return 1.0f;
    const float* m = c.toLocal;
    float f[3];
    int i0[3], i1[3];
    for (int k = 0; k < 3; ++k) {
        const float u = m[4 * k] * p[0] + m[4 * k + 1] * p[1] + m[4 * k + 2] * p[2] + m[4 * k + 3];
        // Cell centres at (i + 0.5) / n; held to the block's first and last.
        float x = u * float(c.n[k]) - 0.5f;
        x = x < 0.0f ? 0.0f : x > float(c.n[k] - 1) ? float(c.n[k] - 1) : x;
        i0[k] = int(x);
        i1[k] = i0[k] + 1 < c.n[k] ? i0[k] + 1 : i0[k];
        f[k] = x - float(i0[k]);
    }
    auto at = [&](int x, int y, int z) {
        return c.cells[(size_t(z) * size_t(c.n[1]) * size_t(c.n[0]) + size_t(y) * size_t(c.n[0]) + size_t(x)) * size_t(c.stride)];
    };
    const float d =
        (1 - f[2]) * ((1 - f[1]) * ((1 - f[0]) * at(i0[0], i0[1], i0[2]) + f[0] * at(i1[0], i0[1], i0[2])) +
                      f[1] * ((1 - f[0]) * at(i0[0], i1[1], i0[2]) + f[0] * at(i1[0], i1[1], i0[2]))) +
        f[2] * ((1 - f[1]) * ((1 - f[0]) * at(i0[0], i0[1], i1[2]) + f[0] * at(i1[0], i0[1], i1[2])) +
                f[1] * ((1 - f[0]) * at(i0[0], i1[1], i1[2]) + f[0] * at(i1[0], i1[1], i1[2])));
    const float t = d / c.coreDepth;
    return t < 0.0f ? 0.0f : t > 1.0f ? 1.0f : t;
}

// Which of count sizes (edge first, core last) a share picks: the nearest.
RAINBOW_HD inline int cloudSize(float share, int count) {
    const int k = int(share * float(count - 1) + 0.5f);
    return k < 0 ? 0 : k >= count ? count - 1 : k;
}

}  // namespace rainbow

// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
#pragma once
#include "modo_bucket_size.h"
#include <moonray/rendering/rndr/FrameState.h>
#include <moonray/rendering/rndr/TileScheduler.h>
#include <numeric>

namespace moonray {
namespace rndr {

// Keep the kit's grouped traversal confined to CPU schedulers. The driver
// owns both the scheduler and mFs, which it refreshes before generateTiles.
template<class Base>
class ModoCpuTiles final : public Base {
    const FrameState& frame;
public:
    explicit ModoCpuTiles(const FrameState& fs) : frame(fs) {}

    void generateTileIndices(scene_rdl2::alloc::Arena* arena, unsigned nx, unsigned ny,
                             uint32_t* indices, uint32_t seed) const override {
        Base::generateTileIndices(arena, nx, ny, indices, seed);
        const unsigned side = modoBucketSize(frame.mWidth, frame.mHeight) / 8;
        const unsigned ox = (unsigned(frame.mViewport.mMinX) >> 3) % side;
        const unsigned oy = (unsigned(frame.mViewport.mMinY) >> 3) % side;
        const unsigned bx = (ox + nx + side - 1) / side;
        const unsigned by = (oy + ny + side - 1) / side;
        std::vector<uint32_t> buckets(bx * by);
        Base::generateTileIndices(arena, bx, by, buckets.data(), seed);
        std::vector<uint32_t> order(nx * ny);
        std::iota(order.begin(), order.end(), 0u);
        auto rank = [&](unsigned i) {
            return buckets[((i / nx + oy) / side) * bx + ((i % nx + ox) / side)];
        };
        std::sort(order.begin(), order.end(), [&](unsigned a, unsigned b) {
            const unsigned ra = rank(a), rb = rank(b);
            return ra == rb ? indices[a] < indices[b] : ra < rb;
        });
        for (unsigned i = 0; i < order.size(); ++i) indices[order[i]] = i;
    }
};

inline std::unique_ptr<TileScheduler>
modoCpuScheduler(TileScheduler::Type type, const FrameState& fs)
{
    switch (type) {
    case TileScheduler::TOP: return std::make_unique<ModoCpuTiles<TopTileScheduler>>(fs);
    case TileScheduler::BOTTOM: return std::make_unique<ModoCpuTiles<BottomTileScheduler>>(fs);
    case TileScheduler::LEFT: return std::make_unique<ModoCpuTiles<LeftTileScheduler>>(fs);
    case TileScheduler::RIGHT: return std::make_unique<ModoCpuTiles<RightTileScheduler>>(fs);
    case TileScheduler::MORTON: return std::make_unique<ModoCpuTiles<MortonTileScheduler>>(fs);
    case TileScheduler::RANDOM: return std::make_unique<ModoCpuTiles<RandomTileScheduler>>(fs);
    case TileScheduler::SPIRAL_SQUARE: return std::make_unique<ModoCpuTiles<SpiralSquareTileScheduler>>(fs);
    case TileScheduler::SPIRAL_RECT: return std::make_unique<ModoCpuTiles<SpiralRectTileScheduler>>(fs);
    case TileScheduler::MORTON_SHIFTFLIP: return std::make_unique<ModoCpuTiles<MortonShiftFlipTileScheduler>>(fs);
    default: return TileScheduler::create(type);
    }
}

} // namespace rndr
} // namespace moonray

#pragma once
// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 Raphael Tobar. MoonLightIPR is not affiliated with DreamWorks Animation; see moonlightipr/NOTICE.md.
// Which of a material's layers a look at one of its channels alone depends on. All of them were gone through for each: four times more at every
// bumped point, for the height a step to each side of it, once more for a displaced one's slope, and at each surface that is partly absent a
// ray passes, for whether it is there. The kernel leaves out what is not marked for the look it takes (evalLayers).
#include "device/shared.h"

#include <cstdint>
#include <vector>

namespace moonlightipr {

// The layers that what is found in these channels (a bit each) at the end comes of: those that write them, what those are masked or looked up
// by, and the groups they are in with the masks of those.
template <class LayerT>
std::vector<bool> layersBehind(const LayerT* layers, unsigned count, uint32_t channels) {
    std::vector<bool> behind(count, false);
    std::vector<int> group(count, -1), opened;  // the group each is in, by where that begins; where it ends
    std::vector<unsigned> closes(count, count);
    for (unsigned i = 0; i < count; ++i) {
        if (layers[i].channel == LAYER_GROUP_END) {
            if (!opened.empty()) closes[size_t(opened.back())] = i, opened.pop_back();
            group[i] = opened.empty() ? -1 : opened.back();
            continue;
        }
        group[i] = opened.empty() ? -1 : opened.back();
        if (layers[i].channel == LAYER_GROUP_BEGIN) opened.push_back(int(i));
    }
    uint32_t wanted = channels, masks = 0;
    const auto take = [&](unsigned i) {
        behind[i] = true;
        const auto& layer = layers[i];
        if (layer.flags & LAYER_MASKED) masks |= 1u << ((layer.flags >> LAYER_MASK_SHIFT) & (MASK_REGISTERS - 1));
        if ((layer.flags & LAYER_RAMP) && layer.uvSlot < CHANNEL_COUNT) wanted |= 1u << layer.uvSlot;
    };
    for (bool more = true; more;) {
        more = false;
        for (unsigned i = 0; i < count; ++i) {
            if (behind[i] || layers[i].channel == LAYER_GROUP_BEGIN || layers[i].channel == LAYER_GROUP_END) continue;
            const unsigned to = layers[i].channel;
            const bool mask = to >= LAYER_MASK_BASE && to < LAYER_MASK_BASE + MASK_REGISTERS;
            // (A group's own mask counts where the group does.)
            const bool taken = mask ? (masks >> (to - LAYER_MASK_BASE)) & 1u
                                    : to < CHANNEL_COUNT && (((wanted >> to) & 1u) || (to == CHANNEL_GROUP_MASK && group[i] >= 0 && behind[size_t(group[i])]));
            if (!taken) continue;
            take(i), more = true;
            for (int g = group[i]; g >= 0 && !behind[size_t(g)]; g = group[size_t(g)]) {
                take(unsigned(g));
                if (closes[size_t(g)] < count) take(closes[size_t(g)]);
            }
        }
    }
    return behind;
}

// The marks a material's layers get for those looks.
template <class LayerT>
void markLayers(LayerT* layers, unsigned count) {
    static_assert(CHANNEL_COUNT <= 32, "a bit for each channel");
    const struct {
        uint32_t channels;
        unsigned mark;
    } looks[] = {{1u << CHANNEL_BUMP, LAYER_FOR_BUMP}, {1u << CHANNEL_SLOPE, LAYER_FOR_SLOPE}, {(1u << CHANNEL_DISSOLVE) | (1u << CHANNEL_STENCIL), LAYER_FOR_PRESENCE}};
    for (const auto& look : looks) {
        bool any = false;
        for (unsigned i = 0; i < count && !any; ++i) any = layers[i].channel < CHANNEL_COUNT && ((look.channels >> layers[i].channel) & 1u);
        if (!any) continue;
        const std::vector<bool> behind = layersBehind(layers, count, look.channels);
        for (unsigned i = 0; i < count; ++i)
            if (behind[i]) layers[i].flags |= look.mark;
    }
}

}

// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
#pragma once
#include "modo_pass_preview.h"
#include <moonray/rendering/rndr/RenderOutputDriver.h>
#include <string>

// The picture of the render output a session shows under a name ("/modo/preview/<view>"), as it stands. False for one
// that is not there, or that is no picture (deep and Cryptomatte data). pixels is the render buffer's picture, for the
// outputs made from it; filtered says whether a display filter makes this one.
template <class Context>
bool modoOutputPicture(const Context& context, const std::string& view, const scene_rdl2::fb_util::RenderBuffer& pixels,
                       ModoOutputPicture& picture, bool* filtered = nullptr)
{
    const auto* outputs = context.getRenderOutputDriver();
    for (unsigned i = 0; i < outputs->getNumberOfRenderOutputs(); ++i) {
        if (outputs->getRenderOutput(i)->getName() != "/modo/preview/" + view) continue;
        if (outputs->requiresDeepBuffer(i) || outputs->requiresCryptomatteBuffer(i)) return false;
        scene_rdl2::fb_util::HeatMapBuffer heat;
        scene_rdl2::fb_util::FloatBuffer weight;
        scene_rdl2::fb_util::RenderBuffer odd;
        const bool needsHeat = outputs->requiresHeatMap(i), needsWeight = outputs->requiresWeightBuffer(i);
        const bool needsOdd = outputs->requiresRenderBufferOdd(i);
        if (needsHeat) context.snapshotHeatMapBuffer(&heat, true, false);
        if (needsWeight) context.snapshotWeightBuffer(&weight, true, false);
        if (needsOdd) context.snapshotRenderBufferOdd(&odd, true, false);
        context.snapshotRenderOutput(&picture.pixels, i, &pixels, &pixels, needsHeat ? &heat : nullptr,
                                     needsWeight ? &weight : nullptr, needsOdd ? &odd : nullptr, true, false);
        picture.channels = outputs->getNumberOfChannels(i);
        if (filtered) *filtered = outputs->requiresDisplayFilter(i);
        return picture.channels && picture.channels <= 3 && picture.pixels.getWidth() == pixels.getWidth() &&
               picture.pixels.getHeight() == pixels.getHeight();
    }
    return false;
}

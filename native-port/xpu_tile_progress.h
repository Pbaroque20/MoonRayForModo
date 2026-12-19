// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
#pragma once
#include "modo_protocol_line.h"
#include "modo_bucket_size.h"
#include <moonray/rendering/rndr/RenderContext.h>
#include <moonray/rendering/rndr/RenderDriver.h>
#include <scene_rdl2/render/util/BitUtils.h>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <sstream>

// Mirrors moonray_gui RenderGui::showTileProgress. RenderContext merges and
// clears each thread's tile bits. Read them once per displayed interval, never
// from the beauty pass or the GPU intersection queues.
class XpuTileProgress {
    moonray::rndr::RenderContext& context;
    scene_rdl2::util::BitArray touched;
    unsigned lastActivity = 0;
    unsigned long long step = 0;
    bool visible = false;
public:
    explicit XpuTileProgress(moonray::rndr::RenderContext& c) : context(c) {}

    std::chrono::microseconds period() const {
        double fps = context.getSceneContext().getSceneVariables().get(scene_rdl2::rdl2::SceneVariables::sFpsKey);
        if (!std::isfinite(fps) || fps < 0.000001) fps = 24.;
        return std::chrono::microseconds(std::max<long long>(1, std::llround(1000000. / fps)));
    }

    // CLI batch has no live beauty transport. It may sample tiles on its own.
    void update(const std::string& generation, unsigned width, unsigned height) {
        if (context.isFrameComplete()) return;
        if (context.getRenderMode() != moonray::rndr::RenderMode::BATCH && !context.isFrameReadyForDisplay()) return;
        const unsigned activity = context.getFilmActivity();
        if (activity == lastActivity) return;
        lastActivity = activity;
        snapshot(generation, width, height);
    }

    // Interactive XPU calls this only from the same update that sent the image.
    void snapshot(const std::string& generation, unsigned width, unsigned height) {
        const auto* tiles = context.getTiles();
        if (!tiles || tiles->empty()) return;
        if (touched.getNumBits() != tiles->size()) {
            touched.init(unsigned(tiles->size()));
            visible = false;
        }
        context.getTilesRenderedTo(touched);
        // Suppress dense early coverage only until the first sparse update.
        // Use the scheduled viewport, including partial edge tiles.
        if (!visible) {
            const float ratio = float(double(touched.getNumBitsSet()) / double(tiles->size()));
            if (ratio < 0.1f) visible = true;
            else return;
        }
        ++step;
        // Keep each line within the kit's 512-rectangle bound. Chunks with the
        // same step are a single snapshot, including an empty step for fading.
        const auto header = "@@MODO_XPU_TILES " + generation + " " + std::to_string(width) + " " +
            std::to_string(height) + " " + std::to_string(step) + " " + std::to_string(modoBucketSize(width, height));
        std::ostringstream line;
        line << header;
        unsigned count = 0;
        touched.forEachBitSet([&](unsigned index) {
            if (index >= tiles->size()) return;
            const auto& t = (*tiles)[index];
            line << " " << t.mMinX << "," << t.mMinY << "," << t.mMaxX << "," << t.mMaxY;
            if (++count == 512) {
                modoProtocolLine(line.str());
                line.str("");
                line << header;
                count = 0;
            }
        });
        // A short last packet commits the entire snapshot, including exact
        // multiples of 512. The host never presents a half-populated tile set.
        modoProtocolLine(line.str());
    }
};


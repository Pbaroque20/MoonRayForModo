// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
#pragma once
#include <scene_rdl2/common/fb_util/FbTypes.h>
#include <atomic>
#include <mutex>
#include <utility>

// One driver per session process. Only the render coordinator snapshots an in-progress
// XPU beauty, after all workers have drained their queues. A published PixelBuffer
// shares immutable storage with the reader, never a pointer into the live film.
class ModoPassPreview {
    using Buffer = scene_rdl2::fb_util::RenderBuffer;
    std::mutex mutex;
    Buffer latest;
    unsigned revision = 0;
public:
    std::atomic<bool> enabled{false};

    // The session calls this between stopFrame and the next startFrame.
    void reset() {
        enabled.store(false);
        std::lock_guard<std::mutex> lock(mutex);
        latest = Buffer();
        revision = 0;
    }

    void publish(Buffer&& buffer) {
        std::lock_guard<std::mutex> lock(mutex);
        latest = std::move(buffer);
        ++revision;
    }

    bool newerThan(unsigned seen) {
        std::lock_guard<std::mutex> lock(mutex);
        return revision > seen;
    }

    bool read(Buffer& buffer, unsigned& seen, bool repeat) {
        std::lock_guard<std::mutex> lock(mutex);
        if (!revision || (!repeat && seen == revision)) return false;
        buffer = latest;
        seen = revision;
        return true;
    }
};

// The singleton lives in rendering_rndr.dll, shared by the CLI and the driver.
extern "C" ModoPassPreview* modoPassPreview();

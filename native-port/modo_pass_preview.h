// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
#pragma once
#include <scene_rdl2/common/fb_util/FbTypes.h>
#include <scene_rdl2/common/fb_util/VariablePixelBuffer.h>
#include <atomic>
#include <cstdlib>
#include <mutex>
#include <string>
#include <utility>

// Whether MoonRay's display filters wait for a tile's light, in XPU and vector mode: unless started with
// MOONRAY_MODO_SETTLED_FILTERS=0 (a MoonRay Source Override: with it off they are made as MoonRay makes them).
inline bool modoSettledFilters()
{
    static const bool on = [] {
        const char* value = std::getenv("MOONRAY_MODO_SETTLED_FILTERS");
        return !value || value[0] != '0';
    }();
    return on;
}

// A render output's picture, and how many channels its pixels have (1 to 3).
struct ModoOutputPicture {
    scene_rdl2::fb_util::VariablePixelBuffer pixels;
    unsigned channels = 0;
};

// One driver per session process. Only the render coordinator snapshots an in-progress
// XPU picture, after all workers have drained their queues. A published PixelBuffer
// shares immutable storage with the reader, never a pointer into the live film.
class ModoPassPreview {
    using Buffer = scene_rdl2::fb_util::RenderBuffer;
    std::mutex mutex;
    Buffer latest;
    unsigned revision = 0;
    // The buffer the session shows in place of the beauty, by its name there ("" for the beauty), and its picture
    // of the same pass as the beauty's.
    std::string shown, taken;
    ModoOutputPicture output;
    unsigned outputRevision = 0;
public:
    std::atomic<bool> enabled{false};

    // The session calls this between stopFrame and the next startFrame.
    void reset() {
        enabled.store(false);
        std::lock_guard<std::mutex> lock(mutex);
        latest = Buffer();
        output = ModoOutputPicture();
        taken.clear();
        revision = outputRevision = 0;
    }

    // The view the session shows: a buffer other than the beauty is pictured with it from the next pass's end on.
    void show(const std::string& view) {
        std::lock_guard<std::mutex> lock(mutex);
        shown = view == "beauty" ? std::string() : view;
    }
    std::string wanted() {
        std::lock_guard<std::mutex> lock(mutex);
        return shown;
    }

    void publish(Buffer&& buffer) {
        std::lock_guard<std::mutex> lock(mutex);
        latest = std::move(buffer);
        ++revision;
    }
    void publish(Buffer&& buffer, const std::string& view, ModoOutputPicture&& picture) {
        std::lock_guard<std::mutex> lock(mutex);
        latest = std::move(buffer);
        output = std::move(picture);
        taken = view;
        outputRevision = ++revision;
    }

    bool newerThan(unsigned seen) {
        std::lock_guard<std::mutex> lock(mutex);
        return revision > seen;
    }
    // The other buffer's picture is there to have while it is of the pass that ended last: one of an earlier pass,
    // of a view looked at again since, is older than the film itself.
    bool newerThan(const std::string& view, unsigned seen) {
        std::lock_guard<std::mutex> lock(mutex);
        return taken == view && outputRevision == revision && outputRevision > seen;
    }
    bool current(const std::string& view) { return newerThan(view, 0); }

    bool read(Buffer& buffer, unsigned& seen, bool repeat) {
        std::lock_guard<std::mutex> lock(mutex);
        if (!revision || (!repeat && seen == revision)) return false;
        buffer = latest;
        seen = revision;
        return true;
    }
    bool read(const std::string& view, ModoOutputPicture& picture, unsigned& seen, bool repeat) {
        std::lock_guard<std::mutex> lock(mutex);
        if (taken != view || !outputRevision || outputRevision != revision || (!repeat && seen == outputRevision)) return false;
        picture = output;
        seen = outputRevision;
        return true;
    }
};

// The singleton lives in rendering_rndr.dll, shared by the CLI and the driver.
extern "C" ModoPassPreview* modoPassPreview();

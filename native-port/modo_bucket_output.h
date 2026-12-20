// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
#pragma once
#include "modo_bucket_tracker.h"
#include "modo_xpu_scheduling.h"
#include "xpu_tile_progress.h"
#include "modo_bucket_size.h"
#include "modo_protocol_line.h"
#include <sstream>
#include <cstdlib>
#include <chrono>
#include <thread>
#include <windows.h>
#include <set>
#include <algorithm>
// Publish one atomic worker sample. The XPU viewer derives the larger boxes
// from the same positions and bucket size, so a display toggle never changes
// traversal or mixes worker samples taken at two different times.
inline void modoXpuWorkers(const std::string& generation, unsigned width, unsigned height, uint64_t step) {
    uint64_t rectangles[512];
    const unsigned count = modoBucketSnapshot(rectangles, 512);
    std::ostringstream line;
    line << "@@MODO_XPU_WORKERS " << generation << " " << width << " " << height
         << " " << step << " " << modoBucketSize(width, height);
    for (unsigned i=0; i<count; ++i) {
        const auto r = rectangles[i];
        line << " " << (r&65535) << "," << ((r>>16)&65535) << "," << ((r>>32)&65535) << "," << ((r>>48)&65535);
    }
    modoProtocolLine(line.str());
}

inline void modoBucketOutput(const std::string& generation,unsigned width,unsigned height) {
    uint64_t rectangles[512];
    unsigned count=modoBucketSnapshot(rectangles,512);
    std::ostringstream line;
    line << "@@MODO_TILES " << generation << " " << width << " " << height;
    // Report occupied scheduling buckets, not invented progress percentages.
    std::set<uint64_t> active;
    const unsigned size=modoBucketSize(width,height);
    for(unsigned i=0;i<count;++i) {
        auto r=rectangles[i];
        unsigned x0=unsigned(r&65535)/size*size;
        unsigned y0=unsigned((r>>16)&65535)/size*size;
        unsigned x1=std::min(x0+size,width),y1=std::min(y0+size,height);
        active.insert(uint64_t(x0)|(uint64_t(y0)<<16)|(uint64_t(x1)<<32)|(uint64_t(y1)<<48));
    }
    for(auto r:active) {
        line << " " << (r&65535) << "," << ((r>>16)&65535) << "," << ((r>>32)&65535) << "," << ((r>>48)&65535);
    }
    // One pipe write keeps both views of the same sample together.
    line << "\n@@MODO_WORKERS " << generation << " " << width << " " << height;
    for(unsigned i=0;i<count;++i){
        auto r=rectangles[i];
        line << " " << (r&65535) << "," << ((r>>16)&65535) << "," << ((r>>32)&65535) << "," << ((r>>48)&65535);
    }
    modoProtocolLine(line.str());
}

// The CLI progress line and completed images can be hundreds of milliseconds apart.
// Sample real worker positions independently, at most once per display interval.
// A local waitable timer avoids changing the system's timer resolution.
class ModoBucketReporter {
    HANDLE done = nullptr;
    std::thread thread;
public:
    ModoBucketReporter(std::string generation, unsigned width, unsigned height, moonray::rndr::RenderContext& context,
                       bool session = false) {
        // Windows XPU and CPU sample occupied worker slots on their own clock.
        // Linux XPU instead sends tile history with each interactive beauty.
        const bool xpu = context.getCurrentExecutionMode() == moonray::mcrt_common::ExecutionMode::XPU;
        const bool history = xpu && !moonray::rndr::modoGroupedTiles(true);
        if (session && history) return;
        const char* enabled = std::getenv("MOONRAY_MODO_BUCKETS");
        if (!enabled || enabled[0] != '1') return;
        done = CreateEventW(nullptr, TRUE, FALSE, nullptr);
        if (!done) return;
        try {
            const auto tick = history ? XpuTileProgress(context).period() : std::chrono::microseconds(16667);
            thread = std::thread([this, generation, width, height, &context, xpu, history, tick]() {
                using namespace std::chrono;
                uint64_t step = 0;
                XpuTileProgress progress(context);
                HANDLE timer = CreateWaitableTimerExW(nullptr, nullptr,
                    CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_MODIFY_STATE | SYNCHRONIZE);
                const HANDLE events[] = {done, timer};
                auto next = steady_clock::now();
                for (;;) {
                    if (history) progress.update(generation, width, height);
                    else if (xpu) modoXpuWorkers(generation, width, height, ++step);
                    else modoBucketOutput(generation, width, height);
                    next += tick;
                    const auto now = steady_clock::now();
                    if (next <= now) next = now + tick; // no catch-up bursts after a blocked pipe
                    LARGE_INTEGER due;
                    due.QuadPart = -std::max<LONGLONG>(1, duration_cast<nanoseconds>(next - now).count() / 100);
                    if (timer && SetWaitableTimer(timer, &due, 0, nullptr, nullptr, FALSE)) {
                        if (WaitForMultipleObjects(2, events, FALSE, INFINITE) != WAIT_OBJECT_0 + 1) break;
                    } else {
                        // Older Windows builds may lack high resolution waitable timers.
                        if (WaitForSingleObject(done, DWORD(std::max<long long>(1, tick.count() / 1000))) != WAIT_TIMEOUT) break;
                        next = steady_clock::now();
                    }
                }
                if (timer) CloseHandle(timer);
            });
        } catch (const std::system_error&) {
            CloseHandle(done);
            done = nullptr; // missing telemetry must not cancel a render
        }
    }
    void stop() {
        if (!done) return;
        SetEvent(done);
        thread.join();
        CloseHandle(done);
        done = nullptr;
    }
    ~ModoBucketReporter() { stop(); }
};

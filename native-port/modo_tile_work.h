// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
#pragma once
#include <atomic>
#include <cstdint>
#include <memory>
#include <vector>

// Monitor the native queues of XPU and vector mode without waiting on them. One
// entry per 8x8 film tile, independent of the scheduler's permutation and the UI
// grouping. A producer holds a reference from the start of a tile until it has
// queued its primaries. Each path holds one until its children, shadow queries,
// radiances and entries of the other buffers have been queued. Those last two
// retire only after the film writes.
class ModoTileWork {
    using Counter = std::atomic<uint64_t>;
    std::unique_ptr<Counter[]> tiles;
    unsigned columns = 0, count = 0;

    unsigned index(unsigned x, unsigned y) const { return (y >> 3)*columns + (x >> 3); }
    Counter& tile(uint32_t pixel) { return tiles[index(pixel & 0xffffu, pixel >> 16)]; }

public:
    // Only the frame coordinator changes the grid, before launching workers, and
    // settles it between passes: a count that had gone wrong would hold its tile's
    // picture back for the rest of the frame.
    void settle() {
        for (unsigned i=0; i<count; ++i) tiles[i].store(tiles[i].load(std::memory_order_relaxed) & ~uint64_t(0xffffffffu), std::memory_order_release);
    }
    void reset(unsigned width, unsigned height) {
        columns = (width+7)/8;
        count = columns*((height+7)/8);
        tiles.reset(count ? new Counter[count] : nullptr);
        for (unsigned i=0; i<count; ++i) tiles[i].store(0, std::memory_order_relaxed);
    }
    bool enabled() const { return count != 0; }

    class Producer {
        Counter* counter;
    public:
        Producer(ModoTileWork& work, unsigned x, unsigned y)
            : counter(work.enabled() ? &work.tiles[work.index(x,y)] : nullptr) {
            // Change the epoch even when all the work finishes inside one snapshot.
            if (counter) counter->fetch_add((uint64_t(1)<<32) + 1, std::memory_order_acq_rel);
        }
        Producer(const Producer&) = delete;
        Producer& operator=(const Producer&) = delete;
        ~Producer() { if (counter) counter->fetch_sub(1, std::memory_order_release); }
    };

    void submit(uint32_t pixel) { tile(pixel).fetch_add(1, std::memory_order_relaxed); }
    void finish(uint32_t pixel, unsigned n=1) { tile(pixel).fetch_sub(n, std::memory_order_release); }

    template<class Ray>
    void finishRays(unsigned n, Ray** rays) {
        if (enabled()) for (unsigned i=0; i<n; ++i) finish(rays[i]->mSubpixel.mPixel);
    }
    template<class Entry>
    void submitEntries(unsigned n, const Entry* entries) {
        if (enabled()) for (unsigned i=0; i<n; ++i) submit(entries[i].mPixel);
    }

    using Snapshot = std::vector<uint64_t>;
    void before(Snapshot& stamps) const {
        stamps.resize(count);
        for (unsigned i=0; i<count; ++i) stamps[i] = tiles[i].load(std::memory_order_acquire);
    }
    // Whether a tile had nothing outstanding as before() looked, and has been given nothing since.
    bool resting(const Snapshot& before, unsigned x, unsigned y) const {
        const uint64_t prior = before[index(x,y)];
        return uint32_t(prior) == 0 && tiles[index(x,y)].load(std::memory_order_acquire) == prior;
    }
    void after(Snapshot& stamps) const {
        std::atomic_thread_fence(std::memory_order_acq_rel);
        for (unsigned i=0; i<count; ++i) {
            const uint64_t prior = stamps[i];
            stamps[i] = uint32_t(prior)==0 && tiles[i].load(std::memory_order_acquire)==prior;
        }
    }
    bool ready(const Snapshot& stamps, unsigned x, unsigned y) const {
        return enabled() && stamps[index(x,y)] != 0;
    }
    bool drained() const {
        for (unsigned i=0; i<count; ++i)
            if (uint32_t(tiles[i].load(std::memory_order_acquire)) != 0) return false;
        return true;
    }
};

// The renderer DLL owns this state. The session reads it after frame readiness.
extern "C" ModoTileWork* modoTileWork();

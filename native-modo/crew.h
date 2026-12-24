// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Threads that read Modo's meshes beside the one that asked, each made known to Modo while it lives, as its SDK asks
// (ILxThreadService InitThread and CleanupThread): one mesh by several of them (mesh_reader.cpp), or several meshes, each by
// one (mesh_digest.cpp, mesh_surfaces.cpp). Modo's main thread is the one that asks, and waits; the accessors a mesh is read
// with are made by it.
#pragma once
#include <lx_thread.hpp>
#include <algorithm>
#include <atomic>
#include <condition_variable>
#include <cstdlib>
#include <functional>
#include <mutex>
#include <stdexcept>
#include <thread>
#include <vector>

namespace crew {
class Crew {
    CLxUser_ThreadService service;
    std::vector<std::thread> pool;
    std::mutex lock;
    std::condition_variable called, answered;
    const std::function<void(unsigned)>* job = nullptr;
    unsigned step = 0, wanted = 0, busy = 0;
    bool over = false;

    void serve(unsigned own) {
        service.InitThread();
        for (unsigned seen = 0;;) {
            const std::function<void(unsigned)>* work;
            {
                std::unique_lock<std::mutex> held(lock);
                called.wait(held, [&] { return over || step != seen; });
                if (over) break;
                seen = step;
                if (own >= wanted) continue;
                work = job;
            }
            (*work)(own);
            std::lock_guard<std::mutex> held(lock);
            if (!--busy) answered.notify_one();
        }
        service.CleanupThread();
    }

public:
    // How many threads may read, the asking one among them (0: as many as the machine has).
    explicit Crew(int asked) {
        static const int set = [] { const char* v = std::getenv("MOONRAY_MODO_MESH_THREADS"); return v ? std::atoi(v) : 0; }();
        if (asked <= 0) asked = set > 0 ? set : int(std::max(1u, std::thread::hardware_concurrency()));
        // Without Modo's services (an adapter loaded as a library, not as its plug-in) the asking thread reads alone.
        if (!service.m_loc) asked = 1;
        try {
            pool.reserve(std::size_t(asked));
            for (int i = 1; i < asked; ++i) pool.emplace_back([this, i] { serve(unsigned(i)); });
        } catch (const std::exception&) {}      // fewer, then
    }
    ~Crew() {
        { std::lock_guard<std::mutex> held(lock); over = true; }
        called.notify_all();
        for (std::thread& thread : pool) thread.join();
    }
    unsigned count() const { return unsigned(pool.size()) + 1; }
    // work(i) for each i under hands at once, 0 by this thread; back when all are done. work throws nothing.
    void all(unsigned hands, const std::function<void(unsigned)>& work) {
        if (hands > 1) {
            { std::lock_guard<std::mutex> held(lock); job = &work; wanted = hands; busy = hands - 1; ++step; }
            called.notify_all();
        }
        work(0);
        if (hands > 1) {
            std::unique_lock<std::mutex> held(lock);
            answered.wait(held, [&] { return !busy; });
        }
    }
};

// work(i) for every i in order, the next taken by whichever thread is free: several meshes, each read by one thread. The last
// of them (the least, where order goes from the most work to the least) by this thread alone and first, so that whatever Modo
// makes at the first reading of any mesh stands before the others start. work throws nothing.
inline void each(const std::vector<int>& order, int threads, const std::function<void(int)>& work) {
    if (order.empty()) return;
    work(order.back());
    const int count = int(order.size()) - 1;
    if (count < 1) return;
    std::atomic<int> next{0};
    const std::function<void(unsigned)> take = [&](unsigned) { for (int at; (at = next.fetch_add(1)) < count;) work(order[std::size_t(at)]); };
    if (count < 2 || threads == 1) { take(0); return; }
    Crew all(threads);
    all.all(std::min(all.count(), unsigned(count)), take);
}
}

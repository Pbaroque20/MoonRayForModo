// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// A preview's pictures through a dwVintageFilter's film, each whole and in memory, at the rate they are made: the display
// filter's own arithmetic (film.isph, by film_picture.ispc a row at a time) on the processor's threads. The film's grain is
// where it is on the film, whatever the picture: it is worked out once for a size and a frame, and kept.
#pragma once
#include "film_settings.h"
#include "film_picture_ispc.h"
#include "../moonlightipr/session/display_lut.h"
#include <atomic>
#include <condition_variable>
#include <functional>
#include <memory>
#include <mutex>
#include <thread>
#include <vector>
#ifdef _WIN32
#include <windows.h>
#endif

// Threads that last, asleep between pictures: a picture's rows are shared out among them and the caller's own.
class FilmThreads {
    std::vector<std::thread> threads;
    std::mutex mutex;
    std::condition_variable wake, ended;
    const std::function<void(unsigned, unsigned)>* work = nullptr;
    std::atomic<unsigned> next{0};
    unsigned count = 0, round = 0, busy = 0;
    bool quit = false;

    void share(unsigned thread) {
        for (unsigned y; (y = next.fetch_add(4)) < count;)
            for (const unsigned end = std::min(y + 4, count); y < end; ++y) (*work)(y, thread);
    }

public:
    // Ahead of the renderer's own threads, which take every processor: a picture is a few milliseconds of them.
    static void ahead() {
#ifdef _WIN32
        SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_ABOVE_NORMAL);
#endif
    }
    static unsigned most() { return std::clamp(std::thread::hardware_concurrency(), 1u, 32u); }
    ~FilmThreads() {
        {
            std::lock_guard<std::mutex> lock(mutex);
            quit = true;
        }
        wake.notify_all();
        for (std::thread& t : threads) t.join();
    }
    // f(row, thread) for every row, by the threads (made the first time) and this one.
    void run(unsigned rows, const std::function<void(unsigned, unsigned)>& f) {
        std::unique_lock<std::mutex> lock(mutex);
        while (threads.size() + 1 < most())
            threads.emplace_back([this, k = unsigned(threads.size()) + 1] {
                ahead();
                std::unique_lock<std::mutex> own(mutex);
                for (unsigned seen = 0;;) {
                    wake.wait(own, [&] { return quit || round != seen; });
                    if (quit) return;
                    seen = round;
                    own.unlock();
                    share(k);
                    own.lock();
                    if (--busy == 0) ended.notify_one();
                }
            });
        work = &f, count = rows, next = 0, busy = unsigned(threads.size()), ++round;
        lock.unlock();
        wake.notify_all();
        share(0);
        lock.lock();
        ended.wait(lock, [&] { return busy == 0; });
    }
};

class FilmPicture {
    ispc::VintageFilter film{};
    const float* rgb = nullptr;
    unsigned w = 0, h = 0, stride = 0;
    bool halos = false, grains = false;
    std::vector<float> sums, grain;                 // each row's part of the halation; the grain before its strength
    std::vector<int> lit;                           // whether a row has any halation
    std::vector<std::vector<float>> scratch;        // a row of highlights for each thread
    struct Kept {
        unsigned w = 0, h = 0, seed = 0;
        float cells = 0, blend = 0;
        bool operator==(const Kept& o) const { return w == o.w && h == o.h && seed == o.seed && cells == o.cells && blend == o.blend; }
    } kept;                                         // what the grain was worked out for
    FilmThreads threads;

    // The rows a row's halation adds, in the filter's order, those with none left out.
    int gather(unsigned y, const float** rows, float* weights) const {
        int n = 0;
        if (halos)
            for (int j = -film.tapCount; j <= film.tapCount; ++j) {
                const int row = std::clamp(int(y) + (j < 0 ? -film.offsets[-j] : film.offsets[j]), 0, int(h) - 1);
                if (lit[row]) rows[n] = &sums[size_t(row) * stride], weights[n++] = film.weights[std::abs(j)];
            }
        return n;
    }

public:
    // What a picture's pixels may be read past their end (film_picture.ispc).
    static constexpr size_t Beyond = 64;

    // A picture to develop: linear RGB, three floats a pixel, rows from the bottom, with room for Beyond floats after them;
    // not copied, so there until its last rows are had. False: no such film.
    bool take(const float* pixels, unsigned width, unsigned height, const FilmSettings& settings) {
        if (!width || !height || !filmParameters(settings, 0.0f, int(width), 0, 0, film)) return false;
        rgb = pixels, w = width, h = height, stride = (width + 15) & ~15u;
        const bool develops = film.stock && film.mix > 0;
        halos = develops && film.halation > 0, grains = develops && film.grain > 0;
        const Kept now{w, h, film.seed, film.cells, film.blend};
        const bool make = grains && !(kept == now);
        if (make) grain.resize(size_t(stride) * h);
        if (halos) {
            sums.resize(size_t(stride) * h), lit.resize(h), scratch.resize(FilmThreads::most());
            // A neighbour further off than the picture is long is its edge's pixel all the same.
            for (int i = 1; i <= film.tapCount; ++i) film.offsets[i] = std::min(film.offsets[i], int(std::max(w, h)));
        }
        if (make || halos)
            threads.run(h, [&](unsigned y, unsigned thread) {
                if (make) ispc::film_grain(&film, int(y), int(w), &grain[size_t(y) * stride]);
                if (!halos) return;
                const int past = film.offsets[film.tapCount];
                std::vector<float>& row = scratch[thread];
                row.resize(size_t(w) + 2 * past + Beyond);
                float* own = row.data() + past;
                int first, last;
                ispc::film_highlights(&film, rgb + size_t(y) * w * 3, int(w), own, &first, &last);
                lit[y] = first < last;
                if (!lit[y]) return;
                std::fill(row.data(), own, own[0]);
                std::fill(own + w, own + w + past, own[w - 1]);
                // (Pixels too far from any highlight have none of it.)
                first = std::max(0, first - past), last = std::min(int(w), last + past);
                float* to = &sums[size_t(y) * stride];
                std::fill(to, to + first, 0.0f);
                std::fill(to + last, to + w, 0.0f);
                ispc::film_along(&film, own, first, last, to);
            });
        if (make) kept = now;
        return true;
    }
    // The film's picture as numbers, three floats a pixel, rows from the bottom.
    void numbers(float* to) {
        threads.run(h, [&](unsigned y, unsigned) {
            const float* rows[65];
            float weights[65];
            const int n = gather(y, rows, weights);
            float* out = to + size_t(y) * w * 3;
            if (film.stock && film.mix > 0)
                ispc::film_numbers(&film, rgb + size_t(y) * w * 3, rows, weights, n, grains ? &grain[size_t(y) * stride] : nullptr, int(w), out);
            else std::copy_n(rgb + size_t(y) * w * 3, size_t(w) * 3, out);
        });
    }
    // The film's picture drawn through the display's table: 8-bit RGBA, rows from the top.
    void drawn(const DisplayTable& table, std::uint8_t* to) {
        threads.run(h, [&](unsigned y, unsigned) {
            const float* rows[65];
            float weights[65];
            const int n = gather(y, rows, weights);
            std::uint8_t* out = to + size_t(h - 1 - y) * w * 4;
            if (film.stock && film.mix > 0)
                ispc::film_drawn(&film, rgb + size_t(y) * w * 3, rows, weights, n, grains ? &grain[size_t(y) * stride] : nullptr, int(w),
                                 reinterpret_cast<const int32_t*>(table.colors()), int(table.size()), table.shaper(), table.steps(),
                                 reinterpret_cast<int32_t*>(out));
            else table.row(rgb + size_t(y) * w * 3, 3, w, out);
        });
    }
};

// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// How noisy a finished render is and how many samples its pixels had, in dots of a few pixels: what the Diagnostics of the
// kit's preview window show (moonray_modo/render_noise.py, whose image tool makes the same two small pictures of a render's
// files). XPU2's session makes them of its film as a render ends, and Modo's geometry adapter of the files MoonRay wrote.
#pragma once
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstddef>
#include <exception>
#include <thread>
#include <vector>

namespace readings {

// What MoonRay's adaptive sampling judges at once, 8 by 8 pixels ("a spot" here), and the unit of the error it compares with
// Target Error (its film's own numbers).
constexpr int Spot = 8;
inline float unit() { return float(64 * 10000 / std::sqrt(64 * ((815.0 * 1967.0) / 4))); }
inline float luma(const float* c) { return c[0] * 0.299f + c[1] * 0.587f + c[2] * 0.114f; }

// work on several threads at once, as many as there are things to do and eight at most, this one among them.
template <class Work>
void crew(int things, const Work& work) {
    std::vector<std::thread> pool;
    try {
        for (int t = std::min(things, int(std::min(8u, std::max(1u, std::thread::hardware_concurrency())))); t > 1; --t) pool.emplace_back(work);
    } catch (const std::exception&) {}  // fewer, then
    work();
    for (std::thread& t : pool) t.join();
}

// The dots of a picture, fine of them across a spot, three numbers each, the bottom row first; the spots are counted from the
// picture's lower left corner, as the renderers' tiles are, and what lies past its edges is nothing. errors: the means over a
// dot's pixels of their errors, of how many of them could be compared and of the light in the half kept apart; taken: of their
// samples, of how many had any, and of that again.
struct Dots {
    int wide, high, side;
    std::vector<float> errors, taken;
    Dots(int width, int height, int fine)
        : wide((width + Spot - 1) / Spot * fine), high((height + Spot - 1) / Spot * fine), side(Spot / fine),
          errors(std::size_t(wide) * high * 3), taken(std::size_t(wide) * high * 3) {}

    // The pixel at x, y (from the bottom): the mean of its samples, what every second one of them has of that mean (MoonRay's
    // beauty aux) and how many there were. The mean of the ones is held against that of the others.
    void add(int x, int y, const float* mean, const float* second, float samples) {
        const std::size_t at = (std::size_t(y / side) * wide + x / side) * 3;
        const auto known = [](float v) { return std::isfinite(v) ? v : 0.0f; };
        const float n = known(samples), part = 1.0f / float(side * side);
        if (!(n > 0.0f)) return;
        taken[at] += n * part;
        const float any = std::min(n, 1.0f) * part;
        taken[at + 1] += any;
        taken[at + 2] += any;
        const float half = std::floor(n * 0.5f), rest = n - half;
        float beauty[3], kept[3], apart[3];
        for (int c = 0; c < 3; ++c) {
            beauty[c] = known(mean[c]);
            kept[c] = known(second[c]) * n;
            apart[c] = std::fabs((beauty[c] * n - kept[c]) / rest - (half > 0.0f ? kept[c] / half : 0.0f));
        }
        errors[at + 2] += luma(kept) * part;
        // A pixel of one sample has nothing to compare.
        if (!(half > 0.0f)) return;
        errors[at + 1] += part;
        const float light = luma(beauty);
        if (light > 0.0f) errors[at] += luma(apart) / std::sqrt(light) * unit() * part;
    }

    // Every row of a picture's from first to before last, on several threads: no two of them write into the same dots.
    template <class Row>
    void rows(int first, int last, const Row& row) const {
        const int from = first / side, bands = (last + side - 1) / side - from;
        if (last <= first) return;
        std::atomic<int> next{0};
        const auto work = [&] {
            for (int k; (k = next.fetch_add(1)) < bands;)
                for (int y = std::max(first, (from + k) * side), end = std::min(last, (from + k + 1) * side); y < end; ++y) row(y);
        };
        crew(bands, work);
    }
};

}  // namespace readings

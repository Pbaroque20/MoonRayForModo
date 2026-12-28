// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// MoonRay's adaptive sampling for the asynchronous renderer, host side.
//
// Adapted from MoonRay rndr/adaptive/AdaptiveRegionTree.{h,cc}, OverlappingRegions.h, ActivePixelMask.h and
// RenderDriver.cc (refineProgressivePasses), Apache-2.0, copyright 2023-2024 DreamWorks Animation LLC; see
// MOONRAY_LICENSE.txt. The error measure, region layout, split and stopping rules and pass schedule are MoonRay's
// (after Dammertz et al., "A hierarchical automatic stopping condition for Monte Carlo global illumination").
//
// How it fits the work grid: a pass is a range of sample counts. Its work is chunks over the tiles that still have
// active pixels, each tile carrying an 8x8 mask, appended to the tiles' cells, so unconverged cells are the ones
// under pressure. Each pass's masks come from trees that have seen every pass before it, as each of MoonRay's
// tiles reads trees its region rebuilt when the region finished the pass before (AdaptiveRegions::update).
#pragma once
#include "async_adaptive_core.h"
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <functional>
#include <vector>

namespace xpu2::interactive::async::adaptive {

struct Pass {
    U32 start, end;  // sample counts: each active pixel goes from start to end samples
};

// MoonRay's batch adaptive passes (it renders them progressively): one sample, then 4, 6, 8, ... more.
inline std::vector<Pass> schedule(U32 maxSamples) {
    std::vector<Pass> passes{{0, 1}};
    U32 current = 1, remaining = maxSamples - 1, size = 4;
    while (remaining > size && passes.size() < 999) {
        passes.push_back({current, current + size});
        remaining -= size;
        current += size;
        size += 2;
    }
    if (remaining) passes.push_back({current, current + remaining});
    return passes;
}

// One region's error tree (AdaptiveRegionTree), built with the arithmetic the GPU's chain shares
// (async_adaptive_core.h).
class Tree {
public:
    Tree(IBox root, float target) : root_(root), target_(target) {
        nodes_.push_back({{float(root.x0), float(root.y0), float(root.x1), float(root.y1)}, -1, 0});
    }

    // Rebuilds the tree from the image's per-pixel errors (pixelError, async_integrator.h), row by row with the
    // given stride.
    void update(const float* errors, int stride) {
        nodes_.resize(1);
        nodes_[0].children = -1;
        nodes_[0].complete = 0;
        // A summed-area table of the errors: any node's marginal sums in O(length). (Its memory with the first errors: a frame by
        // sampling generations asks no tree.)
        const size_t w1 = size_t(width()) + 1;
        if (sat_.empty()) sat_.assign(w1 * (height() + 1), 0.0);
        for (int y = root_.y0; y < root_.y1; ++y) {
            double row = 0;
            const size_t r = size_t(y - root_.y0);
            for (int x = root_.x0; x < root_.x1; ++x) {
                const float e = errors[size_t(y) * stride + x];
                // Not every pixel has both halves yet: sample everything.
                if (e < 0) return;
                row += e;
                const size_t c = size_t(x - root_.x0) + 1;
                sat_[(r + 1) * w1 + c] = sat_[r * w1 + c] + row;
            }
        }
        updateNode(0);
    }
    bool done() const { return nodes_[0].complete != 0; }
    IBox root() const { return root_; }
    const std::vector<Node>& nodes() const { return nodes_; }

    // The pixels of an 8x8 tile at (tx, ty) still to sample (bit y*8+x), filled to their bounding rectangle.
    std::uint64_t sampleArea(int tx, int ty) const { return adaptive::sampleArea(nodes_.data(), tx, ty); }

private:
    int width() const { return root_.x1 - root_.x0; }
    int height() const { return root_.y1 - root_.y0; }

    void updateNode(int index) {
        FBox left, right;
        const Sat sat{sat_.data(), root_.x0, root_.y0, width() + 1};
        const int fate = decide(sat, root_, nodes_[index].bounds, target_, left, right);
        if (fate == Converged) nodes_[index].complete = 1;
        if (fate != Split) return;
        const int first = int(nodes_.size());
        nodes_.push_back({left, -1, 0});
        nodes_.push_back({right, -1, 0});
        nodes_[index].children = first;
        updateNode(first);
        updateNode(first + 1);
        if (nodes_[first].complete && nodes_[first + 1].complete) nodes_[index].complete = 1;
    }

    IBox root_;
    float target_;
    std::vector<double> sat_;  // (width + 1) x (height + 1), the first row and column zero
    std::vector<Node> nodes_;
};

// The image's overlapping regions (OverlappingRegions with 8-pixel tiles, an 8-pixel overlap and up to 4x4
// regions), each with its own tree. A tile's mask comes from the region its corner lies in.
class Regions {
public:
    Regions(int width, int height, float target) : width_(width), height_(height), target_(target) {
        constexpr int tile = 8, overlap = 8, desired = 4;
        const int minW = tile + overlap, minH = tile + overlap;
        if (minW >= width || minH >= height) {
            layout_.regionW = width;
            layout_.regionH = height;
            layout_.perDim = 1;
        } else {
            layout_.perDim = std::max(1, std::min(desired, std::min(width / minW, height / minH)));
            layout_.regionW = roundUp(1 + (width - 1) / layout_.perDim, tile);
            layout_.regionH = roundUp(1 + (height - 1) / layout_.perDim, tile);
        }
        const int perDim = layout_.perDim, regionW = layout_.regionW, regionH = layout_.regionH;
        for (int i = 0; i < perDim * perDim; ++i) {
            const int rx = i % perDim, ry = i / perDim;
            IBox b{rx * regionW - overlap, ry * regionH - overlap, (rx + 1) * regionW + overlap, (ry + 1) * regionH + overlap};
            b = {std::max(b.x0, 0), std::max(b.y0, 0), std::min(b.x1, width), std::min(b.y1, height)};
            trees_.emplace_back(b, target);
            done_.push_back(false);
        }
    }
    size_t count() const { return trees_.size(); }
    // Rebuilds region i's tree; regions are independent, so they may rebuild at once.
    void update(size_t i, const float* errors) {
        trees_[i].update(errors, width_);
        done_[i] = trees_[i].done() ? 1 : 0;
    }
    bool done() const { return std::all_of(done_.begin(), done_.end(), [](char d) { return d != 0; }); }
    std::uint64_t sampleArea(int tx, int ty) const { return trees_[size_t(layout_.regionOf(tx, ty))].sampleArea(tx, ty); }
    const Layout& layout() const { return layout_; }
    const Tree& tree(size_t i) const { return trees_[i]; }
    float target() const { return target_; }

private:
    static int roundUp(int n, int m) { return n % m ? n + m - n % m : n; }
    int width_, height_;
    float target_;
    Layout layout_;
    std::vector<Tree> trees_;
    std::vector<char> done_;  // not vector<bool>: regions are written from different threads
};

// One device's film of an adaptive frame, on the host: each pixel's sums and odd-index sums (four channels) and its samples.
struct Film {
    const double *sums, *odd;
    const U32* counts;
};
// What a tile's pixels say of its noise together: their light added up, and the squares of how far the means of their even and of
// their odd samples lie apart (luma). A half's mean over White counts for White: more is a spark, which no number of samples settles.
struct Halves {
    static constexpr double White = 1.0;
    double light = 0, apart = 0;
    void add(const double* total, const double* odd, U32 samples) {
        const U32 nOdd = samples / 2, nEven = samples - nOdd;
        if (!nOdd) return;
        static constexpr double luma[3] = {0.299, 0.587, 0.114};
        double mean = 0, off = 0;
        for (int c = 0; c < 3; ++c) {
            mean += luma[c] * std::min(total[c] / samples, White);
            off += luma[c] * std::fabs(std::min((total[c] - odd[c]) / nEven, White) - std::min(odd[c] / nOdd, White));
        }
        light += mean, apart += off * off;
    }
};
// A pixel's error where several devices took its samples: from all their sums, odd sums and counts together, so it is the error
// one device with all the samples finds. (Pooled from each one's own error by its count, it was noisier, each error resting on
// a share of the samples; and where one alone had found the pixel's light it read as little as half of what it is, for that
// one's error is over the root of its own light, not of the pixel's: blocks stopped too early. A coffee maker through a lens with haze,
// 2026-12-27: 136 black squares of 12,500 with card and processor together, 94 with either alone.)
// Its halves are added to its tile's.
inline float jointError(const Film* films, size_t count, size_t pixel, Halves& tile) {
    double total[4] = {0, 0, 0, 0}, odd[4] = {0, 0, 0, 0};
    U32 samples = 0;
    for (size_t f = 0; f < count; ++f) {
        for (int c = 0; c < 4; ++c) {
            total[c] += films[f].sums[pixel * 4 + c];
            odd[c] += films[f].odd[pixel * 4 + c];
        }
        samples += films[f].counts[pixel];
    }
    tile.add(total, odd, samples);
    return pixelError(total, odd, samples);
}
inline float jointError(const Film* films, size_t count, size_t pixel) {
    Halves none;
    return jointError(films, count, pixel, none);
}

// Cellular generations (the preview session's default; MoonRay's trees above are the option). Each adaptive pass is
// a generation of the image's 8x8 tiles as cells, and a live tile samples all its pixels in the pass. A tile's error
// is MoonRay's node error over it (areaError of its pixels' summed error: the test MoonRay's trees put to a leaf) over
// the target. Its own error keeps a tile alive at 1 or more; live neighbours (of its eight) keep it alive down to
// Survive when at least SurviveNeighbours are alive, and bring a dead tile back from Birth when at least
// BirthNeighbours are (it takes more to come back than to stay, so tiles do not flicker). A tile with a pixel still
// missing one of its halves stays alive. The rules decide only where samples go: every sample is MoonRay's estimator,
// so the image converges to MoonRay's.
//
// MoonRay's pixel error is over the root of the pixel's own light, and that hides the noise of a place where light is seldom
// found (a lamp that one sample in 30 reaches: through a lens's haze, in the corner its hood darkens, through a gap): a pixel no
// sample has found light in reports none, and the dot that one sample makes in the next counts as if that pixel were as bright as
// the dot. After few samples such a tile read as up to three times cleaner than it was and stopped there, one by luck and not the
// next: black squares in the dark parts of a picture, which a denoiser keeps for things in it (the user, 2026-12-26 and 27, a
// coffee maker through a dwVintageCamera). So a tile is judged by its halves over the light of the whole tile as well: judge.
//
// A uniform frame by sampling generations (cpu::Plan::sampleBudget) has no target of its own: each generation's is
// the error every tile would come down to if the samples still to spend (what the frame's time left buys,
// async_render.h Adaptive::samplesLeft) were all spent, a tile's error falling as the square root of its samples
// (MoonRay's error is the difference of two half-images) and no pixel going past the most it may have. Tiles above it
// live; the evenest error the frame's time can buy.
struct Budget {
    const std::vector<U32>* samples;  // each pixel's samples so far (its passes generated, all completed)
    double remaining;                 // the frame's samples still to spend
    U32 most;                         // the most samples a pixel may have
    float floor;                      // the error no tile need go below (the kit's noise target; 0: none)
};

class Cellular {
public:
    static constexpr float Survive = 0.5f, Birth = 0.75f;
    static constexpr int SurviveNeighbours = 3, BirthNeighbours = 5;
    // judge: a mean error over the root of the mean square, for even noise; the part of its own reading that a tile among
    // quieter ones is judged by at least.
    static constexpr double Even = 0.798, Own = 0.7;

    Cellular(int width, int height, float target)
        : width_(width), height_(height), tilesX_((width + 7) / 8), tilesY_((height + 7) / 8), target_(target),
          alive_(size_t(tilesX_) * tilesY_, 1), next_(alive_.size(), 0), ratio_(alive_.size(), 0.0f),
          error_(alive_.size(), 0.0f), pixels_(alive_.size(), 0.0), samples_(alive_.size(), 0.0), noise_(alive_.size(), -1.0) {}

    // Tiles outside the render region never live (inImage: each tile's pixels in the image). A tile across the region's
    // edge is judged by its pixels inside it alone: those outside never take a sample, so their error stays unknown, and
    // the tiles along a region's border lived for ever and took the frame's samples (a region render, 2026-12-04).
    void deadForever(const std::vector<std::uint64_t>& inImage) {
        inside_ = inImage;
        dead_.assign(alive_.size(), 0);
        for (size_t t = 0; t < alive_.size() && t < inImage.size(); ++t)
            if (!inImage[t]) dead_[t] = 1, alive_[t] = 0;
    }
    // The next generation from the image's per-pixel errors (pixelError, width a row); the live tiles' count. samples: each
    // pixel's so far (a budget has them). With a budget, the target is the budget's (budgetTarget). halves: each tile's, by which
    // it is judged too (none: by its pixels' errors alone).
    // spread: does a piece of work for each of so many parts, over what threads there are (none: one after another); a row of
    // tiles is a part, and none looks at what another writes in the same step.
    using Spread = std::function<void(unsigned, const std::function<void(unsigned)>&)>;
    size_t update(const float* errors, const Budget* budget = nullptr, const std::vector<U32>* samples = nullptr,
                  const Spread& spread = {}, const Halves* halves = nullptr) {
        if (budget) samples = budget->samples;
        const auto rows = [&](const std::function<void(unsigned)>& f) {
            if (spread) return spread(unsigned(tilesY_), f);
            for (unsigned ty = 0; ty < unsigned(tilesY_); ++ty) f(ty);
        };
        rows([&](unsigned ty) { read(int(ty), errors, samples, halves); });
        if (samples && halves) rows([&](unsigned ty) { judge(int(ty)); });
        const float target = budget ? std::max(budgetTarget(*budget), budget->floor) : target_;
        for (size_t t = 0; t < ratio_.size(); ++t) ratio_[t] = error_[t] < 0 ? 3.4e38f : error_[t] / target;
        size_t live = 0;
        for (int ty = 0; ty < tilesY_; ++ty)
            for (int tx = 0; tx < tilesX_; ++tx) {
                const size_t t = size_t(ty) * tilesX_ + tx;
                int k = 0;
                for (int dy = -1; dy <= 1; ++dy)
                    for (int dx = -1; dx <= 1; ++dx) {
                        const int x = tx + dx, y = ty + dy;
                        if ((dx || dy) && x >= 0 && y >= 0 && x < tilesX_ && y < tilesY_ && alive_[size_t(y) * tilesX_ + x]) ++k;
                    }
                const float r = ratio_[t];
                next_[t] = alive_[t] ? (r >= 1.0f || (r >= Survive && k >= SurviveNeighbours))
                                     : (r >= 1.0f || (r >= Birth && k >= BirthNeighbours));
                if (!dead_.empty() && dead_[t]) next_[t] = 0;
                live += next_[t] ? 1 : 0;
            }
        alive_.swap(next_);
        ++generation_;
        return live;
    }
    bool alive(size_t tile) const { return alive_[tile] != 0; }
    // A tile's error over the last generation's target.
    float ratio(size_t tile) const { return ratio_[tile]; }
    U32 generation() const { return generation_; }
    float lastTarget() const { return lastTarget_; }
    // Its state as bytes, and back (a render taken up from a resumable checkpoint, xpu2_session.cc): false where the
    // bytes are of another image's tiles. (0.6.5's hold two more counts of each tile, at their end: left unread.)
    std::vector<char> save() const {
        std::vector<char> b;
        auto put = [&](const void* p, size_t n) { b.insert(b.end(), static_cast<const char*>(p), static_cast<const char*>(p) + n); };
        auto array = [&](const auto& v) {
            const uint64_t n = v.size();
            put(&n, sizeof n);
            put(v.data(), v.size() * sizeof(v[0]));
        };
        put(&tilesX_, sizeof tilesX_), put(&tilesY_, sizeof tilesY_), put(&target_, sizeof target_), put(&lastTarget_, sizeof lastTarget_);
        put(&generation_, sizeof generation_);
        array(alive_), array(dead_), array(ratio_), array(error_), array(pixels_), array(samples_);
        return b;
    }
    bool load(const std::vector<char>& b) {
        size_t at = 0;
        auto get = [&](void* p, size_t n) {
            if (at + n > b.size()) return false;
            if (n) std::memcpy(p, b.data() + at, n);
            at += n;
            return true;
        };
        auto array = [&](auto& v) {
            uint64_t n = 0;
            if (!get(&n, sizeof n) || n > b.size()) return false;
            v.resize(size_t(n));
            return get(v.data(), v.size() * sizeof(v[0]));
        };
        int tx = 0, ty = 0;
        float target = 0, last = 0;
        U32 generation = 0;
        std::vector<char> alive, dead;
        std::vector<float> ratio, error;
        std::vector<double> pixels, samples;
        if (!get(&tx, sizeof tx) || !get(&ty, sizeof ty) || !get(&target, sizeof target) || !get(&last, sizeof last) ||
            !get(&generation, sizeof generation) || !array(alive) || !array(dead) || !array(ratio) || !array(error) || !array(pixels) ||
            !array(samples) || tx != tilesX_ || ty != tilesY_ || alive.size() != alive_.size())
            return false;
        target_ = target, lastTarget_ = last, generation_ = generation;
        alive_.swap(alive), dead_.swap(dead), ratio_.swap(ratio), error_.swap(error), pixels_.swap(pixels), samples_.swap(samples);
        return true;
    }

private:
    // A row of tiles' errors and samples, from their pixels', and how noisy each one's halves say it is: the squares of what they
    // lie apart over its light, at one sample a pixel (the same after 5 samples and after 71); -1 where that is not known.
    void read(int ty, const float* errors, const std::vector<U32>* samples, const Halves* halves) {
        for (int tx = 0; tx < tilesX_; ++tx) {
            const size_t t = size_t(ty) * tilesX_ + tx;
            double sum = 0, most = 0, rendered = 0;
            int n = 0;
            bool unknown = false;
            const std::uint64_t in = t < inside_.size() ? inside_[t] : ~0ull;
            for (int y = ty * 8; y < std::min(height_, ty * 8 + 8); ++y)
                for (int x = tx * 8; x < std::min(width_, tx * 8 + 8); ++x) {
                    if (!((in >> ((y - ty * 8) * 8 + (x - tx * 8))) & 1ull)) continue;
                    const size_t i = size_t(y) * size_t(width_) + size_t(x);
                    const float e = errors[i];
                    if (e < 0) unknown = true;
                    else sum += e;
                    ++n;
                    if (samples) {
                        const double s = (*samples)[i];
                        most = std::max(most, s);
                        rendered += s > 0 ? 1 : 0;
                    }
                }
            error_[t] = unknown ? -1.0f : n ? areaError(float(sum), float(n)) : 0.0f;
            pixels_[t] = rendered;
            samples_[t] = most;
            const bool known = halves && !unknown && most > 0 && (dead_.empty() || !dead_[t]);
            noise_[t] = !known ? -1.0 : halves[t].light > 0 ? std::sqrt(most * halves[t].apart / halves[t].light) : 0.0;
        }
    }
    // A row of tiles judged by their halves: a tile's error is no less than what the noise about it, its own and its neighbours'
    // alike, leaves at its samples. Over 576 pixels it is no longer luck whether one has found the seldom light yet, so tiles that
    // look alike go on alike, and one that has found none goes on beside those that have. Black beside a silhouette is
    // asked a ninth of the noisy side's samples; a tile noisier than all about it (a hair, a dot) is judged by its own.
    //
    // The coffee maker (12,500 blocks, Halt at Noise 40), the generations replayed on its films of 5 to 71 samples and held
    // against 256: a block's error (between the roots of its light and the settled one's, times 10,000) in ten parts of the
    // picture 48 to 122 -> 45 to 56, whatever their light; blocks left at half their like neighbours' samples or fewer 915 -> none;
    // 27.5 -> 35.0 samples a pixel. (By way of three questions asked of the dark tiles alone - what counts as lit, do the lit pixels
    // grow in number, who sees light alike - 48 to 87 and 86 blocks at 30.3.) Evenly noisy pictures take the samples they took.
    void judge(int ty) {
        for (int tx = 0; tx < tilesX_; ++tx) {
            const size_t t = size_t(ty) * tilesX_ + tx;
            if (noise_[t] < 0) continue;
            double sum = 0;
            int n = 0;
            for (int y = std::max(0, ty - 1); y <= std::min(tilesY_ - 1, ty + 1); ++y)
                for (int x = std::max(0, tx - 1); x <= std::min(tilesX_ - 1, tx + 1); ++x)
                    if (const double noise = noise_[size_t(y) * tilesX_ + x]; noise >= 0) sum += noise, ++n;
            const double mean = Even * std::max(sum / n, Own * noise_[t]) / std::sqrt(samples_[t]);
            error_[t] = std::max(error_[t], areaError(float(mean * pixels_[t]), float(pixels_[t])));
        }
    }
    // The error the samples still to spend would bring every tile to (Budget): the target whose cost, each tile's
    // pixels times the samples that take its error down to it, n (error / target)^2 less the n it has, at most the
    // most a pixel may have, is the samples left. Halving the interval in log space: the cost falls as the target rises.
    float budgetTarget(const Budget& b) {
        double lo = 3.4e38, hi = 0;
        for (size_t t = 0; t < error_.size(); ++t)
            if ((dead_.empty() || !dead_[t]) && error_[t] > 0 && samples_[t] > 0)
                lo = std::min(lo, double(error_[t])), hi = std::max(hi, double(error_[t]));
        if (b.remaining <= 0 || hi <= 0) return lastTarget_ = 3.4e38f;  // nothing to spend, or nothing left to refine
        auto cost = [&](double target) {
            double c = 0;
            for (size_t t = 0; t < error_.size(); ++t) {
                if ((!dead_.empty() && dead_[t]) || error_[t] <= 0 || samples_[t] <= 0) continue;
                const double n = samples_[t], r = double(error_[t]) / target;
                c += pixels_[t] * (std::min(std::max(n * r * r, n), double(b.most)) - std::min(n, double(b.most)));
            }
            return c;
        };
        double low = lo * 1e-3, high = hi;  // cost(high) is 0
        if (cost(low) <= b.remaining) return lastTarget_ = float(low);  // every tile to the most it may have
        for (int i = 0; i < 48; ++i) {
            const double middle = std::sqrt(low * high);
            (cost(middle) > b.remaining ? low : high) = middle;
        }
        return lastTarget_ = float(high);
    }

    int width_, height_, tilesX_, tilesY_;
    float target_, lastTarget_ = 0;
    std::vector<char> alive_, next_, dead_;
    std::vector<std::uint64_t> inside_;  // each tile's pixels in the render region (deadForever); empty: all
    std::vector<float> ratio_, error_;
    std::vector<double> pixels_, samples_;  // where the samples are known: each tile's rendered pixels and its samples a pixel
    std::vector<double> noise_;             // and how noisy its halves say it is (read)
    U32 generation_ = 0;
};

}  // namespace xpu2::interactive::async::adaptive

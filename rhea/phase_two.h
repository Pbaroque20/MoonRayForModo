// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Rhea's phase two in passes (rhea/DESIGN.md 53; the user, 2026-12-23: "for phase 2 rhea, lets split this phase into xpu2
// subphases, like iterative passes by 5. So right now, it reaches up to 30 percent by default, but from that 30 percent,
// lets split this into five smaller passes").
//
// After a camera move XPU2 gives every pixel a few samples (RT Sample %: 30% of Generation Samples, five a pixel unless
// changed). They came region by region, each region all of them at once, so that the picture's edges waited for the last
// region (11.8 s on the user's Cobra). In passes, every region gets a share of the samples in turn, the whole view through
// before the next share begins (async_render.h, RenderOptions::regionalRounds): the view is XPU2's after the first pass, and
// each pass after it refines all of it.
//
// What is shown of a region is its last pass that is whole. The next one's samples stay hidden until every one of them is
// in, then that picture fades to the new one over fadeSeconds (the user: "there shouldn't be black grid XPU2 iterations, that
// should be hidden until they're done and there's another fade"; each cell fades in once it is done).
//
// Rhea's colour R stands in for the samples still to come. With c of the n samples the phase gives a pixel in, X their mean:
//     shown = (c X + m R) / (c + m),  m = min(headStart, n - c) x confidence
// (confidence: how sure Rhea is of the pixel; none where R and X part grossly, a highlight the cache holds as seen from
// elsewhere). So of five passes each lets go of another fifth of Rhea's picture, and the last is XPU2's own. c is
// smooth over the picture: the regions' samples blurred over their 8-pixel tiles, so no region's edge shows where one is a
// pass ahead of its neighbour. A region with no pass in yet shows Rhea's picture alone, whatever its neighbours have.
#pragma once
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <utility>
#include <vector>

namespace rhea {

class PhaseTwo {
public:
    struct Options {
        double fadeSeconds = 0.5;  // a region's new picture fades in over it
        double headStart = 8.0;    // the most samples Rhea's colour counts as
        double least = 0.5;        // Rhea's colour let go where the two part by more than this, relative (0.5: 1.7 times as
        double part = 3.0;         // bright), or than this / sqrt(samples) where that is more; all of it at twice that
        // The work split over threads: over(n, f) calls f(i) for each i of [0, n) (none: one after another).
        std::function<void(size_t, const std::function<void(size_t)>&)> over;
    } op;

    bool active() const { return regions_ > 0; }
    void stop() { regions_ = 0; }
    // A frame begins: the picture's size, each 8-pixel tile's region (row by row) and how many regions there are; after[r]
    // the samples a pixel has once pass r is in; average: the samples a pixel the whole frame gives (more than the passes'
    // where generations follow them); Rhea's picture (3 a pixel), which stays as it is till the end, and how sure it is of each
    // pixel (0 to 1).
    void begin(unsigned w, unsigned h, const std::vector<std::uint16_t>& batch, unsigned regions, const std::vector<unsigned>& after,
               double average, const float* rhea, std::vector<float>&& sure) {
        w_ = w, h_ = h, tx_ = (w + 7) / 8, ty_ = (h + 7) / 8, n_ = size_t(w) * h;
        regions_ = batch.size() == size_t(tx_) * ty_ && !after.empty() && rhea && sure.size() == n_ ? regions : 0;
        if (!regions_) return;
        batch_ = batch, after_ = after, average_ = std::max(average, double(after.back()));
        rhea_ = rhea, sure_ = std::move(sure);
        region_.assign(regions_, Region{});
        x0_.resize(n_ * 3), x1_.resize(n_ * 3), k0_.assign(n_, None), k1_.assign(n_, None), e0_.clear(), e1_.clear();
        lumR_.resize(n_), lumX_.resize(n_), nearR_.resize(n_), agree_.resize(n_), in_.resize(n_), tile_.resize(size_t(tx_) * ty_), blur_.resize(tile_.size());
        along_.resize(n_), about_.resize(n_);
        wholeAt_.assign(after.size(), -1.0);
        landed_ = false;
        rows([&](size_t y) {
            for (size_t i = y * w_; i < (y + 1) * w_; ++i) lumR_[i] = std::max(0.0f, lum(rhea_ + i * 3)), lumX_[i] = 0;
        });
        means(lumX_, lumR_);
        rows([&](size_t y) {
            for (size_t i = y * w_; i < (y + 1) * w_; ++i) nearR_[i] = about_[i].r;
        });
    }
    // XPU2's picture so far (its colours, 4 a pixel, and samples a pixel), the frame's first `whole` passes of which hold
    // every sample of theirs (pass r of region b is pass r x regions + b). The regions with a pass more in it than what is
    // shown of them take it. Once every region has every pass, the whole picture each time (the generations after them).
    // Whether anything was taken.
    bool land(const float* rgba, const std::uint32_t* counts, unsigned whole, double now) {
        if (!regions_) return false;
        const unsigned rounds = unsigned(after_.size()), all = rounds * regions_;
        const bool past = whole >= all && allIn();
        std::vector<unsigned char> take(regions_, past);
        std::vector<unsigned> to(regions_, rounds);
        bool any = past;
        for (unsigned b = 0; b < regions_ && !past; ++b) {
            to[b] = whole > b ? std::min(rounds, (whole - b - 1) / regions_ + 1) : 0;
            take[b] = to[b] > region_[b].in, any = any || take[b];
        }
        if (!any) return false;
        takePicture(rgba, counts, take, to, now, false);
        unsigned least = rounds;
        for (const Region& g : region_) least = std::min(least, g.in);
        for (unsigned r = 0; r < least; ++r)
            if (wholeAt_[r] < 0) wholeAt_[r] = now;
        return true;
    }
    // The frame's end: its last picture, XPU2's own everywhere, faded to from what is shown (Rhea's share let go).
    void end(const float* rgba, const std::uint32_t* counts, double now) {
        if (!regions_) return;
        const unsigned rounds = unsigned(after_.size());
        takePicture(rgba, counts, std::vector<unsigned char>(regions_, 1), std::vector<unsigned>(regions_, rounds), now, true);
        for (double& t : wholeAt_)
            if (t < 0) t = now;
    }
    // Whether anything shown is still fading at that time.
    bool fading(double now) const {
        if (!regions_) return false;
        for (const Region& g : region_)
            if (g.in && now - g.at < op.fadeSeconds) return true;
        return false;
    }
    bool landed() const { return landed_; }
    // What is shown at that time, into rgba (its colours, 4 a pixel; its alpha is left). share: each pixel's weight of XPU2's
    // colour, where wanted. Returns the mean of those weights over the picture.
    double show(double now, float* rgba, std::vector<float>* share = nullptr) {
        if (!regions_) return 0;
        samples(now);
        if (share) share->resize(n_);
        std::vector<double> row(h_, 0.0);
        std::vector<float> faded(regions_);
        for (unsigned b = 0; b < regions_; ++b) faded[b] = eased(region_[b], now);
        rows([&](size_t y) {
            double sum = 0;
            const std::uint16_t* tiles = &batch_[(y / 8) * tx_];
            for (unsigned x = 0; x < w_; ++x) {
                const size_t i = y * w_ + x;
                const unsigned b = tiles[x / 8];
                const float* r = rhea_ + i * 3;
                float s = 0;
                if (region_[b].in && k1_[i] >= 0) {
                    const float a = faded[b];
                    const float* p = &x0_[i * 3];
                    const float* q = &x1_[i * 3];
                    s = weight(i, a, in_[i]);
                    for (int c = 0; c < 3; ++c) rgba[i * 4 + c] = s >= 1 && a >= 1 ? q[c] : r[c] + s * (p[c] + a * (q[c] - p[c]) - r[c]);
                } else
                    for (int c = 0; c < 3; ++c) rgba[i * 4 + c] = r[c];
                if (share) (*share)[i] = s;
                sum += s;
            }
            row[y] = sum;
        });
        double sum = 0;
        for (double v : row) sum += v;
        return n_ ? sum / double(n_) : 0;
    }
    // The share of the view whose every pass is in and faded to by then.
    double complete(double now) const {
        if (!regions_) return 0;
        std::vector<size_t> tiles(regions_, 0);
        for (std::uint16_t b : batch_) ++tiles[b];
        size_t done = 0, all = 0;
        for (unsigned b = 0; b < regions_; ++b) {
            all += tiles[b];
            if (region_[b].in >= after_.size() && now - region_[b].at >= op.fadeSeconds) done += tiles[b];
        }
        return all ? double(done) / double(all) : 0;
    }
    // Each pixel's part in the picture's other outputs: 1 where its region has a pass in at least half faded to.
    void reached(double now, std::vector<float>& out) const {
        out.assign(n_, 0.0f);
        rows([&](size_t y) {
            for (unsigned x = 0; x < w_; ++x) {
                out[y * w_ + x] = reachedBy(region_[batch_[(y / 8) * tx_ + x / 8]], now) ? 1.0f : 0.0f;
            }
        });
    }
    // The share of the view with a pass of XPU2's in, at least half faded to.
    double reachedShare(double now) const {
        size_t some = 0;
        for (std::uint16_t b : batch_) some += reachedBy(region_[b], now);
        return batch_.empty() ? 0 : double(some) / double(batch_.size());
    }
    unsigned passes() const { return unsigned(after_.size()); }
    unsigned regions() const { return regions_; }
    // When each pass was in over the whole view (-1: not yet).
    const std::vector<double>& wholeAt() const { return wholeAt_; }

private:
    static constexpr float None = -1.0f;  // no sample of XPU2's in the pixel: Rhea's colour
    struct Region {
        unsigned in = 0;             // the passes shown of it
        double at = 0;               // when the last came
        float before = 0, after = 0;  // its samples a pixel before that one and with it
    };
    unsigned w_ = 0, h_ = 0, tx_ = 0, ty_ = 0, regions_ = 0;
    size_t n_ = 0;
    std::vector<std::uint16_t> batch_;
    std::vector<unsigned> after_;
    double average_ = 0;
    const float* rhea_ = nullptr;
    std::vector<float> sure_;
    std::vector<Region> region_;
    // Each pixel's XPU2 colour before the last picture taken and with it, Rhea's confidence there with each (None: no
    // sample), and its samples past the passes' (the generations after them; empty: none yet).
    std::vector<float> x0_, x1_, k0_, k1_, e0_, e1_;
    // Light: Rhea's and XPU2's a pixel (-1: no sample there), Rhea's mean about it; how well the two agree (-1: no sample);
    // the means about each pixel (means()).
    static constexpr int Near = 3;  // the 7 x 7 pixels about one
    struct Mean {
        float n, x, r;  // the pixels told of, and the two means over them
    };
    std::vector<float> lumR_, lumX_, nearR_, agree_, in_, tile_, blur_;
    std::vector<Mean> along_, about_;
    std::vector<double> wholeAt_;
    bool landed_ = false;

    bool reachedBy(const Region& g, double now) const { return g.in > 1 || (g.in && now - g.at >= 0.5 * op.fadeSeconds); }
    static float lum(const float* c) { return 0.2126f * c[0] + 0.7152f * c[1] + 0.0722f * c[2]; }
    template <class F>
    void rows(F&& f) const {
        if (op.over) op.over(h_, f);
        else
            for (size_t y = 0; y < h_; ++y) f(y);
    }
    bool allIn() const {
        for (const Region& g : region_)
            if (g.in < after_.size()) return false;
        return true;
    }
    float eased(const Region& g, double now) const {
        const double t = op.fadeSeconds > 0 ? std::clamp((now - g.at) / op.fadeSeconds, 0.0, 1.0) : 1.0;
        return float(t * t * (3 - 2 * t));
    }
    // The weight of XPU2's colour in a pixel with a sample: a, how far its last picture has faded in; c, its region's samples.
    float weight(size_t i, float a, float c) const {
        if (!e1_.empty()) c += e0_[i] + a * (e1_[i] - e0_[i]);
        const float k = k0_[i] + a * (k1_[i] - k0_[i]);
        const float m = float(std::clamp(average_ - double(c), 0.0, op.headStart)) * k;
        return c > 0 ? c / (c + m) : 0.0f;
    }
    // Each pixel's samples now, smooth over the picture (in_): the regions', each on its way from one pass to the next,
    // blurred twice by [1 2 1] each way over their tiles and spread bilinearly; 0 in a region with no pass in.
    void samples(double now) {
        std::vector<float> value(regions_);
        for (unsigned b = 0; b < regions_; ++b) value[b] = region_[b].in ? region_[b].before + eased(region_[b], now) * (region_[b].after - region_[b].before) : 0.0f;
        for (size_t t = 0; t < tile_.size(); ++t) tile_[t] = value[batch_[t]];
        for (int pass = 0; pass < 2; ++pass) {
            for (unsigned j = 0; j < ty_; ++j)
                for (unsigned i = 0; i < tx_; ++i) {
                    const size_t c = size_t(j) * tx_ + i;
                    blur_[c] = 0.25f * tile_[i > 0 ? c - 1 : c] + 0.5f * tile_[c] + 0.25f * tile_[i + 1 < tx_ ? c + 1 : c];
                }
            for (unsigned j = 0; j < ty_; ++j)
                for (unsigned i = 0; i < tx_; ++i) {
                    const size_t c = size_t(j) * tx_ + i;
                    tile_[c] = 0.25f * blur_[j > 0 ? c - tx_ : c] + 0.5f * blur_[c] + 0.25f * blur_[j + 1 < ty_ ? c + tx_ : c];
                }
        }
        rows([&](size_t y) {
            const double v = (double(y) + 0.5 - 4.0) / 8.0;
            const int j0 = std::clamp(int(std::floor(v)), 0, int(ty_) - 1), j1 = std::min(j0 + 1, int(ty_) - 1);
            const float fy = float(std::clamp(v - j0, 0.0, 1.0));
            for (unsigned x = 0; x < w_; ++x) {
                const size_t own = (y / 8) * tx_ + x / 8;
                if (!region_[batch_[own]].in) {
                    in_[y * w_ + x] = 0;
                    continue;
                }
                const double u = (double(x) + 0.5 - 4.0) / 8.0;
                const int i0 = std::clamp(int(std::floor(u)), 0, int(tx_) - 1), i1 = std::min(i0 + 1, int(tx_) - 1);
                const float fx = float(std::clamp(u - i0, 0.0, 1.0));
                const float top = (1 - fx) * tile_[size_t(j0) * tx_ + i0] + fx * tile_[size_t(j0) * tx_ + i1];
                const float bot = (1 - fx) * tile_[size_t(j1) * tx_ + i0] + fx * tile_[size_t(j1) * tx_ + i1];
                in_[y * w_ + x] = (1 - fy) * top + fy * bot;
            }
        });
    }
    // The regions told take this picture, their passes shown now to[b]: what they show becomes what it fades in from.
    // last: the frame's end, no share of Rhea's kept.
    void takePicture(const float* rgba, const std::uint32_t* counts, const std::vector<unsigned char>& take, const std::vector<unsigned>& to,
                     double now, bool last) {
        const unsigned seed = after_.back();
        // Samples past the passes' anywhere: their array from here on.
        if (e1_.empty()) {
            std::atomic<bool> more{false};
            rows([&](size_t y) {
                for (size_t i = y * w_; i < (y + 1) * w_; ++i)
                    if (counts[i] > seed) {
                        more.store(true, std::memory_order_relaxed);
                        break;
                    }
            });
            if (more.load()) e0_.assign(n_, 0.0f), e1_.assign(n_, 0.0f);
        }
        // One stray sample, however bright, tells as eight times the light about it: alone it says nothing of 49 pixels.
        rows([&](size_t y) {
            for (size_t i = y * w_; i < (y + 1) * w_; ++i) {
                const float l = counts[i] ? lum(rgba + i * 4) : -1.0f;
                lumX_[i] = counts[i] && std::isfinite(l) ? std::clamp(l, 0.0f, 8.0f * std::max(0.02f, nearR_[i])) : -1.0f;
            }
        });
        if (!last) {
            means(lumX_, lumR_);
            rows([&](size_t y) {
                for (size_t i = y * w_; i < (y + 1) * w_; ++i) agree_[i] = lumX_[i] >= 0 ? agreement(about_[i], counts[i]) : -1.0f;
            });
            means(agree_, agree_);
        }
        std::vector<float> faded(regions_);
        for (unsigned b = 0; b < regions_; ++b) faded[b] = eased(region_[b], now);
        rows([&](size_t y) {
            for (unsigned x = 0; x < w_; ++x) {
                const unsigned b = batch_[(y / 8) * tx_ + x / 8];
                if (!take[b]) continue;
                const size_t i = y * w_ + x;
                const float* c = rgba + i * 4;
                const bool sampled = counts[i] > 0 && std::isfinite(c[0]) && std::isfinite(c[1]) && std::isfinite(c[2]);
                float* p = &x0_[i * 3];
                float* q = &x1_[i * 3];
                if (!sampled) {
                    k0_[i] = k1_[i] = None;
                    continue;
                }
                const float k = last ? 0.0f : about_[i].x * sure_[i];
                const float extra = counts[i] > seed ? float(counts[i] - seed) : 0.0f;
                if (k1_[i] < 0) {  // the first sample there: nothing of XPU2's to fade from
                    for (int ch = 0; ch < 3; ++ch) p[ch] = q[ch] = c[ch];
                    k0_[i] = k1_[i] = k;
                    if (!e1_.empty()) e0_[i] = e1_[i] = extra;
                    continue;
                }
                const float a = faded[b];
                for (int ch = 0; ch < 3; ++ch) p[ch] += a * (q[ch] - p[ch]), q[ch] = c[ch];
                k0_[i] += a * (k1_[i] - k0_[i]), k1_[i] = k;
                if (!e1_.empty()) e0_[i] += a * (e1_[i] - e0_[i]), e1_[i] = extra;
            }
        });
        for (unsigned b = 0; b < regions_; ++b) {
            if (!take[b]) continue;
            Region& g = region_[b];
            g.before += faded[b] * (g.after - g.before), g.after = float(after_[to[b] - 1]);
            g.in = to[b], g.at = now;
        }
        landed_ = true;
    }
    // about_: the means of two figures over the 7 x 7 pixels about each, of those where the first is told (not below 0).
    void means(const std::vector<float>& first, const std::vector<float>& second) {
        rows([&](size_t y) {
            const float* x = &first[y * w_];
            const float* r = &second[y * w_];
            double n = 0, sx = 0, sr = 0;
            auto take = [&](int u, double s) {
                if (u >= 0 && u < int(w_) && x[u] >= 0) n += s, sx += s * x[u], sr += s * r[u];
            };
            for (int u = 0; u < Near; ++u) take(u, 1);
            for (int u = 0; u < int(w_); ++u) {
                take(u + Near, 1);
                along_[y * w_ + size_t(u)] = {float(n), float(sx), float(sr)};
                take(u - Near, -1);
            }
        });
        rows([&](size_t y) {
            const size_t from = y > size_t(Near) ? y - Near : 0, to = std::min<size_t>(h_, y + Near + 1);
            for (unsigned u = 0; u < w_; ++u) {
                float n = 0, x = 0, r = 0;
                for (size_t v = from; v < to; ++v) {
                    const Mean& m = along_[v * w_ + u];
                    n += m.n, x += m.x, r += m.r;
                }
                about_[y * w_ + u] = n > 0 ? Mean{n, x / n, r / n} : Mean{0, 0, 0};
            }
        });
    }
    // Whether Rhea's picture and XPU2's agree about a pixel: 1 as far as they may part (Options::least; more where XPU2's
    // samples there are too few to tell), less and less past that, 0 at twice that. Then averaged over the 7 x 7 pixels about
    // each, so that neighbours go together: told by 3 x 3 pixels, all or nothing, single ones let go of Rhea's colour among
    // others that kept it, dark specks over the Cobra's windscreen; and held to what the samples allowed alone, ever stricter
    // from pass to pass, its seat, a third too bright in the cache, let go in patches at the third (2026-12-23).
    float agreement(const Mean& m, std::uint32_t count) const {
        const double apart = std::fabs(double(m.x) - m.r) / std::max(0.02, 0.5 * (double(m.x) + m.r));
        const double allowed = std::max(op.least, op.part / std::sqrt(double(count) * std::max(1.0f, m.n)));
        const double t = std::clamp(2.0 - apart / allowed, 0.0, 1.0);
        return float(t * t * (3 - 2 * t));
    }
};

}  // namespace rhea

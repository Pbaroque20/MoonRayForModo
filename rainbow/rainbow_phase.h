// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
//
// The rainbow's scattering by rain (rainbow/mie_tables.cpp makes the table): how much light a volume of water drops
// sends each way, per colour channel, for a mean drop size and a spread of sizes. MoonRay (a Source Override in its
// volume integrator), XPU2 and MoonLightIPR share it: the host mixes the table for a volume (Mixer), and the renderer
// evaluates and samples the result (View, plain arrays, usable in CUDA device code).
//
// Angles: the scattering angle theta between the light's direction of travel and the direction it leaves in (0:
// straight on). A renderer's wo (toward the viewer) and wi (toward the light) give cos theta = -dot(wo, wi). The bow
// is where theta is about 138 degrees (42 from the point opposite the sun), the second bow about 129.
//
// Each channel's phase integrates to 1 over the sphere, past the forward diffraction peak the table took out (a
// renderer sees that peak as light going on as it was: the kit lowers the volume's scattering by the share it held,
// Mixer::keep). Directions are drawn from the channels' mean, piecewise uniform in theta within each table step; pdf()
// is exactly that density, and eval() / pdf() the per-channel weight of a drawn direction.
#pragma once

#if defined(__CUDACC__)
#define RAINBOW_HD __host__ __device__
#else
#define RAINBOW_HD
#endif

#if !defined(__CUDACC_RTC__)
#include <math.h>
#endif

#if !defined(__CUDACC__)
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>
#endif

namespace rainbow {

// What a renderer reads: count angles (radians, rising from 0 to pi), each channel's phase at them (rgb, 3 a step),
// and the sampling density's cumulative share at them (cdf, 0 to 1).
struct View {
    const float* theta = nullptr;
    const float* rgb = nullptr;
    const float* cdf = nullptr;
    int count = 0;

    RAINBOW_HD bool valid() const { return count > 1 && theta && rgb && cdf; }

    // The table step theta falls in (theta[k] <= t < theta[k + 1]).
    RAINBOW_HD int step(float t) const {
        int lo = 0, hi = count - 1;
        while (hi - lo > 1) {
            const int mid = (lo + hi) >> 1;
            if (theta[mid] <= t) lo = mid; else hi = mid;
        }
        return lo;
    }

    // Each channel's phase for a scattering angle's cosine (per steradian).
    RAINBOW_HD void eval(float cosTheta, float out[3]) const {
        const float c = fminf(1.0f, fmaxf(-1.0f, cosTheta));
        const float t = acosf(c);
        const int k = step(t);
        const float span = theta[k + 1] - theta[k];
        const float f = span > 0 ? fminf(1.0f, fmaxf(0.0f, (t - theta[k]) / span)) : 0.0f;
        for (int ch = 0; ch < 3; ++ch) out[ch] = rgb[3 * k + ch] + f * (rgb[3 * (k + 1) + ch] - rgb[3 * k + ch]);
    }

    // The density sample() draws with, per steradian.
    RAINBOW_HD float pdf(float cosTheta) const {
        const float c = fminf(1.0f, fmaxf(-1.0f, cosTheta));
        const float t = acosf(c);
        const int k = step(t);
        const float span = theta[k + 1] - theta[k];
        const float s = sinf(t);
        if (!(span > 0) || !(s > 1e-6f)) return 0.0f;
        return (cdf[k + 1] - cdf[k]) / (6.283185307f * s * span);
    }

    // A scattering angle's cosine drawn with u in [0, 1): the step by the cumulative share, uniform in theta within it.
    RAINBOW_HD float sampleCos(float u) const {
        int lo = 0, hi = count - 1;
        while (hi - lo > 1) {
            const int mid = (lo + hi) >> 1;
            if (cdf[mid] <= u) lo = mid; else hi = mid;
        }
        const float width = cdf[lo + 1] - cdf[lo];
        const float f = width > 0 ? fminf(1.0f, fmaxf(0.0f, (u - cdf[lo]) / width)) : 0.5f;
        return cosf(theta[lo] + f * (theta[lo + 1] - theta[lo]));
    }

    // A direction scattered from travel direction d (unit), with u1, u2 in [0, 1); its cosine to d is drawn by
    // sampleCos, its turn about d uniform.
    RAINBOW_HD void sample(const float d[3], float u1, float u2, float out[3]) const {
        const float c = sampleCos(u1);
        const float s = sqrtf(fmaxf(0.0f, 1.0f - c * c));
        const float phi = 6.283185307f * u2;
        // An orthonormal frame about d (Duff et al. 2017).
        const float sign = d[2] >= 0.0f ? 1.0f : -1.0f;
        const float a = -1.0f / (sign + d[2]);
        const float b = d[0] * d[1] * a;
        const float t[3] = {1.0f + sign * d[0] * d[0] * a, sign * b, -sign * d[0]};
        const float bt[3] = {b, sign + d[1] * d[1] * a, -d[1]};
        const float cp = cosf(phi) * s, sp = sinf(phi) * s;
        for (int i = 0; i < 3; ++i) out[i] = cp * t[i] + sp * bt[i] + c * d[i];
    }
};

#if !defined(__CUDACC__)
// The table as rainbow/mie_tables.cpp wrote it.
struct Table {
    std::vector<float> theta;   // degrees
    std::vector<float> radius;  // millimetres, rising, log-spaced
    std::vector<float> removed; // per radius and channel: the forward peak's share of the scattering
    std::vector<float> phase;   // per radius, channel, angle
    // Haze (RAINBOW2, mie_tables' haze mode): per radius and channel, the extinction efficiency (Q_ext) and albedo
    // (Q_sca / Q_ext). Empty for water's table (RAINBOW1): white, every channel alike.
    std::vector<float> extinction, albedo;
    std::string error;

    bool load(const std::string& path) {
        FILE* f = std::fopen(path.c_str(), "rb");
        if (!f) {
            error = "cannot open " + path;
            return false;
        }
        char magic[8];
        std::uint32_t head[2] = {0, 0};
        bool ok = std::fread(magic, 1, 8, f) == 8 && (std::memcmp(magic, "RAINBOW1", 8) == 0 || std::memcmp(magic, "RAINBOW2", 8) == 0) &&
                  std::fread(head, 4, 2, f) == 2 && head[0] > 0 && head[0] < 1024 && head[1] > 1 && head[1] < 1000000;
        if (ok) {
            const size_t R = head[0], A = head[1];
            theta.resize(A), radius.resize(R), removed.resize(R * 3), phase.resize(R * 3 * A);
            ok = std::fread(theta.data(), 4, A, f) == A && std::fread(radius.data(), 4, R, f) == R &&
                 std::fread(removed.data(), 4, R * 3, f) == R * 3 && std::fread(phase.data(), 4, R * 3 * A, f) == R * 3 * A;
            extinction.clear(), albedo.clear();
            if (ok && magic[7] == '2') {
                extinction.resize(R * 3), albedo.resize(R * 3);
                ok = std::fread(extinction.data(), 4, R * 3, f) == R * 3 && std::fread(albedo.data(), 4, R * 3, f) == R * 3;
            }
        }
        std::fclose(f);
        if (!ok) error = "not a rainbow table: " + path;
        return ok;
    }
};

// A volume's rain mixed from the table: drops of mean radius radiusMM (millimetres), sizes spread log-normally by
// spread (the deviation of their natural log; 0: one size), each size weighed by its cross-section. Owns the arrays a
// View reads.
struct Mixer {
    std::vector<float> theta, rgb, cdf;
    float keep[3] = {1, 1, 1};  // the share of scattering past the forward peak, per channel
    // Haze (a RAINBOW2 table): each channel's extinction over green's (the haze's colour: a fine smoke's blue taken more
    // than its red reddens what is seen through it) and its albedo (what of that is scattered, not absorbed). Water's:
    // 1 each.
    float extinction[3] = {1, 1, 1};
    float albedo[3] = {1, 1, 1};
    // Which bows (the Rain Volume's Rainbow Bands): 0 both; 1 the lower only (the secondary's ridge, just outside
    // Alexander's dark band, flattened to the sky beside it); 2 the higher only (all inside the dark band, the primary
    // and the brighter sky it lights inside itself, down to the dark band's level). Set before make; the light taken out
    // is lost, not given to the rest (no renormalising), as where the bow is not.
    int bands = 0;
    // The drops hidden (rain_overlay.h): the bows' colours alone, each angle's light less its colourless part (the least
    // of its channels), over the bows' angles (124 to 143 degrees, fading to 118 and 150; the haze, the white light inside the bow and the
    // glory opposite the sun go). Set before make; for an overlay's eval, not a medium's sampling.
    bool bowOnly = false;

    // Rain of rateMMh millimetres an hour, its drops as rain has them (Marshall & Palmer 1948): diameters D (mm)
    // numbering N0 exp(-lambda D) per cubic metre and millimetre of D, lambda = 4.1 rateMMh^-0.21 per mm. Over the
    // table's log-spaced radii each size's count is N(D) D (per unit of log D), and what it scatters that times D^2.
    static double marshallPalmerLambda(double rateMMh) { return 4.1 * std::pow(std::max(1e-3, rateMMh), -0.21); }
    // The extinction of such rain per metre (each drop's cross-section twice over: half of it the forward peak, which
    // keep takes out again): 2 * (pi/4) D^2 summed over N(D), 1e-6 m^2 per mm^2.
    static double marshallPalmerExtinction(double rateMMh) {
        const double l = marshallPalmerLambda(rateMMh);
        return 2.0 * 0.25 * 3.14159265358979323846 * 8000.0 * 2.0 / (l * l * l) * 1e-6;
    }
    bool makeRain(const Table& t, double rateMMh) {
        const double l = marshallPalmerLambda(rateMMh);
        std::vector<double> w(t.radius.size());
        for (size_t k = 0; k < w.size(); ++k) {
            const double D = 2.0 * t.radius[k];
            w[k] = std::exp(-l * D) * D * D * D;
        }
        return mix(t, w);
    }

    bool make(const Table& t, double radiusMM, double spread) {
        const size_t R = t.radius.size(), A = t.theta.size();
        if (!R || A < 2) return false;
        std::vector<double> w(R, 0.0);
        const double lr = std::log(std::max(1e-4, radiusMM));
        const double step = R > 1 ? std::log(double(t.radius[1]) / t.radius[0]) : 1.0;
        if (spread * 2.0 < step || R == 1) {
            // One size: the two table sizes either side of it, by where it falls between them in log radius.
            size_t k = 0;
            while (k + 2 < R && std::log(double(t.radius[k + 1])) <= lr) ++k;
            if (R == 1) w[0] = 1.0;
            else {
                const double f = std::clamp((lr - std::log(double(t.radius[k]))) / step, 0.0, 1.0);
                w[k] = 1.0 - f, w[k + 1] = f;
            }
        } else {
            for (size_t k = 0; k < R; ++k) {
                const double d = (std::log(double(t.radius[k])) - lr) / spread;
                w[k] = std::exp(-0.5 * d * d) * double(t.radius[k]) * t.radius[k];
            }
        }
        return mix(t, w);
    }

    // The table mixed by w, each table size's share of the scattering (any scale).
    bool mix(const Table& t, std::vector<double> w) {
        const size_t R = t.radius.size(), A = t.theta.size();
        if (!R || A < 2 || w.size() != R) return false;
        double total = 0.0;
        for (double v : w) total += v;
        if (!(total > 0)) return false;
        for (double& v : w) v /= total;
        const bool hazy = t.extinction.size() == R * 3 && t.albedo.size() == R * 3;
        if (hazy) {
            // The mix's extinction per channel (each size by its count times cross-section, w, times its efficiency), over
            // green's; its albedo; and each size's share of the scattering by its own (Q_sca), not its cross-section alone.
            double ext[3] = {0, 0, 0}, sca[3] = {0, 0, 0};
            for (size_t r = 0; r < R; ++r)
                for (int c = 0; c < 3; ++c) ext[c] += w[r] * t.extinction[r * 3 + c], sca[c] += w[r] * t.extinction[r * 3 + c] * t.albedo[r * 3 + c];
            if (!(ext[1] > 0)) return false;
            for (int c = 0; c < 3; ++c) extinction[c] = float(ext[c] / ext[1]), albedo[c] = float(ext[c] > 0 ? sca[c] / ext[c] : 0.0);
        } else
            for (int c = 0; c < 3; ++c) extinction[c] = albedo[c] = 1.0f;
        theta.resize(A), rgb.assign(A * 3, 0.0f), cdf.assign(A, 0.0f);
        for (size_t a = 0; a < A; ++a) theta[a] = float(double(t.theta[a]) * 3.14159265358979323846 / 180.0);
        for (int c = 0; c < 3; ++c) {
            // Each size's phase weighed by what it scatters past the peak, so the mix is what the volume scatters.
            // A haze's sizes by what each scatters (efficiency times albedo); water's by cross-section.
            auto by = [&](size_t r) { return hazy ? w[r] * t.extinction[r * 3 + c] * t.albedo[r * 3 + c] : w[r]; };
            double kept = 0.0, all = 0.0;
            for (size_t r = 0; r < R; ++r) kept += by(r) * (1.0 - t.removed[r * 3 + c]), all += by(r);
            keep[c] = float(all > 0 ? kept / all : 1.0);
            for (size_t r = 0; r < R; ++r) {
                const double share = kept > 0 ? by(r) * (1.0 - t.removed[r * 3 + c]) / kept : 0.0;
                if (share <= 0) continue;
                const float* row = &t.phase[(r * 3 + size_t(c)) * A];
                for (size_t a = 0; a < A; ++a) rgb[a * 3 + size_t(c)] += float(share * row[a]);
            }
        }
        // Each channel made exactly a density as View::eval reads it (linear in theta within a step): over a step,
        // the integral of f(theta) sin(theta) is f1 cos t1 - f2 cos t2 + (f2 - f1) (sin t2 - sin t1) / (t2 - t1).
        auto piece = [&](size_t a, int c) {
            const double t1 = theta[a - 1], t2 = theta[a];
            const double f1 = rgb[(a - 1) * 3 + size_t(c)], f2 = rgb[a * 3 + size_t(c)];
            return 2.0 * 3.14159265358979323846 * (f1 * std::cos(t1) - f2 * std::cos(t2) + (f2 - f1) * (std::sin(t2) - std::sin(t1)) / (t2 - t1));
        };
        for (int c = 0; c < 3; ++c) {
            double whole = 0.0;
            for (size_t a = 1; a < A; ++a) whole += piece(a, c);
            if (!(whole > 0)) return false;
            for (size_t a = 0; a < A; ++a) rgb[a * 3 + size_t(c)] = float(rgb[a * 3 + size_t(c)] / whole);
        }
        cull();
        if (bowOnly) hideDrops();
        // The sampling density: the channels' mean, its cumulative share step by step.
        double run = 0.0;
        cdf[0] = 0.0f;
        std::vector<double> sum(A, 0.0);
        for (size_t a = 1; a < A; ++a) {
            run += (piece(a, 0) + piece(a, 1) + piece(a, 2)) / 3.0;
            sum[a] = run;
        }
        if (!(run > 0)) return false;
        for (size_t a = 0; a < A; ++a) cdf[a] = float(sum[a] / run);
        cdf[A - 1] = 1.0f;
        return true;
    }

    // The dark band: the channels' mean at its least between the bows (125 to 140 degrees).
    size_t darkBand() const {
        const double lo = 125.0 * 3.14159265358979323846 / 180.0, hi = 140.0 * 3.14159265358979323846 / 180.0;
        size_t best = 0;
        double least = 1e300;
        for (size_t a = 0; a < theta.size(); ++a) {
            if (theta[a] < lo || theta[a] > hi) continue;
            const double m = rgb[a * 3] + rgb[a * 3 + 1] + rgb[a * 3 + 2];
            if (m < least) least = m, best = a;
        }
        return best;
    }
    void cull() {
        if (bands != 1 && bands != 2) return;
        const size_t A = theta.size(), dark = darkBand();
        if (!dark) return;
        if (bands == 2) {
            // The lower bow out: everything past the dark band down to its level.
            for (size_t a = dark + 1; a < A; ++a)
                for (int c = 0; c < 3; ++c) rgb[a * 3 + c] = std::min(rgb[a * 3 + c], rgb[dark * 3 + c]);
            return;
        }
        // The higher bow out: its ridge, from 14 degrees short of the dark band to it, a straight line between the two.
        const double from = theta[dark] - 14.0 * 3.14159265358979323846 / 180.0;
        size_t start = dark;
        while (start > 0 && theta[start - 1] >= from) --start;
        if (start == dark) return;
        const double t0 = theta[start], t1 = theta[dark];
        for (size_t a = start + 1; a < dark; ++a) {
            const double f = (theta[a] - t0) / (t1 - t0);
            for (int c = 0; c < 3; ++c) {
                const double line = rgb[start * 3 + c] + f * (rgb[dark * 3 + c] - rgb[start * 3 + c]);
                rgb[a * 3 + c] = float(std::min<double>(rgb[a * 3 + c], line));
            }
        }
    }

    // The bows alone (bowOnly): each channel less a smooth floor that follows its haze and the white light inside the
    // bow but cannot rise into the bows, which are a degree or two wide (an opening: the least within 2.5 degrees, then
    // the most of those, then smoothed); what stands above it, lightly smoothed (the table's own grain), over the bows'
    // span (124 to 143 degrees, faded out to 118 and 150).
    void hideDrops() {
        const size_t A = theta.size();
        if (A < 3) return;
        const double degree = 3.14159265358979323846 / 180.0;
        auto window = [&](size_t a, double reach, size_t& lo, size_t& hi) {
            lo = a, hi = a;
            while (lo > 0 && theta[a] - theta[lo - 1] <= reach) --lo;
            while (hi + 1 < A && theta[hi + 1] - theta[a] <= reach) ++hi;
        };
        std::vector<float> out(A * 3, 0.0f), floorMin(A), floorOpen(A), floorSmooth(A), above(A);
        for (int c = 0; c < 3; ++c) {
            for (size_t a = 0; a < A; ++a) {
                size_t lo, hi;
                window(a, 2.5 * degree, lo, hi);
                float m = rgb[lo * 3 + c];
                for (size_t k = lo + 1; k <= hi; ++k) m = std::min(m, rgb[k * 3 + c]);
                floorMin[a] = m;
            }
            for (size_t a = 0; a < A; ++a) {
                size_t lo, hi;
                window(a, 2.5 * degree, lo, hi);
                float m = floorMin[lo];
                for (size_t k = lo + 1; k <= hi; ++k) m = std::max(m, floorMin[k]);
                floorOpen[a] = m;
            }
            for (size_t a = 0; a < A; ++a) {
                size_t lo, hi;
                window(a, 1.0 * degree, lo, hi);
                double s = 0.0;
                for (size_t k = lo; k <= hi; ++k) s += floorOpen[k];
                floorSmooth[a] = float(s / double(hi - lo + 1));
            }
            for (size_t a = 0; a < A; ++a) above[a] = std::max(0.0f, rgb[a * 3 + c] - floorSmooth[a]);
            for (size_t a = 0; a < A; ++a) {
                // The bows' own span: the secondary from about 124 degrees, the primary and the supernumerary bands just
                // inside it to about 143. Faded out past them (to 118 outside, 150 inside): deeper in, what stood above
                // the floor was the table's grain, faint rings with dark gaps between them (the user, 2026-12-10: "dark
                // streaks" with Infinite Depth and Hide Drops).
                const double t = theta[a] / degree;
                const double fade = t < 124.0 ? (t - 118.0) / 6.0 : t > 143.0 ? (150.0 - t) / 7.0 : 1.0;
                if (!(fade > 0.0)) continue;
                const double f = std::min(1.0, fade), smooth = f * f * (3.0 - 2.0 * f);
                size_t lo, hi;
                window(a, 0.25 * degree, lo, hi);
                double s = 0.0;
                for (size_t k = lo; k <= hi; ++k) s += above[k];
                out[a * 3 + c] = float(smooth * s / double(hi - lo + 1));
            }
        }
        // What white is left (where the light inside the bow falls faster than the floor follows): the least channel.
        for (size_t a = 0; a < A; ++a) {
            const float least = std::min({out[a * 3], out[a * 3 + 1], out[a * 3 + 2]});
            for (int c = 0; c < 3; ++c) out[a * 3 + c] -= least;
        }
        rgb.swap(out);
    }

    View view() const {
        View v;
        v.theta = theta.data(), v.rgb = rgb.data(), v.cdf = cdf.data(), v.count = int(theta.size());
        return v;
    }
};
#endif

}  // namespace rainbow

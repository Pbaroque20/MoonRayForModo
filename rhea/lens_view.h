// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// A view through a dwVintageCamera's lens (rhea/DESIGN.md 62). XPU2 sends its samples through all of the glass; Rhea draws a view
// from one point, and that much such a lens has: the rays through the middle of its iris all cross its axis at one place, its
// pupil, a few centimetres ahead of the film, and over a whole picture that place wanders by 4 mm at the most (every lens the
// camera has). So the view is a pinhole's that stands there: each place of the picture reads it where the lens bends that place's
// ray to, and is as much darker toward the corners as the lens is. What haze, dust and diffusion filters turn aside lands beside
// it (lens_glow.h). What is out of focus is sharp, as in any drag.
#pragma once
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <memory>
#include <mutex>
#include <thread>
#include <vector>
#include "../vintage/lens_table.h"  // (after XPU2's camera_core.h in its programs, which says whose mathematics its trace takes)

namespace rhea {

class LensView {
public:
    double ahead = 0;               // the pupil from the film, in the scene's units
    double bend[4] = {1, 0, 0, 0};  // a place's slope off the axis times bend[0] + t2 (bend[1] + t2 (bend[2] + t2 bend[3])) is its ray's
    double most = 0;                // the largest slope this was made for
    double past = 0;                // and the largest the lens covers, squared: beyond it no light comes through, and the curve ends
    // The light turned aside, as parts of what lands where it would have: rings about a place, each so many times wider than the one in
    // it, by the slope between the two places. A ring's part over its area, by the glass alone; and all that the hood lets by.
    enum { Rings = 24 };
    double ringFrom = 0, ringTimes = 1;
    float ring[Rings][3] = {}, aside[3] = {};
    float kept[3] = {1, 1, 1};      // and what of a ray's light through the glass with nothing on it (lenstrace::Table::clear) lands where it would
    bool spreads = false;
    unsigned number = 0;            // this lens's own, among all that were made

    // The lens a camera traces, for a picture whose farthest corner has this slope; none where nothing comes through it. Kept
    // for the last few asked for: tracing it takes 20 to 80 ms, and every picture asks.
    static std::shared_ptr<const LensView> of(const lenstrace::Lens& lens, double corner) {
        if (!(lens.focal > 0) || !(lens.unit > 0) || !(corner > 0) || !(corner < 10)) return nullptr;
        const double slope = std::ceil(corner * 32.0) / 32.0;
        // (A drag's steps trace the same lens with all three colours in a ray, by its middle band: lenstrace::Table::plain, which has
        // these four another way. One view for both, made while the camera was at rest.)
        lenstrace::Lens head;
        std::memcpy(&head, &lens, sizeof head);
        head.bands = head.ratios = head.chief = head.correction = 0;
        const auto* tables = reinterpret_cast<const std::uint32_t*>(&lens) + sizeof head / 4;
        const size_t more = size_t(std::max(0, lens.words - int(sizeof head / 4)));
        struct Kept {
            lenstrace::Lens head;
            std::vector<std::uint32_t> tables;
            double slope;
            std::shared_ptr<const LensView> view;
        };
        static std::mutex lock;
        static std::vector<Kept> kept;
        std::lock_guard<std::mutex> hold(lock);
        for (size_t k = 0; k < kept.size(); ++k)
            if (kept[k].slope == slope && kept[k].tables.size() == more && !std::memcmp(&kept[k].head, &head, sizeof head) &&
                !std::memcmp(kept[k].tables.data(), tables, more * 4)) {
                std::rotate(kept.begin(), kept.begin() + std::ptrdiff_t(k), kept.begin() + std::ptrdiff_t(k) + 1);
                return kept.front().view;
            }
        auto made = std::make_shared<LensView>();
        static unsigned numbers = 0;
        made->number = ++numbers;
        if (!made->make(lens, slope)) made.reset();
        kept.insert(kept.begin(), Kept{head, std::vector<std::uint32_t>(tables, tables + more), slope, made});
        if (kept.size() > 4) kept.pop_back();
        return made;
    }

    // How much farther off the axis a place's ray goes than the place itself lies, from its slope squared; and the same from the ray's.
    double bent(double t2) const {
        t2 = std::min(t2, past);
        return bend[0] + t2 * (bend[1] + t2 * (bend[2] + t2 * bend[3]));
    }
    double straight(double u2) const {
        double f = bend[0];
        for (int k = 0; k < 6; ++k) f = bent(u2 / (f * f));
        return f;
    }
    // What of the light comes through at a place and lands there, a colour channel each.
    void through(double t2, float out[3]) const { read(light, t2, out); }
    // The same had the lens no hood and no filter's ring before it: they stop what comes from a place, and nothing that the glass behind
    // them turns there from another.
    void open(double t2, float out[3]) const { read(spreads ? bare : light, t2, out); }
    // What of a place's light lands so far from it (the slope between them, squared), over an area of that slope squared: from the middle
    // of one ring to the next's by their logarithms.
    void lands(double t2, float out[3]) const {
        out[0] = out[1] = out[2] = 0;
        if (!spreads || t2 < ringFrom * ringFrom) return;
        const double at = std::clamp(0.5 * std::log(t2 / (ringFrom * ringFrom)) / std::log(ringTimes) - 0.5, 0.0, Rings - 1.0);
        const int k = std::min(int(at), Rings - 2);
        const double f = at - k;
        for (int c = 0; c < 3; ++c)
            out[c] = ring[k][c] > 0 && ring[k + 1][c] > 0 ? float(std::exp((1 - f) * std::log(double(ring[k][c])) + f * std::log(double(ring[k + 1][c]))))
                                                         : float((1 - f) * ring[k][c] + f * ring[k + 1][c]);
    }

    // f(0) to f(n - 1), on a few threads: a lens is traced while a picture waits for it.
    template <class F>
    static void several(int n, const F& f) {
        std::atomic<int> next{0};
        const auto work = [&] {
            for (int k; (k = next++) < n;) f(k);
        };
        std::vector<std::thread> others;
        for (int k = std::min(n, std::min(8, int(std::thread::hardware_concurrency()))); --k > 0;) others.emplace_back(work);
        work();
        for (auto& t : others) t.join();
    }

private:
    static constexpr int Steps = 24;
    using Table = float[Steps + 1][3];
    Table light = {}, bare = {};

    void read(const Table& table, double t2, float out[3]) const {
        const double at = std::clamp(std::sqrt(std::max(0.0, t2)) / most, 0.0, 1.0) * Steps;
        const int k = std::min(int(at), Steps - 1);
        const float f = float(at - k);
        for (int c = 0; c < 3; ++c) out[c] = table[k][c] + f * (table[k + 1][c] - table[k][c]);
    }

    // A ray that meets nothing on the glass: no haze and no dust (lenstrace::scatter, its first number), and of a filter's ways the
    // straight one (choosePath, its first; then what its diffusion does).
    struct Still {
        void operator()(unsigned group, float* u) const { u[0] = group ? 0.5f : 0.0f, u[1] = u[2] = u[3] = 0.0f; }
    };
    // One that the first thing to do so turns aside: the particles on the lens (0), or a filter's (1 and on). u: which of them, how far,
    // which way. Or a filter's glass, off which it goes back to the lens and off that out again (a filter's first number: choosePath).
    // What lies before that thing it passes; what comes after takes it as it does any ray.
    struct Turned {
        unsigned by;
        bool back;
        float u[3];
        std::uint32_t seed;
        void operator()(unsigned group, float* v) const {
            Still{}(group, v);
            if (group < by || (group == by && !back)) {
                if (group == by) std::copy_n(u, 3, group ? v + 1 : v);
                return;
            }
            std::uint32_t h = seed ^ (group * 0x9e3779b9u);
            for (int k = 0; k < 4; ++k) {
                h ^= h >> 16, h *= 0x7feb352du, h ^= h >> 15, h *= 0x846ca68bu, h ^= h >> 16;
                v[k] = float(h >> 8) / 16777216.0f;
            }
            if (group == by) v[0] = Back;
        }
    };
    static constexpr float Back = 0.0125f;
    // How often a filter's rays are drawn that way: 0 where its glass sends none back.
    static float often(const lenstrace::Plate& plate, float u, int path) {
        float one[3] = {1, 1, 1};
        return lenstrace::choosePath(plate, u, one) == path ? 1.0f / one[0] : 0.0f;
    }
    // How likely a ray goes past such a thing as it came.
    static float passing(const lenstrace::Lens& lens, unsigned by) {
        const lenstrace::Particles& a = by ? lens.plate[by - 1].diffusion : lens.haze;
        if (!(a.cover > 0) && (by || !(lens.dust.cover > 0))) return 1.0f;
        float least = 0, most = 1;
        for (int k = 0; k < 24; ++k) {
            const float u[3] = {0.5f * (least + most), 0.9f, 0.0f};
            float rgb[3] = {1, 1, 1};
            lenstrace::V local{0.0f, 0.0f, 1.0f};
            lenstrace::scatter(lens, a, by ? nullptr : &lens.dust, 1.0f, u, rgb, local);
            (lenstrace::turns(local) ? most : least) = u[0];
        }
        return least;
    }
    bool make(const lenstrace::Lens& lens, double slope) {
        most = slope;
        const int bands = std::max(1, lens.bands), middle = bands > 1 ? 1 : 0;
        // Each place's own ray, through the middle of the iris: its slope over the place's, and where it crosses the axis. The curve
        // nearest to them all, those far out counting most.
        constexpr int Places = 48;
        double a[4][5] = {}, pupil = 0, sure = 0;
        for (int k = 1; k <= Places; ++k) {
            const double t = slope * k / Places, t2 = t * t;
            lenstrace::Traced r;
            lenstrace::trace(lens, float(lens.focal * t), 0.0f, 0.0f, 0.0f, middle, Still{}, r);
            if (!r.seen || !(r.d.x != 0) || !(r.d.z < 0)) break;  // (past what it covers)
            const double row[5] = {1, t2, t2 * t2, t2 * t2 * t2, std::hypot(double(r.d.x), double(r.d.y)) / -double(r.d.z) / t};
            for (int i = 0; i < 4; ++i)
                for (int j = 0; j < 5; ++j) a[i][j] += t2 * row[i] * row[j];
            pupil += t2 * (double(r.p.z) - double(r.p.x) * r.d.z / r.d.x), sure += t2;
            past = t2;
        }
        if (!(sure > 0) || past < 0.01 * slope * slope) return false;
        for (int i = 0; i < 4; ++i) {
            int best = i;
            for (int r = i + 1; r < 4; ++r)
                if (std::fabs(a[r][i]) > std::fabs(a[best][i])) best = r;
            for (int j = 0; j < 5; ++j) std::swap(a[i][j], a[best][j]);
            if (!(std::fabs(a[i][i]) > 0)) return false;
            for (int r = 0; r < 4; ++r) {
                const double f = a[r][i] / a[i][i];
                for (int j = i; r != i && j < 5; ++j) a[r][j] -= f * a[i][j];
            }
        }
        for (int i = 0; i < 4; ++i) bend[i] = a[i][4] / a[i][i];
        ahead = -pupil / sure / lens.unit;
        // The light at a place: the mean over the lens, over every wavelength's band, of what nothing turned aside. The same places of the
        // lens for every place of the picture: what a mean over so few rays is off by is then the same all over, not rings.
        const unsigned things = 1 + unsigned(std::clamp(lens.plates, 0, int(lenstrace::Lens::MaxPlates)));
        float pass[1 + lenstrace::Lens::MaxPlates], straight = 1;
        for (unsigned s = 0; s < things; ++s) pass[s] = passing(lens, s), straight *= pass[s];
        // (A filter's ghosts are drawn more often than their light: this many rays are none.)
        for (unsigned s = 1; s < things; ++s) straight *= often(lens.plate[s - 1], 0.5f, 0);
        lit(lens, slope, bands, straight, light);
        for (unsigned s = 0; s < things; ++s) spreads = spreads || pass[s] < 0.9995f || (s && often(lens.plate[s - 1], Back, -1) > 0);
        if (spreads) {
            std::vector<std::uint32_t> words(reinterpret_cast<const std::uint32_t*>(&lens), reinterpret_cast<const std::uint32_t*>(&lens) + lens.words);
            auto& glass = *reinterpret_cast<lenstrace::Lens*>(words.data());
            glass.hoodRearClear = 0;
            for (auto& plate : glass.plate) plate.bore = 0;
            lit(glass, slope, bands, straight, bare);
            turnedAside(glass, lens, pass, things, bands);
            std::vector<std::uint32_t> clean(reinterpret_cast<const std::uint32_t*>(&lens), reinterpret_cast<const std::uint32_t*>(&lens) + lens.words);
            lenstrace::Table::wiped(*reinterpret_cast<lenstrace::Lens*>(clean.data()));
            Table all = {};
            lit(*reinterpret_cast<const lenstrace::Lens*>(clean.data()), slope, bands, 1.0f, all, 1);
            for (int c = 0; c < 3; ++c) kept[c] = all[0][c] > 0 ? light[0][c] / all[0][c] : 0.0f;
        }
        return std::isfinite(ahead + bend[0] + bend[1] + bend[2] + bend[3]) && bent(0) > 0.2 && bent(0.25 * past) > 0.2 && bent(past) > 0.2 &&
               light[0][0] + light[0][1] + light[0][2] > 0;
    }
    // (places: how many of them from the middle out, all but its first alone.)
    static void lit(const lenstrace::Lens& lens, double slope, int bands, float straight, Table& out, int places = Steps + 1) {
        constexpr int Rays = 256;
        several(places, [&](int k) {
            for (int b = 0; b < bands; ++b)
                for (int m = 0; m < Rays; ++m) {
                    const double q = std::sqrt((m + 0.5) / Rays), turn = 2.399963229728653 * m;
                    lenstrace::Traced r;
                    lenstrace::trace(lens, float(lens.focal * slope * k / Steps), 0.0f, float(q * std::cos(turn)), float(q * std::sin(turn)), b, Still{}, r);
                    for (int c = 0; c < 3; ++c)
                        if (std::isfinite(r.rgb[c])) out[k][c] += r.rgb[c] * straight / float(Rays * bands);
                }
        });
        // (A ray more or less past an edge from one place to the next: a step no lens makes.)
        for (int c = 0; c < 3; ++c) {
            float before = out[0][c];
            for (int k = 1; k < Steps; ++k) {
                const float now = out[k][c];
                out[k][c] = 0.25f * before + 0.5f * now + 0.25f * out[k + 1][c], before = now;
            }
        }
    }
    // Where the light lands that haze, dust, diffusion filters and their glass turn aside: from the middle of the picture, for all of it.
    // By the first of them to turn a ray, every one beside the same ray left alone. lens: the glass without its hood; whole: with it.
    void turnedAside(const lenstrace::Lens& lens, const lenstrace::Lens& whole, const float* pass, unsigned things, int bands) {
        constexpr int Turns = 1536;
        ringFrom = most / 40.0, ringTimes = std::pow(2.1 * most / ringFrom, 1.0 / Rings);
        const double back = 1.0 / bent(0), widen = std::log(ringTimes);
        double stays[3] = {}, land[Rings + 1][3] = {}, past[3] = {};
        std::mutex lock;
        double before = 1;  // the rays no thing before this one turned
        for (unsigned way = 0; way < 2 * things; ++way) {
            const unsigned s = way / 2;
            const bool returned = way % 2;  // (each thing's particles, then its glass)
            const double plain = s ? often(lens.plate[s - 1], 0.5f, 0) : 1.0;
            const double share = before * (!returned ? plain * (1.0 - pass[s]) : s ? double(often(lens.plate[s - 1], Back, -1)) : 0.0);
            if (returned) before *= plain * pass[s];
            if (!(share > 0)) continue;
            several(bands * 8, [&](int part) {
                double mine[Rings + 2][3] = {}, by[3] = {};  // (near; the rings; farther; and past the hood, of all but the near)
                const int b = part / 8;
                for (int m = part % 8; m < Turns; m += 8) {
                    // Every one of them another how far; the rest of what is drawn well spread for any number of rays (the additive recurrence
                    // of four dimensions).
                    const auto drawn = [&](double by) { return std::fmod(0.5 + by * (m + 1), 1.0); };
                    const double q = std::sqrt(drawn(0.5388452438058893)), turn = 6.283185307179586 * drawn(0.6287067210378087);
                    const Turned u{s, returned, {float(pass[s] + (1.0 - pass[s]) * drawn(0.7337918811196622)), float((m + 0.5) / Turns), float(drawn(0.8566748838545029))},
                                   std::uint32_t(m * 7919 + b * 104729 + 31)};
                    const float lx = float(q * std::cos(turn)), ly = float(q * std::sin(turn));
                    lenstrace::Traced as, now;
                    lenstrace::trace(lens, 0.0f, 0.0f, lx, ly, b, Still{}, as);
                    lenstrace::trace(lens, 0.0f, 0.0f, lx, ly, b, u, now);
                    if (!as.seen || !now.seen || !(as.d.z < 0) || !(now.d.z < 0)) continue;
                    const double off = back * std::hypot(double(now.d.x) / now.d.z - double(as.d.x) / as.d.z, double(now.d.y) / now.d.z - double(as.d.y) / as.d.z);
                    const int at = off < ringFrom ? 0 : std::min(Rings + 1, 1 + int(std::log(off / ringFrom) / widen));
                    lenstrace::V from = now.p;
                    from.z += lens.back;
                    const bool passes = at && (!(whole.hoodRearClear > 0) || (lenstrace::within(lenstrace::along(from, now.d, whole.hoodRear), whole.hoodRearClear) &&
                                                                             lenstrace::within(lenstrace::along(from, now.d, whole.hoodMouth), whole.hoodMouthClear)));
                    for (int c = 0; c < 3; ++c)
                        if (std::isfinite(now.rgb[c])) mine[at][c] += now.rgb[c], by[c] += passes ? now.rgb[c] : 0.0f;
                }
                const std::lock_guard<std::mutex> hold(lock);
                for (int c = 0; c < 3; ++c) {
                    const double each = bare[0][c] > 0 ? share / (double(Turns) * bands * bare[0][c]) : 0.0;
                    stays[c] += each * mine[0][c], past[c] += each * by[c];
                    for (int k = 0; k <= Rings; ++k) land[k][c] += each * mine[k + 1][c];
                }
            });
        }
        for (int c = 0; c < 3; ++c) {
            // (Turned by less than half a cell of lens_glow.h's: it lands where it would have.)
            const double here = 1.0 + stays[c];
            for (int k = 0; k <= Steps; ++k) light[k][c] = float(light[k][c] * here), bare[k][c] = float(bare[k][c] * here);
            for (int k = 0; k < Rings; ++k) {
                const double from = ringFrom * std::pow(ringTimes, k), to = from * ringTimes;
                ring[k][c] = float(land[k][c] / here / (3.141592653589793 * (to * to - from * from)));
            }
            aside[c] = float(past[c] / here);
        }
    }
};

// Where such a lens lies over a picture: its axis's place, and a slope from the axis by the way there. A view's (view.h), and
// MoonLightIPR's (moonlightipr/session).
struct LensFrame {
    std::shared_ptr<const LensView> glass;                // none: another camera's
    double axisX = 0, axisY = 0, per[3] = {0, 0, 0};      // a slope's square from the way there: xx, 2 xy, yy

    // The slope between two places so far apart, squared.
    double slope2(double dx, double dy) const { return per[0] * dx * dx + per[1] * dx * dy + per[2] * dy * dy; }
    // As much of the light as comes through at a place (none of this: false, and out as it was), and lands there; whole: with
    // what lands beside it, which is what a finished picture's colour has of its own and of the others' light.
    bool dims(double x, double y, float out[3], bool whole = false) const {
        if (!glass) return false;
        const double t2 = slope2(x - axisX, y - axisY);
        glass->through(t2, out);
        if (whole && glass->spreads) {
            float open[3];
            glass->open(t2, open);
            for (int c = 0; c < 3; ++c) out[c] += open[c] * glass->aside[c];
        }
        return true;
    }
    // As much as would come through with nothing before the glass (LensView::open).
    void dimsOpen(double x, double y, float out[3]) const {
        if (glass) glass->open(slope2(x - axisX, y - axisY), out);
    }
};

}  // namespace rhea

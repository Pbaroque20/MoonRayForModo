// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Rhea's drag pictures from colours kept on the surfaces (rhea/DESIGN.md 30).
//
// The mesh gradient (mesh_warp.h, DESIGN.md 28) interpolates the last picture's colours in screen space: a turn to look
// behind the model shows what that picture never held (gaps, filled from around them), a surface seen edge on stretches
// its triangles into spikes, and its cost grows with the picture's edges (the user's dragon, 2026-11-22: "it struggles
// to drag because it's geometrically complex"). Here the colours live on the surfaces instead (the user: "it would be
// better if the interpolations are object-space, so that there aren't any gaps when the user tries to look behind the
// model").
//
// ObjectStore: every picture XPU2 finishes (each kept as the warp's source) adds its colours to cells on the surfaces it
// shows - a sparse hash of cubes in trace space, each a few of that picture's pixels wide, kept at four sizes, by the side
// they face (the six directions) - weighted by the pixel's samples. Pictures from other views add to it: the far side of
// the model is there once some picture has shown it. A pixel at a silhouette (two surfaces, or the environment, in it) adds
// nothing; the environment's pixels add to a map of directions.
//
// ObjectWarp: a view drawn from the store. The CPU lane's own scene (Embree) gives each ray its first hit, on the meshes
// as they are, whatever the last picture held; the hit's colour is the store's at that point, interpolated between its
// cells (trilinear), a coarser size where the finer has none. Rays go out on a grid, sparser the more the picture holds
// (a budget of rays), and between them the colours are interpolated (bilinear) where the four corners are one smooth
// surface; a cell they are not (a silhouette, a crease) takes a ray every pixel. What no picture has shown yet is filled
// from the grid around it (its doubt 1: XPU2's completion fade takes those regions first). A radial vignette (the fine
// grid in the middle alone, a coarse one outside) came first; with the cells along grazing surfaces the whole picture was
// clean and cheap enough (the user, 2026-11-22: "much cleaner, we can remove vignette").
//
// Streamed (the user: "the reconstructions should be streamed. the user should be able to see the radial topology
// updating in realtime"): a grid four times sparser first, blurred, over all of it, then the fine grid ring by ring from
// the centre out (rings of equal area, so of about equal time), each shown as it lands; the next move stops it where it is.
#pragma once
#include "view.h"
#include "virtual_surface.h"
#include "async_cpu.h"
#include "rhea_store_core.h"
#include "rhea_light_core.h"
#include "step_given.h"
#include "posterized.h"
#include "matter.h"
#include "by_angle.h"
#include "lamps_seen.h"
#include "rough_sky.h"
#include "wide_light.h"

// The vector look's posterized textures (Options::poster), compiled out: nothing of them runs, no bake, no lookups
// (the user, 2026-12-03: nothing posterized showed in the vector view; "comment out the posterized code ... so that
// there isn't any unwanted computation"). Build with RHEA_POSTER=1 to have them again.
#ifndef RHEA_POSTER
#define RHEA_POSTER 0
#endif
#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <deque>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <unordered_map>
#include <vector>

namespace rhea {

namespace async = xpu2::interactive::async;

// Where a drag's step spends its time, by the clock (XPU2_SESSION_STEP_LAPS=1): each part's since the one before it, told in
// one line by the session (rhea/DESIGN.md 61). Of one thread, the session's own.
struct StepLaps {
    using Clock = std::chrono::steady_clock;
    bool on = false;
    Clock::time_point at;
    std::string told;
    void begin() {
        if (on) told.clear(), at = Clock::now();
    }
    void operator()(const char* what) {
        if (!on) return;
        const auto now = Clock::now();
        char one[96];
        std::snprintf(one, sizeof one, "%s%s %.1f", told.empty() ? "" : ", ", what, std::chrono::duration<double, std::milli>(now - at).count());
        told += one, at = now;
    }
};
inline StepLaps& stepLaps() {
    static StepLaps laps;
    return laps;
}

// The weighted pull-push of a grid (Gortler and others, The Lumigraph, 1996): rgb and a weight (0 to 1) a texel. The
// weights' averages go up level by level (a parent's weight its children's, at most whole); coming back down, a texel short
// of a whole weight takes the rest from the coarser level's estimate, interpolated (bilinear): a smooth colour interpolation
// from the texels that hold their colour, where copying the coarser texel made blocks of its size (the user, 2026-11-22:
// the "splotchy backgrounds").
// pullPush taking depth into account (the user, 2026-11-22: "do the depth-aware fill"; the Bregman divergence of Rhea's
// research, its lifted inverse depth): z is each texel's lifted inverse depth (> 0, the surface there; 0 none). A texel
// short of colour takes it from the coarser level's texels about it weighed by how near their colour's depth is to its
// own (relative, exp(-(d / sigma)^2)): a tyre's colour no longer runs onto the floor beside it, nor a wall's onto the
// object before it. Where none near in depth holds colour, the plain weights (pullPush's), so nothing is left unfilled.
// Each coarser texel carries the depth of the colour it holds (its known texels', averaged by their weight) and the
// depth of its region's surface (every texel's with a depth, for one that held no colour and was filled).
// ids (DESIGN.md 38): each texel's object (0 none); a texel short of colour then takes it from texels of its own object
// first (each coarser texel carrying the object most of its colour's weight came from), others weighing a fiftieth.
inline void pullPushDepth(std::vector<float>& c, const std::vector<float>& z, unsigned w, unsigned h, double sigma,
                          const std::vector<std::uint32_t>* ids = nullptr) {
    struct Level {
        unsigned w, h;
        std::vector<float> m;      // rgb, weight
        std::vector<float> zc, zg;  // the colour's depth, the surface's depth (0: none)
        std::vector<std::uint32_t> ic, ig;  // the colour's object, the surface's (ids)
    };
    const bool objects = ids && ids->size() == size_t(w) * h;
    std::vector<Level> lv;
    lv.push_back({w, h, c, z, z, {}, {}});
    if (objects) {
        lv[0].ig = *ids;
        lv[0].ic.assign(ids->size(), 0u);
        for (size_t i = 0; i < ids->size(); ++i)
            if (c[i * 4 + 3] > 0) lv[0].ic[i] = (*ids)[i];
    }
    while (lv.back().w > 1 || lv.back().h > 1) {
        const Level& f = lv.back();
        Level q{std::max(1u, (f.w + 1) / 2), std::max(1u, (f.h + 1) / 2), {}, {}, {}, {}, {}};
        const size_t qn = size_t(q.w) * q.h;
        q.m.assign(qn * 4, 0.0f), q.zc.assign(qn, 0.0f), q.zg.assign(qn, 0.0f);
        std::vector<float> zcw(qn, 0.0f), zgn(qn, 0.0f), icw(objects ? qn : 0, 0.0f);
        if (objects) q.ic.assign(qn, 0u), q.ig.assign(qn, 0u);
        for (unsigned y = 0; y < f.h; ++y)
            for (unsigned x = 0; x < f.w; ++x) {
                const size_t fi = size_t(y) * f.w + x, qi = size_t(y / 2) * q.w + x / 2;
                if (f.zg[fi] > 0) q.zg[qi] += f.zg[fi], zgn[qi] += 1.0f;
                if (objects && !q.ig[qi]) q.ig[qi] = f.ig[fi];
                const float* s = &f.m[fi * 4];
                if (!(s[3] > 0)) continue;
                if (objects && f.ic[fi] && s[3] > icw[qi]) q.ic[qi] = f.ic[fi], icw[qi] = s[3];
                float* d = &q.m[qi * 4];
                for (int k = 0; k < 3; ++k) d[k] += s[k] * s[3];
                d[3] += s[3];
                if (f.zc[fi] > 0) q.zc[qi] += f.zc[fi] * s[3], zcw[qi] += s[3];
            }
        for (size_t i = 0; i < qn; ++i) {
            float* d = &q.m[i * 4];
            if (d[3] > 0)
                for (int k = 0; k < 3; ++k) d[k] /= d[3];
            d[3] = std::min(1.0f, d[3]);
            q.zc[i] = zcw[i] > 0 ? q.zc[i] / zcw[i] : 0.0f;
            q.zg[i] = zgn[i] > 0 ? q.zg[i] / zgn[i] : 0.0f;
        }
        lv.push_back(std::move(q));
    }
    if (lv.back().m[3] > 0) lv.back().m[3] = 1.0f;
    const double inv = sigma > 0 ? 1.0 / sigma : 0.0;
    auto near = [&](float a, float b) {
        if (!(a > 0) || !(b > 0) || !(inv > 0)) return 1.0;
        const double d = std::fabs(double(a) - b) / std::max(a, b) * inv;
        return std::exp(-d * d);
    };
    for (size_t k = lv.size() - 1; k-- > 0;) {
        Level& f = lv[k];
        const Level& q = lv[k + 1];
        for (unsigned y = 0; y < f.h; ++y)
            for (unsigned x = 0; x < f.w; ++x) {
                const size_t fi = size_t(y) * f.w + x;
                float* d = &f.m[fi * 4];
                if (d[3] >= 1.0f) continue;
                const double qx = std::clamp((x + 0.5) * 0.5 - 0.5, 0.0, double(q.w - 1)), qy = std::clamp((y + 0.5) * 0.5 - 0.5, 0.0, double(q.h - 1));
                const unsigned x0 = unsigned(qx), y0 = unsigned(qy), x1 = std::min(x0 + 1, q.w - 1), y1 = std::min(y0 + 1, q.h - 1);
                const double tx = qx - x0, ty = qy - y0;
                const double wt[4] = {(1 - tx) * (1 - ty), tx * (1 - ty), (1 - tx) * ty, tx * ty};
                const size_t at[4] = {size_t(y0) * q.w + x0, size_t(y0) * q.w + x1, size_t(y1) * q.w + x0, size_t(y1) * q.w + x1};
                const float own = f.zg[fi];
                const std::uint32_t ownObj = objects ? f.ig[fi] : 0u;
                double up[3] = {0, 0, 0}, sw = 0, plain[3] = {0, 0, 0}, pw = 0;
                for (int j = 0; j < 4; ++j) {
                    const float* s = &q.m[at[j] * 4];
                    const double a = wt[j] * s[3];
                    if (!(a > 0)) continue;
                    const double b = a * near(own, q.zc[at[j]]) * (ownObj && q.ic[at[j]] && q.ic[at[j]] != ownObj ? 0.02 : 1.0);
                    for (int ch = 0; ch < 3; ++ch) plain[ch] += a * s[ch], up[ch] += b * s[ch];
                    pw += a, sw += b;
                }
                if (!(pw > 0)) continue;
                // Near in depth where any is (a hundredth of the plain weight at least), else the plain fill.
                const bool deep = sw > 1e-2 * pw;
                const double own3 = std::max(0.0f, d[3]);
                for (int ch = 0; ch < 3; ++ch) d[ch] = float(own3 * d[ch] + (1.0 - own3) * (deep ? up[ch] / sw : plain[ch] / pw));
                d[3] = 1.0f;
                // Its colour is now its own surface's.
                if (!(f.zc[fi] > 0)) f.zc[fi] = own;
                if (objects && ownObj) f.ic[fi] = ownObj;
            }
    }
    c.swap(lv.front().m);
}

// The uniform cubic B-spline's four weights at t in [0, 1] (the nodes at -1, 0, 1, 2): smooth to the second derivative,
// a blur and an interpolation in one.
inline void cubicBSpline(double t, double wt[4]) {
    const double t2 = t * t, t3 = t2 * t, u = 1.0 - t;
    wt[0] = u * u * u / 6.0;
    wt[1] = (3.0 * t3 - 6.0 * t2 + 4.0) / 6.0;
    wt[2] = (-3.0 * t3 + 3.0 * t2 + 3.0 * t + 1.0) / 6.0;
    wt[3] = t3 / 6.0;
}

inline void pullPush(std::vector<float>& c, unsigned w, unsigned h) {
    struct Level {
        unsigned w, h;
        std::vector<float> m;
    };
    std::vector<Level> lv;
    lv.push_back({w, h, c});
    while (lv.back().w > 1 || lv.back().h > 1) {
        const Level& f = lv.back();
        Level q{std::max(1u, (f.w + 1) / 2), std::max(1u, (f.h + 1) / 2), {}};
        q.m.assign(size_t(q.w) * q.h * 4, 0.0f);
        for (unsigned y = 0; y < f.h; ++y)
            for (unsigned x = 0; x < f.w; ++x) {
                const float* s = &f.m[(size_t(y) * f.w + x) * 4];
                if (!(s[3] > 0)) continue;
                float* d = &q.m[(size_t(y / 2) * q.w + x / 2) * 4];
                for (int k = 0; k < 3; ++k) d[k] += s[k] * s[3];
                d[3] += s[3];
            }
        for (size_t i = 0; i < size_t(q.w) * q.h; ++i) {
            float* d = &q.m[i * 4];
            if (d[3] > 0)
                for (int k = 0; k < 3; ++k) d[k] /= d[3];
            d[3] = std::min(1.0f, d[3]);
        }
        lv.push_back(std::move(q));
    }
    // The coarsest: whatever it holds, whole (nothing coarser to take the rest from).
    if (lv.back().m[3] > 0) lv.back().m[3] = 1.0f;
    for (size_t k = lv.size() - 1; k-- > 0;) {
        Level& f = lv[k];
        const Level& q = lv[k + 1];
        for (unsigned y = 0; y < f.h; ++y)
            for (unsigned x = 0; x < f.w; ++x) {
                float* d = &f.m[(size_t(y) * f.w + x) * 4];
                if (d[3] >= 1.0f) continue;
                // The coarser level at this texel's centre, bilinear between the texels that hold anything.
                const double qx = std::clamp((x + 0.5) * 0.5 - 0.5, 0.0, double(q.w - 1)), qy = std::clamp((y + 0.5) * 0.5 - 0.5, 0.0, double(q.h - 1));
                const unsigned x0 = unsigned(qx), y0 = unsigned(qy), x1 = std::min(x0 + 1, q.w - 1), y1 = std::min(y0 + 1, q.h - 1);
                const double tx = qx - x0, ty = qy - y0;
                const double wt[4] = {(1 - tx) * (1 - ty), tx * (1 - ty), (1 - tx) * ty, tx * ty};
                const float* s[4] = {&q.m[(size_t(y0) * q.w + x0) * 4], &q.m[(size_t(y0) * q.w + x1) * 4], &q.m[(size_t(y1) * q.w + x0) * 4],
                                     &q.m[(size_t(y1) * q.w + x1) * 4]};
                double up[3] = {0, 0, 0}, sw = 0;
                for (int j = 0; j < 4; ++j) {
                    const double a = wt[j] * s[j][3];
                    if (!(a > 0)) continue;
                    for (int ch = 0; ch < 3; ++ch) up[ch] += a * s[j][ch];
                    sw += a;
                }
                if (!(sw > 0)) continue;
                const double own = std::max(0.0f, d[3]);
                for (int ch = 0; ch < 3; ++ch) d[ch] = float(own * d[ch] + (1.0 - own) * up[ch] / sw);
                d[3] = 1.0f;
            }
    }
    c.swap(lv[0].m);
}

class ObjectStore {
public:
    struct Options {
        double scale = 2;       // a finest cell's side, in pixels of the picture that adds to it (along its surface)
        int levels = 4;         // the sizes kept: the finest and three, each twice the one before
        double jump = 0.03;     // a neighbour whose depth differs by more (relative) is another surface
        double grazing = 8;     // a surface seen edge on: a pixel's length along it counted at most this many times its width
        // The light and the albedo apart (the user, 2026-11-22: "re-use those buffers, like z-depth and albedo, with a
        // composite to get cleaner first phases"): each cell holds the picture's colour, albedo and emission, cells half as
        // wide its albedo alone; a hit's colour is the fine albedo times the cell's light (its colour less emission over
        // its albedo), its emission added back. Off: the colour as it was.
        bool albedo = false;
        // A surface partly present (its presence under 1: the user's machine scene's GroundPlane, a texture fading it)
        // learned too, where its pixel has the same surface all round it (a silhouette's partial pixel has the
        // environment or another depth on a side). Its colour is what the picture shows there, what is behind it in it.
        // Without it the floor was never learned: every view filled it from around it, flat, in patches, and its light
        // came onto the machine's dark edges as white dots (2026-12-16). XPU2_SESSION_RHEA_LEARN_PARTIAL.
        bool learnPartial = false;
        size_t maxCells = size_t(1) << 22;  // past this the store starts again from the next picture
        unsigned threads = 8;
        // Cells of one object each (DESIGN.md 38; XPU2_SESSION_RHEA_STORE_OBJECTS): a pixel's object from its first hit, so
        // that a tyre's colour and the floor's under it never share a cell. Needs Outputs::extra.
        bool byObject = false;
        // The sparse radiance cache (DESIGN.md 43; XPU2_SESSION_RHEA_SPARSE): each cell keeps, beside its means, how its
        // light changes across it (a least-squares slope from its pixels' places: Hermite, first-order records), and a
        // lookup reads a cell as its mean plus that slope times the way to the point, so a few cells interpolate as a
        // gradient; and a pixel is added from the coarsest size down, a finer cell made for it only where the coarser one
        // (of sparseMinWeight at least) does not foresee its light within sparseTolerance (relative): fine cells where the
        // light changes (shadows' edges, highlights), coarse ones where it is smooth. Cells there already keep learning.
        bool sparse = false;
        double smoothSamples = 0;  // the cache smoothed by what it has learned (means); 0: off
        // The light alone (DESIGN.md 50; XPU2_SESSION_RHEA_LIGHT): a cell keeps the light its surface gets, a pixel's diffuse
        // light over its own diffuse colour (Outputs::pixels), and nothing of its colour, its texture or what it reflects:
        // those a view reads from the material (Matter). Every size is kept (lightLevels of them), and what a lookup reads
        // is each cell smoothed by what is known of its noise (publish): where a finer cell says no more than its noise
        // would, the coarser cells' light about it, else its own.
        bool lightOnly = false;
        int lightLevels = 5;
        double lightNoise = 2.0;  // how many times its noise a cell's difference must be to count whole (0: no smoothing)
        double sparseTolerance = 0.08, sparseMinWeight = 2.0;
    };
    // What a learning picture's pixel adds besides its outputs (Realtime::learn, from its own first hit): its object, and
    // the light reflected toward it along the mirror direction (where known: the store's colour where the reflected ray
    // met a surface, the environment's where it left the scene).
    struct PixelExtra {
        float reflected[3] = {0, 0, 0};
        std::uint32_t obj = 0;
        bool reflectedKnown = false;
    };
    // What a pixel teaches of the light alone (Options::lightOnly): its light, how much it counts (0: nothing), its variance
    // (its luminance's). seen: a surface that is not taken apart (hair, skin under its surface): its colour as it was seen,
    // in cells of its own (SeenAs).
    struct PixelLight {
        float light[3] = {0, 0, 0};
        float weight = 0, variance = 0;
        std::uint32_t seen = 0;
    };
    static constexpr float LensLeast = 0.01f;  // a pixel a lens lets less than this through to teaches nothing
    static constexpr std::uint32_t SeenAs = 0x80000000u;  // an object's cells of its colour as seen (PixelLight::seen)
    // A picture's outputs for the composite: its AOV values, a pixel's count of them, and where the first hit's albedo,
    // the light emitted at it and the light reflected diffusely there are among them (-1: none).
    struct Outputs {
        const std::vector<float>* aov = nullptr;
        size_t stride = 0;
        int albedo = -1, emission = -1, diffuse = -1;
        const std::vector<PixelExtra>* extra = nullptr;  // a pixel each, or none
        // Into cells this many sizes coarser than its pixels' (a picture of a sample or two a pixel: rheaLearnAhead's;
        // its noise averaged over more of them).
        int coarser = 0;
        // The light alone (Options::lightOnly): each pixel's (Realtime::lightOf).
        const std::vector<PixelLight>* pixels = nullptr;
        // Each pixel's weight scaled by this (a pixel each; none: 1): the sample filter's (DESIGN.md 40), less for noisier pixels.
        const std::vector<float>* scale = nullptr;
        // Asked while the pixels go in, every few rows: true (the user's next command waits) leaves the rest for finish.
        const std::function<bool()>* stop = nullptr;
    };
    // A lookup's parts (lookup's parts): the diffuse light, the emission, and where the cells hold it, the specular light
    // and the light reflected toward the camera that saw it, with the share of the cells' weight that had it.
    struct Parts {
        float colour[3] = {0, 0, 0}, diffuse[3] = {0, 0, 0}, emission[3] = {0, 0, 0}, specular[3] = {0, 0, 0}, reflected[3] = {0, 0, 0};
        float share = 0;  // of the weight with a known reflection (and a diffuse output)
        float albedo[3] = {0, 0, 0};  // the cells' albedo (the smoothing's demodulation)
    };
    Options op;
    double addSeconds = 0;
    double publishSeconds = 0;  // of it: the light cells made as lookups read them (publish)
    size_t added = 0;  // pixels the last picture added

    void clear() {
        light.clear(), fine.clear(), shown.clear(), noise.clear(), facings.clear(), coming.clear(), toShow = false;
        sky.assign(SkyW * SkyH * 4, 0.0f), skyFilled.clear();
        generation = freshGeneration();
    }
    bool empty() const { return light.used == 0 && skyFilled.empty(); }
    // Whether a picture drawn before those cells are let go would show an old look: the store holds colours, not the light
    // alone, or one of these objects' colour as seen (SeenAs: skin, wax).
    bool showsColourOf(const std::vector<std::uint8_t>& gone) const {
        if (!op.lightOnly) return true;
        for (size_t k = 0; k < gone.size(); ++k)
            if (gone[k] && facings.count(std::uint32_t(k) | SeenAs)) return true;
        return false;
    }
    // After an edit of materials alone (Realtime::materialsEdited): the cells of the objects that wear them let go (gone: a
    // flag each, by the object's number plus one), and the others' weight held to `most` a cell, so that light the edit
    // changed on them, what it bounces there, gives way to the next pictures' soon. The light alone (op.lightOnly) has
    // nothing of an object's own material in it: only its cells of its colour as seen go (SeenAs). moved: these things stand elsewhere now, and
    // all of their cells go, the light where they were with them.
    // On every thread, and every cell stays where it lies but those next to one that goes: laid out anew and published again, as it was, 724,000
    // cells took 0.7 s of the first picture after a thing was let go of. The cells as lookups read them (shown) lie slot for slot as the light's:
    // a mean is the same for less of each of its sums, so that they are held to less with them.
    void forget(const std::vector<std::uint8_t>& gone, double most, bool moved = false) {
        auto goes = [&](std::uint32_t obj) {
            const std::uint32_t k = obj & ~SeenAs;
            return k < gone.size() && gone[k] && (moved || !op.lightOnly || (obj & SeenAs));
        };
        const bool beside = op.lightOnly && !light.slots.empty() && !light.regrown && shown.slots.size() == light.slots.size() &&
                            shown.grads.size() == light.slots.size() && noise.size() == light.slots.size();
        for (Table* t : {&light, &fine}) {
            if (t->slots.empty()) continue;
            Table* const as = beside && t == &light ? &shown : nullptr;
            constexpr size_t Part = Table::PageSlots * 4;  // (a page's mark is one thread's own)
            const size_t size = t->slots.size(), pages = size / Table::PageSlots + 1;
            for (Table* o : {t, as})
                if (o && o->dirty.size() < pages) o->dirty.resize(pages, 0);
            std::vector<std::vector<std::uint32_t>> those((size + Part - 1) / Part);
            parallel(std::max(1u, op.threads), those.size(), [&](size_t part) {
                for (size_t i = part * Part; i < std::min(size, (part + 1) * Part); ++i) {
                    Table::Entry& e = t->slots[i];
                    if (!e.full) continue;
                    if (goes(e.obj)) {
                        those[part].push_back(std::uint32_t(i));
                        continue;
                    }
                    const double w = e.v[VW];
                    if (!(w > most) || !(most > 0)) continue;
                    const float by = float(most / w);
                    // The variance beside the light alone is its weight's square's (publish): scaled as such.
                    for (int q = 0; q < NB; ++q) e.v[q] *= op.lightOnly && q == 3 ? by * by : by;
                    if (t->extras.size() == size)
                        for (float& v : t->extras[i].v) v *= by;
                    if (t->grads.size() == size)
                        for (float& v : t->grads[i].s) v *= by;
                    t->touch(i);
                    if (!as) continue;
                    for (float& v : as->slots[i].v) v *= by;
                    for (float& v : as->grads[i].s) v *= by;
                    as->touch(i);
                }
            });
            takeOut(*t, as, those, goes);
        }
        for (auto it = facings.begin(); it != facings.end();) it = goes(it->first) ? facings.erase(it) : std::next(it);
        for (Coming& c : coming)
            for (auto& row : c.rows) row.erase(std::remove_if(row.begin(), row.end(), [&](const Add& e) { return goes(e.obj); }), row.end());
        generation = freshGeneration();
        if (beside) return sumFacings();
        shown.clear(), noise.clear();
        if (op.lightOnly) publish();
    }
    // Cells taken out of a table (those: their slots, in parts) as a search needs it, which goes on from a cell's own place to the first empty one: the run of
    // full slots about each is emptied, and what stays of it laid in again. as: the table that lies slot for slot as that (and noise).
    template <class T, class Goes>
    void takeOut(T& t, T* as, const std::vector<std::vector<std::uint32_t>>& those, const Goes& goes) {
        struct Held {
            Table::Entry cell, shown;
            Table::Extra more;
            Table::Grad slope, shownSlope;
            Noise noise;
            std::uint8_t changed = 0;
        };
        const size_t size = t.slots.size(), mask = size - 1;
        const bool extras = t.extras.size() == size, grads = t.grads.size() == size, changed = t.changed.size() == size;
        std::vector<Held> run;
        for (const std::vector<std::uint32_t>& part : those)
            for (const std::uint32_t i : part) {
                if (!t.slots[i].full || !goes(t.slots[i].obj)) continue;  // (its run has been laid anew)
                size_t from = i, to = i;
                while (t.slots[(from - 1) & mask].full) from = (from - 1) & mask;
                while (t.slots[(to + 1) & mask].full) to = (to + 1) & mask;
                run.clear();
                for (size_t k = from;; k = (k + 1) & mask) {
                    if (goes(t.slots[k].obj)) --t.used;
                    else {
                        Held h;
                        h.cell = t.slots[k];
                        if (extras) h.more = t.extras[k];
                        if (grads) h.slope = t.grads[k];
                        if (changed) h.changed = t.changed[k];
                        if (as) h.shown = as->slots[k], h.shownSlope = as->grads[k], h.noise = noise[k];
                        run.push_back(h);
                    }
                    t.slots[k] = Table::Entry{}, t.touch(k);
                    if (as) as->slots[k] = Table::Entry{}, as->touch(k);
                    if (k == to) break;
                }
                for (const Held& h : run) {
                    const Table::Entry& e = h.cell;
                    size_t k = Table::hashOf(e.x, e.y, e.z, e.level, e.bin, e.obj) & mask;
                    while (t.slots[k].full) k = (k + 1) & mask;
                    t.slots[k] = e;
                    if (extras) t.extras[k] = h.more;
                    if (grads) t.grads[k] = h.slope;
                    if (changed) t.changed[k] = h.changed;
                    if (as) as->slots[k] = h.shown, as->grads[k] = h.shownSlope, noise[k] = h.noise;
                }
            }
        if (as) as->used = t.used;
    }
    // Something added to the scene or taken from it: each object's cells under the number it has now, by its number before plus one: its number
    // now plus one, or 0 for one that is gone, or is another there, whose cells go. shaded: the objects (as now is) whose material is another,
    // whose colour as it was seen goes (SeenAs).
    void renumber(const std::vector<std::uint32_t>& now, const std::vector<std::uint8_t>& shaded) {
        if (!op.byObject) return;
        const auto number = [&](std::uint32_t obj) -> std::uint32_t {
            const std::uint32_t k = obj & ~SeenAs, seen = obj & SeenAs;
            return k < now.size() && now[k] && !(seen && k < shaded.size() && shaded[k]) ? now[k] | seen : 0u;
        };
        for (Table* t : {&light, &fine}) {
            if (t->slots.empty()) continue;
            for (Table::Entry& e : t->slots) {
                if (!e.full) continue;
                const std::uint32_t to = number(e.obj);
                if (to) e.obj = to;
                else e.full = 0, --t->used;
            }
            t->grow(t->slots.size());  // every cell where a search finds it again
        }
        std::unordered_map<std::uint32_t, Facing> kept;
        for (auto& [obj, one] : facings)
            if (const std::uint32_t to = number(obj)) kept.emplace(to, std::move(one));
        facings.swap(kept);
        for (Coming& c : coming)
            for (auto& row : c.rows) {
                for (Add& e : row) e.obj = number(e.obj);
                row.erase(std::remove_if(row.begin(), row.end(), [](const Add& e) { return !e.obj; }), row.end());
            }
        shown.clear(), noise.clear();
        generation = freshGeneration();
        if (op.lightOnly) publish();
    }
    size_t cells() const { return light.used + fine.used; }
    // A place's own number, all 64 bits of it mixed (guessAt).
    static std::uint64_t placeKey(long long x, long long y, long long z, int level, int bin, std::uint32_t obj) {
        std::uint64_t k = 0x9e3779b97f4a7c15ull;
        for (std::uint64_t v : {std::uint64_t(x), std::uint64_t(y), std::uint64_t(z), std::uint64_t(level) << 32 | std::uint32_t(bin), std::uint64_t(obj)}) {
            k ^= v, k *= 0xbf58476d1ce4e5b9ull, k ^= k >> 29, k *= 0x94d049bb133111ebull, k ^= k >> 32;
        }
        return k;
    }
    // What the store holds in memory, in bytes (its tables' slots and the environment's).
    size_t bytes() const {
        return (light.slots.size() + fine.slots.size()) * sizeof(Table::Entry) + light.extras.size() * sizeof(Table::Extra) + light.grads.size() * sizeof(Table::Grad) +
               shown.slots.size() * sizeof(Table::Entry) + shown.grads.size() * sizeof(Table::Grad) + noise.size() * sizeof(Noise) +
               (sky.size() + skyFilled.size()) * sizeof(float);
    }
    // A store taken in from elsewhere (rhea_cache.h: kept between realtime's runs, or read from a file): the lookups'
    // memo, keyed by the store's place and generation, must not take it for the one that stood there before.
    void renewed() { generation = freshGeneration(); }

    // The store written out and read back (rhea_cache.h, the radiance cache on disk): its options that shape the cells
    // (a store made under others is not read), each table's cells, and the environment. False where it cannot be.
    // 2: cells with their object (DESIGN.md 38). 3: each table's cells with the records beside them that it keeps: the
    // view-dependent light (diffuse, specular, reflected: DESIGN.md 35; form 2 left them out, so a store read back had no
    // specular parts) and the sparse cache's slopes (DESIGN.md 43). Form 2 is still read.
    static constexpr std::uint32_t FileForm = 3;
    bool save(std::FILE* f) const {
        auto put = [&](const void* p, size_t n) { return n == 0 || std::fwrite(p, 1, n, f) == n; };
        const std::uint32_t form = FileForm, entry = sizeof(Table::Entry);
        const double shape[3] = {op.scale, op.grazing, op.jump};
        const std::int32_t levels = op.levels, albedo = shapeFlags();
        bool ok = put("RHEASTOR", 8) && put(&form, 4) && put(&entry, 4) && put(shape, sizeof shape) && put(&levels, 4) && put(&albedo, 4);
        for (const Table* t : {&light, &fine}) {
            const std::uint64_t used = t->used;
            const bool more = t->extras.size() == t->slots.size() && !t->extras.empty(), slopes = t->grads.size() == t->slots.size() && !t->grads.empty();
            const std::uint32_t beside = (more ? 1u : 0u) | (slopes ? 2u : 0u), extra = sizeof(Table::Extra), grad = sizeof(Table::Grad);
            ok = ok && put(&used, 8) && put(&beside, 4) && put(&extra, 4) && put(&grad, 4);
            for (size_t i = 0; i < t->slots.size(); ++i) {
                const Table::Entry& e = t->slots[i];
                if (!e.full) continue;
                ok = ok && put(&e, sizeof e);
                if (more) ok = ok && put(&t->extras[i], sizeof(Table::Extra));
                if (slopes) ok = ok && put(&t->grads[i], sizeof(Table::Grad));
            }
        }
        for (const std::vector<float>* v : {&sky, &skyFilled}) {
            const std::uint64_t n = v->size();
            ok = ok && put(&n, 8) && put(v->data(), v->size() * sizeof(float));
        }
        // The light alone (Options::lightOnly, in shapeFlags): each object's light over the way it faces.
        if (op.lightOnly) {
            const std::uint64_t n = facings.size(), one = sizeof(Facing);
            ok = ok && put(&n, 8) && put(&one, 8);
            for (const auto& [obj, f] : facings) ok = ok && put(&obj, 4) && put(&f, sizeof f);
        }
        return ok;
    }
    bool load(std::FILE* f) {
        auto get = [&](void* p, size_t n) { return n == 0 || std::fread(p, 1, n, f) == n; };
        char magic[8];
        std::uint32_t form = 0, entry = 0;
        double shape[3];
        std::int32_t levels = 0, albedo = 0;
        if (!get(magic, 8) || std::memcmp(magic, "RHEASTOR", 8) != 0 || !get(&form, 4) || (form != FileForm && form != 2) || !get(&entry, 4) ||
            entry != sizeof(Table::Entry) || !get(shape, sizeof shape) || !get(&levels, 4) || !get(&albedo, 4))
            return false;
        if (shape[0] != op.scale || shape[1] != op.grazing || shape[2] != op.jump || levels != op.levels || albedo != shapeFlags()) return false;
        Table tables[2];
        for (Table& t : tables) {
            std::uint64_t used = 0;
            std::uint32_t beside = 0, extra = sizeof(Table::Extra), grad = sizeof(Table::Grad);
            if (!get(&used, 8) || used > op.maxCells * 4) return false;
            if (form >= 3 && (!get(&beside, 4) || !get(&extra, 4) || !get(&grad, 4) || extra != sizeof(Table::Extra) || grad != sizeof(Table::Grad)))
                return false;
            size_t size = size_t(1) << 16;
            while ((used + 1) * 2 > size) size *= 2;
            t.slots.assign(used ? size : 0, Table::Entry{});
            if (used && (beside & 1u)) t.extras.assign(t.slots.size(), Table::Extra{});
            if (used && (beside & 2u)) t.grads.assign(t.slots.size(), Table::Grad{});
            const size_t mask = t.slots.size() - 1;
            for (std::uint64_t k = 0; k < used; ++k) {
                Table::Entry e;
                Table::Extra x;
                Table::Grad g;
                if (!get(&e, sizeof e) || !e.full) return false;
                if ((beside & 1u) && !get(&x, sizeof x)) return false;
                if ((beside & 2u) && !get(&g, sizeof g)) return false;
                size_t i = Table::hashOf(e.x, e.y, e.z, e.level, e.bin, e.obj) & mask;
                while (t.slots[i].full) i = (i + 1) & mask;
                t.slots[i] = e;
                if (beside & 1u) t.extras[i] = x;
                if (beside & 2u) t.grads[i] = g;
            }
            t.used = size_t(used);
        }
        std::vector<float> held[2];
        for (std::vector<float>& v : held) {
            std::uint64_t n = 0;
            if (!get(&n, 8) || (n != 0 && n != SkyW * SkyH * 4)) return false;
            v.resize(size_t(n));
            if (!get(v.data(), v.size() * sizeof(float))) return false;
        }
        std::unordered_map<std::uint32_t, Facing> faces;
        if (op.lightOnly) {
            std::uint64_t n = 0, one = 0;
            if (!get(&n, 8) || !get(&one, 8) || one != sizeof(Facing) || n > (1u << 24)) return false;
            for (std::uint64_t k = 0; k < n; ++k) {
                std::uint32_t obj = 0;
                Facing f;
                if (!get(&obj, 4) || !get(&f, sizeof f)) return false;
                faces[obj] = f;
            }
        }
        facings = std::move(faces);
        light = std::move(tables[0]), fine = std::move(tables[1]);
        light.regrown = fine.regrown = true;
        sky = std::move(held[0]), skyFilled = std::move(held[1]);
        renewed();
        if (op.lightOnly) {
            shown.clear(), noise.clear();
            publish();
        }
        return true;
    }
    // What the cells hold, for a store kept on disk: one made another way is not read.
    std::int32_t shapeFlags() const { return (op.albedo ? 1 : 0) | (op.byObject ? 2 : 0) | (op.lightOnly ? 12 : 0); }

    // A picture's pixel size at depth 1 (perspective and directional: a pixel's footprint is this times its depth;
    // orthographic: this, at every depth).
    static double pixelAngle(const View& v) {
        surface::V3 a, b;
        const double cx = 0.5 * v.width, cy = 0.5 * v.height;
        if (!v.pointAt(cx, cy, 1.0, a) || !v.pointAt(cx + 1.0, cy, 1.0, b)) return 0;
        return std::sqrt(double(b.x - a.x) * (b.x - a.x) + double(b.y - a.y) * (b.y - a.y) + double(b.z - a.z) * (b.z - a.z));
    }
    static double footprint(const View& v, double angle, double depth) { return v.kind == View::Orthographic ? angle : angle * depth; }
    // How much longer a pixel is along a surface than across it: one over the cosine between the surface's normal and
    // the ray, at most `most` (a surface seen edge on, the sea toward the horizon).
    static double stretch(const D3& n, const D3& d, double most) {
        const double nl = std::sqrt(n.x * n.x + n.y * n.y + n.z * n.z), dl = std::sqrt(d.x * d.x + d.y * d.y + d.z * d.z);
        if (!(nl > 0) || !(dl > 0)) return 1.0;
        const double c = std::fabs(n.x * d.x + n.y * d.y + n.z * d.z) / (nl * dl);
        return 1.0 / std::max(c, 1.0 / std::max(1.0, most));
    }

    // A picture's colours onto the surfaces it shows: depth its nearest first-hit depth (0 none), depthFar its farthest
    // (empty: none); outs its albedo and emission, for the composite.
    // A cell's colour at d (its place in the cell, cell units from its middle; op.sparse): rhea_store_core.h's, the card's.
    static void cellColour(const xpu2::interactive::rheastore::Entry& e, const float* gs, const double d[3], double out[3]) {
        xpu2::interactive::rheastore::cellColour(e, gs, d, out);
    }
    // A pixel's place in a cell of a size (cell units from its middle; the cell floor(p / size)).
    static void inCell(const surface::V3& p, int level, double d[3]) {
        const double size = std::ldexp(1.0, level);
        const double q[3] = {p.x / size, p.y / size, p.z / size};
        for (int i = 0; i < 3; ++i) d[i] = q[i] - (std::floor(q[i]) + 0.5);
    }
    void add(const View& view, unsigned w, unsigned h, const std::vector<float>& rgba, const std::vector<std::uint32_t>& counts,
             const std::vector<float>& depth, const std::vector<float>& depthFar, const Outputs* outputs = nullptr) {
        const Outputs outs = outputs ? *outputs : Outputs{};
        const auto began = std::chrono::steady_clock::now();
        const size_t n = size_t(w) * h;
        added = 0;
        generation = freshGeneration();  // the cells about to change: the lookups' memo (means) starts again
        if (rgba.size() != n * 4 || depth.size() != n || counts.size() != n) return;
        if (cells() > op.maxCells) clear();
        if (sky.empty()) sky.assign(SkyW * SkyH * 4, 0.0f);
        const double angle = pixelAngle(view);
        if (!(angle > 0)) return;
        const bool parts = outs.aov && outs.stride && outs.aov->size() == n * outs.stride && outs.albedo >= 0 &&
                           size_t(outs.albedo) + 3 <= outs.stride && (outs.emission < 0 || size_t(outs.emission) + 3 <= outs.stride);
        const bool diffuse = parts && outs.diffuse >= 0 && size_t(outs.diffuse) + 3 <= outs.stride;
        const std::vector<PixelExtra>* extra = outs.extra && outs.extra->size() == n ? outs.extra : nullptr;
        const std::vector<PixelLight>* pixels = op.lightOnly && outs.pixels && outs.pixels->size() == n ? outs.pixels : nullptr;
        // Every pixel at a large picture would cost more than it adds: a stride keeps it under a third of a million.
        const unsigned stride = unsigned(std::max(1.0, std::floor(std::sqrt(double(n) / 330000.0))));
        const unsigned rows = (h + stride - 1) / stride;
        coming.emplace_back();
        coming.back().diffuse = diffuse, coming.back().parts = parts;
        std::vector<std::vector<Add>>& perRow = coming.back().rows;
        perRow.resize(rows);
        std::vector<std::vector<std::array<float, 6>>> skyRow(rows);
        auto at = [&](unsigned x, unsigned y, surface::V3& p) { return depth[size_t(y) * w + x] > 0 && view.pointAt(x + 0.5, y + 0.5, depth[size_t(y) * w + x], p); };
        parallel(std::max(1u, op.threads), rows, [&](size_t r) {
            const unsigned y = unsigned(r) * stride;
            for (unsigned x = 0; x < w; x += stride) {
                const size_t i = size_t(y) * w + x;
                if (!counts[i]) continue;
                const float d = depth[i];
                float c[4] = {rgba[i * 4], rgba[i * 4 + 1], rgba[i * 4 + 2], rgba[i * 4 + 3]}, much[3] = {1, 1, 1};
                if (!(std::isfinite(c[0]) && std::isfinite(c[1]) && std::isfinite(c[2]))) continue;
                // (Through a lens: the light there is before it. Next to none in a corner tells nothing.)
                if (view.dims(x + 0.5, y + 0.5, much, true)) {
                    if (!(std::min({much[0], much[1], much[2]}) > LensLeast)) continue;
                    for (int k = 0; k < 3; ++k) c[k] /= much[k];
                }
                const float weight = float(std::min<std::uint32_t>(counts[i], 64u)) / 64.0f;
                surface::Ray ray;
                if (!view.ray(x + 0.5, y + 0.5, ray)) continue;
                if (!(d > 0)) {
                    // The environment: by direction (alpha little: no surface's coverage in it).
                    if (c[3] > 0.02f && c[3] < 0.98f) continue;
                    skyRow[r].push_back({ray.direction.x, ray.direction.y, ray.direction.z, c[0], c[1], c[2]});
                    continue;
                }
                if (op.lightOnly && !(pixels && (*pixels)[i].weight > 0)) continue;  // nothing of the light alone in it
                // A silhouette's pixel (the environment in it, or two depths a jump apart) adds nothing; a partly present
                // surface's (op.learnPartial), only with its surface all round it (below).
                const bool partial = c[3] < 0.98f;
                if (partial && (!op.learnPartial || c[3] < 0.05f)) continue;
                if (depthFar.size() == n && depthFar[i] > 0 && (depthFar[i] - d) > op.jump * d) continue;
                surface::V3 p, px0, px1, py0, py1;
                if (!view.pointAt(x + 0.5, y + 0.5, d, p)) continue;
                // The surface's side, from its neighbours on the same surface (one-sided at its edges).
                auto near = [&](int dx, int dy, surface::V3& q) {
                    const int xx = int(x) + dx, yy = int(y) + dy;
                    if (xx < 0 || yy < 0 || xx >= int(w) || yy >= int(h)) return false;
                    const float dd = depth[size_t(yy) * w + size_t(xx)];
                    return dd > 0 && std::fabs(dd - d) <= op.jump * d && at(unsigned(xx), unsigned(yy), q);
                };
                const bool l = near(-1, 0, px0), rr = near(1, 0, px1), u = near(0, -1, py0), dn = near(0, 1, py1);
                if (!(l || rr) || !(u || dn)) continue;
                if (partial && !(l && rr && u && dn)) continue;
                const surface::V3 a0 = l ? px0 : p, a1 = rr ? px1 : p, b0 = u ? py0 : p, b1 = dn ? py1 : p;
                const D3 ex{double(a1.x) - a0.x, double(a1.y) - a0.y, double(a1.z) - a0.z}, ey{double(b1.x) - b0.x, double(b1.y) - b0.y, double(b1.z) - b0.z};
                D3 nn{ex.y * ey.z - ex.z * ey.y, ex.z * ey.x - ex.x * ey.z, ex.x * ey.y - ex.y * ey.x};
                nn = view.toward(nn, p);
                if (!(nn.x != 0 || nn.y != 0 || nn.z != 0)) continue;
                Add e;
                e.p = p;
                const double along = stretch(nn, D3{ray.direction.x, ray.direction.y, ray.direction.z}, op.grazing);
                e.level = levelOf(footprint(view, angle, d) * along * op.scale * stride) + std::max(0, outs.coarser);
                binsOf(nn, e.bins);
                for (int k = 0; k < NV; ++k) e.v[k] = 0;
                for (int k = 0; k < 3; ++k) e.v[k] = c[k];
                e.obj = op.byObject && extra ? (*extra)[i].obj : 0u;
                if (op.lightOnly) {
                    // Its light alone, and its variance (as a part of the sum's: times its weight once more in the cell).
                    e.n[0] = float(nn.x), e.n[1] = float(nn.y), e.n[2] = float(nn.z);
                    const PixelLight& q = (*pixels)[i];
                    for (int k = 0; k < 3; ++k) e.v[k] = q.light[k];
                    e.v[3] = q.variance * q.weight;
                    e.weight = q.weight, e.obj |= q.seen;
                    perRow[r].push_back(e);
                    continue;
                }
                if (parts) {
                    const float* o = &(*outs.aov)[i * outs.stride];
                    for (int k = 0; k < 3; ++k) {
                        e.v[3 + k] = std::isfinite(o[outs.albedo + k]) ? std::max(0.0f, o[outs.albedo + k]) : 0.0f;
                        e.v[6 + k] = outs.emission >= 0 && std::isfinite(o[outs.emission + k]) ? std::max(0.0f, o[outs.emission + k] / much[k]) : 0.0f;
                    }
                    if (diffuse) {
                        for (int k = 0; k < 3; ++k) e.v[VD + k] = std::isfinite(o[outs.diffuse + k]) ? std::max(0.0f, o[outs.diffuse + k] / much[k]) : 0.0f;
                        // The specular light (all the pixel's light but its emission and its diffuse light) beside the light
                        // reflected toward the camera along the mirror direction: their ratio is the surface's specular
                        // reflectance as that view saw it (Realtime::learn; lookup's parts).
                        if (extra && (*extra)[i].reflectedKnown) {
                            for (int k = 0; k < 3; ++k) {
                                e.v[VS + k] = std::max(0.0f, c[k] - e.v[VD + k] - e.v[6 + k]);
                                e.v[VR + k] = std::max(0.0f, (*extra)[i].reflected[k]);
                            }
                            e.v[VWS] = 1.0f;
                        }
                    }
                }
                e.weight = outs.scale && outs.scale->size() == n ? weight * (*outs.scale)[i] : weight;
                perRow[r].push_back(e);
            }
        });
        bool skyAdded = false;
        for (auto& row : skyRow)
            for (const auto& s : row) {
                const int k = skyCell(D3{s[0], s[1], s[2]});
                if (k < 0) continue;
                float* m = &sky[size_t(k) * 4];
                m[0] += s[3], m[1] += s[4], m[2] += s[5], m[3] += 1.0f;
                skyAdded = true;
            }
        if (skyAdded) fillSky();
        finish(outs.stop);
        addSeconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
    }
    // The pixels still to go in (add's, where its stop said so), in the order they came. Going in, one thread's work, was
    // most of a learning pass (0.1 s on the user's Hyundai), and a move that came meanwhile waited for the end of it.
    // False: stopped again, some still to go.
    bool finish(const std::function<bool()>* stop = nullptr) {
        if (coming.empty() && !toShow) return true;
        generation = freshGeneration();
        // (Never more than two pictures' of them kept: 40 MB each at the most.)
        while (!coming.empty()) {
            if (!goIn(coming.front(), coming.size() > 2 ? nullptr : stop)) return false;
            coming.pop_front();
        }
        if (op.lightOnly) {
            toShow = !publish(stop);
            generation = freshGeneration();
        }
        return !toShow;
    }

private:
    // A pixel on its way into the cells.
    struct Add {
        surface::V3 p;
        int level;
        std::uint8_t bins[2];
        std::uint32_t obj;
        float v[xpu2::interactive::rheastore::NV], weight;  // as a cell's sums (Table::Entry::v), v[VW] unused
        float n[3];           // its surface's normal, facing the camera (op.lightOnly)
    };
    struct Coming {
        std::vector<std::vector<Add>> rows;
        size_t at = 0;  // the next row
        bool diffuse = false, parts = false;
    };
    std::deque<Coming> coming;
    bool goIn(Coming& c, const std::function<bool()>* stop) {
        const bool diffuse = c.diffuse, parts = c.parts;
        Facing* facing = nullptr;
        std::uint32_t facingOf = ~0u;
        for (; c.at < c.rows.size(); ++c.at) {
            if (stop && *stop && c.at % 8 == 0 && (*stop)()) return false;
            const std::vector<Add>& row = c.rows[c.at];
            for (const Add& e : row) {
                if (op.lightOnly) {
                    if (e.obj != facingOf) facing = &facings[e.obj], facingOf = e.obj;
                    facing->add(e.n, e.v, e.weight);
                }
                for (int b = 0; b < 2; ++b) {
                    if (e.bins[b] == NoBin) continue;
                    auto into = [&](Table::Entry& t, size_t idx, int level) {
                        for (int q = 0; q < NB; ++q) t.v[q] += e.v[q] * e.weight;
                        t.v[VW] += e.weight;
                        // The view-dependent sums beside it, where this store learns them (a diffuse output).
                        if (diffuse && !op.lightOnly) {
                            Table::Extra& x = light.more(idx);
                            for (int q = NB; q < NV; ++q) x.v[q - NB] += e.v[q] * e.weight;
                        }
                        if (op.sparse || op.lightOnly) {
                            // Its slope's sums (cellColour).
                            Table::Grad& g = light.slope(idx);
                            double d[3];
                            inCell(e.p, level, d);
                            const float wgt = e.weight;
                            for (int i = 0; i < 3; ++i) g.s[i] += float(wgt * d[i]);
                            g.s[3] += float(wgt * d[0] * d[0]), g.s[4] += float(wgt * d[1] * d[1]), g.s[5] += float(wgt * d[2] * d[2]);
                            g.s[6] += float(wgt * d[0] * d[1]), g.s[7] += float(wgt * d[0] * d[2]), g.s[8] += float(wgt * d[1] * d[2]);
                            for (int c = 0; c < 3; ++c)
                                for (int i = 0; i < 3; ++i) g.s[9 + c * 3 + i] += float(wgt * d[i] * e.v[c]);
                        }
                    };
                    if (op.lightOnly) {
                        for (int k = 0; k < op.lightLevels; ++k) {
                            Table::Entry& t = light.slot(e.p, e.level + k, e.bins[b], e.obj);
                            into(t, light.last, e.level + k);
                            light.changed[light.last] = 1;
                        }
                    } else if (!op.sparse) {
                        for (int k = 0; k < op.levels; ++k) {
                            Table::Entry& t = light.slot(e.p, e.level + k, e.bins[b], e.obj);
                            into(t, light.last, e.level + k);
                        }
                    } else {
                        // Coarsest first; a finer cell made only where this one does not foresee the pixel (op.sparse). A
                        // pixel of few samples is noisier: its tolerance wider.
                        const double tolerance = op.sparseTolerance * (1.0 + 2.0 * (1.0 - std::clamp(double(e.weight), 0.0, 1.0)));
                        bool finer = true;
                        for (int k = op.levels - 1; k >= 0; --k) {
                            const int level = e.level + k;
                            if (finer) {
                                Table::Entry& t = light.slot(e.p, level, e.bins[b], e.obj);
                                const size_t idx = light.last;
                                if (k > 0 && t.v[VW] >= op.sparseMinWeight) {
                                    double d[3], seen[3];
                                    inCell(e.p, level, d);
                                    cellColour(t, light.slope(idx).s, d, seen);
                                    const double scale = std::max(0.2126 * seen[0] + 0.7152 * seen[1] + 0.0722 * seen[2],
                                                                  0.2126 * e.v[0] + 0.7152 * e.v[1] + 0.0722 * e.v[2]) + 0.02;
                                    double off = 0;
                                    for (int c = 0; c < 3; ++c) off = std::max(off, std::fabs(seen[c] - double(e.v[c])));
                                    if (off <= tolerance * scale) finer = false;
                                }
                                into(t, idx, level);
                            } else {
                                // Finer cells made before keep learning; none made for this pixel.
                                const double size = std::ldexp(1.0, level);
                                const long long i = light.index((long long)std::floor(e.p.x / size), (long long)std::floor(e.p.y / size),
                                                                (long long)std::floor(e.p.z / size), level, e.bins[b], e.obj);
                                if (i >= 0) {
                                    light.touch(size_t(i));
                                    into(light.slots[size_t(i)], size_t(i), level);
                                }
                            }
                        }
                    }
                    // The albedo alone, in cells half as wide.
                    if (op.albedo && parts)
                        for (int k = 0; k < op.levels + 1; ++k) {
                            Table::Entry& t = fine.slot(e.p, e.level - 1 + k, e.bins[b], e.obj);
                            for (int q = 0; q < 3; ++q) t.v[q] += e.v[3 + q] * e.weight;
                            t.v[9] += e.weight;
                        }
                }
                ++added;
            }
        }
        return true;
    }

public:

    // The colour at a surface's point (trace space; n its normal facing the camera, dir the ray to it, foot a pixel's
    // width there): true where the store holds it (confidence: the share of the neighbouring cells it has, at the finest
    // size it has).
    // up: how many sizes coarser than the point's own its colour came from.
    // maxUp: the most sizes up from the point's own the lookup climbs (-1: up to op.levels + 6). A point no picture has
    // shown climbed every size, up to 16 hash probes each, the most of a drag step's lookups on the user's car.
    // obj: the hit's object (op.byObject: its cells alone). parts: the colour's parts, where wanted.
    bool lookup(const surface::V3& p, const D3& n, const D3& dir, double foot, float rgb[3], float& confidence, int* up = nullptr,
                int maxUp = -1, std::uint32_t obj = 0, Parts* parts = nullptr, float* learned = nullptr) const {
        confidence = 0;
        if (up) *up = 0;
        if (learned) *learned = 0;
        if (!light.used) return false;
        if (!op.byObject) obj = 0;
        std::uint8_t bins[2];
        binsOf(n, bins);
        const int first = levelOf(foot * stretch(n, dir, op.grazing) * op.scale);
        double m[NV];
        int sizesUp = 0;
        const int levels = maxUp >= 0 ? std::min(op.levels + 6, maxUp + 1) : op.levels + 6;
        const Table& cells = read();
        const bool more = parts && !cells.extras.empty();
        if (!means(cells, p, bins, obj, first, levels, m, confidence, &sizesUp, more ? NV : NB, learned)) return false;
        if (up) *up = sizesUp;
        for (int ch = 0; ch < 3; ++ch) rgb[ch] = float(std::max(0.0, m[ch]));
        if (parts && !more) *parts = Parts{}, parts->colour[0] = rgb[0], parts->colour[1] = rgb[1], parts->colour[2] = rgb[2];
        if (parts)
            for (int ch = 0; ch < 3; ++ch) parts->albedo[ch] = float(std::max(0.0, m[3 + ch]));
        if (more) {
            for (int ch = 0; ch < 3; ++ch) {
                parts->colour[ch] = rgb[ch];
                parts->emission[ch] = float(std::max(0.0, m[6 + ch]));
                parts->diffuse[ch] = float(std::max(0.0, m[VD + ch]));
                parts->specular[ch] = m[VWS] > 0 ? float(std::max(0.0, m[VS + ch] / m[VWS])) : 0.0f;
                parts->reflected[ch] = m[VWS] > 0 ? float(std::max(0.0, m[VR + ch] / m[VWS])) : 0.0f;
            }
            parts->share = float(std::clamp(m[VWS], 0.0, 1.0));
        }
        if (op.albedo && fine.used) {
            double a[NV];
            float fineConfidence;
            if (means(fine, p, bins, obj, first - 1, op.levels + 7, a, fineConfidence, nullptr))
                for (int ch = 0; ch < 3; ++ch)
                    if (m[3 + ch] > 0.02) rgb[ch] = float(std::max(0.0, a[ch] * (m[ch] - m[6 + ch]) / m[3 + ch] + m[6 + ch]));
        }
        return true;
    }
    // How far the cells found at p tell of it, 0 to 1 (rhea_light_core.h toldAt, the same).
    float toldAt(const surface::V3& p, const D3& n, const D3& dir, double foot, std::uint32_t obj) const {
        const double side = foot * stretch(n, dir, op.grazing) * op.scale;
        if (!light.used || !(side > 0)) return light.used ? 1.0f : 0.0f;
        if (!op.byObject) obj = 0;
        std::uint8_t bins[2];
        binsOf(n, bins);
        const Table& t = read();
        const int first = levelOf(side);
        const float past = float(std::log2(side) - double(first)) + 3.5f;
        float have = 0;
        for (int k = 0; k < 5 && past > float(k); ++k) {
            const double size = std::ldexp(1.0, first + k), fx = p.x / size - 0.5, fy = p.y / size - 0.5, fz = p.z / size - 0.5;
            const long long x0 = (long long)std::floor(fx), y0 = (long long)std::floor(fy), z0 = (long long)std::floor(fz);
            const float tx = float(fx - double(x0)), ty = float(fy - double(y0)), tz = float(fz - double(z0));
            float there = 0;
            for (int corner = 0; corner < 8; ++corner) {
                const int dx = corner & 1, dy = corner >> 1 & 1, dz = corner >> 2 & 1;
                const Table::Entry* e = t.find(x0 + dx, y0 + dy, z0 + dz, first + k, bins[0], obj);
                if (!e && bins[1] != NoBin) e = t.find(x0 + dx, y0 + dy, z0 + dz, first + k, bins[1], obj);
                if (e && e->v[VW] > 0) there += (dx ? tx : 1 - tx) * (dy ? ty : 1 - ty) * (dz ? tz : 1 - tz);
            }
            have += (1.0f - have) * std::clamp(past - float(k), 0.0f, 1.0f) * std::clamp(2.0f * there, 0.0f, 1.0f);
            if (have > 0.999f) return 1.0f;
        }
        return have;
    }
    // The light an object's surface gets by the way it faces (op.lightOnly): a straight fit (a constant and three slopes over
    // the normal, a channel each) of every pixel learned of it, held within the light it was seen with. What a surface no
    // picture has shown yet takes for its light: one gradient, no cells in it. obj 0: every object's together.
    bool facingLight(std::uint32_t obj, const D3& n, float out[3]) const {
        auto it = facings.find(obj);
        if (it == facings.end() || !it->second.made) it = facings.find(0);
        if (it == facings.end() || !it->second.made) return false;
        it->second.at(n, out);
        return true;
    }
    // Whether an object has cells of this kind (SeenAs in it).
    bool has(std::uint32_t obj) const { return facings.count(obj) != 0; }
    // Every object's (the table shadePoint reads, ObjectWarp::lightJob).
    const auto& allFacings() const { return facings; }
    // The scene's environment lights' radiance in a direction (trace space), as a ray leaving the scene there meets them.
    static bool environment(const cpu::Plan& plan, const surface::V3& p, const surface::V3& dir, float rgb[3], double blur = 0) {
        namespace L = xpu2::interactive::lights;
        rgb[0] = rgb[1] = rgb[2] = 0.0f;
        bool any = false;
        for (const L::Light& l : plan.lights) {
            if (l.type != L::Env) continue;
            L::Hit h{};
            if (!L::intersectShapeHere(l, p, nullptr, dir, 3.4e38f, h)) continue;
            float pdf = 0;
            const surface::V3 c = L::evalShapeHere(l, p, dir, h, pdf, blur > 0 ? float(std::log2(blur)) : L::NoFootprint);
            if (!(std::isfinite(c.x) && std::isfinite(c.y) && std::isfinite(c.z))) continue;
            rgb[0] += c.x, rgb[1] += c.y, rgb[2] += c.z;
            any = true;
        }
        return any;
    }
    // A ray's own width, log2 of its angle (async_integrator.h, dirFootprint).
    static float widthOf(const surface::Ray& ray) {
        const surface::V3 back = surface::mul(ray.direction, -1.0f), dx = surface::add(ray.dx, back), dy = surface::add(ray.dy, back);
        return 0.25f * std::log2(surface::dot(dx, dx) * surface::dot(dy, dy));
    }
    // What a ray of the camera that meets nothing sees: the light of the lights the camera sees, as XPU2 shows them (its
    // paths::visibleLightRadiance takes one of those the ray meets by chance, times their number: here their sum), at the
    // level of their textures a pixel is wide. An environment's without its share of the sampling (evalShape's pdf).
    static void beyond(const cpu::Plan& plan, const surface::Ray& ray, float rgb[3]) {
        namespace L = xpu2::interactive::lights;
        rgb[0] = rgb[1] = rgb[2] = 0.0f;
        const float footprint = widthOf(ray);
        for (const L::Light& l : plan.lights) {
            if (!l.visibleInCamera) continue;
            L::Hit h{};
            if (!L::intersect(l, ray.origin, nullptr, ray.direction, 3.4028234663852886e+38f, h, true, true)) continue;
            float pdf = 0;
            surface::V3 c;
            if (l.type == L::Env && l.image) {
                const surface::V3 t = L::imageEval(*l.image, h.data0, h.data1, footprint - l.log2TexelAngle, l.filter);
                c = surface::V3{l.radiance.x * t.x, l.radiance.y * t.y, l.radiance.z * t.z};
            } else
                c = L::eval(l, ray.origin, ray.direction, h, pdf, footprint, true);
            if (std::isfinite(c.x + c.y + c.z)) rgb[0] += c.x, rgb[1] += c.y, rgb[2] += c.z;
        }
    }
    // Whether that is what XPU2 shows there: no rain before them, no lens that blurs them by more than three pixels, and few
    // enough to ask at every pixel. (Volumes: Veils.)
    static bool seesBeyond(const cpu::Plan& plan, const surface::Camera& lens, double angle) {
        if (!plan.rainOverlays.empty()) return false;
        if (lens.dof && !(lens.focusDistance > 0 && 2.0 * lens.lensRadius / lens.focusDistance <= 3.0 * angle)) return false;
        size_t seen = 0;
        for (const auto& l : plan.lights) seen += l.visibleInCamera ? 1 : 0;
        return seen <= 8;
    }
    // The light reflected toward a ray's first hit along its mirror direction (the shading normal's): the store's colour
    // where the reflected ray meets a surface (at cells a few times the hit's footprint), the environment lights' where it
    // leaves the scene. False where neither is known. The same at learning (Realtime::learn) and at a view's lookups
    // (ObjectWarp), so that the specular light divided by it at one and multiplied by it at the other agree.
    bool reflectedAt(const async::CpuBackend& backend, const cpu::Plan& plan, const surface::Ray& ray, const resume::Hit& hit, double foot, double blur, bool traced,
                     float out[3]) const {
        out[0] = out[1] = out[2] = 0.0f;
        if (hit.geom == ~0u) return false;
        const double dl = std::sqrt(double(ray.direction.x) * ray.direction.x + double(ray.direction.y) * ray.direction.y +
                                    double(ray.direction.z) * ray.direction.z);
        if (!(dl > 0)) return false;
        const D3 d{ray.direction.x / dl, ray.direction.y / dl, ray.direction.z / dl};
        D3 nn{hit.normal.x, hit.normal.y, hit.normal.z};
        xpu2::interactive::shade::State st{};
        if (backend.surfaceState(hit, ray, st)) nn = D3{st.N.x, st.N.y, st.N.z};
        const double nl = std::sqrt(nn.x * nn.x + nn.y * nn.y + nn.z * nn.z);
        if (!(nl > 0)) return false;
        nn = D3{nn.x / nl, nn.y / nl, nn.z / nl};
        double dn = d.x * nn.x + d.y * nn.y + d.z * nn.z;
        if (dn > 0) nn = D3{-nn.x, -nn.y, -nn.z}, dn = -dn;  // facing the viewer
        const surface::V3 r{float(d.x - 2 * dn * nn.x), float(d.y - 2 * dn * nn.y), float(d.z - 2 * dn * nn.z)};
        // Untraced (traced false): the environment's light in the mirror direction, whatever stands in the way (no ray).
        if (!traced) return environment(plan, hit.point, r, out, blur);
        surface::Ray rr = ray;
        rr.origin = hit.origin, rr.direction = r, rr.nearT = 0.0f, rr.farT = 3.4e38f;
        const resume::Hit h2 = backend.trace(rr);
        if (h2.geom == ~0u) return environment(plan, hit.point, r, out, blur);
        float conf = 0;
        int up = 0;
        const D3 n2{h2.normal.x, h2.normal.y, h2.normal.z};
        return lookup(h2.point, n2, D3{r.x, r.y, r.z}, std::max(foot * 2.0, blur * double(h2.t)), out, conf, &up, 5, h2.geom + 1);
    }
    // The colour table for the graphics card's copy (rhea_store_core.h, DESIGN.md 37): its slots, and what changed since
    // the last sending (cardChanges: whole, or the dirty pages of PageSlots slots each; then forgotten).
    const std::vector<xpu2::interactive::rheastore::Entry>& cardSlots() const { return read().slots; }
    const std::vector<xpu2::interactive::rheastore::Extra>& cardExtras() const { return read().extras; }
    // Whether its cells keep the diffuse light (a picture with the /rhea_diffuse output learned): lookup's parts have it.
    bool viewDependent() const { return !read().extras.empty(); }
    // The slope sums the card's lookups read (op.sparse; none otherwise).
    const std::vector<xpu2::interactive::rheastore::Grad>& cardGrads() const { return read().grads; }
    bool cardChanges(std::vector<std::pair<size_t, size_t>>& pages) {
        pages.clear();
        Table& sent = op.lightOnly ? shown : light;
        const bool whole = sent.regrown;
        if (!whole)
            for (size_t k = 0; k < sent.dirty.size(); ++k)
                if (sent.dirty[k]) {
                    const size_t from = k * Table::PageSlots, to = std::min(sent.slots.size(), from + Table::PageSlots);
                    if (from < to) {
                        if (!pages.empty() && pages.back().second == from) pages.back().second = to;
                        else pages.emplace_back(from, to);
                    }
                }
        sent.regrown = false;
        std::fill(sent.dirty.begin(), sent.dirty.end(), std::uint8_t(0));
        return whole;
    }
    // Slots cardChanges gave that did not go after all: they go with the next sending.
    void cardAgain(const std::vector<std::pair<size_t, size_t>>& left) {
        Table& sent = op.lightOnly ? shown : light;
        for (const auto& [from, to] : left)
            for (size_t k = from / Table::PageSlots; k * Table::PageSlots < to && k < sent.dirty.size(); ++k) sent.dirty[k] = 1;
    }
    // The lookups' view for the card (its options' part).
    void cardView(xpu2::interactive::rheastore::View& v) const {
        v.levels = op.levels, v.byObject = op.byObject ? 1 : 0, v.scale = op.scale, v.grazing = op.grazing;
        v.smoothSamples = float(op.smoothSamples);
    }
    // The environment's colour in a direction (trace space): false where no picture has shown it.
    bool skyAt(const D3& d, float rgb[3]) const {
        if (skyFilled.empty()) return false;
        double u, v;
        if (!skyUV(d, u, v)) return false;
        const double fx = u * SkyW - 0.5, fy = v * SkyH - 0.5;
        const int x0 = int(std::floor(fx)), y0 = int(std::floor(fy));
        const double tx = fx - x0, ty = fy - y0;
        double c[3] = {0, 0, 0}, wsum = 0;
        for (int k = 0; k < 4; ++k) {
            const int xx = ((x0 + (k & 1)) % int(SkyW) + int(SkyW)) % int(SkyW), yy = std::clamp(y0 + (k >> 1), 0, int(SkyH) - 1);
            const double wt = ((k & 1) ? tx : 1 - tx) * ((k >> 1) ? ty : 1 - ty);
            const float* m = &skyFilled[(size_t(yy) * SkyW + size_t(xx)) * 4];
            if (!(m[3] > 0)) continue;
            for (int ch = 0; ch < 3; ++ch) c[ch] += wt * m[ch];
            wsum += wt;
        }
        if (wsum <= 0) return false;
        for (int ch = 0; ch < 3; ++ch) rgb[ch] = float(c[ch] / wsum);
        return true;
    }


    // rhea/tools/store_cache_test.cc: the store written and read back, cell by cell.
    friend struct StoreTest;

private:
    static constexpr std::uint8_t NoBin = 255;
    // A cell's sums (Table::Entry::v): the weight's place among them, the diffuse light's, the specular light's, the
    // reflected light's and their weight's.
    static constexpr int NB = xpu2::interactive::rheastore::NB, NV = xpu2::interactive::rheastore::NV, VW = xpu2::interactive::rheastore::VW,
                         VD = xpu2::interactive::rheastore::VD,
                         VS = xpu2::interactive::rheastore::VS, VR = xpu2::interactive::rheastore::VR, VWS = xpu2::interactive::rheastore::VWS;
    static constexpr size_t SkyW = 256, SkyH = 128;
    // A sparse hash of cubes: by their place at their size (2^level a side) and the side their surface faces; each the
    // weighted sums of what was added to it (colour, albedo, emission) and the weights.
    struct Table {
        // v: the sums of colour (0-2), albedo (3-5), emission (6-8), the weight (9), the diffuse light (10-12), and, from the
        // pixels whose reflected light was known (op.specular), their specular light (13-15), that reflected light (16-18)
        // and their weight (19). obj: the object the cell is of (op.byObject; 0 otherwise).
        // (Its layout and hash shared with the graphics card's copy: rhea_store_core.h.)
        using Entry = xpu2::interactive::rheastore::Entry;
        using Extra = xpu2::interactive::rheastore::Extra;
        // A slot's sums for its light's slope (op.sparse), d its pixels' places in the cell (cell units, -0.5 to 0.5 from
        // its middle), L their colour, all weighted as its means: d (0-2), d d' (3-8: xx yy zz xy xz yz), d L (9-17: a colour
        // channel's three).
        using Grad = xpu2::interactive::rheastore::Grad;
        std::vector<Entry> slots;
        std::vector<Extra> extras;  // a slot's view-dependent sums each (more()), or none
        std::vector<Grad> grads;    // a slot's slope sums each (slope()), or none
        std::vector<std::uint8_t> changed;  // a slot each: added to since it was last published (ObjectStore::publish)
        size_t used = 0;
        size_t last = 0;  // the slot slot() last gave
        // The view-dependent sums, made for every slot where first asked for.
        Extra& more(size_t i) {
            if (extras.size() != slots.size()) extras.assign(slots.size(), Extra{}), regrown = true;
            return extras[i];
        }
        Grad& slope(size_t i) {
            if (grads.size() != slots.size()) grads.assign(slots.size(), Grad{});
            return grads[i];
        }
        // A slot's index (find's, for a table that may be added to), or -1.
        long long index(long long x, long long y, long long z, int level, int bin, std::uint32_t obj) const {
            const Entry* e = find(x, y, z, level, bin, obj);
            return e ? (long long)(e - slots.data()) : -1;
        }
        // The card's copy (rheaStore): pages of slots written since it was last sent, or the whole (regrown).
        static constexpr size_t PageSlots = 4096;
        std::vector<std::uint8_t> dirty;
        bool regrown = true;
        void touch(size_t i) {
            const size_t page = i / PageSlots;
            if (page >= dirty.size()) dirty.resize(slots.size() / PageSlots + 1, 0);
            dirty[page] = 1;
        }
        void clear() { slots.clear(), extras.clear(), grads.clear(), changed.clear(), used = 0, dirty.clear(), regrown = true; }
        static std::uint64_t hashOf(long long x, long long y, long long z, int level, int bin, std::uint32_t obj) {
            return xpu2::interactive::rheastore::hashOf(x, y, z, level, bin, obj);
        }
        const Entry* find(long long x, long long y, long long z, int level, int bin, std::uint32_t obj) const {
            if (slots.empty()) return nullptr;
            const size_t mask = slots.size() - 1;
            for (size_t i = hashOf(x, y, z, level, bin, obj) & mask;; i = (i + 1) & mask) {
                const Entry& e = slots[i];
                if (!e.full) return nullptr;
                if (e.x == x && e.y == y && e.z == z && e.level == level && e.bin == bin && e.obj == obj) return &e;
            }
        }
        Entry& slot(const surface::V3& p, int level, int bin, std::uint32_t obj) {
            const double size = std::ldexp(1.0, level);
            const long long x = (long long)std::floor(p.x / size), y = (long long)std::floor(p.y / size), z = (long long)std::floor(p.z / size);
            if ((used + 1) * 2 > slots.size()) grow(std::max<size_t>(slots.size() * 2, size_t(1) << 16));
            const size_t mask = slots.size() - 1;
            for (size_t i = hashOf(x, y, z, level, bin, obj) & mask;; i = (i + 1) & mask) {
                Entry& e = slots[i];
                if (!e.full) {
                    e = Entry{};
                    e.x = x, e.y = y, e.z = z, e.level = std::int16_t(level), e.bin = std::uint8_t(bin), e.full = 1, e.obj = obj;
                    ++used;
                    touch(i);
                    if (!extras.empty()) extras[i] = Extra{};
                    if (!grads.empty()) grads[i] = Grad{};
                    last = i;
                    return e;
                }
                if (e.x == x && e.y == y && e.z == z && e.level == level && e.bin == bin && e.obj == obj) {
                    touch(i);
                    last = i;
                    return e;
                }
            }
        }
        void grow(size_t size) {
            std::vector<Entry> old;
            std::vector<Extra> oldMore;
            std::vector<Grad> oldGrads;
            old.swap(slots), oldMore.swap(extras), oldGrads.swap(grads);
            slots.assign(size, Entry{});
            changed.assign(size, 1);  // (every cell in another place: all of them published again)
            if (!oldMore.empty()) extras.assign(size, Extra{});
            if (!oldGrads.empty()) grads.assign(size, Grad{});
            regrown = true, dirty.assign(size / PageSlots + 1, 0);
            const size_t mask = slots.size() - 1;
            for (size_t k = 0; k < old.size(); ++k) {
                const Entry& e = old[k];
                if (!e.full) continue;
                size_t i = hashOf(e.x, e.y, e.z, e.level, e.bin, e.obj) & mask;
                while (slots[i].full) i = (i + 1) & mask;
                slots[i] = e;
                if (!oldMore.empty()) extras[i] = oldMore[k];
                if (!oldGrads.empty()) grads[i] = oldGrads[k];
            }
        }
    };
    Table light, fine;  // the colours (with albedo and emission), and the albedo in cells half as wide (op.albedo)
    // The light alone (op.lightOnly): the cells as lookups read them (publish), slot for slot as light's sums are; and each
    // slot's difference from the coarser cells' light there, squared, and its mean's variance (their luminance's).
    struct Noise {
        float off = 0, own = 0;
    };
    Table shown;
    std::vector<Noise> noise;
    const Table& read() const { return op.lightOnly ? shown : light; }
    // An object's light over the way its surface faces (facingLight): the sums of its pixels' (1, n) (1, n)' and light (1, n),
    // and the straight fit of them.
    struct Facing {
        double w = 0, m[4][4] = {}, l[3][4] = {}, y = 0, yy = 0;
        float c[3][4] = {}, lo = 0, hi = 0;
        bool made = false;
        void add(const float n[3], const float v[3], double weight) {
            const double q[4] = {1, n[0], n[1], n[2]};
            const double lum = 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2];
            w += weight, y += weight * lum, yy += weight * lum * lum;
            for (int i = 0; i < 4; ++i) {
                for (int j = 0; j < 4; ++j) m[i][j] += weight * q[i] * q[j];
                for (int ch = 0; ch < 3; ++ch) l[ch][i] += weight * q[i] * v[ch];
            }
        }
        void join(const Facing& o) {
            w += o.w, y += o.y, yy += o.yy;
            for (int i = 0; i < 4; ++i) {
                for (int j = 0; j < 4; ++j) m[i][j] += o.m[i][j];
                for (int ch = 0; ch < 3; ++ch) l[ch][i] += o.l[ch][i];
            }
        }
        void make() {
            made = false;
            if (!(w > 0)) return;
            // The slopes held back a little: an object seen from one side alone says nothing of the others.
            double a[4][7];
            for (int i = 0; i < 4; ++i) {
                for (int j = 0; j < 4; ++j) a[i][j] = m[i][j] / w + (i == j && i > 0 ? 0.05 : 0.0);
                for (int ch = 0; ch < 3; ++ch) a[i][4 + ch] = l[ch][i] / w;
            }
            for (int k = 0; k < 4; ++k) {
                int most = k;
                for (int i = k + 1; i < 4; ++i)
                    if (std::fabs(a[i][k]) > std::fabs(a[most][k])) most = i;
                if (!(std::fabs(a[most][k]) > 1e-12)) return;
                if (most != k)
                    for (int j = 0; j < 7; ++j) std::swap(a[k][j], a[most][j]);
                for (int i = 0; i < 4; ++i) {
                    if (i == k) continue;
                    const double f = a[i][k] / a[k][k];
                    for (int j = k; j < 7; ++j) a[i][j] -= f * a[k][j];
                }
            }
            for (int ch = 0; ch < 3; ++ch)
                for (int i = 0; i < 4; ++i) c[ch][i] = float(a[i][4 + ch] / a[i][i]);
            const double mean = y / w, spread = std::sqrt(std::max(0.0, yy / w - mean * mean));
            lo = float(std::max(0.3 * mean, mean - 1.5 * spread)), hi = float(mean + 1.5 * spread);
            made = true;
        }
        void at(const D3& n, float out[3]) const {
            for (int ch = 0; ch < 3; ++ch) out[ch] = std::max(0.0f, float(c[ch][0] + c[ch][1] * n.x + c[ch][2] * n.y + c[ch][3] * n.z));
            const float lum = 0.2126f * out[0] + 0.7152f * out[1] + 0.0722f * out[2], held = std::clamp(lum, lo, std::max(lo, hi));
            if (lum > 1e-6f)
                for (int ch = 0; ch < 3; ++ch) out[ch] *= held / lum;
            else
                for (int ch = 0; ch < 3; ++ch) out[ch] = held;
        }
    };
    std::unordered_map<std::uint32_t, Facing> facings;  // by object plus one (SeenAs: its colour as seen); 0: all but those
    // The light the shown cells of one size give at a point (trilinear, each by its slope), and its slope there (a cell of
    // that size each way); the share of the eight cells about the point that hold any.
    double shownAt(const double p[3], int level, int bin, std::uint32_t obj, double out[3], double slope[9]) const {
        const double size = std::ldexp(1.0, level);
        const double f[3] = {p[0] / size - 0.5, p[1] / size - 0.5, p[2] / size - 0.5};
        const long long at[3] = {(long long)std::floor(f[0]), (long long)std::floor(f[1]), (long long)std::floor(f[2])};
        const double t[3] = {f[0] - at[0], f[1] - at[1], f[2] - at[2]};
        double share = 0;
        for (int c = 0; c < 3; ++c) out[c] = 0;
        for (int c = 0; c < 9; ++c) slope[c] = 0;
        for (int corner = 0; corner < 8; ++corner) {
            const int d[3] = {corner & 1, corner >> 1 & 1, corner >> 2 & 1};
            const double w = (d[0] ? t[0] : 1 - t[0]) * (d[1] ? t[1] : 1 - t[1]) * (d[2] ? t[2] : 1 - t[2]);
            if (!(w > 0)) continue;
            const Table::Entry* e = shown.find(at[0] + d[0], at[1] + d[1], at[2] + d[2], level, bin, obj);
            if (!e || !(e->v[VW] > 0)) continue;
            const float* g = shown.grads[size_t(e - shown.slots.data())].s;
            for (int c = 0; c < 3; ++c) {
                double v = e->v[c];
                for (int i = 0; i < 3; ++i) v += g[9 + c * 3 + i] * (t[i] - d[i]), slope[c * 3 + i] += w * g[9 + c * 3 + i] / e->v[VW];
                out[c] += w * v / e->v[VW];
            }
            share += w;
        }
        if (share > 0) {
            for (int c = 0; c < 3; ++c) out[c] = std::max(0.0, out[c] / share);
            for (int c = 0; c < 9; ++c) slope[c] /= share;
        }
        return share;
    }
    // The changed cells as lookups read them, the coarsest first: each cell's own light where it stands out of its noise,
    // the coarser cells' smooth light where it does not (the user, 2026-12-22: "non-blotchy but interpolated, almost in a
    // gaussian"). A cell's difference from the coarser light is weighed with its neighbours' (27 cells, a Gaussian), and so
    // is its noise: what a difference is over that noise is signal, and it counts by signal / (signal + lightNoise x noise),
    // Wiener's filter. A shadow's edge stands far out of it and stays; a blotch does not. The slopes go the same way, so the
    // lookups' blend of cells is one gradient.
    // stop: asked now and then whether to leave off; what is not come to stays as it was shown, and is made with the next picture's
    // (false: something was left so). At a million cells it takes a fifth of a second, which the first step of a drag waited for.
    bool toShow = false;
    bool publish(const std::function<bool()>* stop = nullptr) {
        const auto began = std::chrono::steady_clock::now();
        const size_t size = light.slots.size();
        if (!size) {
            shown.clear(), noise.clear();
            return true;
        }
        if (light.changed.size() != size) light.changed.assign(size, 1);
        if (light.grads.size() != size) light.grads.assign(size, Table::Grad{});
        if (shown.slots.size() != size || light.regrown) {
            shown.slots.assign(size, Table::Entry{}), shown.grads.assign(size, Table::Grad{}), noise.assign(size, Noise{});
            shown.dirty.assign(size / Table::PageSlots + 1, 0), shown.regrown = true;
            light.changed.assign(size, 1), light.regrown = false;
        }
        using Sizes = std::map<int, std::vector<std::uint32_t>, std::greater<int>>;
        const unsigned threads = std::max(1u, op.threads);
        // (On every thread, so many whole pages each: a page's mark is one thread's own.)
        constexpr size_t Part = Table::PageSlots * 16;
        std::vector<Sizes> found((size + Part - 1) / Part);
        if (shown.dirty.size() < size / Table::PageSlots + 1) shown.dirty.resize(size / Table::PageSlots + 1, 0);
        parallel(threads, found.size(), [&](size_t part) {
            for (size_t i = part * Part; i < std::min(size, (part + 1) * Part); ++i) {
                if (!light.changed[i]) continue;
                light.changed[i] = 0;
                const Table::Entry& e = light.slots[i];
                if (!e.full) continue;
                // Its key first, every changed cell's: a search of the shown cells walks past each other's places.
                Table::Entry& o = shown.slots[i];
                if (!o.full) o = e, std::fill(o.v, o.v + NB, 0.0f);
                shown.touch(i);
                if (e.v[VW] > 0) found[part][e.level].push_back(std::uint32_t(i));
            }
        });
        Sizes sizes;
        for (const Sizes& part : found)
            for (const auto& [level, list] : part) sizes[level].insert(sizes[level].end(), list.begin(), list.end());
        shown.used = light.used;
        std::atomic<bool> off{false};
        const auto leaves = [&](size_t run) {
            if (stop && *stop && run % 16 == 0 && !off.load(std::memory_order_relaxed) && (*stop)()) off = true;
            return off.load(std::memory_order_relaxed);
        };
        struct Made {
            float value[3], slope[9], own[3], ownSlope[9], from[3];
        };
        std::vector<Made> made;
        constexpr size_t Run = 256;
        for (auto at = sizes.begin(); at != sizes.end(); ++at) {
            const int level = at->first;
            const std::vector<std::uint32_t>& list = at->second;
            made.resize(list.size());
            const double side = std::ldexp(1.0, level);
            parallel(threads, (list.size() + Run - 1) / Run, [&](size_t run) {
                if (leaves(run)) return;
                for (size_t k = run * Run; k < std::min(list.size(), (run + 1) * Run); ++k) {
                    const size_t i = list[k];
                    const Table::Entry& e = light.slots[i];
                    const float* gs = light.grads[i].s;
                    Made& m = made[k];
                    const double W = e.v[VW];
                    double mean[3], slope[9], from[3];
                    for (int c = 0; c < 3; ++c) mean[c] = e.v[c] / W, from[c] = gs[c] / W;
                    slopeOf(gs, W, mean, from, slope);
                    const double p[3] = {(double(e.x) + 0.5 + from[0]) * side, (double(e.y) + 0.5 + from[1]) * side, (double(e.z) + 0.5 + from[2]) * side};
                    double about[3], aboutSlope[9];
                    const double share = shownAt(p, level + 1, e.bin, e.obj, about, aboutSlope);
                    if (!(share > 0.05))
                        for (int c = 0; c < 9; ++c) aboutSlope[c] = 2 * slope[c];
                    if (!(share > 0.05))
                        for (int c = 0; c < 3; ++c) about[c] = mean[c];
                    for (int c = 0; c < 3; ++c) m.own[c] = float(mean[c]), m.value[c] = float(about[c]), m.from[c] = float(from[c]);
                    for (int c = 0; c < 9; ++c) m.ownSlope[c] = float(slope[c]), m.slope[c] = float(0.5 * aboutSlope[c]);
                    const double off = 0.2126 * (mean[0] - about[0]) + 0.7152 * (mean[1] - about[1]) + 0.0722 * (mean[2] - about[2]);
                    noise[i].off = float(off * off), noise[i].own = float(std::max(0.0, double(e.v[3])) / (W * W));
                }
            });
            if (off.load()) {
                for (; at != sizes.end(); ++at)
                    for (const std::uint32_t i : at->second) light.changed[i] = 1;
                break;
            }
            parallel(threads, (list.size() + Run - 1) / Run, [&](size_t run) {
                for (size_t k = run * Run; k < std::min(list.size(), (run + 1) * Run); ++k) {
                    const size_t i = list[k];
                    const Table::Entry& e = light.slots[i];
                    const Made& m = made[k];
                    double off = 0, own = 0;
                    if (op.lightNoise > 0)
                        for (int dz = -1; dz <= 1; ++dz)
                            for (int dy = -1; dy <= 1; ++dy)
                                for (int dx = -1; dx <= 1; ++dx) {
                                    const Table::Entry* q = dx || dy || dz ? light.find(e.x + dx, e.y + dy, e.z + dz, level, e.bin, e.obj) : &e;
                                    if (!q || !(q->v[VW] > 0)) continue;
                                    const Noise& a = noise[size_t(q - light.slots.data())];
                                    const double w = (dx ? 0.6 : 1.0) * (dy ? 0.6 : 1.0) * (dz ? 0.6 : 1.0);
                                    off += w * a.off, own += w * a.own;
                                }
                    const double signal = std::max(0.0, off - own);
                    const double keep = op.lightNoise > 0 && own > 0 ? (signal > 0 ? signal / (signal + op.lightNoise * own) : 0.0) : 1.0;
                    const float W = e.v[VW];
                    Table::Entry& o = shown.slots[i];
                    Table::Grad& g = shown.grads[i];
                    std::fill(g.s, g.s + 18, 0.0f);
                    // As cellColour reads them: no way from the middle, a spread of one each way (its 0.01 added there).
                    g.s[3] = g.s[4] = g.s[5] = 0.99f * W;
                    for (int c = 0; c < 3; ++c) {
                        double v = m.value[c] + keep * (m.own[c] - m.value[c]);
                        for (int q = 0; q < 3; ++q) {
                            const double by = m.slope[c * 3 + q] + keep * (m.ownSlope[c * 3 + q] - m.slope[c * 3 + q]);
                            g.s[9 + c * 3 + q] = float(by * W);
                            v -= by * m.from[q];
                        }
                        o.v[c] = float(std::max(0.0, v) * W);
                    }
                    o.v[VW] = W;
                }
            });
        }
        sumFacings();
        publishSeconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
        return !off.load();
    }
    // Each object's light by the way it faces as lookups read it, and that of all of them.
    void sumFacings() {
        Facing all;
        for (auto& [obj, f] : facings) {
            if (!obj) continue;
            f.make();
            if (!(obj & SeenAs)) all.join(f);
        }
        all.make();
        facings[0] = all;
    }
    // A cell's least-squares slope from its sums, a channel's three (a cell unit each way), as cellColour works it out.
    static void slopeOf(const float* gs, double W, const double mean[3], const double pc[3], double out[9]) {
        double C[3][3];
        const int ia[6] = {0, 1, 2, 0, 0, 1}, ib[6] = {0, 1, 2, 1, 2, 2};
        for (int k = 0; k < 6; ++k) C[ia[k]][ib[k]] = C[ib[k]][ia[k]] = gs[3 + k] / W - pc[ia[k]] * pc[ib[k]];
        for (int i = 0; i < 3; ++i) C[i][i] += 0.01;
        const double det = C[0][0] * (C[1][1] * C[2][2] - C[1][2] * C[2][1]) - C[0][1] * (C[1][0] * C[2][2] - C[1][2] * C[2][0]) +
                           C[0][2] * (C[1][0] * C[2][1] - C[1][1] * C[2][0]);
        for (int k = 0; k < 9; ++k) out[k] = 0;
        if (!(std::fabs(det) > 1e-12)) return;
        const double inv[3][3] = {{(C[1][1] * C[2][2] - C[1][2] * C[2][1]) / det, (C[0][2] * C[2][1] - C[0][1] * C[2][2]) / det, (C[0][1] * C[1][2] - C[0][2] * C[1][1]) / det},
                                  {(C[1][2] * C[2][0] - C[1][0] * C[2][2]) / det, (C[0][0] * C[2][2] - C[0][2] * C[2][0]) / det, (C[0][2] * C[1][0] - C[0][0] * C[1][2]) / det},
                                  {(C[1][0] * C[2][1] - C[1][1] * C[2][0]) / det, (C[0][1] * C[2][0] - C[0][0] * C[2][1]) / det, (C[0][0] * C[1][1] - C[0][1] * C[1][0]) / det}};
        for (int c = 0; c < 3; ++c)
            for (int i = 0; i < 3; ++i)
                for (int j = 0; j < 3; ++j) out[c * 3 + i] += inv[i][j] * (gs[9 + c * 3 + j] / W - pc[j] * mean[c]);
    }
    // Changed with the cells (add, clear, renewed): the lookups' memo holds for one generation. Drawn from one count for
    // every store, so that a store moved into another's place (rhea_cache.h) never meets the memo of the one before.
    std::uint64_t generation = freshGeneration();
    static std::uint64_t freshGeneration() {
        static std::atomic<std::uint64_t> next{1};
        return next.fetch_add(1);
    }
    std::vector<float> sky, skyFilled;  // rgb and weight a direction: summed, and its holes filled (fillSky)

    static int levelOf(double side) { return side > 0 ? int(std::floor(std::log2(side))) : -60; }
    // A thread's last eight cells at a size (means): neighbouring rays meet the same cells.
    struct Memo {
        const ObjectStore* store = nullptr;
        const Table* table = nullptr;
        std::uint64_t generation = ~0ull;
        int level = 0;
        std::uint8_t bins[2] = {0, 0};
        std::uint32_t obj = 0;
        long long x0 = 0, y0 = 0, z0 = 0;
        const Table::Entry* e[8] = {};
    };
    // The side a normal faces: its largest axis and sign, and the next where it is nearly as large (the boundary's
    // cells kept in both, so that a surface at 45 degrees finds its colour from either).
    static void binsOf(const D3& n, std::uint8_t out[2]) {
        const double a[3] = {std::fabs(n.x), std::fabs(n.y), std::fabs(n.z)}, s[3] = {n.x, n.y, n.z};
        int i0 = 0;
        for (int k = 1; k < 3; ++k)
            if (a[k] > a[i0]) i0 = k;
        int i1 = (i0 + 1) % 3;
        for (int k = 0; k < 3; ++k)
            if (k != i0 && a[k] > a[i1]) i1 = k;
        out[0] = std::uint8_t(i0 * 2 + (s[i0] < 0));
        out[1] = a[i1] > 0.75 * a[i0] ? std::uint8_t(i1 * 2 + (s[i1] < 0)) : NoBin;
    }
    // Table t's means (v[0..8] over its weight) at p: trilinear between the cells about it at the first size that has
    // any, the coarser sizes filling what the finer leave (a size's share by the cells it has).
    bool means(const Table& t, const surface::V3& p, const std::uint8_t bins[2], std::uint32_t obj, int first, int levels, double out[NV],
               float& confidence, int* up, int nv = VW + 1, float* learned = nullptr) const {
        double acc[NV] = {}, have = 0;
        confidence = 0;
        if (learned) *learned = 0;
        for (int k = 0; k < levels; ++k) {
            const int level = first + k;
            const double size = std::ldexp(1.0, level);
            const double fx = p.x / size - 0.5, fy = p.y / size - 0.5, fz = p.z / size - 0.5;
            const long long x0 = (long long)std::floor(fx), y0 = (long long)std::floor(fy), z0 = (long long)std::floor(fz);
            const double tx = fx - x0, ty = fy - y0, tz = fz - z0;
            // The eight cells about the point: found again only where the last lookup at this size (this thread's, a
            // neighbouring ray's, most often) was about other cells.
            static thread_local Memo memo[8];
            Memo& m = memo[unsigned(level) & 7u];
            if (m.store != this || m.table != &t || m.generation != generation || m.level != level || m.bins[0] != bins[0] ||
                m.bins[1] != bins[1] || m.obj != obj || m.x0 != x0 || m.y0 != y0 || m.z0 != z0) {
                for (int corner = 0; corner < 8; ++corner) {
                    const int dx = corner & 1, dy = corner >> 1 & 1, dz = corner >> 2 & 1;
                    const Table::Entry* e = t.find(x0 + dx, y0 + dy, z0 + dz, level, bins[0], obj);
                    if (!e && bins[1] != NoBin) e = t.find(x0 + dx, y0 + dy, z0 + dz, level, bins[1], obj);
                    m.e[corner] = e && e->v[VW] > 0 ? e : nullptr;
                }
                m.store = this, m.table = &t, m.generation = generation, m.level = level, m.bins[0] = bins[0], m.bins[1] = bins[1], m.obj = obj;
                m.x0 = x0, m.y0 = y0, m.z0 = z0;
            }
            double c[NV] = {}, wsum = 0, lsum = 0;
            for (int corner = 0; corner < 8; ++corner) {
                const Table::Entry* e = m.e[corner];
                if (!e) continue;
                const int dx = corner & 1, dy = corner >> 1 & 1, dz = corner >> 2 & 1;
                const double tri = (dx ? tx : 1 - tx) * (dy ? ty : 1 - ty) * (dz ? tz : 1 - tz);
                if (tri <= 0) continue;
                const double k = tri / e->v[VW];
                const size_t at = size_t(e - t.slots.data());
                if ((&t == &shown || (op.sparse && &t == &light)) && t.grads.size() == t.slots.size()) {
                    // Its colour at the point by its slope (cellColour), the rest by its means.
                    const double d[3] = {p.x / size - (double(x0 + dx) + 0.5), p.y / size - (double(y0 + dy) + 0.5), p.z / size - (double(z0 + dz) + 0.5)};
                    double col[3];
                    cellColour(*e, t.grads[at].s, d, col);
                    for (int q = 0; q < 3; ++q) c[q] += tri * col[q];
                    for (int q = 3; q < std::min(nv, NB); ++q) c[q] += k * e->v[q];
                } else
                    for (int q = 0; q < std::min(nv, NB); ++q) c[q] += k * e->v[q];
                if (nv > NB && !t.extras.empty()) {
                    const Table::Extra& x = t.extras[at];
                    for (int q = NB; q < nv; ++q) c[q] += k * x.v[q - NB];
                }
                wsum += tri;
                lsum += tri * e->v[VW];
            }
            if (wsum <= 0) continue;
            // The cache smoothed by what it has learned (Options::smoothSamples; rheastore::means, the card's, the same).
            double take = (1.0 - have) * std::min(1.0, wsum / 0.5);
            if (op.smoothSamples > 0 && k + 1 < levels) take *= std::min(1.0, lsum / wsum / op.smoothSamples);
            for (int q = 0; q < nv; ++q) acc[q] += take * c[q] / wsum;
            if (have == 0) {
                confidence = float(std::min(1.0, wsum));
                if (up) *up = k;
                if (learned) *learned = float(lsum / wsum);
            }
            have += take;
            if (have > 0.999) break;
        }
        if (have <= 0) return false;
        for (int q = 0; q < nv; ++q) out[q] = acc[q] / have;
        return true;
    }
    static bool skyUV(const D3& d, double& u, double& v) {
        const double l = std::sqrt(d.x * d.x + d.y * d.y + d.z * d.z);
        if (!(l > 0)) return false;
        u = 0.5 + std::atan2(d.x, -d.z) / (2 * 3.14159265358979323846);
        v = std::acos(std::clamp(d.y / l, -1.0, 1.0)) / 3.14159265358979323846;
        return std::isfinite(u) && std::isfinite(v);
    }
    static int skyCell(const D3& d) {
        double u, v;
        if (!skyUV(d, u, v)) return -1;
        const int x = std::clamp(int(u * SkyW), 0, int(SkyW) - 1), y = std::clamp(int(v * SkyH), 0, int(SkyH) - 1);
        return y * int(SkyW) + x;
    }
    // The directions no picture has shown, from those around them (pullPush: smooth, no blocks).
    void fillSky() {
        std::vector<float> c(SkyW * SkyH * 4, 0.0f);
        for (size_t i = 0; i < SkyW * SkyH; ++i) {
            const float* m = &sky[i * 4];
            if (!(m[3] > 0)) continue;
            for (int k = 0; k < 3; ++k) c[i * 4 + k] = m[k] / m[3];
            c[i * 4 + 3] = 1.0f;
        }
        pullPush(c, unsigned(SkyW), unsigned(SkyH));
        skyFilled.swap(c);
    }
};

// Screen-space anti-aliasing of phase one's picture (the user, 2026-11-22: "is it possible for rhea phase 1 to have
// screen-space anti-aliasing? if it's cheap and makes the image nice and smooth would be good"): FXAA's quality pass
// (Lottes, 2011), on the picture's luma (HDR values brought to [0, 1) by l / (1 + l)). A pixel whose neighbourhood's
// luma range is small is left as it is; else its edge's direction is found from the 3x3 around it, the edge followed both
// ways to its ends, and the pixel blended across it by how far it lies from the nearer end, at least by the 3x3's
// low-pass share (sub-pixel aliasing). Phase one's silhouettes are a ray a pixel, hard: this smooths their steps.
struct Fxaa {
    double edgeThreshold = 0.125, edgeThresholdMin = 0.0312, subpix = 0.75;

    void apply(std::vector<float>& rgb, unsigned w, unsigned h, unsigned threads) const {
        const size_t n = size_t(w) * h;
        if (rgb.size() != n * 3 || w < 3 || h < 3) return;
        std::vector<float> luma(n);
        parallel(std::max(1u, threads), h, [&](size_t y) {
            for (size_t i = y * w; i < (y + 1) * w; ++i) {
                const double l = 0.299 * rgb[i * 3] + 0.587 * rgb[i * 3 + 1] + 0.114 * rgb[i * 3 + 2];
                luma[i] = std::isfinite(l) && l > 0 ? float(l / (1.0 + l)) : 0.0f;
            }
        });
        std::vector<float> out(rgb);
        auto L = [&](int x, int y) {
            x = std::clamp(x, 0, int(w) - 1), y = std::clamp(y, 0, int(h) - 1);
            return double(luma[size_t(y) * w + size_t(x)]);
        };
        // The picture's colour at a place between pixels (bilinear; pixel centres at integers).
        auto colourAt = [&](double fx, double fy, float o[3]) {
            fx = std::clamp(fx, 0.0, double(w - 1)), fy = std::clamp(fy, 0.0, double(h - 1));
            const int x0 = int(std::floor(fx)), y0 = int(std::floor(fy));
            const int x1 = std::min(x0 + 1, int(w) - 1), y1 = std::min(y0 + 1, int(h) - 1);
            const double tx = fx - x0, ty = fy - y0;
            for (int c = 0; c < 3; ++c) {
                const double a = rgb[(size_t(y0) * w + x0) * 3 + c], b = rgb[(size_t(y0) * w + x1) * 3 + c];
                const double d = rgb[(size_t(y1) * w + x0) * 3 + c], e = rgb[(size_t(y1) * w + x1) * 3 + c];
                o[c] = float((a + tx * (b - a)) + ty * ((d + tx * (e - d)) - (a + tx * (b - a))));
            }
        };
        // FXAA's search steps along the edge (its quality preset 12).
        static constexpr double steps[] = {1.0, 1.5, 2.0, 2.0, 2.0, 2.0, 4.0, 8.0};
        parallel(std::max(1u, threads), h, [&](size_t yy) {
            const int y = int(yy);
            for (int x = 0; x < int(w); ++x) {
                const double m = L(x, y), nn = L(x, y - 1), s = L(x, y + 1), e = L(x + 1, y), ww = L(x - 1, y);
                const double most = std::max({m, nn, s, e, ww}), least = std::min({m, nn, s, e, ww});
                const double range = most - least;
                if (range < std::max(edgeThresholdMin, most * edgeThreshold)) continue;
                const double nw = L(x - 1, y - 1), ne = L(x + 1, y - 1), sw = L(x - 1, y + 1), se = L(x + 1, y + 1);
                // The low-pass share: how far the pixel stands from its neighbours' mean, for sub-pixel aliasing.
                const double mean = (2.0 * (nn + s + e + ww) + (nw + ne + sw + se)) / 12.0;
                const double sub0 = std::clamp(std::fabs(mean - m) / range, 0.0, 1.0);
                const double sub1 = (-2.0 * sub0 + 3.0) * sub0 * sub0;
                const double subBlend = sub1 * sub1 * subpix;
                // The edge's direction: horizontal where the luma changes more from row to row.
                const double edgeH = std::fabs(nw - 2 * ww + sw) + 2 * std::fabs(nn - 2 * m + s) + std::fabs(ne - 2 * e + se);
                const double edgeV = std::fabs(nw - 2 * nn + ne) + 2 * std::fabs(ww - 2 * m + e) + std::fabs(sw - 2 * s + se);
                const bool horizontal = edgeH >= edgeV;
                // Which side of the pixel the edge is on (the steeper gradient), and the step across it.
                const double l1 = horizontal ? nn : ww, l2 = horizontal ? s : e;
                const double g1 = std::fabs(l1 - m), g2 = std::fabs(l2 - m);
                const bool first = g1 >= g2;
                const double gradient = 0.25 * std::max(g1, g2);
                double across = first ? -1.0 : 1.0;
                const double side = first ? l1 : l2;
                const double edgeLuma = 0.5 * (m + side);
                // Follow the edge both ways, half a pixel across toward that side, to where its luma leaves the edge's.
                const double ox = horizontal ? 0.0 : 0.5 * across, oy = horizontal ? 0.5 * across : 0.0;
                const double dx = horizontal ? 1.0 : 0.0, dy = horizontal ? 0.0 : 1.0;
                auto lumaAt = [&](double fx, double fy) {
                    fx = std::clamp(fx, 0.0, double(w - 1)), fy = std::clamp(fy, 0.0, double(h - 1));
                    const int x0 = int(std::floor(fx)), y0 = int(std::floor(fy));
                    const int x1 = std::min(x0 + 1, int(w) - 1), y1 = std::min(y0 + 1, int(h) - 1);
                    const double tx = fx - x0, ty = fy - y0;
                    const double a = luma[size_t(y0) * w + x0], b = luma[size_t(y0) * w + x1], c = luma[size_t(y1) * w + x0], d = luma[size_t(y1) * w + x1];
                    return (a + tx * (b - a)) + ty * ((c + tx * (d - c)) - (a + tx * (b - a)));
                };
                double px = x + ox, py = y + oy, qx = px, qy = py, dn = 0, dp = 0;
                bool doneN = false, doneP = false;
                double endN = 0, endP = 0;
                for (double step : steps) {
                    if (!doneN) {
                        px -= dx * step, py -= dy * step, dn += step;
                        endN = lumaAt(px, py) - edgeLuma;
                        doneN = std::fabs(endN) >= gradient;
                    }
                    if (!doneP) {
                        qx += dx * step, qy += dy * step, dp += step;
                        endP = lumaAt(qx, qy) - edgeLuma;
                        doneP = std::fabs(endP) >= gradient;
                    }
                    if (doneN && doneP) break;
                }
                // The nearer end decides: the pixel blends across the edge only if the luma there goes the other way
                // from its own (it is on the edge's step), by how far it is from that end.
                const bool nearerN = dn < dp;
                const double endLuma = nearerN ? endN : endP;
                const bool step = (m - edgeLuma < 0) != (endLuma < 0);
                const double edgeBlend = step ? 0.5 - std::min(dn, dp) / (dn + dp) : 0.0;
                const double blend = std::max(edgeBlend, subBlend);
                if (blend <= 0) continue;
                float o[3];
                colourAt(x + (horizontal ? 0.0 : across * blend), y + (horizontal ? across * blend : 0.0), o);
                for (int c = 0; c < 3; ++c) out[(size_t(y) * w + x) * 3 + c] = o[c];
            }
        });
        rgb.swap(out);
    }
};

class ObjectWarp {
public:
    struct Options {
        size_t rays = 60000;     // the fine grid's rays, at most (its stride from it)
        double jump = 0.03;      // corners whose depths differ by more (relative) are another surface: a ray a pixel
        unsigned rings = 3;      // the fine grid's stages, rings of equal area from the centre out (streamed)
        bool antialias = true;   // the finished picture through FXAA (Fxaa)
        bool packets = true;     // rays four at a time (Embree's packets), where the scene is triangles alone
        // The store's answer trusted where it came from the point's own size or the next (a curved scale's few cells are
        // its detail), or from up to trustUp sizes coarser with at least this share of the cells about the point holding
        // colour; else the colour interpolated from the trusted (fillNodes): a coarse answer from a few cells is a block.
        double trust = 0.15;
        int trustUp = 3;
        // The most sizes up a lookup climbs (ObjectStore::lookup's maxUp): an answer past trustUp weighs little in the
        // interpolation, and the climb through empty sizes was the dearest part of a drag step. -1: every size.
        int lookupUp = 5;
        // The fill of what the store did not answer for, by depth (pullPushDepth): sources whose depth is off by about this
        // share (relative, in lifted inverse depth) weigh little. 0: the plain fill (pullPush).
        double fillDepth = 0.06;
        // The fine grid coarse to fine (the user, 2026-11-22: "do the adaptive sampling"; Rhea's research refined "within a
        // variance"), where it is drawn as one ring (a drag's step): a block of 4 x 4 fine cells whose corners (the coarse
        // grid's nodes) are one smooth surface of about one colour is interpolated, not traced; another is split once in
        // four, each part again interpolated or traced whole. Colours alike: each channel's spread under adaptColour of
        // their mean brightness.
        bool adaptive = true;
        double adaptColour = 0.06;
        // With nothing in the store (the first frame of realtime): each hit's material colour (the CPU's), lit from the
        // camera, so that phase one has a first look before XPU2's first pictures fade in.
        bool firstLook = true;
        // View-dependent light (DESIGN.md 35; XPU2_SESSION_RHEA_SPECULAR): where the store's cells hold a surface's specular
        // light beside the light that was reflected toward the view that saw it, the specular light is made again for this
        // view: the reflectance they give times the light reflected toward this ray (ObjectStore::reflectedAt). specMax: the
        // most that reflectance may be (more is no mirror: transmission, a rough lobe), specShare: the least share of the
        // cells' weight that knew its reflection.
        bool specular = false;
        double specMax = 1.5, specShare = 0.3;
        bool specTrace = false;  // the reflected ray traced (a surface in the way: its colour), else the environment alone
        bool specDecouple = false;  // the specular light seen never shown as it was (XPU2_SESSION_RHEA_SPEC_DECOUPLE)
        // The reflection made again at this share of its strength (XPU2_SESSION_RHEA_SPEC_STRENGTH; the user, 2026-12-16: "the
        // car looks muddy and confused ... reflections shouldn't be at 100 percent"): each cell's own reflectance times the
        // environment, at full strength, drew a mostly reflective car as blocks of sky. Half measured best (relMSE against
        // XPU2's converged frames, 2026-12-16: the car 0.307 -> 0.272, behind it 0.462 -> 0.431, a machine 1.267 ->
        // 0.989; a quarter was better on the machine alone, and a lower specMax helped the car but not behind it). A quarter
        // since the user, 2026-12-18: "for rhea, we should make environment opacity 25%".
        double specStrength = 0.25;
        // The scene's lights' highlights made again for this view (XPU2_SESSION_RHEA_SPEC_LIGHTS; the user's machine,
        // 2026-12-16: its glossy floor's sheen and its metal's highlights, the rect lights' reflections, came out flat:
        // the environment alone is reflected again, and the cells' view-averaged highlights were left out): the hit
        // shaded as XPU2 shades it (CpuBackend::shade), each light (specLightPick of them, a sample each, a shadow ray)
        // through its glossy lobes. Added to the light the cells hold less their own highlights.
        bool specLights = false;
        int specLightPick = 4;
        // A first look lit as the scene lights it (XPU2_SESSION_RHEA_FIRST_LIGHT, the user, 2026-12-16: "shadows done
        // cheaper"): a surface the store does not know, which was its albedo lit from the camera, takes each light's
        // light (the environment's too: it is one of the plan's lights) with one shadow ray a sample, firstLightSamples
        // samples a light; past firstLightPick lights, that many picked at random a node, each weighed by the count.
        bool firstLight = false;
        int firstLightSamples = 1, firstLightPick = 4;
        double specBlur = 0.15;  // the reflection's blur (radians): the environment's filtered over it, a surface's cells as wide
        // The outlines smoothed by what covers them (XPU2_SESSION_RHEA_EDGE_RAYS; the user, 2026-12-23: "in some instances
        // Rhea previews can look jaggy"): a pixel beside another object, another depth or a crease is traced edgeRays times
        // more, for what each ray meets alone, and each takes the colour of the pixel about it that shows the same surface
        // there: an outline is as smooth as so many samples a pixel, no colour made for it but where a ray meets what no
        // pixel shows (a wire). In the place of FXAA, which guesses at outlines from the colours. 0: FXAA.
        int edgeRays = 0;
        double edgeCrease = 0.9;  // normals parted by more (cosine) are a crease
        // Not where the colours about the pixel part by no more than this (their square roots): an outline nobody sees.
        double edgeContrast = 0.04;
        // A drag's step (DESIGN.md 51; XPU2_SESSION_RHEA_STEP_HALF): of the pixels traced each (outlines, details), every
        // second one is shaded, a checkerboard; the others take the mean of those beside them that show the same surface,
        // where two of them do and their colours agree (within stepAgree, of their square roots), and are shaded as well
        // where they do not: what is sharp stays sharp, what is even costs half. 0: every one shaded.
        int stepHalf = 0;
        double stepAgree = 0.12;
        // The store keeps the light alone (ObjectStore::Options::lightOnly, DESIGN.md 50; XPU2_SESSION_RHEA_LIGHT): a hit's
        // colour is made here, from its own material (Matter): its diffuse colour times the store's light, its glow, what
        // its mirror direction meets and what a ray bent through it meets, traced for this view (meets), the scene's lights
        // in its broad reflections (glints). lightStrength: of the reflections; lightBounces: the reflections in a
        // reflection followed; lightPanes: the surfaces of glass a ray goes through; lightNarrow: the roughest reflection that
        // shows a light's own shape, a rougher one's lights sampled over its lobe (lightLobes directions).
        bool light = false;
        // Its points by the source the graphics card runs (rhea_light_core.h), on the CPU: to check the one by the other.
        bool lightCore = false;
        // And the fine grid's every node in one call of them, not coarse to fine (draw, wholeFine).
        bool lightWhole = true;
        // The light alone's background: the lights the camera sees looked up at each pixel (ObjectStore::beyond), in place of
        // the 256 by 128 map learned of the pictures shown (a photograph behind a car was a blur until the mouse was let go).
        // The map still where a volume lies before them (veils_).
        bool backdrop = true;
        double lightStrength = 1.0, lightNarrow = MatterBroad;
        int lightBounces = 1, lightPanes = 5, lightLobes = 6;
        int lightShow = 0;  // a part alone, to look at (XPU2_SESSION_RHEA_LIGHT_SHOW): 1 the store's light, 2 that on the diffuse colours, 3 the rest
        // A broad reflection (rougher than lightNarrow): the environment blurred by its own shape (RoughSky), as much of it
        // as stands open to this many rays over the lobe, and what the others meet (XPU2_SESSION_RHEA_LIGHT_SPREAD).
        int lightSpread = 4;
        // That light smoothed over the surface by this many a-trous passes (wideGrid), each node's rays then at a phase of
        // their own among sixteen (phaseOf); 0: every node's rays the same, nothing smoothed. An outline's pixels take it
        // from the grid beside them. The fine grid's coarser nodes (every second, every fourth) take two and four times
        // the rays: what they find is interpolated over the cells between them, and its noise with it.
        int lightWide = 4;
        // What those rays meet by its mesh's mean colours, the first hits' of a view (plainOf), not by a material of its own
        // at each: for reflections at least this rough (0: all of them; over 1: none).
        double lightPlain = 0.35;
        // A cell of the fine grid whose corners' colours part by more than this (their square roots, the broad reflections
        // left out: a texture, a narrow highlight) takes a ray a pixel, as across an outline. 0: by surfaces alone.
        double lightContrast = 0.12;
        // The details' points handed to the card in the order of their materials (sortDetails; XPU2_SESSION_RHEA_LIGHT_SORT).
        bool lightSorted = true;
        // A surface met in a reflection that no picture has shown yet: its light worked out there by this many rays toward
        // the environment, and one to each lamp's middle (guessLight), once a patch of it (guessAt). 0: its object's light
        // by the way it faces (a floor known by its shadow alone was dark all over).
        int lightGuess = 32;
        // And a view's own first hits the store has nothing for lit by it too, eased into what it has (lightGrid): a surface
        // the drag uncovers, or a scene's first picture. Off: by their object's mean light.
        bool lightFirst = true;
        // What the store has nothing for lit by a few rays a point, sent ahead of the points by a launch of their own and added
        // up by place over the steps: a shadow dithered at first, as in games, that settles while it is looked at (DESIGN.md
        // 59; rhea_light_core.h ownOf). Each node of the grid sends this many to its lamps, and this many about its normal; a
        // pixel between them one of each. Off: that light once a patch of eight pixels or more, by lightGuess rays.
        // When a light or an object moves, that table's cubes start again with so much of what they held (0: nothing), four rays'
        // at the most for a sun's: the old shadow leaves over a few steps, and the new one is less grainy.
        bool lightShadows = true;
        int lightShadowLamps = 4, lightShadowFar = 4;
        double lightShadowKeep = 0.5;
        // The area lights in reflections rougher than this by directions over the lobe (glints); in smoother ones by the
        // mirror direction alone, there or not (lightsAlong).
        double lightGlint = 0.08;
        bool lightGlints = true;
        // Lamps that together would add less than this much of a point's light to its highlights are passed over, and one small
        // against a reflection is looked for along its middle alone (the card's launch; 0: every lamp, every direction).
        double lightGlintLeast = 0.01;
        // The materials with nothing to read at a hit looked up by the angle they are seen at (by_angle.h).
        bool lightAngles = true;
        // Edges by object and crease (DESIGN.md 38; XPU2_SESSION_RHEA_OBJECT_EDGES): grid corners of different objects, or
        // whose normals part by more than creaseCos, are no smooth surface (their pixels traced each); the fills take a
        // node's colour from its own object; a ray's lookups from its object's cells (ObjectStore::Options::byObject).
        bool objectEdges = false;
        double creaseCos = 0.8;
        // The light smoothed over its surfaces (DESIGN.md 39; XPU2_SESSION_RHEA_SMOOTH): the fine grid's light, the cells'
        // albedo divided out where it is at least smoothFloor (else the colour itself), through smoothPasses a-trous passes
        // (rheastore::smoothNode) kept to a node's object, plane (smoothDepth, lifted depth's share), facing (normals' cosine
        // to smoothNormal) and light (smoothLight, luminance's share), then multiplied back. Where the fine grid is drawn as
        // one ring (a drag's step, the adaptive pass), on the card where it takes them (cardSmooth), else on the CPU.
        bool smooth = false;
        // Rhea Draft (DESIGN.md 42): black lines where MoonLightIPR's Draft draws them (rheastore::draftEdge: silhouettes,
        // objects' boundaries, creases), over the smoothed light (smooth, kept from crossing a line) times the surface's
        // colour; what the store does not know a flat fill (the first look's colour under a soft light), not the fill from
        // around. lineSamples: a pixel's fixed places, lineSamples x lineSamples; lineApart: the rays' spacing, which is the
        // line's width (pixels; 0: one pixel a 1100 of width, one at least; it was MoonLightIPR's two, and the user found
        // the lines too thick, 2026-11-28); lineColour: the ink (black: the user, 2026-11-28, tried a dark grey and wanted
        // black back); lineFade: lines fade with distance, full up to the view's median depth, none at lineFade times it (the
        // user: "when the outline moves away from the camera it should fade out"; 1 or less: no fade).
        bool draft = false;
        // The coarse first picture not shown where the store knows this share of it or more (the coarse nodes on a surface
        // or the environment, known with half confidence at least): the fine picture follows at once there, and the coarse
        // one only flashed (the user, 2026-11-28: "it always goes coarse for a split second even though the scene is
        // learned"). 0: always shown, as before.
        double skipCoarseKnown = 0.9;
        int lineSamples = 1;
        double lineApart = 0, lineCrease = 0.82, linePlane = 0.03;
        float lineColour[3] = {0, 0, 0};
        double lineFade = 3.0;
        // The lines' opacity (the user, 2026-11-28: "have the outlines be 50% percent transparent").
        float lineOpacity = 0.5f;
        // Rhea Draft's vector look (DESIGN.md 45; the user, 2026-11-28: "the radiance data look more like a vector
        // gradient", "specular highlights eliminative instead of additive", "white as areas that have no data"): each
        // object's light one smooth gradient over its normals (a first-order spherical-harmonic fit of its diffuse light
        // over its albedo, the LPE /rhea_diffuse, no highlight in it), eased from view to view; its highlights (the
        // reflectance the store learned times what is reflected toward this view) taking the colour toward paper; paper
        // where the store has nothing. vectorBands: the gradient stepped (0: smooth); paper: the paper's light;
        // highlightFrom: a highlight shows where the store's colour is this share over the gradient, whole at twice it.
        bool vector = true;
        // The hybrid look (the user, 2026-12-09: "the unseen aspects of the view is a vector gradient without outlines,
        // while the seen view is the radiance projection"): with vector on, a node the store knows keeps the store's own
        // light (the radiance projection), one it does not know takes its object's vector gradient, and one it knows a
        // little (found, not trusted) a mix by how well (hybridShare). No lines.
        bool hybrid = false;
        // The hybrid look's fade (the user, 2026-12-09: "it's not the confidence levels, but just the areas that aren't
        // learned is vector ... the radiance cache would just get blurred/fade into the vector gradient"): within this
        // many pixels of the part of its object the store has nothing for, a node's store light eases into the gradient
        // (hybridFadeGrid). 0: no fade, the store's light whole wherever it has any.
        float hybridFade = 32.0f;
        int vectorBands = 0;
        float paper = 1.0f;
        double highlightFrom = 0.3;
        // The user, 2026-11-28: "most of the colors look muddy and no real difference between them"; "have the similar
        // behavior like the outlines but get brighter as surfaces move away". vectorContrast: the gradient's light (grey:
        // its luminance, so the environment's tint no longer greys every object alike) raised to this power over the
        // view's light; vectorSaturation: each colour pushed from its luminance by this; vectorLift: how far toward paper
        // a surface goes at lineFade times the view's median depth (from none at the median).
        double vectorContrast = 1.4, vectorSaturation = 1.3, vectorLift = 0.6;
        // The user, 2026-11-28: "an intermediary step between rhea and unbiased xpu2 where rhea's vector slowly fades into
        // what we similarly had with the radiance cache, and the unbiased fades in". 0: the vector look; 1: the store's own
        // colours (and no lines). The session moves it from 0 to 1 at rest (XPU2_SESSION_RHEA_DRAFT_SETTLE), XPU2's samples
        // fading in over it; a move starts again at 0.
        float vectorMix = 0;
        // The user, 2026-11-28: "we need the shadows to look blurrier", "same thing with specular highlights in vector. we
        // can give shadows/specular a gaussian filtering". vectorBlur: a Gaussian's sigma over the vector look, in fine-grid
        // nodes (0: none): its shading and highlights softened, within an object, at about its depth, stopped at lines.
        double vectorBlur = 3.0;
        double vectorBlurCrease = 0.82;
        std::string vectorDebug;  // a file: the fine grid's nodes of each view written there (debugging the vector look)
        double vectorFloor = 0.35;  // a gradient's least: this share of its object's mean light (no black patches)
        // The vector look's textures posterized (posterized.h; the user, 2026-12-02: "a posterized 2d sdf preview during
        // rhea"): each material's diffuse colour baked once over its surface coordinates into at most posterLevels
        // colours with crisp edges (posterSize texels a side), taken at every node and, between nodes, at every pixel.
        // posterPerStep: the materials baked in one picture's making at most (the rest in the next).
        bool poster = true;
        int posterSize = 64, posterLevels = 4, posterPerStep = 2;
        bool vectorMaterialAlbedo = true;  // known nodes take the material's diffuse albedo, as fills do (vectorNode's colour)
        double vectorGlass = 0.75;  // glass and metal lifted to this share of a white surface's light (vectorNode)  // the cosine between normals the blur does not cross (lineCrease's)
        int smoothPasses = 3;
        double smoothDepth = 0.02, smoothNormal = 32, smoothLight = 0.25, smoothFloor = 0.02;
        unsigned threads = 8;
    };
    Options op;
    size_t specularRebuilt = 0;  // the last view's nodes whose specular light was made again (op.specular)
    size_t rays = 0, edgeRays = 0;
    unsigned stride = 0, stages = 0;
    double seconds = 0, firstSeconds = 0, unknown = 0;  // the view's time, its first picture's, the rays the store had nothing for
    // Of the rays' lookups: those that found colour only in cells too coarse to trust (o.known's rule), and their mean
    // number of sizes up (the log's why for unknown; the user's machine floor, 2026-12-16).
    double coarseOnly = 0, coarseUp = 0;
    // The rays given the first look (the store empty: the material's colour lit from the camera, or the environment's grey):
    // the store knew 1 - unknown - firstLooks of the view (rhea_cache.h's measure of a store taken back).
    double firstLooks = 0;
    bool coarseSkipped = false;  // the last view's coarse picture not shown (op.skipCoarseKnown)
    // Where the time went (seconds): the coarse grid's rays, its picture (sampled, blurred, written), the rings' grid rays,
    // their pictures (the edges' own rays among them), FXAA, and the stages shown (stage(): the session's part).
    // The light alone's parts (lightNode), one node in 16 timed: the material read, its reflections and what lies behind it
    // followed, the lights in its broad reflections; every thread's time together. And the rays its reflections took.
    RoughSky roughSky;  // the environment as rough surfaces see it (skyAlong)
    // Which of sixteen phases a raster place's rays over a lobe take: an ordered pattern of four by four, over the pixels
    // and over every coarser grid of them alike.
    static unsigned phaseOf(double x, double y) {
        static constexpr std::uint8_t Order[16] = {0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5};
        unsigned a = unsigned(std::max(0.0, x)), b = unsigned(std::max(0.0, y));
        for (int k = 0; k < 4 && !((a | b) & 1u); ++k) a >>= 1, b >>= 1;
        return Order[(b & 3u) * 4 + (a & 3u)];
    }
    static unsigned foldOf(double x, double y) {
        const unsigned both = unsigned(std::max(0.0, x)) | unsigned(std::max(0.0, y));
        unsigned k = 0;
        while (k < 8 && !((both >> k) & 1u)) ++k;
        return k;
    }
    double wideSeconds = 0;  // the broad reflections' light smoothed (wideGrid)
    mutable std::atomic<long long> matterNs{0}, meetsNs{0}, glintsNs{0}, meetsRays{0}, glintsRays{0};
    double coverSeconds = 0;  // the outlines' own rays (Options::edgeRays), the pixels smoothed and the rays that found no colour
    double coverFindSeconds = 0, coverTraceSeconds = 0;  // of it, finding those pixels, and their rays
    size_t covered = 0, coverShaded = 0;
    size_t stepShaded = 0, stepTaken = 0;  // the pixels traced each: those shaded, and those given their neighbours' colour (Options::stepHalf)
    double lightGridSeconds = 0, edgeShadeSeconds = 0;  // the grids' light put together (lightGrid), those pixels' shading
    double coarseRaySeconds = 0, coarsePictureSeconds = 0, ringRaySeconds = 0, ringPictureSeconds = 0, fxaaSeconds = 0, stageSeconds = 0;
    bool packetsUsed = false;
    // The graphics card's first hits (the session's, XPU2's launch mode 5): count rays at once into hits, each as the path
    // tracer's own; false where the card does not take them now (a frame's launches out), the CPU tracing them. A stage's
    // rays go to it together (the coarse grid, a ring, a ring's edges), the store's lookups staying on the CPU's threads
    // (the user, 2026-11-22: "have Rhea phase 1 use both gpu/cpu"). Empty: the CPU alone.
    // looks: each ray's lookup in the store's copy on the card (cardStore), where wanted (null: hits alone).
    std::function<bool(const surface::Ray*, size_t, resume::Hit*, xpu2::interactive::rheastore::Look*)> cardTrace;
    // cardTrace in two (the card's launch queued, then its hits waited for): the fine grid's rays, every ring's, sent once
    // the coarse grid is traced and traced while the coarse picture is made and shown. Either empty: the rings' rays as
    // they come.
    std::function<bool(const surface::Ray*, size_t, bool)> cardBegin;
    std::function<bool(resume::Hit*, xpu2::interactive::rheastore::Look*)> cardEnd;
    // The store's lookups on the card beside its first hits (DESIGN.md 37; XPU2_SESSION_RHEA_GPU_STORE): the session's
    // copy of the store brought up to date and this view's lookup settings sent; true where the card answers this view's
    // lookups (its hits' looks then used in place of the CPU's, the environment's and the specular light's own work
    // left to the CPU). Empty: the CPU's lookups.
    std::function<bool(const xpu2::interactive::rheastore::View&)> cardStore;
    size_t cardLooked = 0;  // the last view's hits whose colour the card looked up
    // The smoothing on the card (launch mode 6): nodes, light in and out, settings, passes; false where it does not take it.
    std::function<bool(const xpu2::interactive::rheastore::SmoothNode*, float*, const xpu2::interactive::rheastore::SmoothParams&, int)>
        cardSmooth;
    // Rhea Draft's lines on the card (launch mode 7): the chief rays' camera, the settings, a float a pixel out; false where
    // it does not take them (the CPU finds them).
    std::function<bool(const surface::Camera&, const xpu2::interactive::rheastore::LineSettings&, float*)> cardLines;
    // The light alone's points shaded on the card (Options::light, DESIGN.md 52; launch of its own, async_rhea.cu): a view's
    // settings and tables, raster places asked for; each one's parts, there until the next call; null where it does not take
    // them now (a frame's launches out, its program not made yet), the CPU shading them (lightNode). What is given next is
    // done by the calling thread while the card is at them; the last takes the answers as they come (GpuLane::rheaLight). Empty: the
    // CPU alone.
    using Taking = std::function<void(const xpu2::interactive::rhealight::Lit*, const unsigned*, const std::function<size_t(size_t)>&)>;
    // A picture that goes to the screen through a view transform: so many pixels of one row from x on, painted as soon as their colours stand, by
    // whichever thread laid them (an outline's again once it is smoothed). painted: all of the last picture's are. Empty: nobody asks.
    std::function<void(const float* rgb, unsigned x, unsigned y, unsigned count)> paint;
    bool painted = false;
    // A view drawn on the card whole, from its points' light on (cardStep, DESIGN.md 71; xpu2/interactive/step_card.h); none: here. cardTable:
    // the display's table, where its pictures go to the screen from there (drawnOnCard: ready to draw, rows top to bottom). onCard: the last view
    // was drawn so, and its picture is there alone (what the caller gave for it is not written).
    std::function<bool(xpu2::interactive::step::Given&, xpu2::interactive::step::Made&)> cardPicture;
    xpu2::interactive::step::Given::Table cardTable;
    const std::uint8_t* drawnOnCard = nullptr;
    bool onCard = false;
    size_t cardSteps = 0;
    std::string cardWhyNot;  // what of the last view was the processor's, in words (told once each)
    std::function<const xpu2::interactive::rhealight::Lit*(const xpu2::interactive::rhealight::Job&, const xpu2::interactive::rhealight::Ask*, size_t,
                                                           const std::function<void()>&, const Taking&)>
        cardLight;
    // What rays through raster places meet and no more, by the same program (the outlines'): there until the next call of
    // either; null: not taken.
    std::function<const xpu2::interactive::rhealight::Met*(const xpu2::interactive::rhealight::Job&, const xpu2::interactive::rhealight::Ask*, size_t)> cardMet;
    // The last view's: the points it shaded, its calls and their time.
    // The light that stands while lamps change (rhea/DESIGN.md 60; Realtime::lampsChanged): the store as it was before, those
    // lamps as they were then, and which of the scene's lights they are now. made, told: the numbers of its cells and of these
    // lamps (what is told of them stays as long as they are the same).
    struct Standing {
        const ObjectStore* store = nullptr;  // none: no light stands
        std::vector<xpu2::interactive::lights::Light> gone;
        std::vector<unsigned> goneAs, fresh;  // which of the scene's lights each of those is now (what it lights), and which are others now, or new
        std::uint64_t made = 0, told = 0;
        bool seen = true;  // no material was edited since: the colours some objects were seen in are still theirs
        // Or the store's own light where it lies on the card, while things in the view are pulled (rhea/DESIGN.md 73), and how many boxes there are
        // round these (StepCard::things): where they are, and with those where they were. None yet: the view as it stands.
        // (Or lamps were pulled, DESIGN.md 74: gone, goneAs, fresh and told are of those then.)
        bool here = false;
        unsigned boundsNow = 0, boundsAll = 0;
        bool lamps() const { return here && !boundsAll && !(gone.empty() && fresh.empty()); }
    } standing;
    // The picture that was on the screen before they were pulled, for a view drawn on the card to be laid on (step_given.h). laid: the last one was.
    xpu2::interactive::step::Given::Under under;
    bool laid = false;
    // Its points asked for again only where what moved comes by a way that their light came along (step_given.h); the ways kept, and room for how many.
    bool trails = true;
    unsigned legs = 0, legsMost = 0, nearMoved = 0;  // (nearMoved: the last view's nodes that what moved may shade, or be seen in)
    // Render Booleans pulled with the camera still (rhea/DESIGN.md 66): what the card said of each place is kept from one step's picture to
    // the next (Answers), and a place that shows what it showed is not shaded again. Set before a picture for it alone; 0: nothing is
    // kept, and what was goes; 1: kept from this picture on; 2: and what the last one kept stands.
    int keepsAnswers = 0;
    // A view for what the card keeps of it, which nobody is shown (Realtime::viewForCard): by the card or not at all; in launches of so many points, and given
    // up between two of them where leavesOff says so.
    bool cardAlone = false;
    size_t inPieces = 0;
    std::function<bool()> leavesOff;
    bool answersKept() const { return answered_; }
    void answersAreOnCard() { answered_ = answersOnCard_ = true; }
    void letGoAnswers() {
        for (Answers& a : answers_) a.letGo();
        answered_ = false;
    }
    size_t answersTaken = 0;  // the last view's points that were not shaded again
    size_t lightPoints = 0, lightCalls = 0;
    std::uint64_t lightRays = 0, lightMatters = 0;  // what the points took in all, and the most rays of one in each call added up
    unsigned lightLongest = 0;
    double lightSeconds = 0;
    double chosenSeconds = 0, besideSeconds = 0;  // its detail pixels chosen, and the rest of the picture made while they are shaded
    double lineSeconds = 0;  // the last view's lines, and whether the card found them
    bool linesOnCard = false;
    std::vector<float> lines;  // the last view's line coverage, a pixel each (op.draft)
    double smoothSeconds = 0;  // the last view's smoothing, and whether the card did it
    bool smoothedOnCard = false;
    // The last view's rays the card traced, and the time its calls took (rays out, launch, hits back; a begun launch's from
    // its end's wait alone).
    size_t cardRays = 0;
    double cardSeconds = 0;
    // The last view's CPU time in the rays' making (rows, rays), the hits' shading (the store's lookups), the fills.
    double rowsSeconds = 0, shadeSeconds = 0, fillSeconds = 0;
    // The last view's fine nodes interpolated, not traced (Options::adaptive), and its time choosing them.
    size_t interpolated = 0;
    double adaptSeconds = 0;

    // A view of the store through camera nv, by the scene's first hits: each pixel's colour (rgb), lifted depth w (-1 the
    // environment), depth (0 none), state (1 drawn, 2 filled from around it) and doubt (0 to 1). Streamed (the user,
    // 2026-11-22: "the reconstructions should be streamed. the user should be able to see the radial topology updating
    // in realtime"): stage() is called once the whole picture is there from the coarse grid, then after each ring of the
    // fine grid from the centre out; false from it stops the drawing where it stands (the next move has come).
    // How many pixels a view of so many has to a node of its grid, for so many rays at the most.
    static unsigned strideFor(size_t pixels, size_t rays) { return unsigned(std::max(1.0, std::ceil(std::sqrt(double(pixels) / double(std::max<size_t>(rays, 1000)))))); }
    bool draw(const View& nv, const async::CpuScene& scene, const ObjectStore& store, unsigned w, unsigned h, std::vector<float>& color,
              std::vector<double>& outW, std::vector<float>& outDepth, std::vector<std::uint8_t>& state, std::vector<float>& doubt,
              const std::function<bool()>& stage = {}) {
        using Clock = std::chrono::steady_clock;
        const auto began = Clock::now();
        auto since = [](Clock::time_point t) { return std::chrono::duration<double>(Clock::now() - t).count(); };
        StepLaps& lap = stepLaps();
        const size_t n = size_t(w) * h;
        answering_ = std::exchange(keepsAnswers, 0), answersTaken = 0;
        if (!answering_ && answered_) letGoAnswers();
        rays = edgeRays = 0, stages = 0, unknown = 0, firstSeconds = 0, firstLooks = 0, painted = laid = false;
        coarseRaySeconds = coarsePictureSeconds = ringRaySeconds = ringPictureSeconds = fxaaSeconds = stageSeconds = coverSeconds = 0;
        covered = coverShaded = stepShaded = stepTaken = 0, lightGridSeconds = edgeShadeSeconds = 0;
        if (op.light && scene.plan) roughSky.update(*scene.plan, std::max(1u, op.threads), op.lightShadows);
        lap("sky");
        if (op.light && scene.plan && op.lightAngles) angles.update(scene.plan, std::max(1u, op.threads));
        lap("angles");
        lamps_ = false;
        if (scene.plan)
            for (const auto& l : scene.plan->lights) lamps_ = lamps_ || l.type != xpu2::interactive::lights::Env;
        if (op.light && (plainStale || plains_ != scene.plan->meshes.size())) plainFresh(scene.plan->meshes.size()), plainStale = false, toldStale_ = true, ++plainMade_;
        if (op.light && op.lightGuess > 0) guessFresh(*scene.plan, store);
        lap("tables");
        matterNs = 0, meetsNs = 0, glintsNs = 0, meetsRays = 0, glintsRays = 0, wideSeconds = 0, softFrom_ = nullptr;
        cardRays = 0, cardSeconds = 0, rowsSeconds = shadeSeconds = fillSeconds = 0, interpolated = 0, adaptSeconds = 0;
        lightPoints = lightCalls = 0, lightSeconds = 0, lightRays = lightMatters = 0, lightLongest = 0;
        coverFindSeconds = coverTraceSeconds = chosenSeconds = besideSeconds = 0;
        if (!w || !h) return false;
        const double angle = ObjectStore::pixelAngle(nv);
        if (!(angle > 0)) return false;
        const unsigned threads = std::max(1u, op.threads);
        const double cx = 0.5 * w, cy = 0.5 * h, half = std::sqrt(cx * cx + cy * cy);
        stride = strideFor(n, op.rays);
        const unsigned S = stride * 4;
        strideFold_ = int(foldOf(stride, stride));
        shownReady_ = false;
        // Packets where every mesh is triangles: the curves' and points' own intersectors take one ray at a time.
        packetsUsed = op.packets && trianglesAlone(scene);
        std::atomic<size_t> traced{0}, empty{0}, edge{0}, looked{0}, specularMade{0}, coarseFound{0}, coarseUps{0};
        // A hit's colour from the store (or the environment's), into a node: trusted where the store's cells about it hold
        // it (op.trust, op.trustUp), else weighed little in the interpolation. The store empty (realtime's first frame):
        // the first look, the hit's material colour lit from the camera.
        const bool firstLook = op.firstLook && store.empty() && !op.light;
        if (op.draft && !op.hybrid && !op.light) findLines(nv, scene, w, h, threads);
        else lines.clear();
        // The card's copy of the store, where it answers this view's lookups (not the albedo composite's finer table).
        bool cardLooks = false;
        cardLooked = 0;
        if (cardStore && cardTrace && !store.op.albedo && !store.cardSlots().empty()) {
            xpu2::interactive::rheastore::View sv;
            store.cardView(sv);
            sv.lookupUp = op.lookupUp, sv.angle = angle, sv.kind = int(nv.kind), sv.parts = !op.light && (op.specular || op.vector) ? 1 : 0;
            for (int i = 0; i < 4; ++i)
                for (int j = 0; j < 4; ++j) sv.toCamera[i][j] = nv.toCamera[i][j];
            const D3 f = nv.focal();
            sv.fp[0] = f.x, sv.fp[1] = f.y, sv.fp[2] = f.z;
            cardLooks = cardStore(sv);
        }
        // The light alone's points shaded together (cardLight, or the card's source on the CPU). By the card where it has the
        // store's cells, or where there is none: a scene that gives off its light and reflects none (a photo scan worn as
        // luminosity) teaches the store the environment alone, never a cell, and every step was the CPU's: 0.3 to 0.5 s each on
        // the user's cloister (2026-12-25).
        lightTogether_ = op.light && scene.plan && (op.lightCore || (cardLight && (cardLooks || store.cardSlots().empty())));
        lap("store's view");
        if (lightTogether_) lightJob(nv, scene, store, angle), rankMeshes(*scene.plan);
        lap("light's job");
        backdrop_ = op.light && op.backdrop && scene.plan && ObjectStore::seesBeyond(*scene.plan, nv.lens(), angle);
        skyPlaces_.of = nullptr;
        if (backdrop_) veils_.of(scene.volumes);
        if (lampsStale || !(op.light && op.backdrop && scene.plan)) lampsSeen_.forget(), lampsStale = false;
        bool looksForLamps = true;
        auto lookForLamps = [&] {
            if (!std::exchange(looksForLamps, false)) return;
            if (!(op.light && op.backdrop && scene.plan)) lampsSeen_.lamps.clear();
            else
                lampsSeen_.look(nv, scene.plan->lights, w, h, [](const surface::Ray& r) { return ObjectStore::widthOf(r); },
                                [&](size_t count, const auto& row) { parallel(threads, count, row); });
        };
        // Coarse to fine (op.adaptive) where the fine grid is drawn as one ring (a drag's step): its nodes chosen as the
        // blocks ask, so its rays are not sent ahead.
        const bool oneRing = op.adaptive && std::max(1u, op.rings) == 1 && S == 4 * stride;
        // The light alone's points shaded together: every node of the fine grid in one call, its every fourth the coarse
        // grid's. A call lasts as long as its longest point's rays one after another, so the coarse grid's 2,700 points and
        // the three rounds of nodes asked for after it took most of what the whole grid's 41,000 do (DESIGN.md 52).
        const bool wholeFine = oneRing && lightTogether_ && op.lightWhole;
        wholeFine_ = wholeFine;
        // (A grid shaded whole: looked for while the card is at it. No picture is written before it is back.)
        gridMeanwhile_ = nullptr;
        if (wholeFine) gridMeanwhile_ = lookForLamps;
        else lookForLamps();
        lap("lamps seen");
        onCard = false, drawnOnCard = nullptr;
        if (wholeFine && cardPicture && cardStep(nv, scene, store, w, h, threads, angle, lookForLamps)) {
            seconds = since(began);
            return true;
        }
        if (cardAlone) return false;
        if (wholeFine) color.resize(n * 3), outW.resize(n), outDepth.resize(n), state.resize(n), doubt.resize(n);  // (each pixel is written below)
        else color.assign(n * 3, 0.0f), outW.assign(n, -1.0), outDepth.assign(n, 0.0f), state.assign(n, 2), doubt.assign(n, 1.0f);
        lap("memory");
        std::atomic<size_t> lookedOnCard{0};
        using Look = xpu2::interactive::rheastore::Look;
        // Where a hit lies: its object, its depth, its normal toward the camera; no colour yet.
        auto place = [&](const resume::Hit& hit, Node& o) {
            if (hit.geom == ~0u) {
                o.kind = 2;
                return;
            }
            o.kind = 1;
            o.obj = hit.geom + 1;
            const double d = nv.depthOf(nv.camera(hit.point));
            o.depth = float(d), o.w = nv.wOf(d);
            const D3 nn = nv.toward(D3{hit.normal.x, hit.normal.y, hit.normal.z}, hit.point);
            o.n[0] = float(nn.x), o.n[1] = float(nn.y), o.n[2] = float(nn.z);
        };
        auto shade = [&](const async::CpuBackend& backend, const surface::Ray& ray, const resume::Hit& hit, Node& o, const Look* look = nullptr) {
            if (hit.geom == ~0u) {
                o.kind = 2;
                if (backdrop_ && !veils_.before(ray)) ObjectStore::beyond(*scene.plan, ray, o.rgb), o.known = true;
                else o.known = store.skyAt(D3{ray.direction.x, ray.direction.y, ray.direction.z}, o.rgb);
                // (The light alone: what no picture has shown of the environment, its lights' own.)
                if (!o.known && op.light && scene.plan) o.known = ObjectStore::environment(*scene.plan, ray.origin, ray.direction, o.rgb);
                o.conf = o.known ? 1.0f : 0.0f, o.weight = o.known ? 1.0f : 0.0f;
                if (!o.known && firstLook) o.rgb[0] = o.rgb[1] = o.rgb[2] = 0.5f, o.known = true, o.weight = 1.0f, looked.fetch_add(1, std::memory_order_relaxed);
                return;
            }
            o.kind = 1;
            o.obj = hit.geom + 1;
            const double d = nv.depthOf(nv.camera(hit.point));
            o.depth = float(d), o.w = nv.wOf(d);
            const D3 nn = nv.toward(D3{hit.normal.x, hit.normal.y, hit.normal.z}, hit.point);
            o.n[0] = float(nn.x), o.n[1] = float(nn.y), o.n[2] = float(nn.z);
            int up = 0;
            ObjectStore::Parts parts;
            const double foot = ObjectStore::footprint(nv, angle, d);
            bool found;
            if (look) {  // the card's lookup (rhea_store_core.h: ObjectStore::lookup's arithmetic)
                found = look->found != 0;
                for (int ch = 0; ch < 3; ++ch) {
                    o.rgb[ch] = look->rgb[ch];
                    parts.colour[ch] = look->rgb[ch], parts.diffuse[ch] = look->diffuse[ch], parts.emission[ch] = look->emission[ch];
                    parts.specular[ch] = look->specular[ch], parts.reflected[ch] = look->reflected[ch];
                }
                o.conf = look->conf, up = look->up, parts.share = look->share, o.learned = look->learned;
                for (int ch = 0; ch < 3; ++ch) parts.albedo[ch] = look->albedo[ch];
                lookedOnCard.fetch_add(1, std::memory_order_relaxed);
            } else
                found = store.lookup(hit.point, nn, D3{ray.direction.x, ray.direction.y, ray.direction.z}, foot, o.rgb, o.conf, &up, op.lookupUp,
                                     o.obj, op.specular || op.smooth || op.draft || op.vector ? &parts : nullptr, &o.learned);
            if (op.light) {
                lightNode(scene, backend, store, ray, hit, nn, foot, found, o);
                return;
            }
            o.known = found && (up <= 1 || (up <= op.trustUp && o.conf >= op.trust));
            if (found && !o.known) coarseFound.fetch_add(1, std::memory_order_relaxed), coarseUps.fetch_add(size_t(up), std::memory_order_relaxed);
            if (found)
                for (int ch = 0; ch < 3; ++ch) o.a[ch] = parts.albedo[ch];
            // The vector look's albedo: the material's own diffuse one, as a fill takes below. The store's is the render's
            // albedo, its specular lobes too: a glossy floor's known nodes came out brighter than its unknown ones beside
            // them, a staircase along the store's cells (the coffee maker's floor, 2026-11-29).
            if (found && op.vector && op.vectorMaterialAlbedo) {
                surface::Lambert l{};
                backend.material(hit, ray, l);
                o.a[0] = l.albedo.x, o.a[1] = l.albedo.y, o.a[2] = l.albedo.z;
            }
            // The specular light made again for this view: the reflectance the cells saw times the light reflected now.
            // Decoupled (op.specDecouple, the user 2026-12-16: "some of the reflection/specular is baked into it, which needs
            // to be decoupled as well"): the specular light the cells saw is never shown as it was; the rest of their light,
            // plus the reflectance (held to specMax) times the light reflected now, or no specular light where that is not
            // known. Coupled, a cell that knew too little of its reflection, or whose reflectance passed specMax (a
            // metallic paint's flakes, a highlight's fireflies), kept the colour as seen: the Cobra's paint sparkled with
            // highlights of other views.
            if (found && op.specular && op.specDecouple && store.viewDependent() && scene.plan) {
                float now[3];
                const bool known = store.reflectedAt(backend, *scene.plan, ray, hit, foot, op.specBlur, op.specTrace, now);
                // The base: the cells' diffuse light and emission (the /rhea_diffuse output's), clean of every highlight seen,
                // whether its reflection was known or not; the colour less the specular light where there is none.
                const bool clean = parts.diffuse[0] >= 0 && parts.diffuse[1] >= 0 && parts.diffuse[2] >= 0;
                for (int ch = 0; ch < 3; ++ch) {
                    const double rest = clean ? double(parts.diffuse[ch]) + parts.emission[ch]
                                              : std::max(0.0, double(parts.colour[ch]) - parts.specular[ch]);
                    const double k = reflectance(parts, ch, op.specMax);
                    o.rgb[ch] = float(rest + (known ? op.specStrength * k * now[ch] : 0.0));
                }
                double lit[3];
                if (op.specLights && litSpecular(scene, backend, ray, hit, lit))
                    for (int ch = 0; ch < 3; ++ch) o.rgb[ch] += float(lit[ch]);
                specularMade.fetch_add(1, std::memory_order_relaxed);
            } else if (found && op.specular && parts.share >= op.specShare && scene.plan) {
                const double spec = parts.specular[0] + parts.specular[1] + parts.specular[2];
                const double all = parts.colour[0] + parts.colour[1] + parts.colour[2];
                float now[3];
                if (spec > 0.02 * all + 1e-4 && store.reflectedAt(backend, *scene.plan, ray, hit, foot, op.specBlur, op.specTrace, now)) {
                    for (int ch = 0; ch < 3; ++ch) {
                        // A reflectance past specMax is no mirror's (light through glass, a rough lobe): kept as seen.
                        const double k = parts.reflected[0] + parts.reflected[1] + parts.reflected[2] > 3e-4 ? reflectance(parts, ch, 1e30) : -1.0;
                        const double rest = std::max(0.0, double(parts.colour[ch]) - parts.specular[ch]);
                        o.rgb[ch] = float(k >= 0 && k <= op.specMax ? rest + op.specStrength * k * now[ch] : parts.colour[ch]);
                    }
                    // The lights' highlights for this view (specLights), where the cells' own were taken out.
                    double lit[3];
                    if (op.specLights && litSpecular(scene, backend, ray, hit, lit))
                        for (int ch = 0; ch < 3; ++ch) {
                            const double was = parts.reflected[ch], k = parts.reflected[0] + parts.reflected[1] + parts.reflected[2] > 3e-4 ? reflectance(parts, ch, 1e30) : -1.0;
                            if (k >= 0 && k <= op.specMax) o.rgb[ch] += float(lit[ch]);
                            (void)was;
                        }
                    specularMade.fetch_add(1, std::memory_order_relaxed);
                }
            }
            for (int ch = 0; ch < 3; ++ch) o.raw[ch] = o.rgb[ch];
            // The vector look's diffuse light (the LPE /rhea_diffuse the cells keep), and the ray's direction.
            if (op.vector) {
                o.d[0] = ray.direction.x, o.d[1] = ray.direction.y, o.d[2] = ray.direction.z;
                if (found && store.viewDependent())
                    for (int ch = 0; ch < 3; ++ch) o.dif[ch] = parts.diffuse[ch];
            }
            o.weight = o.known ? 1.0f : found ? float(0.25 * std::max(0.0f, o.conf) / (1.0 + std::max(0, up - op.trustUp))) : 0.0f;
            // A surface the store does not know: lit by the scene's lights where firstLight is on, in every view (filled
            // from the known around it otherwise, fillNodes, whose light behind a car turned 120 degrees was another
            // surface's); the first look alone otherwise.
            if ((!found && (firstLook || op.firstLight)) || (op.draft && !o.known)) {
                surface::Lambert l{};
                backend.material(hit, ray, l);
                o.a[0] = l.albedo.x, o.a[1] = l.albedo.y, o.a[2] = l.albedo.z;
                const double dl = std::sqrt(double(ray.direction.x) * ray.direction.x + double(ray.direction.y) * ray.direction.y +
                                            double(ray.direction.z) * ray.direction.z);
                const double nl = std::sqrt(nn.x * nn.x + nn.y * nn.y + nn.z * nn.z);
                const double facing = dl > 0 && nl > 0 ? std::fabs(nn.x * ray.direction.x + nn.y * ray.direction.y + nn.z * ray.direction.z) / (dl * nl) : 1.0;
                const double lit = 0.35 + 0.65 * facing;
                const double base[3] = {l.albedo.x, l.albedo.y, l.albedo.z};
                // A dark material (black paint, glass, water, metal: next to no diffuse colour) keeps its own darkness, its
                // shape read from the sky reflected at grazing angles (Schlick's Fresnel from a dielectric's 4%): the
                // store's sky in the mirror direction where it has it, else a pale grey. It was clay grey, which "doesn't
                // look good" (the user, 2026-11-22, of a black car). Light materials as they were: a floor's far
                // grazing part kept its own colour, not the sky's.
                const double lum = 0.2126 * base[0] + 0.7152 * base[1] + 0.0722 * base[2];
                const double dark = std::clamp((0.3 - lum) / 0.2, 0.0, 1.0);
                double sheen[3] = {0, 0, 0};
                if (dark > 0 && dl > 0 && nl > 0) {
                    const double c = 1.0 - std::min(1.0, facing), c2 = c * c;
                    const double fresnel = 0.04 + 0.96 * c2 * c2 * c;
                    const D3 d{ray.direction.x / dl, ray.direction.y / dl, ray.direction.z / dl}, nh{nn.x / nl, nn.y / nl, nn.z / nl};
                    const double dn = d.x * nh.x + d.y * nh.y + d.z * nh.z;
                    const D3 mirror{d.x - 2 * dn * nh.x, d.y - 2 * dn * nh.y, d.z - 2 * dn * nh.z};
                    float sky[3] = {0.6f, 0.6f, 0.62f};
                    store.skyAt(mirror, sky);
                    for (int ch = 0; ch < 3; ++ch) sheen[ch] = dark * fresnel * sky[ch];
                }
                o.rgb[0] = float(base[0] * lit + sheen[0] + l.emission.x), o.rgb[1] = float(base[1] * lit + sheen[1] + l.emission.y),
                o.rgb[2] = float(base[2] * lit + sheen[2] + l.emission.z);
                if (op.firstLight && scene.plan && !scene.plan->lights.empty()) {
                    double irr[3];
                    if (firstLit(scene, backend, ray, hit, irr))
                        for (int ch = 0; ch < 3; ++ch) o.rgb[ch] = float(base[ch] * irr[ch] / 3.14159265358979 + sheen[ch] + (&l.emission.x)[ch]);
                }
                o.known = true, o.weight = 1.0f, o.conf = 0.0f, o.fill = true;
                // Rhea Draft: lit as the view is (lightFills), here where every fill is made, a grid node's and a pixel's
                // own ray's alike (the pixels between nodes stayed dark when only the nodes were, 2026-11-28).
                if (op.draft && draftLightSet_) {
                    const float* lightHere = fillLight(o.obj);
                    for (int ch = 0; ch < 3; ++ch) o.rgb[ch] *= lightHere[ch];
                    o.fillLit = true;
                }
                looked.fetch_add(1, std::memory_order_relaxed);
            }
#if RHEA_POSTER
            if (op.vector && op.poster) posterAt(scene, backend, ray, hit, o);
#endif
        };
        // Rays through raster places (x, y), each node shaded: four at a time where packets may be used. Adds the rays and
        // those the store had nothing for to the counts (once a row: one atomic each, not one a ray).
        auto shadeAll = [&](Batch& b) {
            async::CpuBackend backend{scene};
            surface::Ray ray4[4];
            Node* to4[4];
            int k = 0;
            size_t made = 0, unknownHere = 0;
            auto flush = [&] {
                resume::Hit hits[4];
                if (packetsUsed && k > 1) trace4(scene, backend, ray4, k, hits);
                else
                    for (int q = 0; q < k; ++q) hits[q] = backend.trace(ray4[q]);
                for (int q = 0; q < k; ++q) {
                    shade(backend, ray4[q], hits[q], *to4[q]);
                    ++made;
                    if (!to4[q]->known) ++unknownHere;
                }
                k = 0;
            };
            for (size_t i = 0; i < b.to.size(); ++i) {
                surface::Ray ray;
                if (!nv.ray(b.x[i], b.y[i], ray)) {
                    b.to[i]->kind = 3;
                    continue;
                }
                ray.mask = 1u;
                ray4[k] = ray, to4[k] = b.to[i], ++k;
                if (k == 4) flush();
            }
            if (k) flush();
            traced.fetch_add(made, std::memory_order_relaxed);
            empty.fetch_add(unknownHere, std::memory_order_relaxed);
        };
        // Every row's rays on the card at once (cardTrace), each row then shaded on a CPU thread (the store's lookups). False
        // where the card did not take them: the caller's rows then traced on the CPU (shadeAll), as before.
        // Each row's rays made (nv.ray; a place with none, kind 3), all of them into one list (flat), each row's first at at.
        auto makeRays = [&](std::vector<Batch>& rowsOf, std::vector<surface::Ray>& flat, std::vector<size_t>& at) -> size_t {
            const auto t = Clock::now();
            parallel(threads, rowsOf.size(), [&](size_t r) {
                Batch& b = rowsOf[r];
                b.rays.clear(), b.rto.clear();
                for (size_t i = 0; i < b.to.size(); ++i) {
                    surface::Ray ray;
                    if (!nv.ray(b.x[i], b.y[i], ray)) {
                        b.to[i]->kind = 3;
                        continue;
                    }
                    ray.mask = 1u;
                    b.rays.push_back(ray), b.rto.push_back(b.to[i]);
                }
            });
            at.assign(rowsOf.size() + 1, 0);
            for (size_t r = 0; r < rowsOf.size(); ++r) at[r + 1] = at[r] + rowsOf[r].rays.size();
            flat.resize(at.back());
            parallel(threads, rowsOf.size(), [&](size_t r) { std::copy(rowsOf[r].rays.begin(), rowsOf[r].rays.end(), flat.begin() + at[r]); });
            rowsSeconds += since(t);
            return at.back();
        };
        // Each row's nodes shaded from their hits (a row a CPU thread): the store's lookups.
        auto shadeHits = [&](std::vector<Batch>& rowsOf, const std::vector<surface::Ray>& rays, const std::vector<resume::Hit>& hits,
                             const std::vector<size_t>& at, const std::vector<Look>* looks = nullptr) {
            const auto t = Clock::now();
            parallel(threads, rowsOf.size(), [&](size_t r) {
                async::CpuBackend backend{scene};
                size_t unknownHere = 0;
                for (size_t k = at[r]; k < at[r + 1]; ++k) {
                    Node& o = *rowsOf[r].rto[k - at[r]];
                    shade(backend, rays[k], hits[k], o, looks ? &(*looks)[k] : nullptr);
                    if (!o.known) ++unknownHere;
                }
                traced.fetch_add(at[r + 1] - at[r], std::memory_order_relaxed);
                empty.fetch_add(unknownHere, std::memory_order_relaxed);
            });
            shadeSeconds += since(t);
        };
        auto shadeOnCard = [&](std::vector<Batch>& rowsOf) -> bool {
            if (!cardTrace || rowsOf.empty()) return false;
            const size_t count = makeRays(rowsOf, cardRays_, rowAt_);
            if (!count) return true;
            cardHits_.resize(count);
            if (cardLooks) cardLooks_.resize(count);
            const auto sent = Clock::now();
            if (!cardTrace(cardRays_.data(), count, cardHits_.data(), cardLooks ? cardLooks_.data() : nullptr)) return false;
            cardSeconds += since(sent);
            cardRays += count;
            shadeHits(rowsOf, cardRays_, cardHits_, rowAt_, cardLooks ? &cardLooks_ : nullptr);
            return true;
        };
        // A node from its point shaded together; what met nothing, the environment's as ever, and what the card does not
        // read, by the CPU. False: the camera has no ray there.
        auto fromLit = [&](const async::CpuBackend& backend, const xpu2::interactive::rhealight::Lit& l, Node& o) -> bool {
            if (l.geom == xpu2::interactive::rhealight::NoRay) {
                o.kind = 3;
                return false;
            }
            surface::Ray ray;
            if (l.geom != ~0u && !(l.flags & xpu2::interactive::rhealight::Undone)) takeLit(nv, l, o);
            else if (nv.ray(o.at[0], o.at[1], ray)) {
                ray.mask = 1u;
                shade(backend, ray, l.geom == ~0u ? resume::Hit{} : backend.trace(ray), o, nullptr);
            }
            return true;
        };
        // The light alone's points traced and shaded in one call (shadeTogether).
        auto shadeLight = [&](std::vector<Batch>& rowsOf) -> bool {
            if (!lightTogether_) return false;
            Lits lits;
            if (!shadeTogether(nv, scene, rowsOf, w, h, threads, lits)) {
                lightTogether_ = false;  // (this view's others neither)
                return false;
            }
            const auto t = Clock::now();
            Tally tally;
            std::atomic<bool> short_{false};
            // (Of the fine grid whole: what lightGrid asks of its nodes first, while they are at hand.)
            const bool gathers = wholeFine_ && askBlocks_ == fine.gw && askRows_ == fine.gh;
            if (gathers) wide_.lay(int(fine.gw), int(fine.gh), std::clamp(op.lightWide, 0, WideLight::MostPasses));
            std::atomic<bool> broad{false}, unseen{false};
            parallel(threads, rowsOf.size(), [&](size_t r) {
                async::CpuBackend backend{scene};
                size_t made = 0, unknownHere = 0;
                Tally::Row row;
                bool shortHere = false, broadHere = false, unseenHere = false;
                for (size_t k = 0; k < rowsOf[r].to.size(); ++k) {
                    Node& o = *rowsOf[r].to[k];
                    const xpu2::interactive::rhealight::Lit& l = lits[askPlace(r, k)];
                    row.add(l);
                    const bool there = fromLit(backend, l, o);
                    if (gathers) broadHere = wideFrom(o, int(k), int(r)) || broadHere, unseenHere = unseenHere || (o.kind == 1 && o.obj && !hybridSeen(o));
                    if (!there) continue;
                    ++made;
                    if (!o.known) ++unknownHere;
                    shortHere = shortHere || ((o.kind == 1 || o.kind == 2) && o.weight < 1);
                }
                if (shortHere) short_.store(true, std::memory_order_relaxed);
                if (broadHere) broad.store(true, std::memory_order_relaxed);
                if (unseenHere) unseen.store(true, std::memory_order_relaxed);
                tally.add(row);
                traced.fetch_add(made, std::memory_order_relaxed);
                empty.fetch_add(unknownHere, std::memory_order_relaxed);
            });
            tallied(tally);
            wholeNodes_ = !short_.load();
            gathered_ = gathers && !unseen.load(), broad_ = broad.load();
            shadeSeconds += since(t);
            return true;
        };
        // Each row's rays traced and shaded: on the card where it takes them, else on the CPU a row a thread.
        auto shadeRows = [&](std::vector<Batch>& rowsOf) {
            wholeNodes_ = false;
            if (shadeLight(rowsOf)) return;
            if (shadeOnCard(rowsOf)) return;
            const auto t = Clock::now();
            parallel(threads, rowsOf.size(), [&](size_t r) { shadeAll(rowsOf[r]); });
            shadeSeconds += since(t);  // the CPU's tracing with its shading
        };
        auto radius = [&](double x, double y) { return std::sqrt((x - cx) * (x - cx) + (y - cy) * (y - cy)); };
        // A grid's nodes between two radii into rows (rowsOf, a batch each).
        auto ringRows = [&](Grid& g, double from, double to, std::vector<Batch>& rowsOf) {
            const auto t = Clock::now();
            rowsOf.resize(g.gh);
            parallel(threads, g.gh, [&](size_t j) {
                Batch& b = rowsOf[j];
                b.clear();
                for (unsigned i = 0; i < g.gw; ++i) {
                    const double x = std::min<double>(double(i) * g.step, w - 1) + 0.5, y = std::min<double>(double(j) * g.step, h - 1) + 0.5;
                    const double r = radius(x, y);
                    if (r < from || r >= to) continue;
                    b.add(x, y, &g.nodes[j * g.gw + i]);
                }
            });
            rowsSeconds += since(t);
        };
        // The fine grid's rays, every ring's, on the card ahead (cardBegin): sent once the coarse grid is traced, traced
        // while the coarse picture is made and shown, waited for at the first ring (fineEnd). fineAt_: each fine node's
        // ray and hit in fineRays_ and fineHits_ (-1: none, its kind 3).
        bool fineAhead = false, fineWaiting = false;
        auto fineEnd = [&]() -> bool {
            if (fineWaiting) {
                const auto t = Clock::now();
                fineWaiting = false;
                if (!cardEnd(fineHits_.data(), cardLooks ? fineLooks_.data() : nullptr)) fineAhead = false;
                cardSeconds += since(t);
            }
            return fineAhead;
        };
        // (A view stopped before the first ring still waits for the card's launch: its buffers are the next one's.)
        struct WaitForCard {
            const std::function<bool()> end;
            ~WaitForCard() { end(); }
        } waitForCard{[&] { return fineEnd(); }};
        auto sendFine = [&] {
            if (!cardBegin || !cardEnd) return;
            layGrid(fine, stride, w, h, threads);
            ringRows(fine, 0.0, 1e30, fineRows_);
            const size_t count = makeRays(fineRows_, fineRays_, fineRowAt_);
            if (!count) return;
            fineHits_.resize(count);
            if (cardLooks) fineLooks_.resize(count);
            const auto sent = Clock::now();
            if (!cardBegin(fineRays_.data(), count, cardLooks)) return;
            cardSeconds += since(sent);
            cardRays += count;
            fineAt_.assign(fine.nodes.size(), -1);
            parallel(threads, fineRows_.size(), [&](size_t r) {
                const Batch& b = fineRows_[r];
                for (size_t k = 0; k < b.rto.size(); ++k) fineAt_[size_t(b.rto[k] - fine.nodes.data())] = std::int64_t(fineRowAt_[r] + k);
            });
            fineAhead = fineWaiting = true;
        };
        // A grid's nodes traced between two radii, a row at a time, then those the store had nothing for filled from the
        // known around them. The fine grid's from the card's hits ahead where they were sent (sendFine).
        auto trace = [&](Grid& g, double from, double to) {
            ringRows(g, from, to, rows_);
            if (&g == &fine && fineAhead && fineEnd()) {
                const auto t = Clock::now();
                parallel(threads, rows_.size(), [&](size_t r) {
                    async::CpuBackend backend{scene};
                    size_t made = 0, unknownHere = 0;
                    for (Node* o : rows_[r].to) {
                        const std::int64_t k = fineAt_[size_t(o - fine.nodes.data())];
                        if (k < 0) continue;  // no ray there (its kind 3)
                        shade(backend, fineRays_[size_t(k)], fineHits_[size_t(k)], *o, cardLooks ? &fineLooks_[size_t(k)] : nullptr);
                        ++made;
                        if (!o->known) ++unknownHere;
                    }
                    traced.fetch_add(made, std::memory_order_relaxed);
                    empty.fetch_add(unknownHere, std::memory_order_relaxed);
                });
                shadeSeconds += since(t);
            } else
                shadeRows(rows_);
            const auto t = Clock::now();
            // (A grid shaded whole, every node with a colour of its own: nothing to fill.)
            if (!(wholeFine && wholeNodes_)) fillNodes(g, op.fillDepth, op.objectEdges);
            fillSeconds += since(t);
        };
        // Two surface nodes on one object and no crease between them (bareAlike).
        auto oneSurface = [&](const Node* a, const Node* b) { return bareAlike(bareOf(*a), bareOf(*b)); };
        // Whether a cell's four corners are one smooth surface (or the environment).
        auto smoothCell = [&](const std::array<const Node*, 4>& c) {
            const Bare b[4] = {bareOf(*c[0]), bareOf(*c[1]), bareOf(*c[2]), bareOf(*c[3])};
            return smoothBare(b[0], b[1], b[2], b[3]);
        };
        // Each pixel's colour from a grid: bilinear between its cell's corners; smooth: they are one smooth surface.
        auto sample = [&](const Grid& g, unsigned x, unsigned y, Pixel& p, bool* smoothOut) {
            const auto c = corners(g, x, y);
            const unsigned i = x / g.step, j = y / g.step;
            const double x0 = double(i) * g.step, x1 = std::min<double>(double(i + 1) * g.step, w - 1);
            const double y0 = double(j) * g.step, y1 = std::min<double>(double(j + 1) * g.step, h - 1);
            const double tx = x1 > x0 ? std::clamp((x - x0) / (x1 - x0), 0.0, 1.0) : 0.0, ty = y1 > y0 ? std::clamp((y - y0) / (y1 - y0), 0.0, 1.0) : 0.0;
            const double wt[4] = {(1 - tx) * (1 - ty), tx * (1 - ty), (1 - tx) * ty, tx * ty};
            double rgb[3] = {0, 0, 0}, conf = 0, sw = 0;
            int best = -1;
            for (int k = 0; k < 4; ++k) {
                if (c[k]->kind == 0 || c[k]->kind == 3) continue;
                for (int ch = 0; ch < 3; ++ch) rgb[ch] += wt[k] * c[k]->rgb[ch];
                conf += wt[k] * (c[k]->known ? c[k]->conf : 0.0f);
                sw += wt[k];
                if (best < 0 || wt[k] > wt[best]) best = k;
            }
            p = Pixel{};
            if (sw > 0)
                for (int ch = 0; ch < 3; ++ch) p.rgb[ch] = float(rgb[ch] / sw);
            p.conf = sw > 0 ? float(conf / sw) : 0.0f;
#if RHEA_POSTER
            if (op.vector && op.poster && sw > 0) posterPixel(c, wt, g.step, p);
#endif
            p.w = best >= 0 && c[best]->kind == 1 ? c[best]->w : -1.0;
            p.depth = best >= 0 && c[best]->kind == 1 ? c[best]->depth : 0.0f;
            if (backdrop_ && c[0]->kind == 2 && c[1]->kind == 2 && c[2]->kind == 2 && c[3]->kind == 2) {
                const bool placed = skyPlaces_.of == &g && skyPlaces_.between(size_t(c[0] - g.nodes.data()), g.gw, wt, p.rgb);
                surface::Ray past;
                if (!placed && nv.ray(x + 0.5, y + 0.5, past) && !veils_.before(past)) ObjectStore::beyond(*scene.plan, past, p.rgb);
            }
            if (smoothOut) *smoothOut = smoothCell(c);
        };
        auto write = [&](size_t i, const Pixel& p) {
            for (int ch = 0; ch < 3; ++ch) color[i * 3 + ch] = p.rgb[ch];
            if (lampsSeen_.any() && p.w > 0) lampsSeen_.over(unsigned(i % w), unsigned(i / w), p.depth, &color[i * 3]);
            throughGlass(nv, unsigned(i % w), unsigned(i / w), &color[i * 3]);
            outW[i] = p.w, outDepth[i] = p.depth;
            state[i] = p.conf > 0 ? 1 : 2;
            doubt[i] = std::clamp(1.0f - p.conf, 0.0f, 1.0f);
        };
        auto showStage = [&] {
            if (!stage) return true;
            const auto t = Clock::now();
            const bool go = stage();
            stageSeconds += since(t);
            return go;
        };
        // The textures of materials the last picture met, posterized (Options::poster), before any node is shaded.
#if RHEA_POSTER
        posterBake(scene, threads);
#endif
        // The coarse grid over the whole picture: the first picture.
        auto t0 = Clock::now();
        layGrid(coarse, S, w, h, threads);
        if (wholeFine) {
            layGrid(fine, stride, w, h, threads);
            lap("grid");
            trace(fine, 0.0, 1e30);
            gridMeanwhile_ = nullptr, lookForLamps();  // (not done yet where the card took nothing)
            lap("light 1");
            for (unsigned cj = 0; cj < coarse.gh; ++cj)
                for (unsigned ci = 0; ci < coarse.gw; ++ci)
                    coarse.nodes[size_t(cj) * coarse.gw + ci] = fine.nodes[size_t(std::min(4 * cj, fine.gh - 1)) * fine.gw + std::min(4 * ci, fine.gw - 1)];
        } else {
            trace(coarse, 0.0, 1e30);
            if (op.light) lightGrid(coarse, nv, scene, store, angle, threads);
            else if (op.vector) vectorGrid(coarse, threads);
        }
        coarseRaySeconds = since(t0);
        // A view the store knows: no coarse picture (op.skipCoarseKnown), the fine one shown as the first; not made then
        // either where the fine grid is one ring (a drag's step), which takes nothing of it.
        size_t seenNodes = 0, knownNodes = 0;
        for (const Node& o : coarse.nodes) {
            if (o.kind != 1 && o.kind != 2) continue;
            ++seenNodes;
            if (o.known && !o.fill && o.conf >= 0.5f) ++knownNodes;
        }
        coarseSkipped = wholeFine || (op.skipCoarseKnown > 0 && seenNodes > 0 && double(knownNodes) >= op.skipCoarseKnown * double(seenNodes));
        const bool coarseMade = !coarseSkipped || std::max(1u, op.rings) > 1;
        t0 = Clock::now();
        if (coarseMade) outside.resize(n);
        // Each pixel a cubic B-spline over the 4 x 4 coarse nodes about it (the user, 2026-11-22: the pictures were most of a
        // drag's step): smooth, with no grid steps along silhouettes, in one pass. It was bilinear then blurred over about a
        // step by two box passes each way at the picture's size, 5 ms of the car's 34. Its depth the nearest surface corner's.
        if (coarseMade) parallel(threads, h, [&](size_t yy) {
            const unsigned y = unsigned(yy);
            const unsigned gw = coarse.gw, gh = coarse.gh;
            const unsigned j = std::min(y / S, gh - 2);
            const double y0 = double(j) * S, y1 = std::min<double>(double(j + 1) * S, h - 1);
            const double ty = y1 > y0 ? std::clamp((y - y0) / (y1 - y0), 0.0, 1.0) : 0.0;
            double wy[4];
            cubicBSpline(ty, wy);
            for (unsigned x = 0; x < w; ++x) {
                const unsigned i = std::min(x / S, gw - 2);
                const double x0 = double(i) * S, x1 = std::min<double>(double(i + 1) * S, w - 1);
                const double tx = x1 > x0 ? std::clamp((x - x0) / (x1 - x0), 0.0, 1.0) : 0.0;
                double wx[4];
                cubicBSpline(tx, wx);
                double rgb[3] = {0, 0, 0}, conf = 0, sw = 0;
                for (int b = 0; b < 4; ++b) {
                    const unsigned jj = unsigned(std::clamp(int(j) - 1 + b, 0, int(gh) - 1));
                    for (int a = 0; a < 4; ++a) {
                        const Node& o = coarse.nodes[size_t(jj) * gw + unsigned(std::clamp(int(i) - 1 + a, 0, int(gw) - 1))];
                        if (o.kind == 0 || o.kind == 3) continue;
                        const double k = wx[a] * wy[b];
                        for (int ch = 0; ch < 3; ++ch) rgb[ch] += k * o.rgb[ch];
                        conf += k * (o.known ? o.conf : 0.0f);
                        sw += k;
                    }
                }
                Pixel p;
                if (sw > 0) {
                    for (int ch = 0; ch < 3; ++ch) p.rgb[ch] = float(rgb[ch] / sw);
                    p.conf = float(conf / sw);
                }
                const Node* near = &coarse.nodes[size_t(j + (ty >= 0.5)) * gw + i + (tx >= 0.5)];
                p.w = near->kind == 1 ? near->w : -1.0, p.depth = near->kind == 1 ? near->depth : 0.0f;
                const size_t at = size_t(y) * w + x;
                outside[at] = p;
                write(at, p);
            }
        });
        coarsePictureSeconds = since(t0);
        firstSeconds = since(began);
        ++stages;
        auto finish = [&] {
            edgeRays = edge.load();
            rays = traced.load();
            unknown = rays ? double(empty.load()) / double(rays) : 0.0;
            coarseOnly = rays ? double(coarseFound.load()) / double(rays) : 0.0;
            coarseUp = coarseFound.load() ? double(coarseUps.load()) / double(coarseFound.load()) : 0.0;
            firstLooks = rays ? double(looked.load()) / double(rays) : 0.0;
            specularRebuilt = specularMade.load();
            cardLooked = lookedOnCard.load();
            seconds = since(began);
        };
        if (!coarseSkipped && !showStage()) {
            finish();
            return true;
        }
        const bool adaptiveNow = oneRing && !wholeFine;
        // The fine grid's rays, every ring's, to the card in one launch once the first picture is out (sent before it, their
        // making, 3 ms on the user's car, held the first picture back); each ring shaded from their hits.
        if (!oneRing && !lightTogether_) sendFine();
        // The fine grid coarse to fine: the coarse grid's nodes are the fine grid's every fourth; a block of 4 x 4 fine cells
        // whose corners are one smooth surface of about one colour interpolated, another split once in four (its middle
        // nodes traced), each part interpolated or traced whole; then the fill (as trace's).
        auto adaptiveFine = [&] {
            const auto began = Clock::now();
            const unsigned fw = fine.gw, fh = fine.gh;
            fineSet_.assign(size_t(fw) * fh, 0);
            auto node = [&](unsigned i, unsigned j) -> Node& { return fine.nodes[size_t(j) * fw + i]; };
            auto setAt = [&](unsigned i, unsigned j) -> std::uint8_t& { return fineSet_[size_t(j) * fw + i]; };
            for (unsigned cj = 0; cj < coarse.gh; ++cj)
                for (unsigned ci = 0; ci < coarse.gw; ++ci) {
                    const unsigned i = std::min(4 * ci, fw - 1), j = std::min(4 * cj, fh - 1);
                    node(i, j) = coarse.nodes[size_t(cj) * coarse.gw + ci];
                    setAt(i, j) = 1;
                }
            // One smooth surface (or the environment) of about one colour at the four corners of [i0, i1] x [j0, j1].
            auto smooth = [&](unsigned i0, unsigned j0, unsigned i1, unsigned j1) {
                const Node* c[4] = {&node(i0, j0), &node(i1, j0), &node(i0, j1), &node(i1, j1)};
                const std::uint8_t kind = c[0]->kind;
                if (kind != 1 && kind != 2) return false;
                double lo = c[0]->w, hi = c[0]->w, mean = 0;
                for (const Node* o : c) {
                    if (o->kind != kind) return false;
                    lo = std::min(lo, o->w), hi = std::max(hi, o->w);
                    mean += 0.25 * (0.2126 * o->rgb[0] + 0.7152 * o->rgb[1] + 0.0722 * o->rgb[2]);
                }
                if (kind == 1 && !(lo > 0 && (hi - lo) <= op.jump * hi)) return false;
                for (int k = 1; k < 4; ++k)
                    if (!oneSurface(c[0], c[k])) return false;
                if (op.light && c[0]->light) {
                    // By parts: all but the broad reflections as below; those, a few rays' guess smoothed later, more freely.
                    double least[3] = {1e30, 1e30, 1e30}, most[3] = {-1e30, -1e30, -1e30}, dim = 1e30, bright = -1e30;
                    for (const Node* o : c) {
                        double wide = 0;
                        for (int ch = 0; ch < 3; ++ch) {
                            const double v = o->mul[ch] * double(o->lit[ch]) + o->add[ch];
                            least[ch] = std::min(least[ch], v), most[ch] = std::max(most[ch], v);
                            wide += (ch == 1 ? 0.7152 : ch ? 0.0722 : 0.2126) * o->tint[ch] * o->wide[ch];
                        }
                        dim = std::min(dim, wide), bright = std::max(bright, wide);
                    }
                    const double allowed = op.adaptColour * std::max(0.02, mean);
                    for (int ch = 0; ch < 3; ++ch)
                        if (most[ch] - least[ch] > allowed) return false;
                    return bright - dim <= (op.lightWide > 0 ? 0.5 : op.adaptColour) * std::max(0.02, mean);
                }
                const double tolerance = op.adaptColour * std::max(0.02, mean);
                for (int ch = 0; ch < 3; ++ch) {
                    float a = c[0]->rgb[ch], b = a;
                    for (const Node* o : c) a = std::min(a, o->rgb[ch]), b = std::max(b, o->rgb[ch]);
                    if (b - a > tolerance) return false;
                }
                return true;
            };
            // The nodes [i0, i1] x [j0, j1] owns not yet made, bilinear from its corners. A part owns its inside and its top
            // and left sides, its right and bottom too at the grid's edge: the parts of a level never share a node, so they
            // are interpolated in parallel (a smooth neighbour's side is the same line between the same two corners).
            std::atomic<size_t> madeHere{0};
            auto interpolate = [&](unsigned i0, unsigned j0, unsigned i1, unsigned j1) {
                const Node* c[4] = {&node(i0, j0), &node(i1, j0), &node(i0, j1), &node(i1, j1)};
                const bool known = c[0]->known && c[1]->known && c[2]->known && c[3]->known;
                const unsigned iEnd = i1 == fw - 1 ? i1 : i1 - 1, jEnd = j1 == fh - 1 ? j1 : j1 - 1;
                size_t made = 0;
                for (unsigned j = j0; j <= jEnd; ++j)
                    for (unsigned i = i0; i <= iEnd; ++i) {
                        if (setAt(i, j)) continue;
                        const double tx = i1 > i0 ? double(i - i0) / (i1 - i0) : 0.0, ty = j1 > j0 ? double(j - j0) / (j1 - j0) : 0.0;
                        const double wt[4] = {(1 - tx) * (1 - ty), tx * (1 - ty), (1 - tx) * ty, tx * ty};
                        Node o;
                        // (Its place: for the estimate, guessBeside, and the background's, placeSky.)
                        o.at[0] = float(std::min<double>(double(i) * fine.step, w - 1) + 0.5), o.at[1] = float(std::min<double>(double(j) * fine.step, h - 1) + 0.5);
                        double w = 0, depth = 0, conf = 0, weight = 0, learned = 0, rgb[3] = {0, 0, 0}, alb[3] = {0, 0, 0};
                        for (int q = 0; q < 4; ++q) {
                            for (int ch = 0; ch < 3; ++ch) rgb[ch] += wt[q] * c[q]->rgb[ch], alb[ch] += wt[q] * c[q]->a[ch];
                            w += wt[q] * c[q]->w, depth += wt[q] * c[q]->depth, conf += wt[q] * c[q]->conf, weight += wt[q] * c[q]->weight;
                            learned += wt[q] * c[q]->learned;
                        }
                        for (int ch = 0; ch < 3; ++ch) o.rgb[ch] = float(rgb[ch]), o.a[ch] = float(alb[ch]);
                        o.w = w, o.depth = float(depth), o.conf = float(conf), o.weight = float(weight), o.learned = float(learned);
                        o.kind = c[0]->kind, o.known = known, o.obj = c[0]->obj;
                        for (int ch = 0; ch < 3; ++ch) o.n[ch] = c[0]->n[ch];
                        if (op.light && c[0]->light) {
                            // Its parts between the corners', its light eased in the grid after (lightGrid).
                            o.light = o.seen = true;
                            for (int q = 0; q < 4; ++q) {
                                o.seen = o.seen && c[q]->seen;
                                for (int ch = 0; ch < 3; ++ch)
                                    o.lit[ch] += float(wt[q] * c[q]->lit[ch]), o.fit[ch] += float(wt[q] * c[q]->fit[ch]),
                                    o.mul[ch] += float(wt[q] * c[q]->mul[ch]), o.add[ch] += float(wt[q] * c[q]->add[ch]),
                                    o.wide[ch] += float(wt[q] * c[q]->wide[ch]), o.tint[ch] += float(wt[q] * c[q]->tint[ch]);
                                o.rough += float(wt[q] * c[q]->rough);
                                for (int ch = 0; ch < 3; ++ch) o.back[ch] += float(wt[q] * c[q]->back[ch]);
                            }
                        } else if (op.vector) {
                            // The vector look's parts between the corners (its gradient follows the normal: interpolated).
                            double raw[3] = {0, 0, 0}, dif[3] = {0, 0, 0}, nn[3] = {0, 0, 0}, dd[3] = {0, 0, 0};
                            bool difAll = true, fill = false;
                            for (int q = 0; q < 4; ++q) {
                                for (int ch = 0; ch < 3; ++ch)
                                    raw[ch] += wt[q] * c[q]->raw[ch], dif[ch] += wt[q] * c[q]->dif[ch], nn[ch] += wt[q] * c[q]->n[ch],
                                    dd[ch] += wt[q] * c[q]->d[ch];
                                difAll = difAll && c[q]->dif[0] >= 0, fill = fill || c[q]->fill;
                            }
                            for (int ch = 0; ch < 3; ++ch)
                                o.raw[ch] = float(raw[ch]), o.dif[ch] = difAll ? float(dif[ch]) : -1.0f, o.n[ch] = float(nn[ch]), o.d[ch] = float(dd[ch]);
                            o.fill = fill;
#if RHEA_POSTER
                            // The posterized texture at the surface coordinates between the corners (one material).
                            bool one = c[0]->mat != 0;
                            for (int q = 1; q < 4 && one; ++q) one = c[q]->mat == c[0]->mat && c[q]->obj == c[0]->obj;
                            for (int q = 0; q < 4; ++q) o.st[0] += float(wt[q] * c[q]->st[0]), o.st[1] += float(wt[q] * c[q]->st[1]);
                            if (const Posterized* poster = one ? posterOf(c[0]->mat) : nullptr) {
                                const auto here = poster->at(o.st[0], o.st[1]);
                                for (int ch = 0; ch < 3; ++ch) o.pa[ch] = here[ch];
                                o.mat = c[0]->mat;
                            }
#endif
                        }
                        node(i, j) = o;
                        setAt(i, j) = 2;
                        ++made;
                    }
                madeHere.fetch_add(made, std::memory_order_relaxed);
            };
            using Part = std::array<unsigned, 4>;
            auto interpolateAll = [&](const std::vector<Part>& parts) {
                parallel(threads, parts.size(), [&](size_t k) { interpolate(parts[k][0], parts[k][1], parts[k][2], parts[k][3]); });
            };
            // The nodes [i0, i1] x [j0, j1] owns not yet made (as interpolate's), asked for.
            auto askOwned = [&](unsigned i0, unsigned j0, unsigned i1, unsigned j1, std::vector<std::pair<unsigned, unsigned>>& to) {
                const unsigned iEnd = i1 == fw - 1 ? i1 : i1 - 1, jEnd = j1 == fh - 1 ? j1 : j1 - 1;
                for (unsigned j = j0; j <= jEnd; ++j)
                    for (unsigned i = i0; i <= iEnd; ++i)
                        if (!setAt(i, j)) to.emplace_back(i, j);
            };
            // The nodes asked for, traced together (the card's or the CPU's), a row at a time.
            auto traceAsked = [&](const std::vector<std::pair<unsigned, unsigned>>& asked) {
                if (asked.empty()) return;
                rows_.resize(fh);
                for (auto& b : rows_) b.clear();
                for (const auto& [i, j] : asked) {
                    if (setAt(i, j)) continue;
                    setAt(i, j) = 1;
                    rows_[j].add(std::min<double>(double(i) * stride, w - 1) + 0.5, std::min<double>(double(j) * stride, h - 1) + 0.5, &node(i, j));
                }
                shadeRows(rows_);
            };
            std::vector<Part> refine, smoothParts;
            std::vector<std::pair<unsigned, unsigned>> asked;
            for (unsigned j0 = 0; j0 + 1 < fh; j0 += 4)
                for (unsigned i0 = 0; i0 + 1 < fw; i0 += 4) {
                    const unsigned i1 = std::min(i0 + 4, fw - 1), j1 = std::min(j0 + 4, fh - 1);
                    if (smooth(i0, j0, i1, j1)) {
                        smoothParts.push_back({i0, j0, i1, j1});
                        continue;
                    }
                    refine.push_back({i0, j0, i1, j1});
                    const unsigned im = std::min(i0 + 2, i1), jm = std::min(j0 + 2, j1);
                    for (const auto& p : {std::make_pair(im, j0), std::make_pair(i0, jm), std::make_pair(im, jm), std::make_pair(i1, jm),
                                          std::make_pair(im, j1)})
                        asked.push_back(p);
                }
            interpolateAll(smoothParts);
            const double choosing = std::chrono::duration<double>(Clock::now() - began).count();
            traceAsked(asked);
            const auto second = Clock::now();
            asked.clear(), smoothParts.clear();
            for (const auto& [i0, j0, i1, j1] : refine) {
                const unsigned im = std::min(i0 + 2, i1), jm = std::min(j0 + 2, j1);
                const unsigned part[4][4] = {{i0, j0, im, jm}, {im, j0, i1, jm}, {i0, jm, im, j1}, {im, jm, i1, j1}};
                for (const auto& p : part) {
                    if (p[2] <= p[0] || p[3] <= p[1]) continue;
                    if (smooth(p[0], p[1], p[2], p[3])) smoothParts.push_back({p[0], p[1], p[2], p[3]});
                    else askOwned(p[0], p[1], p[2], p[3], asked);
                }
            }
            interpolateAll(smoothParts);
            adaptSeconds = choosing + std::chrono::duration<double>(Clock::now() - second).count();
            traceAsked(asked);
            interpolated = madeHere.load();
            // Any node no part owned (none should be): traced.
            asked.clear();
            for (unsigned j = 0; j < fh; ++j)
                for (unsigned i = 0; i < fw; ++i)
                    if (!setAt(i, j)) asked.emplace_back(i, j);
            traceAsked(asked);
            const auto t = Clock::now();
            fillNodes(fine, op.fillDepth, op.objectEdges);
            fillSeconds += since(t);
            if ((op.draft || op.vector) && !op.light) lightFills(fine);  // (the vector look's light of the view: draftLight_)
            if (op.light) lightGrid(fine, nv, scene, store, angle, threads);
            else if (op.vector) {
                vectorGrid(fine, threads);
                vectorBlurGrid(fine, threads);
            } else if (op.smooth || op.draft) smoothGrid(fine, threads);
        };
        // The fine grid ring by ring, rings of equal area out to the picture's corners: each ring's pixels from the fine
        // grid (a ray a pixel in a cell its corners are not one smooth surface of, those rays a row's together), its outer
        // band going over to the coarse grid's until the next ring comes.
        if (!fineAhead && !wholeFine) layGrid(fine, stride, w, h, threads);  // (laid already where its rays went to the card ahead)
        const double reach = half + 2.0 * stride;
        const unsigned rings = std::max(1u, op.rings);
        const double band = std::max(4.0 * stride, 0.08 * half);
        auto ringsLaid = [&] { inner.resize(n), have.assign(n, 0); };
        if (!wholeFine) ringsLaid();
        double tracedTo = 0, validTo = 0;
        for (unsigned k = 1; k <= rings; ++k) {
            const bool last = k == rings;
            const double to = last ? reach : reach * std::sqrt(double(k) / rings);
            t0 = Clock::now();
            if (adaptiveNow) adaptiveFine();  // one ring: the whole fine grid, coarse to fine
            else if (wholeFine) lightGrid(fine, nv, scene, store, angle, threads);  // (its nodes are there)
            else {
                trace(fine, tracedTo, to);
                if (op.light) lightGrid(fine, nv, scene, store, angle, threads);
                else if (op.vector) {
                    vectorGrid(fine, threads, last);
                    if (last) vectorBlurGrid(fine, threads);
                }
            }
            ringRaySeconds += since(t0);
            lap("light grid");
            t0 = Clock::now();
            tracedTo = to;
            // A pixel's fine colour once its cell's corners are all traced: up to a cell and a half inside the ring.
            const double valid = last ? reach : std::max(0.0, to - 1.5 * stride);
            const double from = validTo;
            softFrom_ = op.light && op.lightWide > 0 ? &fine : nullptr;
            // A pixel's own node, shaded, into the picture.
            auto finishEdge = [&](const async::CpuBackend& backend, unsigned x, unsigned y, Node& o, Pixel& p) {
                        if (op.light) {
                            // Its light eased into its object's gradient as the grid's nodes beside it are (lightGrid).
                            const Node* beside = nullptr;
                            for (const Node* c : corners(fine, x, y))
                                if (c->kind == 1 && c->obj == o.obj && (!beside || std::fabs(c->w - o.w) < std::fabs(beside->w - o.w))) beside = c;
                            o.share = beside && beside->share >= 0 ? (o.seen ? beside->share : 0.0f) : -1.0f;
                            if (fades(o)) guessBeside(nv, scene, backend, store, angle, o);
                            lightColour(o);
                        } else if (op.vector) vectorNode(o);
                        if (o.kind != 1 && o.kind != 2) return;
                        if (o.known || op.light) {  // (the light alone: every hit has a colour of its own)
                            for (int ch = 0; ch < 3; ++ch) p.rgb[ch] = o.rgb[ch];
                            p.conf = o.conf;
                        } else {
                            // Nothing in the store: the colour of the cell's corner nearest it on its own surface (or the
                            // environment's), not the cell's mix across the edge (the environment bled into a silhouette
                            // the lens had blurred).
                            const Node* best = nullptr;
                            for (const Node* c : corners(fine, x, y))
                                if (c->kind == o.kind && (!best || (o.kind == 1 && std::fabs(c->w - o.w) < std::fabs(best->w - o.w)))) best = c;
                            // Its own object's nearest, where a corner is of it (op.objectEdges).
                            if (op.objectEdges && o.kind == 1) {
                                const Node* own = nullptr;
                                for (const Node* c : corners(fine, x, y))
                                    if (c->kind == 1 && c->obj == o.obj && (!own || std::fabs(c->w - o.w) < std::fabs(own->w - o.w))) own = c;
                                if (own) best = own;
                            }
                            if (best)
                                for (int ch = 0; ch < 3; ++ch) p.rgb[ch] = best->rgb[ch];
                            p.conf = 0;
                        }
                        p.w = o.kind == 1 ? o.w : -1.0, p.depth = o.kind == 1 ? o.depth : 0.0f;
            };
            // The light alone, one ring: the detail pixels shaded in one call, every pixel's colour from the grid made while
            // the card is at them. No node is kept for each (330 bytes; the Cobra's step has 113,000).
            auto ringTogether = [&]() -> bool {
                namespace rl = xpu2::interactive::rhealight;
                const auto choosing = Clock::now();
                const unsigned step = fine.step, cw = fine.gw - 1, ch = fine.gh - 1;
                if (!std::exchange(bareMade_, false)) bareGrid(fine, threads);
                else if (softFrom_) softSent(fine);
                cells_.resize(size_t(cw) * ch), cellRank_.resize(cells_.size());
                parallel(threads, ch, [&](size_t j) {
                    for (unsigned i = 0; i < cw; ++i) {
                        const Bare* c = &bare_[j * fine.gw + i];
                        std::uint8_t& to = cells_[j * cw + i];
                        // 0: smooth, or past the picture; else its pixels a ray each: 3 beside what the store has not seen, 5 all about it known.
                        if (i * step >= w || j * step >= h || smoothBare(c[0], c[1], c[fine.gw], c[fine.gw + 1])) {
                            to = 0;
                            continue;
                        }
                        to = 5;
                        unsigned rank = ~0u;
                        for (const Bare* o : {c, c + 1, c + fine.gw, c + fine.gw + 1}) {
                            if (o->kind == 1 && o->share >= 0 && o->share < 0.999f) to = 3;
                            else if (o->kind == 1 && !o->sure && to == 5) to = 1;
                            rank = std::min(rank, unsigned(o->rank));
                        }
                        cellRank_[j * cw + i] = std::uint16_t(rank);
                    }
                });
                // A cell's pixels one after another, not a row's, and the cells of one material: the card's threads side by side are
                // then at one surface, or at one kind of it (sortDetails).
                const size_t count = sortDetails(cw, ch, step, w, h);
                auto cellPixels = [&](const Detail& d, const auto& each) {
                    const unsigned x0 = (d.cell % cw) * step, y0 = (d.cell / cw) * step, x1 = std::min(x0 + step, w), y1 = std::min(y0 + step, h);
                    for (unsigned y = y0; y < y1; ++y)
                        for (unsigned x = x0; x < x1; ++x) each(x, y, cells_[d.cell]);
                };
                constexpr size_t Part = 64;  // cells a thread takes at a time
                const size_t parts = (details_.size() + Part - 1) / Part;
                auto partOf = [&](size_t part, const auto& each) {
                    for (size_t k = part * Part; k < std::min(details_.size(), (part + 1) * Part); ++k) each(details_[k]);
                };
                asks_.resize(count);
                parallel(threads, parts, [&](size_t part) {
                    partOf(part, [&](const Detail& d) {
                        rl::Ask* to = asks_.data() + d.at;
                        cellPixels(d, [&](unsigned x, unsigned y, std::uint8_t cell) {
                            to->x = x + 0.5f, to->y = float(y) + 0.5f;
                            to->how = (phaseOf(x + 0.5, double(y) + 0.5) & rl::PhaseBits) | 1u << rl::MoreShift | (softFrom_ ? rl::UseSoft : 0u) |
                                      (softFrom_ && cell == 3 ? rl::WantGuess : cell == 5 ? rl::Sure : 0u);
                            ++to;
                        });
                    });
                });
                chosenSeconds += since(choosing);
                lap("chosen");
                bool pictured = false;
                auto picture = [&] {
                    const auto began = Clock::now();
                    pictured = true;
                    if (op.edgeRays > 0) edgesAbout(cw, ch, step, threads), shown_.resize(n);
                    if (backdrop_) placeSky(nv, *scene.plan, fine, threads);
                    // The smooth cells' pixels, bilinear between their corners as sample has them, a row of a cell at a time from
                    // the nodes in short; the others' come from the details. And what each shows (Shown), where an outline may be.
                    parallel(threads, ch, [&](size_t j) {
                        const unsigned y0 = unsigned(j) * step, y1 = std::min(y0 + step, h);
                        const double tall = std::min<double>(double(j + 1) * step, h - 1) - double(y0);
                        const bool lampsHere = lampsSeen_.within(y0, y1);
                        for (unsigned y = y0; y < y1; ++y) {
                            const float ty = tall > 0 ? std::clamp(float((y - y0) / tall), 0.0f, 1.0f) : 0.0f;
                            for (unsigned i = 0; i * step < w; ++i) {
                                const Bare* c = &bare_[j * fine.gw + i];
                                const unsigned x0 = i * step, x1 = std::min(x0 + step, w);
                                if (op.edgeRays > 0 && edgeCells_[j * cw + i]) {
                                    const Bare* row = c + (2 * (y - y0) >= step ? fine.gw : 0);
                                    for (unsigned x = x0; x < x1; ++x) shown_[size_t(y) * w + x] = shownOf(row[2 * (x - x0) >= step ? 1 : 0]);
                                }
                                if (cells_[j * cw + i]) continue;
                                if (c->kind == 2) {
                                    for (unsigned x = x0; x < x1; ++x) {
                                        Pixel p;
                                        sample(fine, x, y, p, nullptr);
                                        write(size_t(y) * w + x, p);
                                    }
                                    if (paint) paint(&color[(size_t(y) * w + x0) * 3], x0, y, x1 - x0);
                                    continue;
                                }
                                const Bare *a = c, *b = c + 1, *d = c + fine.gw, *e = d + 1;
                                float left[4], more[4];  // the colour and the trust on this row, at its left side, and what they gain to its right
                                for (int q = 0; q < 4; ++q) {
                                    left[q] = a->rgb[q] + ty * (d->rgb[q] - a->rgb[q]);
                                    more[q] = b->rgb[q] + ty * (e->rgb[q] - b->rgb[q]) - left[q];
                                }
                                const double broad = std::min<double>(double(i + 1) * step, w - 1) - double(x0);
                                for (unsigned x = x0; x < x1; ++x) {
                                    const float tx = broad > 0 ? std::clamp(float((x - x0) / broad), 0.0f, 1.0f) : 0.0f;
                                    const Bare* near = tx > 0.5f ? ty > 0.5f ? e : b : ty > 0.5f ? d : a;
                                    const size_t at = size_t(y) * w + x;
                                    for (int ch3 = 0; ch3 < 3; ++ch3) color[at * 3 + ch3] = left[ch3] + tx * more[ch3];
                                    if (lampsHere) lampsSeen_.over(x, y, near->depth, &color[at * 3]);
                                    throughGlass(nv, x, y, &color[at * 3]);
                                    const float conf = left[3] + tx * more[3];
                                    outW[at] = near->w, outDepth[at] = near->depth, state[at] = conf > 0 ? 1 : 2, doubt[at] = std::clamp(1.0f - conf, 0.0f, 1.0f);
                                }
                                if (paint) paint(&color[(size_t(y) * w + x0) * 3], x0, y, x1 - x0);
                            }
                        }
                    });
                    besideSeconds += since(began);
                };
                const auto shading = Clock::now();
                // The details' pixels from their answers: where those come as they are done (which: the point each is of; landed: how many are
                // there, waited for), the first of them while the card is at the last.
                bool laid = false;
                const auto lay = [&](const Lits& lits, const unsigned* which, const std::function<size_t(size_t)>& landed) {
                    laid = true;
                    constexpr size_t Some = 1024;
                    Tally tally;
                    parallel(threads, (count + Some - 1) / Some, [&](size_t part) {
                        const size_t upTo = std::min(count, (part + 1) * Some);
                        if (landed && landed(upTo) < upTo) return;
                        async::CpuBackend backend{scene};
                        size_t made = 0, unknownHere = 0;
                        Tally::Row row;
                        for (size_t k = part * Some; k < upTo; ++k) {
                            const size_t of = which ? which[k] : k;
                            if (of >= count) continue;  // (a thread the card gave up said nothing)
                            const unsigned x = unsigned(asks_[of].x), y = unsigned(asks_[of].y);
                            const size_t i = size_t(y) * w + x;
                            const rl::Lit& l = lits[k];
                            row.add(l);
                            Node o;
                            o.at[0] = x + 0.5f, o.at[1] = float(y) + 0.5f, o.phase = std::uint8_t(phaseOf(x + 0.5, double(y) + 0.5));
                            if (fromLit(backend, l, o)) {
                                ++made;
                                if (!o.known) ++unknownHere;
                            }
                            Pixel p;
                            if (o.kind == 1 || o.kind == 2) finishEdge(backend, x, y, o, p);
                            else sample(fine, x, y, p, nullptr);  // (no ray there)
                            write(i, p);
                            if (paint) paint(&color[i * 3], x, y, 1);
                            if (op.edgeRays > 0) shown_[i] = shownOf(o);
                        }
                        tally.add(row);
                        traced.fetch_add(made, std::memory_order_relaxed);
                        empty.fetch_add(unknownHere, std::memory_order_relaxed);
                    });
                    tallied(tally);
                };
                const Taking come = [&](const rl::Lit* run, const unsigned* which, const std::function<size_t(size_t)>& landed) { lay(Lits{run}, which, landed); };
                const Lits lits = count ? lightKept(1, nv, scene, count, w, h, threads, 1, picture, come) : Lits{};
                if (count && !lits) return lightTogether_ = false;
                if (!pictured) picture();
                lap("light 2");
                edge.fetch_add(count, std::memory_order_relaxed);
                if (!laid) lay(lits, nullptr, {});
                shownReady_ = op.edgeRays > 0;
                painted = paint && (op.edgeRays > 0 || !op.antialias);
                edgeShadeSeconds += since(shading);
                lap("details");
                return true;
            };
            // The pixels newly in reach: bilinear from the fine grid; a cell that is not one smooth surface, a ray of the
            // pixel's own. Those rays found a row at a time, then traced all together (the card's, or a row a CPU thread),
            // then each row's pixels made.
            if (!(wholeFine && lightTogether_ && ringTogether())) {
            if (wholeFine) ringsLaid();
            if (backdrop_) placeSky(nv, *scene.plan, fine, threads);
            edgeX_.resize(h), edgeNodes_.resize(h), edgeRows_.resize(h);
            parallel(threads, h, [&](size_t yy) {
                const unsigned y = unsigned(yy);
                std::vector<unsigned>& edges = edgeX_[y];
                edges.clear();
                for (unsigned x = 0; x < w; ++x) {
                    const size_t i = size_t(y) * w + x;
                    const double r = radius(x + 0.5, y + 0.5);
                    if (r >= valid || have[i] || r < from - 1.0) continue;
                    bool smooth = false;
                    sample(fine, x, y, inner[i], &smooth);
                    if (!smooth) edges.push_back(x);
                    have[i] = 1;
                }
                std::vector<Node>& own = edgeNodes_[y];
                own.assign(edges.size(), Node{});
                Batch& b = edgeRows_[y];
                b.clear();
                for (size_t e = 0; e < edges.size(); ++e) b.add(edges[e] + 0.5, y + 0.5, &own[e]);
                edge.fetch_add(edges.size(), std::memory_order_relaxed);
            });
            if (lightTogether_) softJob(threads);
            auto finishInner = [&](const async::CpuBackend& backend, unsigned x, unsigned y, Node& o) { finishEdge(backend, x, y, o, inner[size_t(y) * w + x]); };
            const auto shading = Clock::now();
            if (op.stepHalf > 0 && op.light && last && !lightTogether_) halfEdges(scene, w, h, threads, cardLooks, makeRays, place, shade, finishInner, traced, empty);
            else {
                shadeRows(edgeRows_);
                parallel(threads, h, [&](size_t y) {
                    if (edgeX_[y].empty()) return;
                    async::CpuBackend backend{scene};
                    for (size_t e = 0; e < edgeX_[y].size(); ++e) finishInner(backend, edgeX_[y][e], unsigned(y), edgeNodes_[y][e]);
                });
            }
            edgeShadeSeconds += since(shading);
            parallel(threads, h, [&](size_t yy) {
                const unsigned y = unsigned(yy);
                for (unsigned x = 0; x < w; ++x) {
                    const size_t i = size_t(y) * w + x;
                    if (!have[i]) continue;
                    if (last) {  // (nothing of the coarse grid's in the last ring)
                        if (radius(x + 0.5, y + 0.5) < valid) write(i, inner[i]);
                        continue;
                    }
                    const double r = radius(x + 0.5, y + 0.5);
                    if (r >= valid) continue;
                    // Over to the coarse grid in this ring's outer band, until the next ring comes (the last: none).
                    const double t = last ? 0.0 : std::clamp((r - (valid - band)) / band, 0.0, 1.0);
                    const double b = t * t * (3 - 2 * t);
                    const Pixel& a = inner[i];
                    const Pixel& o = outside[i];
                    Pixel m;
                    for (int ch = 0; ch < 3; ++ch) m.rgb[ch] = float(a.rgb[ch] + b * (o.rgb[ch] - a.rgb[ch]));
                    m.conf = float(a.conf + b * (o.conf - a.conf));
                    m.w = b < 0.5 ? a.w : o.w, m.depth = b < 0.5 ? a.depth : o.depth;
                    write(i, m);
                }
            });
            }
            ringPictureSeconds += since(t0);
            validTo = valid;
            ++stages;
            // The finished picture's silhouettes smoothed (the rings before it are on screen for a moment only).
            if (last && op.draft && !op.hybrid && !op.light && lines.size() == n) {
                // The view's median depth (of the pixels on a surface, every 16th), the lines faded beyond it.
                float near = 0, span = 0;
                if (op.lineFade > 1 && outDepth.size() == n) {
                    std::vector<float> depths;
                    depths.reserve(n / 16 + 1);
                    for (size_t i = 0; i < n; i += 16)
                        if (outDepth[i] > 0 && std::isfinite(outDepth[i])) depths.push_back(outDepth[i]);
                    if (!depths.empty()) {
                        std::nth_element(depths.begin(), depths.begin() + depths.size() / 2, depths.end());
                        near = depths[depths.size() / 2];
                        span = float((op.lineFade - 1) * near);
                    }
                }
                parallel(threads, h, [&](size_t y) {
                    for (size_t i = y * w; i < (y + 1) * w; ++i) {
                        float a = lines[i];
                        // Greying with distance in the radiance cache's look; the vector gradient's outlines stay at full
                        // strength (Preferences: Rhea style, the user, 2026-12-03).
                        if (a > 0 && span > 0 && !op.vector && outDepth[i] > near)
                            a *= std::clamp(1.0f - (outDepth[i] - near) / span, 0.0f, 1.0f);
                        if (op.vector) a *= 1.0f - std::clamp(op.vectorMix, 0.0f, 1.0f);  // fading with the vector look
                        a *= std::clamp(op.lineOpacity, 0.0f, 1.0f);
                        if (a > 0)
                            for (int ch = 0; ch < 3; ++ch) color[i * 3 + ch] += a * (op.lineColour[ch] - color[i * 3 + ch]);
                    }
                });
            }
            if (last && op.edgeRays > 0) {
                t0 = Clock::now();
                coverEdges(nv, scene, w, h, threads, color, shade, shadeRows);
                coverSeconds = since(t0);
                lap("outlines");
            } else if (last && op.antialias) {
                t0 = Clock::now();
                Fxaa{}.apply(color, w, h, threads);
                fxaaSeconds = since(t0);
            }
            if (!last && !showStage()) break;
        }
        finish();
        return true;
    }

private:
    struct Node {
        float rgb[3] = {0, 0, 0};
        float conf = 0, depth = 0;
        // How much the store's cells at it have learned (rheastore::Look::learned; 1: a pixel of full samples); the
        // hybrid look's share of the store's own light grows with it (hybridShare).
        float learned = 0;
        // The hybrid look's share of the store's own light, faded toward what the store has not seen (hybridFadeGrid);
        // -1: not worked out (a node of its own, off the grid), by whether the store has it alone.
        float share = -1;
        double w = -1;
        std::uint8_t kind = 0;  // 0 not traced, 1 a surface, 2 the environment, 3 nothing (no ray there)
        bool known = false;     // its colour trusted
        float weight = 0;       // its colour's weight in the interpolation (fillNodes): 1 trusted, less from coarse cells, 0 none
        std::uint32_t obj = 0;  // its hit's object plus one (0: none)
        float n[3] = {0, 0, 0};  // its hit's geometric normal (facing the ray)
        float a[3] = {0, 0, 0};  // the cells' albedo at it (the smoothing's demodulation; 0: none)
        bool fill = false;       // its colour the first look's (the store had none): Rhea Draft lights it as the view's light
        bool fillLit = false;    // that light laid on it already (where it was made)
        float raw[3] = {0, 0, 0};     // its colour as the store gave it (the vector look's fit reads it, the picture not)
        float dif[3] = {-1, -1, -1};  // the store's diffuse light at it (the LPE /rhea_diffuse; -1: none)
        float d[3] = {0, 0, 0};       // its ray's direction (the vector look's mirror direction)
        float st[2] = {0, 0};         // its hit's surface coordinates (the posterized texture's; Options::poster)
        std::uint32_t mat = 0;        // its material plus one where its albedo is the posterized texture's (0: none)
        float gain = 0;               // how much of a change in its albedo its vector look colour shows (vectorNode)
        // The posterized texture's colour there (Options::poster, where mat): the vector view's colour alone. Its albedo
        // (a), by which Rhea's light is taken apart and put back together, stays the surface's own: written over it, the
        // posterized colours went into Rhea's own picture after the vector view, in dark blocks where the texture's
        // bake missed (the user, 2026-12-03, a Hyundai scene: "applied on the radiance cache itself").
        float pa[3] = {0, 0, 0};
        // Its colour taken apart (Options::light): the light the store gives it (lit) and its object's gradient's (fit), what
        // they are multiplied by (mul, its diffuse colour) and what is added (add: glow, reflections, what is seen through
        // it). seen: lit is the store's own.
        // guessed: fit is the estimate already (guessAt), nothing to ease into it later. kept: lit is the light that stood and
        // what lamps changed of it (ObjectWarp::standing), which a pixel beside it asks for itself.
        bool light = false, seen = false, guessed = false, kept = false;
        float lit[3] = {0, 0, 0}, fit[3] = {0, 0, 0}, mul[3] = {0, 0, 0}, add[3] = {0, 0, 0};
        // Its broad reflections apart (rough: their roughness, 0: none): the light they gather (wide; soft: smoothed over
        // the surface, wideGrid) and how much of it they give back (tint). at: its raster place (-1: none), phase: phaseOf.
        float wide[3] = {0, 0, 0}, soft[3] = {0, 0, 0}, tint[3] = {0, 0, 0}, rough = 0;
        // fold: how often its place halves evenly (foldOf): a node of a coarser grid by that.
        // back: its mirror direction about the face itself, no bump's: what the smoothing goes by.
        float at[2] = {-1, -1}, back[3] = {0, 0, 0};
        std::uint8_t phase = 0, fold = 0;
    };
    struct Pixel {
        float rgb[3] = {0, 0, 0};
        float conf = 0, depth = 0;
        double w = -1;
    };
    // The grid's nodes in short: what a step's picture needs of each, in 64 bytes. A node has 330, and each look over all 35,000 of
    // them is 11 MB of memory: a step had fifteen of those.
    struct Bare {
        float rgb[4] = {0, 0, 0, 0};           // its colour, and last how far it is trusted (0: not)
        float even[3] = {0, 0, 0}, depth = 0;  // the square roots of that colour without its broad reflections, held to white
        float n[3] = {0, 0, 0}, w = -1;        // the way it faces, one long (or none)
        std::uint32_t obj = 0;
        float share = -1;
        std::uint16_t rank = 0;
        std::uint8_t kind = 0;
        bool sure = false;  // the store's own light, no lamp's change to be asked for
        float pad = 0;
    };
    static_assert(sizeof(Bare) == 64);
    struct Grid {
        unsigned step = 1, gw = 0, gh = 0;
        std::vector<Node> nodes;
    };
    // A row's rays to trace: raster places and the nodes they shade; on the card's way, the rays made and their nodes.
    struct Batch {
        std::vector<double> x, y;
        std::vector<Node*> to;
        std::vector<surface::Ray> rays;
        std::vector<Node*> rto;
        void clear() { x.clear(), y.clear(), to.clear(); }
        void add(double px, double py, Node* o) {
            x.push_back(px), y.push_back(py), to.push_back(o);
            o->at[0] = float(px), o->at[1] = float(py), o->phase = std::uint8_t(phaseOf(px, py)), o->fold = std::uint8_t(foldOf(px, py));
        }
    };
    // Kept from view to view (a drag's steps): no allocation a step.
    Grid coarse, fine;
    std::vector<Pixel> outside, inner, blurred;
    std::vector<std::uint8_t> have;
    std::vector<Batch> rows_, edgeRows_;              // a grid's rows, a ring's edge pixels' rows
    std::vector<std::vector<unsigned>> edgeX_;        // each row's edge pixels
    std::vector<std::vector<Node>> edgeNodes_;        // and their nodes
    std::vector<size_t> rowAt_;                       // each row's first ray on the card's way
    std::vector<surface::Ray> cardRays_;
    std::vector<resume::Hit> cardHits_;
    std::vector<xpu2::interactive::rheastore::Look> cardLooks_, fineLooks_;  // the card's lookups (cardStore)
    std::vector<Batch> fineRows_;                     // the fine grid's rows, traced ahead on the card
    std::vector<size_t> fineRowAt_;
    std::vector<surface::Ray> fineRays_;
    std::vector<resume::Hit> fineHits_;
    std::vector<std::int64_t> fineAt_;                // each fine node's ray in fineRays_ (-1: none)
    std::vector<std::uint8_t> fineSet_;               // adaptive: each fine node made (1 traced or the coarse grid's, 2 interpolated)

    // Whether every mesh of the scene is triangles (no curves, no points): Embree's packets meet them all.
    static bool trianglesAlone(const async::CpuScene& scene) {
        if (!scene.plan) return false;
        // Render booleans: one ray at a time (CpuBackend::trace), which passes through what a cutter takes away
        // (booleanFilter). Four at a time went to Embree with no filter, so a view met the surfaces a cutter had cut away,
        // where XPU2's frames show the cut: the cut popped in and out as Rhea's pictures and XPU2's took turns (the user,
        // 2026-12-18: "xpu2 rhea with render booleans, has 'popping' artifacts where the render boolean isn't read").
        if (!scene.plan->booleanRoles.empty()) return false;
        for (const auto& m : scene.plan->meshes)
            if (!m.data || m.data->points || m.data->curveBasis) return false;
        return true;
    }
    // Up to four rays at once (Embree's packets), each hit made as CpuBackend::trace makes a triangle's.
    static void trace4(const async::CpuScene& scene, const async::CpuBackend& backend, const surface::Ray* rays, int count, resume::Hit* hits) {
        alignas(16) RTCRayHit4 rh;
        alignas(16) int valid[4];
        for (int k = 0; k < 4; ++k) {
            const bool on = k < count;
            const surface::Ray& r = rays[on ? k : 0];
            valid[k] = on ? -1 : 0;
            rh.ray.org_x[k] = r.origin.x, rh.ray.org_y[k] = r.origin.y, rh.ray.org_z[k] = r.origin.z;
            rh.ray.dir_x[k] = r.direction.x, rh.ray.dir_y[k] = r.direction.y, rh.ray.dir_z[k] = r.direction.z;
            rh.ray.tnear[k] = r.nearT, rh.ray.tfar[k] = r.farT, rh.ray.time[k] = backend.time;
            rh.ray.mask[k] = r.mask, rh.ray.id[k] = unsigned(k), rh.ray.flags[k] = 0;
            rh.hit.geomID[k] = RTC_INVALID_GEOMETRY_ID;
            for (unsigned l = 0; l < RTC_MAX_INSTANCE_LEVEL_COUNT; ++l) rh.hit.instID[l][k] = RTC_INVALID_GEOMETRY_ID;
        }
        RTCIntersectArguments args;
        rtcInitIntersectArguments(&args);
        rtcIntersect4(valid, scene.scene, &rh, &args);
        for (int k = 0; k < count; ++k) {
            resume::Hit& out = hits[k];
            out = resume::Hit{};
            if (rh.hit.geomID[k] == RTC_INVALID_GEOMETRY_ID) continue;
            out.geom = rh.hit.instID[0][k] != RTC_INVALID_GEOMETRY_ID ? rh.hit.instID[0][k] : rh.hit.geomID[k];
            out.prim = rh.hit.primID[k];
            const auto& mesh = *scene.plan->meshes[out.geom].data;
            if (mesh.points || mesh.curveBasis) {  // not met: such scenes take one ray at a time
                out = backend.trace(rays[k]);
                continue;
            }
            const auto t = mesh.triangles[out.prim];
            if (!resume::geometryHit(out, rays[k], backend.vertexOf(out.geom, mesh, t.a), backend.vertexOf(out.geom, mesh, t.b),
                                     backend.vertexOf(out.geom, mesh, t.c)))
                out.normal = {};
        }
    }
    // A box blur of the pixels' colour and confidence, radius r, twice each way (about a Gaussian); tmp its scratch.
    static void blur(std::vector<Pixel>& px, std::vector<Pixel>& tmp, unsigned w, unsigned h, unsigned r, unsigned threads) {
        if (!r || px.size() != size_t(w) * h) return;
        tmp.resize(px.size());
        auto pass = [&](const std::vector<Pixel>& from, std::vector<Pixel>& to, bool across) {
            const unsigned lines = across ? h : w, len = across ? w : h;
            parallel(std::max(1u, threads), lines, [&](size_t line) {
                auto at = [&](unsigned k) -> size_t { return across ? size_t(line) * w + k : size_t(k) * w + line; };
                double s[4] = {0, 0, 0, 0};
                int count = 0;
                for (unsigned k = 0; k <= std::min(r, len - 1); ++k) {
                    const Pixel& p = from[at(k)];
                    s[0] += p.rgb[0], s[1] += p.rgb[1], s[2] += p.rgb[2], s[3] += p.conf, ++count;
                }
                for (unsigned k = 0; k < len; ++k) {
                    Pixel& o = to[at(k)];
                    o = from[at(k)];
                    for (int ch = 0; ch < 3; ++ch) o.rgb[ch] = float(s[ch] / count);
                    o.conf = float(s[3] / count);
                    if (k + r + 1 < len) {
                        const Pixel& p = from[at(k + r + 1)];
                        s[0] += p.rgb[0], s[1] += p.rgb[1], s[2] += p.rgb[2], s[3] += p.conf, ++count;
                    }
                    if (k >= r) {
                        const Pixel& p = from[at(k - r)];
                        s[0] -= p.rgb[0], s[1] -= p.rgb[1], s[2] -= p.rgb[2], s[3] -= p.conf, --count;
                    }
                }
            });
        };
        for (int it = 0; it < 2; ++it) {
            pass(px, tmp, true);
            pass(tmp, px, false);
        }
    }
    // The grid's light smoothed over its surfaces (Options::smooth, rheastore::smoothNode): on the card where cardSmooth
    // takes it, else on the CPU's threads, the same arithmetic.
    void smoothGrid(Grid& g, unsigned threads) {
        namespace R = xpu2::interactive::rheastore;
        const auto began = std::chrono::steady_clock::now();
        smoothedOnCard = false;
        const size_t count = g.nodes.size();
        smoothNodes_.assign(count, R::SmoothNode{});
        smoothLight_.assign(count * 3, 0.0f);
        const float floorA = float(op.smoothFloor);
        parallel(threads, g.gh, [&](size_t j) {
            for (size_t k = j * g.gw; k < (j + 1) * g.gw; ++k) {
                const Node& o = g.nodes[k];
                for (int ch = 0; ch < 3; ++ch) smoothLight_[k * 3 + ch] = o.rgb[ch];
                if (o.kind != 1 || !(o.w > 0)) continue;
                R::SmoothNode& sn = smoothNodes_[k];
                sn.w = float(o.w), sn.obj = o.obj;
                // On a line (Rhea Draft): left as it is, and no neighbour's (gradients stop at the lines).
                if (!lines.empty()) {
                    const size_t px = std::min<size_t>(size_t(k % g.gw) * g.step, lineW_ - 1), py = std::min<size_t>(size_t(k / g.gw) * g.step, lineH_ - 1);
                    if (lines[py * lineW_ + px] > 0.25f) sn.flags |= 2u;
                }
                const float l = std::sqrt(o.n[0] * o.n[0] + o.n[1] * o.n[1] + o.n[2] * o.n[2]);
                if (l > 0) sn.n[0] = o.n[0] / l, sn.n[1] = o.n[1] / l, sn.n[2] = o.n[2] / l;
                const float lumA = 0.2126f * o.a[0] + 0.7152f * o.a[1] + 0.0722f * o.a[2];
                if (lumA >= floorA) {
                    sn.flags |= 1u;  // (|=: kept the line's mark above, which = cleared, so the smoothing crossed lines)
                    for (int ch = 0; ch < 3; ++ch) smoothLight_[k * 3 + ch] = o.rgb[ch] / std::max(o.a[ch], floorA);
                }
            }
        });
        R::SmoothParams sp;
        sp.gw = int(g.gw), sp.gh = int(g.gh), sp.depth = float(op.smoothDepth), sp.normal = float(op.smoothNormal), sp.light = float(op.smoothLight);
        const int passes = std::clamp(op.smoothPasses, 0, 6);
        if (cardSmooth && cardSmooth(smoothNodes_.data(), smoothLight_.data(), sp, passes)) smoothedOnCard = true;
        else {
            smoothOut_.resize(count * 3);
            for (int k = 0; k < passes; ++k) {
                sp.step = 1 << k;
                parallel(threads, g.gh, [&](size_t j) {
                    for (unsigned i = 0; i < g.gw; ++i) R::smoothNode(sp, smoothNodes_.data(), smoothLight_.data(), int(i), int(j), &smoothOut_[(j * g.gw + i) * 3]);
                });
                smoothLight_.swap(smoothOut_);
            }
        }
        parallel(threads, g.gh, [&](size_t j) {
            for (size_t k = j * g.gw; k < (j + 1) * g.gw; ++k) {
                Node& o = g.nodes[k];
                if (o.kind != 1 || !(o.w > 0)) continue;
                const bool demod = smoothNodes_[k].flags & 1u;
                for (int ch = 0; ch < 3; ++ch)
                    o.rgb[ch] = std::max(0.0f, smoothLight_[k * 3 + ch] * (demod ? std::max(o.a[ch], floorA) : 1.0f));
            }
        });
        smoothSeconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
    }
    // Rhea Draft's vector look (Options::vector, DESIGN.md 45). Each object's gradient: its light L(n) = c0 + c1 nx + c2 ny
    // + c3 nz (each channel; n the surface's normal, or the mirror direction where it is seen as it is), fitted by least squares to its nodes' diffuse light over their albedo
    // (an object with next to no diffuse colour, glass or metal, to its colour as the store gave it, kept as it is: no
    // albedo times it), then once more with the nodes far off the first fit weighed less; the sums eased from view to view
    // (half the last view's), so a drag's new surfaces add to the gradient and it does not jump.
    struct VectorSums { double A[4][4] = {}; double b[3][4] = {}; double n = 0, albedo = 0, lo = 1e30, hi = 0; };
    std::unordered_map<std::uint64_t, VectorSums> vectorSums_;
    std::unordered_map<std::uint64_t, std::array<float, 15>> vectorFit_;  // 12: its nodes' mean albedo; 13, 14: its light's least and most seen
    float vectorNear_ = 0;  // the view's median surface depth (vectorGrid's), where the lift toward paper starts
    static std::uint64_t vectorKey(std::uint32_t obj, bool dark) { return (std::uint64_t(obj) << 1) | (dark ? 1u : 0u); }
    static float lum3(const float* c) { return 0.2126f * c[0] + 0.7152f * c[1] + 0.0722f * c[2]; }
    // A node whose look is its reflection or its transmission, not its diffuse light: next to no albedo (black paint), or
    // a diffuse light under a quarter of its colour (glass, water and metal, whose albedo output MoonRay makes near white:
    // their diffuse light over it came out black, the dragon's glass). Fitted to its colour as the store gave it.
    static bool seenAsIs(const Node& o) {
        if (lum3(o.a) < 0.05f) return true;
        return o.dif[0] >= 0 && lum3(o.dif) < 0.25f * lum3(o.raw);
    }
    // The direction a node's gradient is over: its normal; for a node seen as it is, the mirror direction (the view's ray
    // reflected about the normal: a mirror's colour is what it reflects, so water's sky, brighter toward grazing, is its
    // gradient, not a highlight over it). False where there is none.
    static bool vectorDirection(const Node& o, bool asIs, double out[3]) {
        const double l = std::sqrt(double(o.n[0]) * o.n[0] + double(o.n[1]) * o.n[1] + double(o.n[2]) * o.n[2]);
        if (!(l > 0)) return false;
        double n[3] = {o.n[0] / l, o.n[1] / l, o.n[2] / l};
        const double dl = std::sqrt(double(o.d[0]) * o.d[0] + double(o.d[1]) * o.d[1] + double(o.d[2]) * o.d[2]);
        if (!asIs || !(dl > 0)) {
            for (int k = 0; k < 3; ++k) out[k] = n[k];
            return true;
        }
        const double d[3] = {o.d[0] / dl, o.d[1] / dl, o.d[2] / dl};
        const double dn = d[0] * n[0] + d[1] * n[1] + d[2] * n[2];
        for (int k = 0; k < 3; ++k) out[k] = d[k] - 2 * dn * n[k];
        return true;
    }
    // The way a node is shaded: its object's (the way most of the object's nodes are), else its own guess (seenAsIs).
    bool vectorDark(const Node& o) const {
        if (o.obj) {
            const auto a = vectorSums_.find(vectorKey(o.obj, false)), b = vectorSums_.find(vectorKey(o.obj, true));
            const double na = a != vectorSums_.end() ? a->second.n : 0.0, nb = b != vectorSums_.end() ? b->second.n : 0.0;
            if (na > 0 || nb > 0) return nb > na;
        }
        return seenAsIs(o);
    }
    // A node's sample for the fit: its key, value and direction; false where it is none (not a known surface, a fill).
    bool vectorSample(const Node& o, std::uint64_t& key, float v[3], double nn[3]) const {
        if (o.kind != 1 || !o.known || o.fill || o.obj == 0) return false;
        const bool dark = seenAsIs(o);
        if (!vectorDirection(o, dark, nn)) return false;
        key = vectorKey(o.obj, dark);
        for (int ch = 0; ch < 3; ++ch) {
            const float light = o.dif[0] >= 0 ? o.dif[ch] : o.raw[ch];
            v[ch] = dark ? o.raw[ch] : light / std::max(0.02f, o.a[ch]);
            if (!std::isfinite(v[ch])) return false;
        }
        return true;
    }
    static bool solve4(const double A[4][4], const double b[4], double x[4]) {
        double M[4][5];
        for (int r = 0; r < 4; ++r) {
            for (int c = 0; c < 4; ++c) M[r][c] = A[r][c];
            M[r][4] = b[r];
        }
        for (int c = 0; c < 4; ++c) {
            int best = c;
            for (int r = c + 1; r < 4; ++r)
                if (std::fabs(M[r][c]) > std::fabs(M[best][c])) best = r;
            if (!(std::fabs(M[best][c]) > 1e-12)) return false;
            if (best != c)
                for (int k = 0; k < 5; ++k) std::swap(M[c][k], M[best][k]);
            for (int r = 0; r < 4; ++r) {
                if (r == c) continue;
                const double f = M[r][c] / M[c][c];
                for (int k = c; k < 5; ++k) M[r][k] -= f * M[c][k];
            }
        }
        for (int r = 0; r < 4; ++r) x[r] = M[r][4] / M[r][r];
        return true;
    }
    // The sums' fit, damped: the normal's terms held toward none where few normals were seen (a face seen from one side
    // only would tilt the gradient past what it showed).
    static bool vectorSolve(const VectorSums& s, std::array<float, 15>& out) {
        if (s.n < 6) return false;
        double A[4][4];
        for (int r = 0; r < 4; ++r)
            for (int c = 0; c < 4; ++c) A[r][c] = s.A[r][c] + (r == c ? (r ? 0.05 : 1e-4) * s.n : 0.0);
        for (int ch = 0; ch < 3; ++ch) {
            double b[4], x[4];
            for (int k = 0; k < 4; ++k) b[k] = s.b[ch][k];
            if (!solve4(A, b, x)) return false;
            for (int k = 0; k < 4; ++k) out[ch * 4 + k] = float(x[k]);
        }
        out[12] = float(s.albedo / s.n);
        out[13] = float(s.lo < s.hi ? s.lo : 0.0), out[14] = float(s.hi);
        return true;
    }
    void vectorFit(const Grid& g) {
        std::unordered_map<std::uint64_t, VectorSums> now;
        for (int pass = 0; pass < 2; ++pass) {
            std::unordered_map<std::uint64_t, VectorSums> sums;
            for (const Node& o : g.nodes) {
                std::uint64_t key;
                float v[3];
                double nn[3];
                if (!vectorSample(o, key, v, nn)) continue;
                const double basis[4] = {1, nn[0], nn[1], nn[2]};
                double w = std::clamp(double(o.conf), 0.25, 1.0);
                if (pass == 1) {
                    // Far off the first fit (a reflection the diffuse light still had, a cell's stray colour): weighed less.
                    const auto it = vectorFit_.find(key);
                    if (it != vectorFit_.end()) {
                        double r = 0, m = 0;
                        for (int ch = 0; ch < 3; ++ch) {
                            const float* c = &it->second[ch * 4];
                            const double f = c[0] + c[1] * nn[0] + c[2] * nn[1] + c[3] * nn[2];
                            r += std::fabs(v[ch] - f), m += std::fabs(f);
                        }
                        const double scale = 0.3 * std::max(m, 0.03);
                        w /= 1.0 + (r / scale) * (r / scale);
                    }
                }
                // Into its object's sums, and its kind's across the scene (object 0): an object with too little of its
                // own (a piece of the sea seen at its edge) takes that, not its raw colour (the user's black patches).
                for (const std::uint64_t into : {key, vectorKey(0, (key & 1u) != 0)}) {
                VectorSums& s = sums[into];
                for (int r = 0; r < 4; ++r) {
                    for (int c = 0; c < 4; ++c) s.A[r][c] += w * basis[r] * basis[c];
                    for (int ch = 0; ch < 3; ++ch) s.b[ch][r] += w * basis[r] * v[ch];
                }
                s.n += w, s.albedo += w * lum3(o.a);
                // The light's range seen (its luminance, from the samples near the fit): the gradient is held within it.
                if (pass == 1 && w >= 0.125) {
                    const double y = 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2];
                    s.lo = std::min(s.lo, y), s.hi = std::max(s.hi, y);
                }
                }
            }
            for (auto& [key, s] : sums) {
                VectorSums all = s;
                const auto old = vectorSums_.find(key);
                if (old != vectorSums_.end()) {
                    for (int r = 0; r < 4; ++r) {
                        for (int c = 0; c < 4; ++c) all.A[r][c] += 0.5 * old->second.A[r][c];
                        for (int ch = 0; ch < 3; ++ch) all.b[ch][r] += 0.5 * old->second.b[ch][r];
                    }
                    all.n += 0.5 * old->second.n, all.albedo += 0.5 * old->second.albedo;
                    all.lo = std::min(all.lo, old->second.lo), all.hi = std::max(all.hi, old->second.hi);
                }
                std::array<float, 15> fit;
                if (vectorSolve(all, fit)) vectorFit_[key] = fit;
                if (pass == 1) now[key] = all;
            }
        }
        for (auto& [key, s] : now) vectorSums_[key] = s;
    }
    // The posterized textures (Options::poster): each material's, baked from a hit on it (posterSeeds_, met while shading;
    // baked at the start of the next picture, posterBake) and kept while the scene's plan is the same. A material whose
    // bake gave one colour (no texture by its surface coordinates) or failed is kept as none (a null).
    struct PosterSeed {
        resume::Hit hit;
        surface::Ray ray;
    };
    std::unordered_map<std::uint32_t, std::shared_ptr<const Posterized>> posters_;
    std::unordered_map<std::uint32_t, PosterSeed> posterSeeds_;
    std::shared_ptr<std::mutex> posterMutex_ = std::make_shared<std::mutex>();  // (shared: the warp stays copyable)
    const void* posterPlan_ = nullptr;
    double posterSeconds = 0;  // the last picture's baking
    const Posterized* posterOf(std::uint32_t mat) const {
        if (!mat) return nullptr;
        const auto it = posters_.find(mat - 1);
        return it == posters_.end() ? nullptr : it->second.get();
    }
    // A surface node's surface coordinates, and its albedo the posterized texture's there where its material has one;
    // a material not baked yet kept as a seed for the next picture.
    void posterAt(const async::CpuScene& scene, const async::CpuBackend& backend, const surface::Ray& ray, const resume::Hit& hit, Node& o) {
        if (!scene.plan || hit.geom >= scene.plan->meshes.size()) return;
        const std::uint32_t m = scene.plan->meshes[hit.geom].material;
        const auto it = posters_.find(m);
        if (it == posters_.end()) {
            std::lock_guard<std::mutex> lock(*posterMutex_);
            if (posterSeeds_.size() < 1024) posterSeeds_.emplace(m, PosterSeed{hit, ray});
            return;
        }
        if (!it->second) return;  // no texture by its surface coordinates: its albedo as it was
        xpu2::interactive::shade::State st{};
        if (!backend.surfaceState(hit, ray, st)) return;
        o.st[0] = st.s, o.st[1] = st.t;
        const auto c = it->second->at(st.s, st.t);
        for (int ch = 0; ch < 3; ++ch) o.pa[ch] = c[ch];
        o.mat = m + 1;
    }
    // The materials met in the last picture baked (posterPerStep at most), their colours sampled by XPU2's own shading
    // (async::CpuBackend::diffuseAt) at twice posterSize a side, in parallel; all forgotten when the plan changes.
    void posterBake(const async::CpuScene& scene, unsigned threads) {
        posterSeconds = 0;
        if (!op.vector || !op.poster || !scene.plan) return;
        const void* plan = scene.plan.get();
        if (plan != posterPlan_) posters_.clear(), posterSeeds_.clear(), posterPlan_ = plan;
        const auto began = std::chrono::steady_clock::now();
        for (int left = std::max(1, op.posterPerStep); left > 0 && !posterSeeds_.empty(); --left) {
            const auto first = posterSeeds_.begin();
            const std::uint32_t m = first->first;
            const PosterSeed seed = first->second;
            posterSeeds_.erase(first);
            if (posters_.count(m)) continue;
            const int size = std::clamp(op.posterSize, 8, 512), fine = 2 * size;
            std::vector<std::array<float, 3>> samples(size_t(fine) * fine);
            std::atomic<bool> failed{false};
            parallel(threads, size_t(fine), [&](size_t j) {
                async::CpuBackend backend{scene};
                for (int i = 0; i < fine && !failed.load(std::memory_order_relaxed); ++i) {
                    float rgb[3];
                    if (!backend.diffuseAt(seed.hit, seed.ray, float((i + 0.5) / fine), float((j + 0.5) / fine), 1.0f / float(fine), rgb)) {
                        failed = true;
                        return;
                    }
                    samples[j * fine + i] = {rgb[0], rgb[1], rgb[2]};
                }
            });
            if (failed) {
                posters_[m] = nullptr;
                continue;
            }
            // The bake samples at its fine texels' middles, as these were taken.
            auto colour = [&](double u, double v) {
                const int i = std::clamp(int(u * fine), 0, fine - 1), j = std::clamp(int(v * fine), 0, fine - 1);
                return samples[size_t(j) * fine + i];
            };
            Posterized baked = Posterized::bake(colour, size, op.posterLevels);
            posters_[m] = baked.levels > 1 ? std::make_shared<const Posterized>(std::move(baked)) : nullptr;
        }
        posterSeconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
    }
    // A pixel between grid nodes (sample): the posterized texture's change from the corners' albedo there, as much as
    // their vector look shows (gain), the cell one surface of one material whose surface coordinates are near together.
    void posterPixel(const std::array<const Node*, 4>& c, const double wt[4], unsigned step, Pixel& p) const {
        const std::uint32_t mat = c[0]->mat;
        if (!mat) return;
        for (int k = 1; k < 4; ++k)
            if (c[k]->kind != 1 || c[k]->mat != mat || c[k]->obj != c[0]->obj) return;
        const Posterized* poster = posterOf(mat);
        if (!poster) return;
        double s = 0, t = 0, gain = 0, a[3] = {0, 0, 0};
        float slo = c[0]->st[0], shi = slo, tlo = c[0]->st[1], thi = tlo;
        for (int k = 0; k < 4; ++k) {
            s += wt[k] * c[k]->st[0], t += wt[k] * c[k]->st[1], gain += wt[k] * c[k]->gain;
            for (int ch = 0; ch < 3; ++ch) a[ch] += wt[k] * c[k]->pa[ch];
            slo = std::min(slo, c[k]->st[0]), shi = std::max(shi, c[k]->st[0]), tlo = std::min(tlo, c[k]->st[1]), thi = std::max(thi, c[k]->st[1]);
        }
        // A cell across a seam of its surface coordinates (or the texture repeating many times in it): the nodes' own.
        const double spread = std::max(shi - slo, thi - tlo);
        if (!(gain > 0) || spread > 0.25) return;
        const auto here = poster->at(s, t, spread / std::max(1u, step));
        double d[3];
        for (int ch = 0; ch < 3; ++ch) d[ch] = here[ch] - a[ch];
        const double y = 0.2126 * d[0] + 0.7152 * d[1] + 0.0722 * d[2], sat = std::clamp(op.vectorSaturation, 0.0, 3.0);
        for (int ch = 0; ch < 3; ++ch) p.rgb[ch] = std::max(0.0f, float(p.rgb[ch] + gain * (y + sat * (d[ch] - y))));
    }
    // A node's colour in the vector look, from its parts (the same each time it is asked: a node copied from the coarse
    // grid to the fine one is made again from them, not from the colour it was given).
    // How much of a node is the store's own light in the hybrid look (the user, 2026-12-09: "it's not the confidence
    // levels, but just the areas that aren't learned is vector. so that means non-projected areas, and the radiance cache
    // would just get blurred/fade into the vector gradient"): all of it wherever the store has anything for it (known, or
    // found at any weight), none where it has nothing (a fill, or nothing found); near the part of its object the store
    // has nothing for, eased toward the gradient (Node::share, hybridFadeGrid). 0 outside the hybrid look.
    static bool hybridSeen(const Node& o) { return o.light ? o.seen : o.kind == 1 && !o.fill && (o.known || o.weight > 0); }
    float hybridShare(const Node& o) const {
        if (!op.hybrid || o.kind != 1) return 0.0f;
        if (!hybridSeen(o)) return 0.0f;
        return o.share >= 0 ? o.share : 1.0f;
    }
    // The hybrid look's fade over a grid (Options::hybridFade): each node the store has seen, a Gaussian of seen (1) and
    // not seen (0) over the nodes of its object about its depth, hybridFade pixels across; its share 0 at the border
    // (where that is a half) and whole a fade inside it, eased. Another object's nodes take no part: where two objects
    // meet, neither fades.
    struct FadeFrom {
        std::uint32_t obj;  // 0: no surface there
        float w;
    };
    std::vector<FadeFrom> fadeFrom_;
    std::vector<float> fadeValue_, fadeTmp_;
    void hybridFadeGrid(Grid& g, unsigned threads) {
        const size_t count = g.nodes.size();
        const double across = op.hybridFade > 0 ? op.hybridFade / std::max(1u, g.step) : 0.0;
        fading_ = false;
        if (!(across > 0.5)) {
            for (Node& o : g.nodes) o.share = -1;
            return;
        }
        // Every surface seen: nothing to fade toward.
        std::atomic<bool> unseen{false};
        parallel(threads, g.gh, [&](size_t j) {
            bool here = false;
            for (size_t k = j * g.gw; k < (j + 1) * g.gw; ++k) {
                Node& o = g.nodes[k];
                const bool seen = hybridSeen(o);
                o.share = seen ? 1.0f : 0.0f, here = here || (o.kind == 1 && o.obj && !seen);
            }
            if (here) unseen.store(true, std::memory_order_relaxed);
        });
        fading_ = unseen.load();
        if (!fading_) return;
        const double sigma = std::min(across * 0.5, 32.0);
        const int R = std::max(1, int(std::ceil(2.0 * sigma)));
        std::vector<float> wt(size_t(R) + 1);
        for (int k = 0; k <= R; ++k) wt[size_t(k)] = float(std::exp(-0.5 * (k / sigma) * (k / sigma)));
        // (What of a node that reads apart, 8 bytes in place of 330: 49 of them a node and pass.)
        fadeValue_.resize(count), fadeTmp_.resize(count), fadeFrom_.resize(count);
        parallel(threads, g.gh, [&](size_t j) {
            for (size_t k = j * g.gw; k < (j + 1) * g.gw; ++k) {
                const Node& o = g.nodes[k];
                fadeValue_[k] = hybridSeen(o) ? 1.0f : 0.0f;
                fadeFrom_[k] = {o.kind == 1 ? o.obj : 0u, float(o.w)};
            }
        });
        auto pass = [&](const std::vector<float>& from, std::vector<float>& to, bool sideways) {
            const long step = sideways ? 1 : long(g.gw);
            parallel(threads, g.gh, [&](size_t j) {
                for (unsigned i = 0; i < g.gw; ++i) {
                    const size_t k = j * g.gw + i;
                    const FadeFrom o = fadeFrom_[k];
                    if (!o.obj) {
                        to[k] = from[k];
                        continue;
                    }
                    const long here = sideways ? long(i) : long(j), last = long(sideways ? g.gw : g.gh) - 1;
                    const float near = 0.1f * o.w;
                    float sum = 0, total = 0;
                    for (long d = std::max(-long(R), -here); d <= std::min(long(R), last - here); ++d) {
                        const size_t q = size_t(long(k) + d * step);
                        const FadeFrom& c = fadeFrom_[q];
                        if (c.obj != o.obj || std::fabs(c.w - o.w) > near) continue;
                        const float weight = wt[size_t(std::abs(d))];
                        sum += weight * from[q], total += weight;
                    }
                    to[k] = total > 0 ? sum / total : from[k];
                }
            });
        };
        pass(fadeValue_, fadeTmp_, true);
        pass(fadeTmp_, fadeValue_, false);
        parallel(threads, g.gh, [&](size_t j) {
            for (size_t k = j * g.gw; k < (j + 1) * g.gw; ++k) {
                Node& o = g.nodes[k];
                if (!hybridSeen(o)) {
                    o.share = 0.0f;
                    continue;
                }
                const float u = std::clamp((fadeValue_[k] - 0.5f) / 0.5f, 0.0f, 1.0f);
                o.share = u * u * (3.0f - 2.0f * u);
            }
        });
    }
    void vectorNode(Node& o) const {
        const float paper = op.paper;
        o.gain = 0.0f;
        if (o.kind == 2) {
            return;
        }
        if (o.kind != 1) return;
        const bool none = o.fill || (!o.known && o.weight <= 0);
        const bool dark = vectorDark(o);
        // (vectorDark: an object is shaded one way, the way most of its nodes are. By its own guess a node of the sea with
        // an albedo just over 0.05 and no diffuse light took the sea's near empty diffuse gradient times that albedo, near
        // black: the user's black patches, found 2026-11-28 by the node dump, 479 nodes, all the sea's.)
        auto it = o.obj ? vectorFit_.find(vectorKey(o.obj, dark)) : vectorFit_.end();
        if (it == vectorFit_.end() && o.obj) it = vectorFit_.find(vectorKey(0, dark));  // its kind's, across the scene
        // No gradient for its object yet: the colour it was given (the store's, or Rhea Draft's lit fill), as before the
        // vector look. A fill on an object that has one takes it (the user, 2026-11-28: paper where there was no data
        // "looks really bad"; the gradients kept).
        if (it == vectorFit_.end()) return;
        // The radiance cache's own colour here (vectorMix's other end): the store's, or the fill it was given.
        float cache[3];
        for (int ch = 0; ch < 3; ++ch) cache[ch] = none ? o.rgb[ch] : o.raw[ch];
        double nn[3] = {0, 0, 0};
        vectorDirection(o, dark, nn);
        float L[3];
        for (int ch = 0; ch < 3; ++ch) {
            const float* c = &it->second[ch * 4];
            L[ch] = std::max(0.0f, float(c[0] + c[1] * nn[0] + c[2] * nn[1] + c[3] * nn[2]));
        }
        // Held within the light the object was seen with: a direction the store never saw (the sea near the camera, seen
        // steeply) took the straight fit past its data, below nothing (black patches) or far over (white blocks).
        {
            // The least is at least a third of its mean light: the sea's darkest sample was near nothing, and its fit ran
            // to nothing where its pieces face the camera steeply (the user's black patches stayed with the range alone).
            const float cmy[3] = {it->second[0], it->second[4], it->second[8]};
            const float floorY = float(op.vectorFloor) * std::max(0.0f, lum3(cmy));
            const float lo = std::max(it->second[13], floorY), hi = std::max(it->second[14], lo), y0 = lum3(L);
            if (hi > 0) {
                const float yc = std::clamp(y0, lo, hi);
                if (y0 > 1e-6f) {
                    for (int ch = 0; ch < 3; ++ch) L[ch] *= yc / y0;
                } else {
                    const float cm0[3] = {it->second[0], it->second[4], it->second[8]};
                    const float ym = std::max(1e-6f, lum3(cm0));
                    for (int ch = 0; ch < 3; ++ch) L[ch] = std::max(0.0f, cm0[ch]) * yc / ym;
                }
            }
        }
        const float ref = std::max(0.05f, lum3(draftLight_));
        // The light as one grey (its luminance), with more contrast about the view's light; stepped where asked.
        // The contrast about the object's own mean light (its gradient's constant term), not the view's: a dark object
        // (the glass dragon) keeps its brightness and only its range grows.
        const float y = lum3(L);
        const float cm[3] = {it->second[0], it->second[4], it->second[8]};
        const float mean = std::max(1e-4f, lum3(cm)) / ref;
        float t = y > 1e-6f ? y / ref : 0.0f;
        t = mean * std::pow(t / mean, float(std::clamp(op.vectorContrast, 0.25, 4.0)));
        // Glass and metal (seen as they are, a bright albedo): lifted to at least vectorGlass of what a white surface of
        // their albedo shows in the view's light (the user: the refractive dragon "would look brighter with light").
        if (dark && it->second[12] >= 0.3f) {
            const float floor = float(op.vectorGlass) * it->second[12];
            if (mean < floor) t *= floor / mean;
        }
        if (op.vectorBands > 0) t = std::ceil(t * float(op.vectorBands)) / float(op.vectorBands);
        const float shade = t * ref;
        float keep = 1.0f;  // the share of the albedo's colour left after the highlight's and the distance's lift toward paper
        // An object seen as it is keeps the colour of what it shows (its gradient's hue); any other its own colour.
        for (int ch = 0; ch < 3; ++ch) o.rgb[ch] = dark ? (y > 1e-6f ? L[ch] / y : 1.0f) * shade : std::max(0.0f, o.mat ? o.pa[ch] : o.a[ch]) * shade;
        const float s = float(std::clamp(op.vectorSaturation, 0.0, 3.0)), yy = lum3(o.rgb);
        for (int ch = 0; ch < 3; ++ch) o.rgb[ch] = std::max(0.0f, yy + s * (o.rgb[ch] - yy));
        // The highlight: where the store's colour (the facing it was seen from, highlights and reflections in it) rises
        // above the object's gradient, by highlightFrom of the brighter of the view's light and the gradient there, the
        // colour goes toward paper (whole at that share again), not light added over it. A mirror's even reflection is in
        // its gradient (seenAsIs), so only its glints are.
        // Only trusted data (half confidence or more, weighed by it): coarse cells' colours made blocky white patches.
        const float trust = o.known ? std::clamp((o.conf - 0.5f) / 0.5f, 0.0f, 1.0f) : 0.0f;
        const float over = none ? 0.0f : trust * (lum3(o.raw) - lum3(o.rgb));
        if (over > 0) {
            const double from = std::clamp(op.highlightFrom, 0.01, 4.0);
            const double u = std::clamp((over / std::max(ref, lum3(o.rgb)) - from) / from, 0.0, 1.0), k = u * u * (3 - 2 * u);
            for (int ch = 0; ch < 3; ++ch) o.rgb[ch] = float(o.rgb[ch] + k * (paper - o.rgb[ch]));
            keep *= float(1 - k);
        }
        // Farther than the view's median depth, lifted toward paper (as the lines fade there), most at lineFade times it.
        if (op.vectorLift > 0 && vectorNear_ > 0 && o.depth > vectorNear_) {
            const double span = std::max(0.5, op.lineFade - 1.0) * vectorNear_;
            const double u = std::clamp((o.depth - vectorNear_) / span, 0.0, 1.0), k = std::clamp(op.vectorLift, 0.0, 1.0) * u * (2 - u);
            for (int ch = 0; ch < 3; ++ch) o.rgb[ch] = float(o.rgb[ch] + k * (paper - o.rgb[ch]));
            keep *= float(1 - k);
        }
        // Settling at rest: the vector look giving way to the radiance cache's colours (vectorMix 0 to 1).
        // The hybrid look: as far as the store knows the node, its own light (hybridShare).
        const float mix = std::max(std::clamp(op.vectorMix, 0.0f, 1.0f), hybridShare(o));
        if (mix > 0)
            for (int ch = 0; ch < 3; ++ch) o.rgb[ch] += mix * (cache[ch] - o.rgb[ch]);
        // A pixel between nodes shows the posterized texture's change by this (posterPixel): the albedo times the shade,
        // as much as the lifts and the settling left of it. An object seen as it is shows its gradient's hue, not its albedo.
        o.gain = o.mat && !dark ? shade * keep * (1.0f - mix) : 0.0f;
    }
    // The vector look's shading and highlights softened (Options::vectorBlur): a separable Gaussian over the grid's nodes,
    // each taking only nodes of its object at about its depth (lifted depth within a tenth) and off the lines, on the colour
    // over the albedo (an object seen as it is: the colour itself), so textures stay sharp.
    std::vector<float> blurValue_, blurTmp_, blurMod_;
    std::vector<std::uint8_t> blurUse_;
    void vectorBlurGrid(Grid& g, unsigned threads) {
        if (!(op.vectorBlur > 0)) return;
        const double sigma = std::min(op.vectorBlur, 32.0);
        const int R = std::max(1, int(std::ceil(2.5 * sigma)));
        std::vector<float> wt(size_t(R) + 1);
        for (int k = 0; k <= R; ++k) wt[size_t(k)] = float(std::exp(-0.5 * (k / sigma) * (k / sigma)));
        const size_t count = g.nodes.size();
        blurValue_.assign(count * 3, 0.0f), blurTmp_.assign(count * 3, 0.0f), blurMod_.assign(count * 3, 1.0f), blurUse_.assign(count, 0);
        parallel(threads, g.gh, [&](size_t j) {
            for (size_t k = j * g.gw; k < (j + 1) * g.gw; ++k) {
                const Node& o = g.nodes[k];
                bool use = o.kind == 1 && o.obj && o.w > 0;
                if (use && !lines.empty()) {
                    const size_t px = std::min<size_t>(size_t(k % g.gw) * g.step, lineW_ - 1), py = std::min<size_t>(size_t(k / g.gw) * g.step, lineH_ - 1);
                    if (lines[py * lineW_ + px] > 0.25f) use = false;
                }
                blurUse_[k] = use;
                const bool demod = use && !vectorDark(o) && lum3(o.a) >= 0.02f;  // as vectorNode shaded it (a halo where not)
                for (int ch = 0; ch < 3; ++ch) {
                    blurMod_[k * 3 + ch] = demod ? std::max(0.02f, o.a[ch]) : 1.0f;
                    blurValue_[k * 3 + ch] = o.rgb[ch] / blurMod_[k * 3 + ch];
                }
            }
        });
        auto pass = [&](const std::vector<float>& from, std::vector<float>& to, bool across) {
            parallel(threads, g.gh, [&](size_t j) {
                for (unsigned i = 0; i < g.gw; ++i) {
                    const size_t k = j * g.gw + i;
                    const Node& o = g.nodes[k];
                    if (!blurUse_[k]) {
                        for (int ch = 0; ch < 3; ++ch) to[k * 3 + ch] = from[k * 3 + ch];
                        continue;
                    }
                    double sum[3] = {0, 0, 0}, total = 0;
                    for (int d = -R; d <= R; ++d) {
                        const long ii = across ? long(i) + d : long(i), jj = across ? long(j) : long(j) + d;
                        if (ii < 0 || jj < 0 || ii >= long(g.gw) || jj >= long(g.gh)) continue;
                        const size_t q = size_t(jj) * g.gw + size_t(ii);
                        if (!blurUse_[q]) continue;
                        const Node& c = g.nodes[q];
                        if (c.obj != o.obj || std::fabs(c.w - o.w) > 0.1 * o.w) continue;
                        // Not across a crease (normals over about 35 degrees apart): the scales keep their shape with no
                        // lines to stop the blur (the user's dragon, outlines off: one flat blob).
                        const double dn = double(c.n[0]) * o.n[0] + double(c.n[1]) * o.n[1] + double(c.n[2]) * o.n[2];
                        const double ln = std::sqrt((double(c.n[0]) * c.n[0] + double(c.n[1]) * c.n[1] + double(c.n[2]) * c.n[2]) *
                                                    (double(o.n[0]) * o.n[0] + double(o.n[1]) * o.n[1] + double(o.n[2]) * o.n[2]));
                        if (!(ln > 0) || dn < op.vectorBlurCrease * ln) continue;
                        const double wq = wt[size_t(std::abs(d))];
                        for (int ch = 0; ch < 3; ++ch) sum[ch] += wq * from[q * 3 + ch];
                        total += wq;
                    }
                    for (int ch = 0; ch < 3; ++ch) to[k * 3 + ch] = total > 0 ? float(sum[ch] / total) : from[k * 3 + ch];
                }
            });
        };
        pass(blurValue_, blurTmp_, true);
        pass(blurTmp_, blurValue_, false);
        parallel(threads, g.gh, [&](size_t j) {
            for (size_t k = j * g.gw; k < (j + 1) * g.gw; ++k)
                if (blurUse_[k]) {
                    // The hybrid look: a node the store knows keeps its light as it is, only its vector share softened.
                    const float keep = hybridShare(g.nodes[k]);
                    for (int ch = 0; ch < 3; ++ch) {
                        const float blurred = std::max(0.0f, blurValue_[k * 3 + ch] * blurMod_[k * 3 + ch]);
                        g.nodes[k].rgb[ch] = blurred + keep * (g.nodes[k].rgb[ch] - blurred);
                    }
                }
        });
    }
    // One line a node of the fine grid (Options::vectorDebug): where it is, what it is, what it was given.
    void vectorDebugWrite(const Grid& g, const std::vector<Node>& before) const {
        if (op.vectorDebug.empty() || &g != &fine) return;
        FILE* f = std::fopen(op.vectorDebug.c_str(), "w");
        if (!f) return;
        std::fprintf(f, "i j step kind obj known fill weight conf rawY rgbY beforeY aY dif0 dark own kindFit n\n");
        for (size_t k = 0; k < g.nodes.size(); ++k) {
            const Node& o = g.nodes[k];
            const bool dark = vectorDark(o);
            const bool own = o.obj && vectorFit_.count(vectorKey(o.obj, dark));
            const bool kindFit = vectorFit_.count(vectorKey(0, dark)) != 0;
            std::fprintf(f, "%zu %zu %u %d %u %d %d %.3f %.3f %.4f %.4f %.4f %.3f %.4f %d %d %d %.2f %.2f %.2f\n", k % g.gw, k / g.gw, g.step,
                         int(o.kind), o.obj, int(o.known), int(o.fill), o.weight, o.conf, lum3(o.raw), lum3(o.rgb), lum3(before[k].rgb),
                         lum3(o.a), o.dif[0], int(dark), int(own), int(kindFit), o.n[0], o.n[1], o.n[2]);
        }
        std::fclose(f);
    }
    void vectorGrid(Grid& g, unsigned threads, bool learn = true) {
        if (learn) {
            vectorFit(g);
            std::vector<float> depths;
            depths.reserve(g.nodes.size());
            for (const Node& o : g.nodes)
                if (o.kind == 1 && o.depth > 0 && std::isfinite(o.depth)) depths.push_back(o.depth);
            if (!depths.empty()) {
                std::nth_element(depths.begin(), depths.begin() + depths.size() / 2, depths.end());
                vectorNear_ = depths[depths.size() / 2];
            }
        }
        if (op.hybrid) hybridFadeGrid(g, threads);
        std::vector<Node> before;
        if (!op.vectorDebug.empty() && &g == &fine) before = g.nodes;
        parallel(threads, g.gh, [&](size_t j) {
            for (size_t k = j * g.gw; k < (j + 1) * g.gw; ++k) vectorNode(g.nodes[k]);
        });
        if (!before.empty()) vectorDebugWrite(g, before);
    }
    // Rhea Draft's flat fill lit as the view is (DESIGN.md 42): a surface the store has nothing for was its albedo under a
    // light of one, so a bright room's unknown wall came out near black beside the same wall known (the interior's left
    // wall, the block behind the car). Its colour is now times its object's light: the mean of that object's known
    // surfaces' light over their albedo (a floor lit as the floor is, a wall as the wall), else, for an object the store
    // knows nothing of yet, the view's median light (the mean let a white sofa light a dark wooden floor white). Both
    // eased from view to view (half each) so a fill does not pulse as the known share changes.
    // The light a point of a surface the store does not know gets from the scene's lights (Options::firstLight): for each
    // light (or firstLightPick of them, picked), its samples' radiance times the cosine over their pdf, where a shadow ray
    // reaches it. The irradiance, each channel; false where it cannot be worked out. Its numbers come from the ray's
    // direction, the same for the same pixel from one step to the next, so the noise does not crawl as the view moves.
    bool firstLit(const async::CpuScene& scene, const async::CpuBackend& backend, const surface::Ray& ray, const resume::Hit& hit,
                  double irr[3]) const {
        namespace xl = xpu2::interactive::lights;
        irr[0] = irr[1] = irr[2] = 0.0;
        if (hit.geom == ~0u || !scene.plan) return false;
        const auto& all = scene.plan->lights;
        const std::uint32_t count = std::uint32_t(all.size());
        if (!count) return false;
        std::uint32_t bits[3];
        std::memcpy(&bits[0], &ray.direction.x, 4), std::memcpy(&bits[1], &ray.direction.y, 4), std::memcpy(&bits[2], &ray.direction.z, 4);
        std::uint64_t state = (std::uint64_t(bits[0]) * 0x9e3779b97f4a7c15ull) ^ (std::uint64_t(bits[1]) << 21) ^ (std::uint64_t(bits[2]) * 0xbf58476d1ce4e5b9ull);
        auto next = [&]() {
            state += 0x9e3779b97f4a7c15ull;
            std::uint64_t z = state;
            z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ull, z = (z ^ (z >> 27)) * 0x94d049bb133111ebull;
            return float((z ^ (z >> 31)) >> 40) * 0x1p-24f;
        };
        const surface::V3 n = hit.normal, p = hit.point;
        const std::uint32_t set = backend.lightSet(hit.geom);
        const std::uint32_t picks = count <= std::uint32_t(std::max(1, op.firstLightPick)) ? count : std::uint32_t(std::max(1, op.firstLightPick));
        const double weight = double(count) / picks;
        const int per = std::max(1, op.firstLightSamples);
        for (std::uint32_t k = 0; k < picks; ++k) {
            const std::uint32_t i = picks == count ? k : std::min(count - 1, std::uint32_t(next() * count));
            if (!backend.inSet(set, i)) continue;
            const xl::Light& L = backend.light(i);
            for (int s = 0; s < per; ++s) {
                float r[3] = {next(), next(), next()};
                surface::V3 wi;
                xl::Hit lh;
                if (!xl::sample(L, p, &n, r, wi, lh)) continue;
                float pdf = 0.0f;
                const surface::V3 li = xl::eval(L, p, wi, lh, pdf);
                const float cosine = n.x * wi.x + n.y * wi.y + n.z * wi.z;
                if (!(pdf > 0.0f) || !(cosine > 0.0f) || !std::isfinite(pdf)) continue;
                float near = 0.0f, far = std::isfinite(lh.distance) ? xl::HitEpsilonEnd * lh.distance : INFINITY;
                // Its start and end as a shadow ray toward the light keeps them (paths::lightShadowSpanScalar).
                near = std::max(near, L.minShadowDistance);
                far = std::max(far - (L.clearRadiusFalloff > 0.0f ? 0.0f : L.clearRadius), near);
                if (!backend.visible(hit.origin, wi, near, far)) continue;
                const double f = weight * cosine / (double(pdf) * per);
                irr[0] += li.x * f, irr[1] += li.y * f, irr[2] += li.z * f;
            }
        }
        return std::isfinite(irr[0] + irr[1] + irr[2]);
    }
    // The scene's lights' glossy highlights at a hit, toward the camera (Options::specLights): the hit shaded as XPU2
    // shades a camera ray's (its material, maps and lobes), each light (specLightPick of them) sampled once with a shadow
    // ray, through the glossy lobes alone (the diffuse light the cells hold; a mirror's reflection of a light is the
    // environment's and the reflected surfaces' look, reflectedAt). Its numbers from the ray's direction, as firstLit's.
    bool litSpecular(const async::CpuScene& scene, const async::CpuBackend& backend, const surface::Ray& ray, const resume::Hit& hit,
                     double out[3]) const {
        namespace xl = xpu2::interactive::lights;
        namespace sh = xpu2::interactive::shade;
        out[0] = out[1] = out[2] = 0.0;
        if (hit.geom == ~0u || !scene.plan) return false;
        const std::uint32_t count = std::uint32_t(scene.plan->lights.size());
        if (!count) return false;
        sh::State st;
        st.pathType = sh::PathPrimary;
        float presence = 1.0f;
        sh::Bsdf& bsdf = backend.bsdf();
        sh::reset(bsdf);
        if (backend.shade(hit, ray, st, bsdf, presence) != xpu2::interactive::tex::Ready) return false;
        const sh::Slice slice{st.Ng, st.wo, sh::AllLobeTypes, false, true, st.entering};
        std::uint32_t bits[3];
        std::memcpy(&bits[0], &ray.direction.x, 4), std::memcpy(&bits[1], &ray.direction.y, 4), std::memcpy(&bits[2], &ray.direction.z, 4);
        std::uint64_t state = (std::uint64_t(bits[0]) * 0x9e3779b97f4a7c15ull) ^ (std::uint64_t(bits[1]) << 21) ^ (std::uint64_t(bits[2]) * 0xbf58476d1ce4e5b9ull) ^ 0x5bd1e995ull;
        auto next = [&]() {
            state += 0x9e3779b97f4a7c15ull;
            std::uint64_t z = state;
            z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ull, z = (z ^ (z >> 27)) * 0x94d049bb133111ebull;
            return float((z ^ (z >> 31)) >> 40) * 0x1p-24f;
        };
        const std::uint32_t set = backend.lightSet(hit.geom);
        const std::uint32_t pick = std::uint32_t(std::max(1, op.specLightPick));
        const std::uint32_t picks = count <= pick ? count : pick;
        const double weight = double(count) / picks;
        bool any = false;
        for (std::uint32_t k = 0; k < picks; ++k) {
            const std::uint32_t i = picks == count ? k : std::min(count - 1, std::uint32_t(next() * count));
            if (!backend.inSet(set, i)) continue;
            const xl::Light& L = backend.light(i);
            float r[3] = {next(), next(), next()};
            surface::V3 wi;
            xl::Hit lh;
            if (!xl::sample(L, st.P, &st.N, r, wi, lh)) continue;
            float pdfL = 0.0f;
            const surface::V3 li = xl::eval(L, st.P, wi, lh, pdfL);
            if (!(pdfL > 0.0f) || !std::isfinite(pdfL)) continue;
            const std::uint32_t flags = sh::surfaceFlags(slice, bsdf.spherical, wi);
            sh::Color f{0, 0, 0};
            for (std::uint32_t q = 0; q < bsdf.topCount; ++q) {
                const sh::Lobe& lobe = sh::topLobe(bsdf, q);
                if (!(lobe.type & sh::Glossy) || !sh::matchesFlags(lobe.type, flags)) continue;
                float pdf = 0.0f;
                const sh::Color g = sh::lobeEval(bsdf, bsdf.top[q], slice, wi, pdf);
                if (!sh::finite3(g)) continue;
                f += g;
            }
            if (!(f.x + f.y + f.z > 0.0f)) continue;
            float near = std::max(0.0f, L.minShadowDistance), far = std::isfinite(lh.distance) ? xl::HitEpsilonEnd * lh.distance : INFINITY;
            far = std::max(far - (L.clearRadiusFalloff > 0.0f ? 0.0f : L.clearRadius), near);
            if (!backend.visible(hit.origin, wi, near, far)) continue;
            const double w = weight / double(pdfL);
            out[0] += li.x * f.x * w, out[1] += li.y * f.y * w, out[2] += li.z * f.z * w;
            any = true;
        }
        return any && std::isfinite(out[0] + out[1] + out[2]);
    }
    // The outlines smoothed by what covers them (Options::edgeRays). What each pixel shows (its object, 0 the environment, ~0
    // nothing; its lifted depth; its normal) from its own ray where it had one, else its cell's nearest corner.
    struct Shown {
        std::uint32_t obj = ~0u;
        float w = 0, n[3] = {0, 0, 0};  // the way it faces, one long
        void faces(float x, float y, float z) {
            const float l = std::sqrt(x * x + y * y + z * z), k = l > 0 ? 1.0f / l : 0.0f;
            n[0] = x * k, n[1] = y * k, n[2] = z * k;
        }
        float along(const Shown& b) const { return n[0] * b.n[0] + n[1] * b.n[1] + n[2] * b.n[2]; }
    };
    std::vector<Shown> shown_, shownNodes_;
    bool shownReady_ = false;  // shown_ is this picture's already (draw, ringTogether)
    // What each pixel shows as the grid has it, its nearest node's.
    void shownFrom(const Grid& g, unsigned w, unsigned h, unsigned threads) {
        shownNodes_.resize(g.nodes.size()), shown_.resize(size_t(w) * h);
        parallel(threads, g.gh, [&](size_t j) {
            for (size_t k = j * g.gw; k < (j + 1) * g.gw; ++k) shownNodes_[k] = shownOf(g.nodes[k]);
        });
        parallel(threads, h, [&](size_t y) {
            const Shown* row = &shownNodes_[(y / g.step + (2 * (y % g.step) >= g.step ? 1 : 0)) * g.gw];
            for (unsigned x = 0; x < w; ++x) shown_[y * w + x] = row[x / g.step + (2 * (x % g.step) >= g.step ? 1 : 0)];
        });
    }
    std::vector<std::vector<unsigned>> coverX_;
    std::vector<surface::Ray> coverRays_;
    std::vector<resume::Hit> coverHits_;
    std::vector<size_t> coverAt_;
    std::vector<float> coverColour_;
    static Shown shownOf(const Bare& o) {
        Shown s;
        if (o.kind == 2) s.obj = 0;
        else if (o.kind == 1) s.obj = o.obj, s.w = float(o.w), s.n[0] = o.n[0], s.n[1] = o.n[1], s.n[2] = o.n[2];
        return s;
    }
    static Shown shownOf(const Node& o) {
        Shown s;
        if (o.kind == 2) s.obj = 0;
        else if (o.kind == 1) s.obj = o.obj, s.w = float(o.w), s.faces(o.n[0], o.n[1], o.n[2]);
        return s;
    }
    // A pixel's colour as much darker as a dwVintageCamera's lens leaves it there (View::dims).
    static void throughGlass(const View& nv, unsigned x, unsigned y, float* rgb) {
        float much[3];
        if (nv.dims(x + 0.5, y + 0.5, much))
            for (int ch = 0; ch < 3; ++ch) rgb[ch] *= much[ch];
    }
    static double facing(const float* a, const float* b) {
        const double l = std::sqrt((double(a[0]) * a[0] + double(a[1]) * a[1] + double(a[2]) * a[2]) * (double(b[0]) * b[0] + double(b[1]) * b[1] + double(b[2]) * b[2]));
        return l > 0 ? (double(a[0]) * b[0] + double(a[1]) * b[1] + double(a[2]) * b[2]) / l : 1.0;
    }
    // Two values further apart than much on the screen (their square roots, held to white).
    static bool partedBy(float least, float most, double much) {
        return std::sqrt(std::clamp(double(most), 0.0, 1.0)) - std::sqrt(std::clamp(double(least), 0.0, 1.0)) > much;
    }
    // The pixels traced each (edgeRows_), every second one shaded (Options::stepHalf).
    std::vector<std::int32_t> edgeAt_;     // a pixel's ray of them (-1: none)
    std::vector<std::uint32_t> edgePix_;   // a ray's pixel
    std::vector<std::uint8_t> edgeTurn_;   // when it is shaded: 0 first, 1 once those beside it are
    template <class MakeRays, class Place, class Shade, class Finish>
    void halfEdges(const async::CpuScene& scene, unsigned w, unsigned h, unsigned threads, bool cardLooks, const MakeRays& makeRays, const Place& place, const Shade& shade,
                   const Finish& finishEdge, std::atomic<size_t>& traced, std::atomic<size_t>& empty) {
        const size_t count = makeRays(edgeRows_, cardRays_, rowAt_);
        if (!count) return;
        cardHits_.resize(count);
        if (cardLooks) cardLooks_.resize(count);
        const auto sent = std::chrono::steady_clock::now();
        const bool onCard = cardTrace && cardTrace(cardRays_.data(), count, cardHits_.data(), cardLooks ? cardLooks_.data() : nullptr);
        if (onCard) cardSeconds += std::chrono::duration<double>(std::chrono::steady_clock::now() - sent).count(), cardRays += count;
        constexpr size_t Chunk = 32;  // rays a thread takes at a time: a row of the car's pixels was 9 ms of one thread's
        const size_t chunks = (count + Chunk - 1) / Chunk;
        edgeAt_.assign(size_t(w) * h, -1), edgePix_.resize(count), edgeTurn_.resize(count);
        auto nodeOf = [&](size_t k) -> Node& { return *edgeRows_[edgePix_[k] / w].rto[k - rowAt_[edgePix_[k] / w]]; };
        parallel(threads, h, [&](size_t y) {
            async::CpuBackend backend{scene};
            const Batch& b = edgeRows_[y];
            for (size_t k = rowAt_[y]; k < rowAt_[y + 1]; ++k) {
                Node& o = *b.rto[k - rowAt_[y]];
                const unsigned x = edgeX_[y][size_t(&o - edgeNodes_[y].data())];
                if (!onCard) cardHits_[k] = backend.trace(cardRays_[k]);
                place(cardHits_[k], o);
                edgePix_[k] = std::uint32_t(y * w + x), edgeAt_[y * w + x] = std::int32_t(k);
            }
        });
        // The pixels beside one that show its surface and are done before it: the checkerboard's other half, and those the
        // grid gave their colour. Theirs into to; how many.
        auto beside = [&](size_t k, size_t to[4]) {
            const Node& o = nodeOf(k);
            const int x = int(edgePix_[k] % w), y = int(edgePix_[k] / w);
            int found = 0;
            static constexpr int Way[4][2] = {{-1, 0}, {1, 0}, {0, -1}, {0, 1}};
            for (const auto& d : Way) {
                const int xx = x + d[0], yy = y + d[1];
                if (xx < 0 || yy < 0 || xx >= int(w) || yy >= int(h)) continue;
                const size_t j = size_t(yy) * w + size_t(xx);
                const Node* c;
                if (edgeAt_[j] >= 0) c = &nodeOf(size_t(edgeAt_[j]));
                else {
                    const auto four = corners(fine, unsigned(xx), unsigned(yy));
                    c = four[(2 * (unsigned(xx) % fine.step) >= fine.step ? 1 : 0) + (2 * (unsigned(yy) % fine.step) >= fine.step ? 2 : 0)];
                }
                if (c->kind != o.kind) continue;
                if (o.kind == 1 && (c->obj != o.obj || std::fabs(c->w - o.w) > op.jump * std::max(c->w, o.w) || facing(c->n, o.n) < op.edgeCrease)) continue;
                to[found++] = j;
            }
            return found;
        };
        parallel(threads, chunks, [&](size_t c) {
            for (size_t k = c * Chunk; k < std::min(count, (c + 1) * Chunk); ++k) {
                const unsigned x = edgePix_[k] % w, y = edgePix_[k] / w;
                size_t to[4];
                edgeTurn_[k] = ((x + y) & 1u) && beside(k, to) >= 2 ? 1 : 0;
            }
        });
        std::atomic<size_t> shaded{0}, taken{0};
        auto shadeOne = [&](async::CpuBackend& backend, size_t k, size_t& unknownHere) {
            Node& o = nodeOf(k);
            shade(backend, cardRays_[k], cardHits_[k], o, onCard && cardLooks ? &cardLooks_[k] : nullptr);
            if (!o.known) ++unknownHere;
            finishEdge(backend, edgePix_[k] % w, edgePix_[k] / w, o);
        };
        const auto began = std::chrono::steady_clock::now();
        for (int turn = 0; turn < 2; ++turn)
            parallel(threads, chunks, [&](size_t c) {
                async::CpuBackend backend{scene};
                size_t shadedHere = 0, takenHere = 0, unknownHere = 0;
                for (size_t k = c * Chunk; k < std::min(count, (c + 1) * Chunk); ++k) {
                    if (edgeTurn_[k] != turn) continue;
                    if (turn) {
                        size_t from[4];
                        const int found = beside(k, from);
                        float least[3] = {1e30f, 1e30f, 1e30f}, most[3] = {-1e30f, -1e30f, -1e30f}, sum[3] = {0, 0, 0}, conf = 0;
                        for (int q = 0; q < found; ++q) {
                            const Pixel& c4 = inner[from[q]];
                            conf += c4.conf;
                            for (int ch = 0; ch < 3; ++ch) least[ch] = std::min(least[ch], c4.rgb[ch]), most[ch] = std::max(most[ch], c4.rgb[ch]), sum[ch] += c4.rgb[ch];
                        }
                        bool agree = found >= 2;
                        for (int ch = 0; ch < 3; ++ch) agree = agree && !partedBy(least[ch], most[ch], op.stepAgree);
                        if (agree) {
                            const Node& o = nodeOf(k);
                            Pixel& p = inner[edgePix_[k]];
                            for (int ch = 0; ch < 3; ++ch) p.rgb[ch] = sum[ch] / float(found);
                            p.conf = conf / float(found), p.w = o.kind == 1 ? o.w : -1.0, p.depth = o.kind == 1 ? o.depth : 0.0f;
                            ++takenHere;
                            continue;
                        }
                    }
                    shadeOne(backend, k, unknownHere), ++shadedHere;
                }
                shaded.fetch_add(shadedHere, std::memory_order_relaxed), taken.fetch_add(takenHere, std::memory_order_relaxed);
                empty.fetch_add(unknownHere, std::memory_order_relaxed);
            });
        shadeSeconds += std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
        stepShaded = shaded.load(), stepTaken = taken.load();
        traced.fetch_add(count, std::memory_order_relaxed);
    }
    template <class Shade, class Rows>
    void coverEdges(const View& nv, const async::CpuScene& scene, unsigned w, unsigned h, unsigned threads, std::vector<float>& color, const Shade& shade,
                    const Rows&) {
        const size_t n = size_t(w) * h;
        auto lap = std::chrono::steady_clock::now();
        auto since = [&] {
            const auto now = std::chrono::steady_clock::now();
            const double s = std::chrono::duration<double>(now - lap).count();
            lap = now;
            return s;
        };
        coverX_.resize(h);
        const unsigned step = fine.step, cw = fine.gw ? fine.gw - 1 : 0;
        if (!shownReady_) {
            shownFrom(fine, w, h, threads);
            parallel(threads, h, [&](size_t y) {
                for (size_t e = 0; e < edgeX_[y].size(); ++e) shown_[y * w + edgeX_[y][e]] = shownOf(edgeNodes_[y][e]);
            });
        }
        // The pixels on an outline: beside another object, more than a step's depth off the line its neighbours' depths make
        // (lifted depths are straight over a plane), or across a crease.
        const float crease = float(op.edgeCrease);
        parallel(threads, h, [&](size_t yy) {
            std::vector<unsigned>& list = coverX_[yy];
            list.clear();
            const std::uint8_t* about = shownReady_ ? &edgeCells_[yy / step * cw] : nullptr;
            for (unsigned x = 0; x < w; ++x) {
                if (about && about[x / step] != 1) {  // (nothing but smooth cells about it)
                    x = (x / step + 1) * step - 1;
                    continue;
                }
                const size_t i = yy * w + x;
                const Shown& a = shown_[i];
                if (a.obj == ~0u) continue;
                bool edge = false;
                for (int down = 0; down < 2 && !edge; ++down) {
                    const bool before = down ? yy > 0 : x > 0, after = down ? yy + 1 < h : x + 1 < w;
                    const size_t step = down ? w : 1;
                    const Shown* p = before ? &shown_[i - step] : nullptr;
                    const Shown* q = after ? &shown_[i + step] : nullptr;
                    for (const Shown* b : {p, q})
                        if (b && (b->obj != a.obj || (a.obj && a.along(*b) < crease))) edge = true;
                    if (!edge && a.obj && p && q && std::fabs(double(p->w) + q->w - 2.0 * a.w) > op.jump * a.w) edge = true;
                }
                if (edge && op.edgeContrast > 0) {
                    float least[3] = {1e30f, 1e30f, 1e30f}, most[3] = {-1e30f, -1e30f, -1e30f};
                    for (int dy = -1; dy <= 1; ++dy)
                        for (int dx = -1; dx <= 1; ++dx) {
                            const int xx = int(x) + dx, up = int(yy) + dy;
                            if (xx < 0 || up < 0 || xx >= int(w) || up >= int(h)) continue;
                            const float* c = &color[(size_t(up) * w + size_t(xx)) * 3];
                            for (int ch = 0; ch < 3; ++ch) least[ch] = std::min(least[ch], c[ch]), most[ch] = std::max(most[ch], c[ch]);
                        }
                    edge = false;
                    for (int ch = 0; ch < 3; ++ch) edge = edge || partedBy(least[ch], most[ch], op.edgeContrast);
                }
                if (edge) list.push_back(x);
            }
        });
        coverAt_.assign(size_t(h) + 1, 0);
        for (size_t y = 0; y < h; ++y) coverAt_[y + 1] = coverAt_[y] + coverX_[y].size();
        covered = coverAt_[h], coverShaded = 0;
        coverFindSeconds = since();
        if (!covered) return;
        const int S = std::clamp(op.edgeRays, 1, 16);
        coverColour_.resize(covered * 3);
        // Places over the pixel by a plastic sequence, the same in every pixel.
        double px[16], py[16];
        // The pixels about each of these places, the nearest first, by what their distance alone costs (below): the rest are not
        // looked at once a nearer one costs less than they do for lying there. The nine next to it, then the sixteen around
        // those, looked at where none of the nine shows the ray's surface (a railing between the pixels' middles): a ray that
        // finds none is shaded on the processor, at the price of a thousand found.
        using Beside = xpu2::interactive::step::Beside;
        Beside beside[16][25];
        outlineRays(S, px, py, beside);
        auto rayAt = [&](unsigned x, size_t y, int k, surface::Ray& r) {
            r = surface::Ray{};
            if (!nv.ray(x + px[k], y + py[k], r)) nv.ray(x + 0.5, y + 0.5, r);
            r.mask = 1u;
        };
        // By the light's program where it shades this view (their places sent, what they show back), else as rays and hits.
        namespace rl = xpu2::interactive::rhealight;
        const rl::Met* met = nullptr;
        if (lightTogether_ && !op.lightCore && cardMet) {
            asks_.resize(covered * S);
            parallel(threads, h, [&](size_t y) {
                rl::Ask* to = asks_.data() + coverAt_[y] * S;
                for (const unsigned x : coverX_[y])
                    for (int k = 0; k < S; ++k, ++to) to->x = float(x + px[k]), to->y = float(double(y) + py[k]), to->how = 0;
            });
            met = cardMet(job_, asks_.data(), asks_.size());
        }
        bool onCard = false;
        if (!met) {
            coverRays_.resize(covered * S), coverHits_.resize(covered * S);
            parallel(threads, h, [&](size_t y) {
                for (size_t e = 0; e < coverX_[y].size(); ++e)
                    for (int k = 0; k < S; ++k) rayAt(coverX_[y][e], y, k, coverRays_[(coverAt_[y] + e) * S + k]);
            });
            onCard = cardTrace && cardTrace(coverRays_.data(), coverRays_.size(), coverHits_.data(), nullptr);
        }
        if (onCard || met) cardRays += covered * S;
        coverTraceSeconds = since();
        std::atomic<size_t> made{0};
        parallel(threads, h, [&](size_t y) {
            async::CpuBackend backend{scene};
            size_t madeHere = 0;
            for (size_t e = 0; e < coverX_[y].size(); ++e) {
                const unsigned x = coverX_[y][e];
                double sum[3] = {0, 0, 0};
                for (int k = 0; k < S; ++k) {
                    const size_t q = (coverAt_[y] + e) * S + k;
                    Shown s;
                    if (met) {
                        s.obj = met[q].obj, s.w = met[q].w;
                        for (int c = 0; c < 3; ++c) s.n[c] = met[q].n[c];
                    } else {
                        if (!onCard) coverHits_[q] = backend.trace(coverRays_[q]);
                        const resume::Hit& hit = coverHits_[q];
                        s.obj = hit.geom == ~0u ? 0 : hit.geom + 1;
                        if (s.obj) {
                            const D3 nn = nv.toward(D3{hit.normal.x, hit.normal.y, hit.normal.z}, hit.point);
                            s.w = float(nv.wOf(nv.depthOf(nv.camera(hit.point))));
                            s.faces(float(nn.x), float(nn.y), float(nn.z));
                        }
                    }
                    // The pixel about it that shows the same surface: its object, at its depth, facing its way, near.
                    constexpr float Most = 4.0f;
                    const float deep = s.obj ? float(1.0 / (op.jump * std::max(1e-12f, s.w))) : 0.0f;
                    float least = Most;
                    size_t from = 0;
                    for (int c = 0; c < 25; ++c) {
                        const Beside& b = beside[k][c];
                        if (least < Most && (c == 9 || b.far >= least)) break;
                        const int xx = int(x) + b.dx, yy = int(y) + b.dy;
                        if (xx < 0 || yy < 0 || xx >= int(w) || yy >= int(h)) continue;
                        const size_t j = size_t(yy) * w + size_t(xx);
                        const Shown& o = shown_[j];
                        if (o.obj != s.obj) continue;
                        const float cost = s.obj ? b.far + std::fabs(o.w - s.w) * deep + 4.0f * (1.0f - o.along(s)) : b.far;
                        if (cost < least) least = cost, from = j;
                    }
                    if (least < Most) {
                        for (int ch = 0; ch < 3; ++ch) sum[ch] += color[from * 3 + ch];
                        continue;
                    }
                    Node own;
                    own.at[0] = float(x + px[k]), own.at[1] = float(double(y) + py[k]), own.phase = std::uint8_t(k & 15);
                    if (met) {
                        surface::Ray ray;
                        rayAt(x, y, k, ray);
                        shade(backend, ray, backend.trace(ray), own);
                    } else
                        shade(backend, coverRays_[q], coverHits_[q], own);
                    if (op.vector && !op.light) vectorNode(own);
                    if (own.kind == 1) lampsSeen_.over(x, unsigned(y), own.depth, own.rgb);
                    throughGlass(nv, x, unsigned(y), own.rgb);
                    ++madeHere;
                    const size_t i = y * w + x;
                    for (int ch = 0; ch < 3; ++ch) sum[ch] += own.known || own.weight > 0 ? own.rgb[ch] : color[i * 3 + ch];
                }
                for (int ch = 0; ch < 3; ++ch) coverColour_[(coverAt_[y] + e) * 3 + ch] = float(sum[ch] / S);
            }
            made.fetch_add(madeHere, std::memory_order_relaxed);
        });
        coverShaded = made.load();
        parallel(threads, h, [&](size_t y) {
            for (size_t e = 0; e < coverX_[y].size(); ++e) {
                float* const own = &color[(y * w + coverX_[y][e]) * 3];
                for (int ch = 0; ch < 3; ++ch) own[ch] = coverColour_[(coverAt_[y] + e) * 3 + ch];
                if (paint) paint(own, coverX_[y][e], unsigned(y), 1);
            }
        });
    }
    // --- The light alone (Options::light, DESIGN.md 50) -------------------------------------------------------------------
    // A node's colour from its parts: its light the store's own as far as share says, its object's gradient for the rest.
    void lightColour(Node& o) const {
        if (!o.light) return;
        const float k = o.seen ? (o.share >= 0 ? o.share : 1.0f) : 0.0f;
        for (int ch = 0; ch < 3; ++ch) {
            const float lit = o.fit[ch] + k * (o.lit[ch] - o.fit[ch]), rest = o.add[ch] + o.tint[ch] * o.soft[ch];
            o.rgb[ch] = op.lightShow == 1 ? lit : op.lightShow == 2 ? o.mul[ch] * lit : op.lightShow == 3 ? rest : o.mul[ch] * lit + rest;
        }
    }
    // The light in a grid's broad reflections (Node::wide) smoothed over their surfaces into Node::soft, a-trous: each node
    // looked along a few directions of its lobe, those about it along the rest (phaseOf). Over one object, as far as its
    // normals part by about its lobe's width, not to another roughness or another depth.
    WideLight wide_;
    int strideFold_ = 0;  // the fine grid's step's own (foldOf)
    const Grid* softFrom_ = nullptr;  // the grid an outline's pixels take that light from (softAt)
    // A node's broad light into its place there; false: it has none.
    bool wideFrom(const Node& o, int i, int j) {
        const bool on = o.kind == 1 && o.light && o.rough > 0 && o.obj;
        if (on) wide_.set(i, j, o.obj, o.back, o.rough, float(o.w), o.wide);
        else wide_.none(i, j);
        return on;
    }
    void wideGrid(Grid& g, unsigned threads) {
        const auto began = std::chrono::steady_clock::now();
        const int passes = std::clamp(op.lightWide, 0, WideLight::MostPasses);
        wide_.lay(int(g.gw), int(g.gh), passes);
        std::atomic<bool> any{false};
        parallel(threads, g.gh, [&](size_t j) {
            bool here = false;
            for (size_t i = 0; i < g.gw; ++i) here = wideFrom(g.nodes[j * g.gw + i], int(i), int(j)) || here;
            if (here) any.store(true, std::memory_order_relaxed);
        });
        if (!any.load()) return;
        wide_.smooth(passes, [&](int rows, const auto& each) { parallel(threads, size_t(rows), each); });
        parallel(threads, g.gh, [&](size_t j) {
            for (size_t i = 0; i < g.gw; ++i) {
                const size_t k = wide_.at(int(i), int(j));
                if (wide_.obj[k])
                    for (int ch = 0; ch < 3; ++ch) g.nodes[j * g.gw + i].soft[ch] = wide_.light[ch][k];
            }
        });
        wideSeconds += std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
    }
    // A grid's smoothed light at a raster place, from its nodes of the same surface about it; false: none near.
    static bool softAt(const Grid& g, const Node& o, float rough, float out[3]) {
        if (!(o.at[0] >= 0) || g.nodes.empty()) return false;
        const double step = g.step, x = (o.at[0] - 0.5) / step, y = (o.at[1] - 0.5) / step;
        const int ci = int(std::floor(x)), cj = int(std::floor(y));
        const float turn = 0.5f * WideLight::turnOf(rough);
        float sum[3] = {0, 0, 0}, all = 0;
        for (int j = cj - 1; j <= cj + 2; ++j)
            for (int i = ci - 1; i <= ci + 2; ++i) {
                if (i < 0 || j < 0 || i >= int(g.gw) || j >= int(g.gh)) continue;
                const Node& p = g.nodes[size_t(j) * g.gw + i];
                if (p.kind != 1 || !p.light || !(p.rough > 0) || p.obj != o.obj || std::fabs(p.rough - rough) > 0.12f || std::fabs(p.w - o.w) > 0.15 * o.w) continue;
                const float weight = float(std::exp(-0.5 * ((x - i) * (x - i) + (y - j) * (y - j)))) * std::exp(-turn * float(1.0 - facing(p.back, o.back)));
                for (int ch = 0; ch < 3; ++ch) sum[ch] += weight * p.soft[ch];
                all += weight;
            }
        if (!(all > 0.05f)) return false;
        for (int ch = 0; ch < 3; ++ch) out[ch] = sum[ch] / all;
        return true;
    }
    void lightGrid(Grid& g, const View& nv, const async::CpuScene& scene, const ObjectStore& store, double angle, unsigned threads) {
        const auto began = std::chrono::steady_clock::now();
        struct Lap {
            const std::chrono::steady_clock::time_point& from;
            double& into;
            ~Lap() { into += std::chrono::duration<double>(std::chrono::steady_clock::now() - from).count(); }
        } lap{began, lightGridSeconds};
        // The usual grid of a drag's step: nothing in it the store has not seen. Its broad light is in rows already (shadeLight), and all
        // that is left is done in one walk over its nodes: that light smoothed, no fade, its colours, and they in short for its picture.
        bareMade_ = false;
        if (std::exchange(gathered_, false) && &g == &fine) {
            const bool smooths = op.lightWide > 0 && broad_;
            if (smooths) wide_.smooth(std::clamp(op.lightWide, 0, WideLight::MostPasses), [&](int rows, const auto& each) { parallel(threads, size_t(rows), each); });
            wideSeconds += std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
            stepLaps()("broad light");
            fading_ = false;
            const bool fades = op.hybridFade / std::max(1u, g.step) > 0.5;  // (hybridFadeGrid's own question)
            bare_.resize(g.nodes.size()), softNodes_.resize(op.lightWide > 0 ? g.nodes.size() : 0);
            parallel(threads, g.gh, [&](size_t j) {
                for (size_t i = 0; i < g.gw; ++i) {
                    const size_t k = j * g.gw + i, at = smooths ? wide_.at(int(i), int(j)) : 0;
                    Node& o = g.nodes[k];
                    if (smooths && wide_.obj[at])
                        for (int ch = 0; ch < 3; ++ch) o.soft[ch] = wide_.light[ch][at];
                    o.share = !fades ? -1.0f : hybridSeen(o) ? 1.0f : 0.0f;
                    lightColour(o);
                    bare_[k] = bareOf(o);
                    if (op.lightWide > 0) softNodes_[k] = softOf(o);
                }
            });
            bareMade_ = true;
            return;
        }
        if (op.lightWide > 0) wideGrid(g, threads);
        stepLaps()("broad light");
        hybridFadeGrid(g, threads);
        stepLaps()("faded");
        if (fading_ && lightTogether_) guessTogether(nv, scene, g, threads);
        parallel(threads, g.gh, [&](size_t j) {
            async::CpuBackend backend{scene};
            for (size_t k = j * g.gw; k < (j + 1) * g.gw; ++k) {
                Node& o = g.nodes[k];
                if (fading_ && fades(o)) guessBeside(nv, scene, backend, store, angle, o);
                lightColour(o);
            }
        });
    }
    // A node the store has seen, beside what it has not: its light eased into the estimate the others are lit by.
    bool fades(const Node& o) const {
        return op.lightGuess > 0 && op.lightFirst && o.light && o.kind == 1 && o.seen && !o.guessed && o.share >= 0 && o.share < 0.999f && lum3(o.mul) > 0.002f;
    }
    // --- The same, a batch of points at a time (DESIGN.md 52): on the graphics card, or by its source on the CPU ----------
    bool lightTogether_ = false, wholeFine_ = false;  // this view's points shaded so, its fine grid whole
    bool backdrop_ = false;                           // this view's background looked up, not learned
    LampsSeen lampsSeen_;                             // the lamps the camera sees before a surface
    // The scene's volumes (their bounds' own Embree scene, and the box about them all): whether a ray of the camera meets one.
    struct Veils {
        RTCScene scene = nullptr;
        float lo[3] = {0, 0, 0}, hi[3] = {0, 0, 0};
        void of(RTCScene volumes) {
            if (!(scene = volumes)) return;
            RTCBounds b;
            rtcGetSceneBounds(scene, &b);
            lo[0] = b.lower_x, lo[1] = b.lower_y, lo[2] = b.lower_z, hi[0] = b.upper_x, hi[1] = b.upper_y, hi[2] = b.upper_z;
        }
        bool before(const surface::Ray& r) const {
            if (!scene) return false;
            const float o[3] = {r.origin.x, r.origin.y, r.origin.z}, d[3] = {r.direction.x, r.direction.y, r.direction.z};
            float from = 0, to = 3.4e38f;
            for (int k = 0; k < 3; ++k) {
                if (d[k] == 0) {
                    if (o[k] < lo[k] || o[k] > hi[k]) return false;
                    continue;
                }
                const float a = (lo[k] - o[k]) / d[k], b = (hi[k] - o[k]) / d[k];
                from = std::max(from, std::min(a, b)), to = std::min(to, std::max(a, b));
            }
            if (from > to * 1.0001f) return false;
            RTCRay ray{};
            ray.org_x = o[0], ray.org_y = o[1], ray.org_z = o[2], ray.dir_x = d[0], ray.dir_y = d[1], ray.dir_z = d[2];
            ray.tnear = 0, ray.tfar = INFINITY, ray.mask = 1u;
            RTCOccludedArguments args;
            rtcInitOccludedArguments(&args);
            rtcOccluded1(scene, &ray, &args);
            return ray.tfar < 0;
        }
    } veils_;
    // Where the camera sees one environment's picture alone: its place in it at each of a grid's nodes, a pixel's between its
    // cell's corners' and one lookup (ObjectStore::beyond at every pixel: 0.4 us each, 13 ms of a view that is half sky).
    struct SkyPlaces {
        struct Place {
            float u, v, mip;  // mip not a number: no such place (a surface, another light, a volume before it)
        };
        const xpu2::interactive::lights::Light* light = nullptr;
        const Grid* of = nullptr;
        std::vector<Place> at;
        bool between(size_t k, size_t row, const double wt[4], float rgb[3]) const {
            if (!light) return false;
            const Place *a = &at[k], *b = a + 1, *c = a + row, *d = c + 1;
            const float all = a->mip + b->mip + c->mip + d->mip;
            if (!(all == all)) return false;
            // (Not across the picture's seam, nor about its poles, where a place turns with the way.)
            if (std::max({a->u, b->u, c->u, d->u}) - std::min({a->u, b->u, c->u, d->u}) > 0.1f) return false;
            if (std::min({a->v, b->v, c->v, d->v}) < 0.02f || std::max({a->v, b->v, c->v, d->v}) > 0.98f) return false;
            const float u = float(wt[0] * a->u + wt[1] * b->u + wt[2] * c->u + wt[3] * d->u), v = float(wt[0] * a->v + wt[1] * b->v + wt[2] * c->v + wt[3] * d->v);
            const surface::V3 t = xpu2::interactive::lights::imageEval(*light->image, u, v, a->mip, light->filter);
            const float to[3] = {light->radiance.x * t.x, light->radiance.y * t.y, light->radiance.z * t.z};
            if (!std::isfinite(to[0] + to[1] + to[2])) return false;
            rgb[0] = to[0], rgb[1] = to[1], rgb[2] = to[2];
            return true;
        }
    } skyPlaces_;
    void placeSky(const View& nv, const cpu::Plan& plan, const Grid& g, unsigned threads) {
        skyPlaces_.of = &g;
        placeSky(nv, plan, g.gw, g.gh, threads, [&](size_t k) { return g.nodes[k].kind == 2; }, [&](size_t k) { return std::pair<double, double>(g.nodes[k].at[0], g.nodes[k].at[1]); });
    }
    template <class Sees, class Where>
    void placeSky(const View& nv, const cpu::Plan& plan, unsigned gw, unsigned gh, unsigned threads, const Sees& sees, const Where& where) {
        namespace L = xpu2::interactive::lights;
        skyPlaces_.light = nullptr;
        const L::Light* one = nullptr;
        for (const L::Light& l : plan.lights) {
            if (!l.visibleInCamera) continue;
            if (one || l.type != L::Env || !l.image) return;
            one = &l;
        }
        if (!one) return;
        skyPlaces_.light = one;
        skyPlaces_.at.resize(size_t(gw) * gh);
        parallel(threads, gh, [&](size_t j) {
            for (size_t k = j * gw; k < (j + 1) * gw; ++k) {
                SkyPlaces::Place& p = skyPlaces_.at[k];
                p = {0, 0, NAN};
                surface::Ray r;
                L::Hit h{};
                if (!sees(k)) continue;
                const auto [x, y] = where(k);
                if (!nv.ray(x, y, r) || veils_.before(r) || !L::intersect(*one, r.origin, nullptr, r.direction, 3.4028234663852886e+38f, h, true, true)) continue;
                p = {h.data0, h.data1, ObjectStore::widthOf(r) - one->log2TexelAngle};
            }
        });
    }
    std::vector<std::uint8_t> cells_;                 // the fine grid's cells (draw, ringTogether)
    // --- A view drawn on the card (DESIGN.md 71) --------------------------------------------------------------------------
    std::uint64_t cardNever_ = ~0ull;        // the materials (plainMade_) whose points the card does not all read
    std::vector<std::uint32_t> skyCells_;    // the cells where the environment shows at a corner
    std::vector<float> skyNodes_;            // its colour at the grid's nodes, where a cell's pixels are drawn between them
    // What a ray of the camera that meets nothing shows at a raster place (draw's shade, of no hit).
    void skyOf(const View& nv, const cpu::Plan& plan, const ObjectStore& store, double x, double y, float rgb[3]) const {
        rgb[0] = rgb[1] = rgb[2] = 0;
        surface::Ray ray;
        if (!nv.ray(x, y, ray)) return;
        ray.mask = 1u;
        if (backdrop_ && !veils_.before(ray)) return ObjectStore::beyond(plan, ray, rgb);
        if (!store.skyAt(D3{ray.direction.x, ray.direction.y, ray.direction.z}, rgb)) ObjectStore::environment(plan, ray.origin, ray.direction, rgb);
    }
    // The rays over an outline's pixel (coverEdges): their places in it, the same in every pixel, and the pixels about each of them, the
    // nearest first by what their distance alone costs: the nine next to it, then the sixteen around those.
    static void outlineRays(int S, double px[16], double py[16], xpu2::interactive::step::Beside (*beside)[25]) {
        for (int k = 0; k < S; ++k) {
            px[k] = std::fmod(0.5 + 0.7548776662466927 * (k + 1), 1.0), py[k] = std::fmod(0.5 + 0.5698402909980532 * (k + 1), 1.0);
            int put[2] = {0, 9};
            for (int dy = -2; dy <= 2; ++dy)
                for (int dx = -2; dx <= 2; ++dx) {
                    const double ax = dx + 0.5 - px[k], ay = dy + 0.5 - py[k];
                    beside[k][put[std::max(std::abs(dx), std::abs(dy)) > 1]++] = {float(0.1 * (ax * ax + ay * ay)), dx, dy};
                }
            const auto nearer = [](const auto& a, const auto& b) { return a.far < b.far; };
            std::sort(beside[k], beside[k] + 9, nearer), std::sort(beside[k] + 9, beside[k] + 25, nearer);
        }
    }
    bool cardStep(const View& nv, const async::CpuScene& scene, const ObjectStore& store, unsigned w, unsigned h, unsigned threads, double angle, const std::function<void()>& lookForLamps) {
        namespace st = xpu2::interactive::step;
        namespace rl = xpu2::interactive::rhealight;
        // (A part of the light alone is there to be looked at, and checked, here.)
        if (op.lightCore || op.lightShow || op.edgeRays <= 0 || nv.kind == View::Directional || cardNever_ == plainMade_) return false;
        const cpu::Plan& plan = *scene.plan;
        StepLaps& lap = stepLaps();
        st::Given g;
        st::Args& a = g.rules;
        const auto& eye = job_.s.eye;
        for (int i = 0; i < 3; ++i) {
            a.at[i] = eye.at[i], a.past[i] = eye.past[i], a.focal[i] = eye.focal[i];
            for (int j = 0; j < 3; ++j) a.axes[i][j] = eye.axes[i][j];
        }
        a.flat = job_.s.flat, a.ortho = nv.kind == View::Orthographic;
        a.w = w, a.h = h, a.step = stride, a.gw = (w - 1) / stride + 2, a.gh = (h - 1) / stride + 2, a.cw = a.gw - 1, a.ch = a.gh - 1;
        a.jump = float(op.jump), a.crease = float(op.creaseCos), a.contrast = float(op.lightContrast), a.edgeCrease = float(op.edgeCrease), a.edgeContrast = float(op.edgeContrast);
        g.passes = std::clamp(op.lightWide, 0, WideLight::MostPasses), a.soft = op.lightWide > 0;
        a.guesses = op.lightGuess > 0 && op.lightFirst;
        if (const double across = op.hybridFade > 0 ? op.hybridFade / std::max(1u, stride) : 0.0; across > 0.5) {  // (hybridFadeGrid's own)
            const double sigma = std::min(across * 0.5, 32.0);
            a.fades = 1, a.reach = std::min(st::FadeMost, std::max(1, int(std::ceil(2.0 * sigma))));
            for (int k = 0; k <= a.reach; ++k) a.fade[k] = float(std::exp(-0.5 * (k / sigma) * (k / sigma)));
        }
        a.rays = std::clamp(op.edgeRays, 1, st::RaysMost);
        double px[16], py[16];
        st::Beside beside[16][25];
        outlineRays(a.rays, px, py, beside);
        for (int k = 0; k < a.rays; ++k) a.px[k] = float(px[k]), a.py[k] = float(py[k]);
        g.beside = &beside[0][0], g.ranks = &meshRank_, a.rankLast = ranks_ ? ranks_ - 1 : 0;
        if (const LensView* glass = nv.lensView()) {
            const LensFrame& frame = nv.lensFrame();
            a.glass = 1, a.axis[0] = float(frame.axisX), a.axis[1] = float(frame.axisY), a.slopeMost = float(glass->most);
            for (int k = 0; k < 3; ++k) a.per[k] = float(frame.per[k]);
            for (int k = 0; k <= st::GlassSteps; ++k) {
                const double t = glass->most * k / st::GlassSteps;
                glass->through(t * t, a.through[k]);
            }
        }
        g.table = cardTable, g.under = under, g.trails = trails;
        if (cardAlone) g.piece = inPieces, g.leaves = leavesOff;
        if (under.blur > 0 && eye.angle > 0) a.blur = under.blur / eye.angle, a.sharp = under.sharp;  // (in pixels)
        // (A Render Boolean's drag: the answers of the step before stand there where that one was drawn there.)
        g.keeps = answering_ == 2 && !(answered_ && answersOnCard_) ? 1 : answering_;
        job_.s.soft = nullptr, job_.s.softW = int(a.gw), job_.s.softH = int(a.gh), job_.s.softStep = float(a.step);  // (where they lie, the card knows)
        g.job = &job_;
        g.turn = [&](unsigned grain) { lightTurn(grain); };
        g.whileGrid = lookForLamps;
        g.lamps = [&](std::vector<st::Given::Seen>& to) {
            lookForLamps();
            for (const auto& o : lampsSeen_.lamps)
                if (o.x0 < o.x1 && o.y0 < o.y1) to.push_back({{o.x0, o.y0, o.x1, o.y1, nullptr}, o.seen.data(), o.key});
        };
        const auto nodeAt = [&](size_t k) { return std::pair<double, double>(std::min<double>(double(k % a.gw) * a.step, w - 1) + 0.5, std::min<double>(double(k / a.gw) * a.step, h - 1) + 0.5); };
        std::vector<std::uint8_t> kinds;
        g.cells = [&](const unsigned char* cells, const unsigned short* ranks, const unsigned char* kindsAre, std::vector<st::Detail>& details, unsigned* behindAt, size_t& blocks) {
            const size_t count = size_t(a.cw) * a.ch;
            cells_.resize(count), cellRank_.resize(count), skyCells_.clear();
            for (size_t c = 0; c < count; ++c) {
                cells_[c] = cells[c] & st::CellBits, cellRank_[c] = ranks[c];
                behindAt[c] = cells[c] & st::CellSky ? unsigned(skyCells_.size()) + 1u : 0u;
                if (cells[c] & st::CellSky) skyCells_.push_back(std::uint32_t(c));
            }
            blocks = skyCells_.size();
            if (blocks) kinds.assign(kindsAre, kindsAre + size_t(a.gw) * a.gh);
            const size_t points = sortDetails(a.cw, a.ch, a.step, w, h);
            static_assert(sizeof(Detail) == sizeof(st::Detail));
            details.resize(details_.size());
            if (!details_.empty()) std::memcpy(static_cast<void*>(details.data()), details_.data(), details_.size() * sizeof(Detail));
            return points;
        };
        // The environment behind the picture, for the cells where it shows: all of a cell whose four corners see it as the grid has it (sample), a
        // pixel's own place in the others.
        g.behind = [&](float* rgb) {
            const auto began = std::chrono::steady_clock::now();
            const auto sees = [&](size_t k) { return kinds[k] == 2; };
            skyPlaces_.of = nullptr, skyPlaces_.light = nullptr;
            if (backdrop_) placeSky(nv, plan, a.gw, a.gh, threads, sees, nodeAt);
            const bool nodes = !backdrop_ || veils_.scene;
            if (nodes) {
                skyNodes_.resize(kinds.size() * 3);
                parallel(threads, a.gh, [&](size_t j) {
                    for (size_t k = j * a.gw; k < (j + 1) * a.gw; ++k)
                        if (sees(k)) skyOf(nv, plan, store, nodeAt(k).first, nodeAt(k).second, &skyNodes_[k * 3]);
                });
            }
            constexpr size_t Part = 16;
            parallel(threads, (skyCells_.size() + Part - 1) / Part, [&](size_t part) {
                for (size_t s = part * Part; s < std::min(skyCells_.size(), (part + 1) * Part); ++s) {
                    const size_t cell = skyCells_[s], i = cell % a.cw, j = cell / a.cw, k = j * a.gw + i;
                    const unsigned x0 = unsigned(i) * a.step, y0 = unsigned(j) * a.step;
                    const bool whole = sees(k) && sees(k + 1) && sees(k + a.gw) && sees(k + a.gw + 1);
                    const double x1 = std::min<double>(double(i + 1) * a.step, w - 1), y1 = std::min<double>(double(j + 1) * a.step, h - 1);
                    for (unsigned y = y0; y < std::min(y0 + a.step, h); ++y)
                        for (unsigned x = x0; x < std::min(x0 + a.step, w); ++x) {
                            float* to = rgb + ((s * a.step + (y - y0)) * a.step + (x - x0)) * 3;
                            if (!whole) {
                                skyOf(nv, plan, store, x + 0.5, y + 0.5, to);
                                continue;
                            }
                            const double tx = x1 > x0 ? std::clamp((x - double(x0)) / (x1 - x0), 0.0, 1.0) : 0.0, ty = y1 > y0 ? std::clamp((y - double(y0)) / (y1 - y0), 0.0, 1.0) : 0.0;
                            const double wt[4] = {(1 - tx) * (1 - ty), tx * (1 - ty), (1 - tx) * ty, tx * ty};
                            surface::Ray past;
                            if (backdrop_ && skyPlaces_.between(k, a.gw, wt, to)) continue;
                            if (backdrop_ && nv.ray(x + 0.5, y + 0.5, past) && !veils_.before(past)) ObjectStore::beyond(plan, past, to);
                            else
                                for (int c = 0; c < 3; ++c)
                                    to[c] = !nodes ? 0.0f : float(wt[0] * skyNodes_[k * 3 + c] + wt[1] * skyNodes_[(k + 1) * 3 + c] + wt[2] * skyNodes_[(k + a.gw) * 3 + c] + wt[3] * skyNodes_[(k + a.gw + 1) * 3 + c]);
                        }
                }
            });
            besideSeconds += std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
        };
        g.skies = [&](const float* places, size_t count, float* rgb) {
            constexpr size_t Part = 64;
            parallel(threads, (count + Part - 1) / Part, [&](size_t part) {
                for (size_t k = part * Part; k < std::min(count, (part + 1) * Part); ++k) skyOf(nv, plan, store, places[2 * k], places[2 * k + 1], rgb + 3 * k);
            });
        };
        // (As coverEdges shades them: lightNode, by the processor's own copy of the store.)
        g.others = [&](const float* places, size_t count, float* rgb) {
            parallel(threads, count, [&](size_t k) {
                const double x = places[2 * k], y = places[2 * k + 1];
                float* const to = rgb + 3 * k;
                surface::Ray ray;
                to[0] = to[1] = to[2] = 0;
                if (!nv.ray(x, y, ray)) return;
                ray.mask = 1u;
                async::CpuBackend backend{scene};
                const resume::Hit hit = backend.trace(ray);
                if (hit.geom == ~0u) skyOf(nv, plan, store, x, y, to);
                else {
                    Node o;
                    const double d = nv.depthOf(nv.camera(hit.point)), foot = ObjectStore::footprint(nv, angle, d);
                    const D3 nn = nv.toward(D3{hit.normal.x, hit.normal.y, hit.normal.z}, hit.point);
                    o.kind = 1, o.obj = hit.geom + 1, o.depth = float(d), o.w = nv.wOf(d), o.at[0] = float(x), o.at[1] = float(y), o.phase = std::uint8_t(k & 15);
                    o.n[0] = float(nn.x), o.n[1] = float(nn.y), o.n[2] = float(nn.z);
                    const bool found = store.lookup(hit.point, nn, D3{ray.direction.x, ray.direction.y, ray.direction.z}, foot, o.rgb, o.conf, nullptr, op.lookupUp, o.obj, nullptr, &o.learned);
                    lightNode(scene, backend, store, ray, hit, nn, foot, found, o);
                    std::copy_n(o.rgb, 3, to);
                    lampsSeen_.over(unsigned(x), unsigned(y), o.depth, to);
                }
                throughGlass(nv, unsigned(x), unsigned(y), to);
            });
        };
        if (lap.on) g.lap = [&](const char* what) { lap(what); };
        st::Made made;
        if (!cardPicture(g, made)) {
            if (made.never) cardNever_ = plainMade_;
            if (made.why && cardWhyNot != made.why) {
                cardWhyNot = made.why;
                std::printf("MoonRay XPU2: Rhea: the processor draws this view's drags: %s\n", made.why);
                std::fflush(stdout);
            }
            return false;
        }
        const st::Counts& c = made.counts;
        onCard = true, drawnOnCard = made.drawn, laid = made.laid, ++cardSteps;
        for (Answers& o : answers_)
            if (!o.blocks.empty()) o.letGo();
        answered_ = answersOnCard_ = answering_ != 0, answersTaken = made.stood, legs = made.legs, legsMost = made.legsMost, nearMoved = made.counts.beside;
        const size_t points = size_t(a.gw) * a.gh + made.details;
        rays = points, edgeRays = made.details, unknown = points ? double(c.unknown) / double(points) : 0.0, coarseOnly = coarseUp = firstLooks = 0;
        lightPoints = points + c.guesses + c.lost, lightCalls = 2 + (c.guesses ? 1 : 0) + (c.lost ? 1 : 0), covered = c.edges, coverShaded = c.lost + c.lostSky;
        cardRays = points + size_t(c.edges) * size_t(a.rays), coarseSkipped = true, stages = std::max(1u, op.rings) + 1;
        return true;
    }
    xpu2::interactive::rhealight::Job job_;
    bool lamps_ = false;  // the scene has lights beside its environment
public:
    AngleTables angles;
private:
    std::vector<xpu2::interactive::rhealight::Facing> facingTable_, facingNow_;
    std::vector<xpu2::interactive::rhealight::Soft> softNodes_;
    std::vector<xpu2::interactive::rhealight::Ask> asks_;
    std::vector<xpu2::interactive::rhealight::Lit> lits_;
    std::vector<size_t> askAt_;  // each row's first point
    std::vector<xpu2::interactive::rhealight::Plain> corePlain_;
    std::vector<xpu2::interactive::rhealight::Guess> coreGuess_;
    unsigned coreGuessed_ = 0;
    std::uint64_t coreGuessMade_ = 0, guessMade_ = 0, facingsMade_ = 0, tablesMade_ = 0, plainMade_ = 0, corePlainMade_ = 0;
    // What the store does not know, by a few rays a point (Options::lightShadows): their table's making, the turn they are at
    // in it, and, by the CPU, the table and what each point's own told.
    static constexpr size_t Tolds = size_t(1) << 20;
    std::uint64_t toldMade_ = 0, coreToldMade_ = 0, toldScene_ = 0;
    unsigned toldTurn_ = 0, coreTolds_ = 0;
    size_t toldMeshes_ = 0, toldLights_ = 0;
    bool toldKept_ = false;
    std::vector<xpu2::interactive::rhealight::Told> coreTold_, coreBefore_, coreGone_;
    std::uint64_t coreGoneMade_ = 0;
    unsigned coreGones_ = 0;
    std::vector<xpu2::interactive::rhealight::Own> coreOwn_;
    bool asksAhead() const { return op.lightShadows && op.lightGuess > 0 && op.lightFirst; }
    // The view's settings and the tables its points are shaded by.
    void lightJob(const View& nv, const async::CpuScene& scene, const ObjectStore& store, double angle) {
        namespace rl = xpu2::interactive::rhealight;
        const cpu::Plan& plan = *scene.plan;
        rl::Settings& s = job_.s;
        s = rl::Settings{};
        xpu2::interactive::rheastore::View& v = s.store;
        store.cardView(v);
        v.lookupUp = op.lookupUp, v.angle = angle, v.kind = int(nv.kind), v.parts = 0;
        for (int i = 0; i < 4; ++i)
            for (int j = 0; j < 4; ++j) v.toCamera[i][j] = nv.toCamera[i][j];
        const D3 f = nv.focal();
        v.fp[0] = f.x, v.fp[1] = f.y, v.fp[2] = f.z;
        rl::lookFrom(s);
        if (!store.cardSlots().empty()) {  // (the card's own copy in their place there: GpuLane::rheaLight)
            v.slots = store.cardSlots().data(), v.mask = store.cardSlots().size() - 1;
            if (store.cardGrads().size() == store.cardSlots().size()) v.grads = store.cardGrads().data();
        }
        // The light that stands, looked up as the store's own is, and what lamps have changed of it since asked for by rays.
        job_.stoodMade = job_.goneMade = 0;
        if (standing.store && asksAhead() && !standing.store->cardSlots().empty() && std::max(standing.gone.size(), standing.fresh.size()) <= rl::ChangedMost) {
            const auto& cells = standing.store->cardSlots();
            const auto& slopes = standing.store->cardGrads();
            s.stood = v;
            standing.store->cardView(s.stood);
            s.stood.slots = cells.data(), s.stood.mask = cells.size() - 1, s.stood.extras = nullptr;
            s.stood.grads = slopes.size() == cells.size() ? slopes.data() : nullptr;
            s.gone = standing.gone.data(), s.goneLamps = unsigned(standing.gone.size()), s.freshLamps = unsigned(standing.fresh.size());
            std::copy(standing.goneAs.begin(), standing.goneAs.end(), s.goneAs), std::copy(standing.fresh.begin(), standing.fresh.end(), s.fresh);
            s.stoodSeen = standing.seen ? 1 : 0;
            job_.stoodMade = standing.made, job_.goneMade = standing.told;
        }
        // (Or the store's own, as it lies: the card alone has the scene as it was as well.)
        job_.here = standing.here && asksAhead() && !op.lightCore && !store.cardSlots().empty();
        s.boundsNow = job_.here ? standing.boundsNow : 0, s.boundsAll = job_.here ? standing.boundsAll : 0;
        if (job_.here && standing.lamps() && std::max(standing.gone.size(), standing.fresh.size()) <= rl::ChangedMost) {
            s.gone = standing.gone.data(), s.goneLamps = unsigned(standing.gone.size()), s.freshLamps = unsigned(standing.fresh.size());
            std::copy(standing.goneAs.begin(), standing.goneAs.end(), s.goneAs), std::copy(standing.fresh.begin(), standing.fresh.end(), s.fresh);
            // (Half of what is seen: a place may have it from about it as well.)
            job_.goneMade = standing.told, s.stoodSeen = 1, s.lampSeen = 0.5f * xpu2::interactive::step::SeenFrom;
        }
        s.flat = float(nv.flatBy());
        // Each object's light by the way it faces: two an object, its light and its colour as seen.
        facingNow_.assign((plan.meshes.size() + 1) * 2, rl::Facing{});
        // (While the store has learned nothing of lamps as they are now, by what stood: hair is lit so where no cell is.)
        const ObjectStore& faces = store.allFacings().empty() && standing.store ? *standing.store : store;
        for (const auto& [obj, one] : faces.allFacings()) {
            const std::uint32_t mesh = obj & ~ObjectStore::SeenAs;
            if (mesh > plan.meshes.size()) continue;
            rl::Facing& to = facingNow_[size_t(mesh) * 2 + (obj & ObjectStore::SeenAs ? 1 : 0)];
            std::memcpy(to.c, one.c, sizeof to.c);
            to.lo = one.lo, to.hi = one.hi, to.made = one.made ? 1 : 0, to.kept = 1;
        }
        for (size_t i = 0; i < plan.meshes.size(); ++i) facingNow_[(i + 1) * 2].strands = strandsOf(plan, unsigned(i));
        for (size_t i = 0; i < plan.meshes.size(); ++i) facingNow_[(i + 1) * 2].flaked = plan.meshes[i].material < plan.flaked.size() ? plan.flaked[plan.meshes[i].material] : 0;
        if (facingNow_.size() != facingTable_.size() || std::memcmp(facingNow_.data(), facingTable_.data(), facingNow_.size() * sizeof(rl::Facing)) != 0)
            facingTable_.swap(facingNow_), ++facingsMade_;
        s.facings = facingTable_.data(), s.facingObjects = unsigned(plan.meshes.size() + 1), job_.facingsMade = facingsMade_;
        if (roughSky.any()) {
            static_assert(RoughSky::Levels == rl::SkyLevels);
            s.skies = rl::SkyLevels;
            for (int k = 0; k < rl::SkyLevels; ++k) s.sky[k].rgb = roughSky.texels(k, s.sky[k].w, s.sky[k].h), s.sky[k].rough = RoughSky::Rough[k];
        }
        if (asksAhead() && roughSky.any() && roughSky.sun().half > 0) {
            const RoughSky::Sun& sun = roughSky.sun();
            s.sun.way = surface::V3{sun.way[0], sun.way[1], sun.way[2]}, s.sun.half = sun.half;
            for (int ch = 0; ch < 3; ++ch) s.sun.light[ch] = sun.light[ch];
            s.bare.rgb = roughSky.bare(s.bare.w, s.bare.h), s.bare.rough = 0.5f;
        }
        job_.skyMade = roughSky.made;
        if (op.lightAngles) {
            s.angles = angles.tables.data(), s.angled = angles.of.data(), s.angleTables = angles.count(), job_.anglesMade = angles.made;
            s.angledMeshes = s.angleTables ? unsigned(angles.of.size()) : 0u;
        }
        s.strength = float(std::clamp(op.lightStrength, 0.0, 1.0)), s.glint = float(op.lightGlint), s.plainFrom = float(op.lightPlain);
        s.bounces = op.lightBounces, s.panes = op.lightPanes, s.lobes = op.lightLobes, s.spread = op.lightSpread, s.wide = op.lightWide;
        s.diffuses = int(std::min({plan.maxDepth, plan.maxDiffuseDepth, 8u}));
        s.depth = int(std::min(plan.maxDepth, 64u)), s.mirrors = int(std::min(plan.maxMirrorDepth, 64u)), s.beyond = plan.mirrorOutsideTotal ? 1 : 0;
        s.most = plan.clampDepth <= 1 ? plan.clampValue * float(plan.bsdfSamples) : 0.0f;
        s.guessRays = op.lightGuess, s.first = op.lightFirst ? 1 : 0, s.glints = op.lightGlints ? 1 : 0, s.glintLeast = float(op.lightGlintLeast);
        for (const auto& l : plan.lights) ++(l.type == xpu2::interactive::lights::Env ? s.skiesLit : s.lamps);
        s.lights = unsigned(plan.lights.size());
        s.plains = unsigned(plan.meshes.size()), job_.plainMade = plainMade_;
        s.guesses = op.lightGuess > 0 ? unsigned(Guesses) : 0u, job_.guessMade = guessMade_;
        s.tolds = asksAhead() ? unsigned(Tolds) : 0u, job_.toldMade = toldMade_, job_.toldKept = toldKept_;
        s.keep = toldKept_ ? float(std::clamp(op.lightShadowKeep, 0.0, 1.0)) : 0.0f;
        job_.camera = &nv.lens();
        s.lens = nv.lensView() ? 1 : 0;
        nv.lensOnCard(s.lensAt, s.lensPer, s.lensBend, s.lensPast);
        if (op.lightCore) {
            if (corePlain_.size() != 2 * size_t(s.plains) || corePlainMade_ != plainMade_) corePlain_.assign(2 * size_t(s.plains), rl::Plain{}), corePlainMade_ = plainMade_;
            s.plain = corePlain_.data();
            if (s.tolds) {
                if (coreTold_.size() != Tolds || coreToldMade_ != toldMade_ || coreTolds_ > Tolds / 2) {
                    if (toldKept_ && coreToldMade_ != toldMade_ && coreTolds_ <= Tolds / 2 && coreTold_.size() == Tolds) coreTold_.swap(coreBefore_);
                    else coreBefore_.clear();
                    coreTold_.assign(Tolds, rl::Told{}), coreToldMade_ = toldMade_, coreTolds_ = 0;
                }
                s.told = coreTold_.data(), s.toldUsed = &coreTolds_, s.worn = s.plain + s.plains;
                s.before = coreBefore_.size() == Tolds ? coreBefore_.data() : nullptr;
                if (s.stood.slots) {
                    if (coreGone_.size() != Tolds || coreGoneMade_ != job_.goneMade || coreGones_ > Tolds / 2)
                        coreGone_.assign(Tolds, rl::Told{}), coreGoneMade_ = job_.goneMade, coreGones_ = 0;
                    s.goneTold = coreGone_.data(), s.goneUsed = &coreGones_;
                }
            }
            if (coreGuess_.size() != Guesses || coreGuessMade_ != guessMade_) coreGuess_.assign(Guesses, rl::Guess{}), coreGuessMade_ = guessMade_;
            s.guess = coreGuess_.data(), s.guessesUsed = &coreGuessed_;
        }
    }
    // The details' points, those of one material one after another. On the card thirty-two threads go in step, and all of them wait for
    // one whose material is read at its hit (no table of it by angle: maps, a bump) while the others' are looked up. rank: a mesh's
    // material, those that are read first; the environment last. Told by a cell's corners: it changes what a launch costs (an RTX 3090 a
    // fourteenth less of the user's Cobra's), never what it says. (The grid's own points stay in blocks as they lie: sorted by what each
    // place showed a step ago they took longer, not less.)
    std::vector<std::uint16_t> meshRank_;  // by object: a mesh plus one, 0 none
    const cpu::Plan* rankedPlan_ = nullptr;
    std::uint64_t rankedAngles_ = 0;
    unsigned ranks_ = 0;  // how many there are, the environment's the last of them
    void rankMeshes(const cpu::Plan& plan) {
        if (rankedPlan_ == &plan && rankedAngles_ == angles.made && meshRank_.size() == plan.meshes.size() + 1) return;
        rankedPlan_ = &plan, rankedAngles_ = angles.made;
        unsigned most = 0;
        for (const auto& m : plan.meshes) most = std::max(most, unsigned(m.material) + 1u);
        most = std::min(most, 30000u);
        ranks_ = 2 * most + 1;
        meshRank_.assign(plan.meshes.size() + 1, std::uint16_t(ranks_ - 1));
        for (size_t i = 0; i < plan.meshes.size(); ++i) {
            const bool looked = i < angles.of.size() && angles.of[i];
            meshRank_[i + 1] = std::uint16_t(std::min(unsigned(plan.meshes[i].material), most - 1) + (looked ? most : 0u));
        }
    }
    unsigned rankOf(const Node& o) const { return o.kind == 1 && o.obj < meshRank_.size() ? meshRank_[o.obj] : ranks_ ? ranks_ - 1 : 0u; }
    // The details' cells so (ringTogether): each with its first point's place in the call. How many points they have.
    struct Detail {
        std::uint32_t cell = 0;
        std::uint32_t at = 0;
    };
    std::vector<Detail> details_;
    std::vector<std::uint16_t> cellRank_;
    std::vector<std::uint32_t> rankAt_;
    size_t sortDetails(unsigned cw, unsigned ch, unsigned step, unsigned w, unsigned h) {
        const unsigned all = std::max(1u, ranks_);
        rankAt_.assign(size_t(all) + 1, 0);
        const auto of = [&](size_t c) { return op.lightSorted ? std::min(unsigned(cellRank_[c]), all - 1) : 0u; };
        for (size_t c = 0; c < cells_.size(); ++c)
            if (cells_[c]) ++rankAt_[of(c) + 1];
        for (unsigned k = 0; k < all; ++k) rankAt_[k + 1] += rankAt_[k];
        details_.resize(rankAt_[all]);
        for (size_t c = 0; c < size_t(cw) * ch; ++c)
            if (cells_[c]) details_[rankAt_[of(c)]++].cell = std::uint32_t(c);
        size_t count = 0;
        for (Detail& d : details_) {
            const unsigned x = (d.cell % cw) * step, y = (d.cell / cw) * step;
            d.at = std::uint32_t(count), count += size_t(std::min(step, w - x)) * std::min(step, h - y);
        }
        return count;
    }
    std::vector<Bare> bare_;
    Bare bareOf(const Node& o) const {
        Bare b;
        b.kind = o.kind, b.obj = o.obj, b.w = float(o.w), b.depth = o.depth, b.share = o.share, b.sure = o.seen && !o.kept;
        b.rgb[3] = o.known ? o.conf : 0.0f, b.rank = std::uint16_t(rankOf(o));
        const float l = std::sqrt(o.n[0] * o.n[0] + o.n[1] * o.n[1] + o.n[2] * o.n[2]), one = l > 0 ? 1.0f / l : 0.0f;
        for (int ch = 0; ch < 3; ++ch) {
            b.rgb[ch] = o.rgb[ch], b.n[ch] = o.n[ch] * one;
            if (op.light) b.even[ch] = std::sqrt(std::clamp(o.rgb[ch] - o.tint[ch] * o.soft[ch], 0.0f, 1.0f));
        }
        return b;
    }
    // Two surface nodes on one object and no crease between them (op.objectEdges and the light alone; else always: there
    // a paint against the rubber beside it, of its depth and darkness, had teeth two pixels deep along the whole gap,
    // and a wheel's spokes, of one mesh with its rim, were blocks between the grid's nodes).
    bool bareAlike(const Bare& a, const Bare& b) const {
        if (!(op.objectEdges || op.light) || a.kind != 1 || b.kind != 1) return true;
        if (a.obj != b.obj) return false;
        const float c = a.n[0] * b.n[0] + a.n[1] * b.n[1] + a.n[2] * b.n[2];
        const auto none = [](const Bare& o) { return o.n[0] == 0 && o.n[1] == 0 && o.n[2] == 0; };
        return c >= float(op.creaseCos) || none(a) || none(b);
    }
    // Whether a cell's four corners are one smooth surface, of about one colour where the light is alone, or the environment.
    bool smoothBare(const Bare& a, const Bare& b, const Bare& c, const Bare& d) const {
        if ((a.kind != 1 && a.kind != 2) || b.kind != a.kind || c.kind != a.kind || d.kind != a.kind) return false;
        if (a.kind == 2) return true;
        const float lo = std::min({a.w, b.w, c.w, d.w}), hi = std::max({a.w, b.w, c.w, d.w});
        if (!(lo > 0) || !(hi - lo <= float(op.jump) * hi) || !bareAlike(a, b) || !bareAlike(a, c) || !bareAlike(a, d)) return false;
        if (op.light && op.lightContrast > 0)
            for (int ch = 0; ch < 3; ++ch)
                if (!(std::max({a.even[ch], b.even[ch], c.even[ch], d.even[ch]}) - std::min({a.even[ch], b.even[ch], c.even[ch], d.even[ch]}) <= float(op.lightContrast)))
                    return false;
        return true;
    }
    // The fine grid's nodes in short (ringTogether), and in the same look what the card has of them (softJob).
    void bareGrid(const Grid& g, unsigned threads) {
        bare_.resize(g.nodes.size());
        if (softFrom_) softNodes_.resize(g.nodes.size());
        parallel(threads, g.gh, [&](size_t j) {
            for (size_t k = j * g.gw; k < (j + 1) * g.gw; ++k) {
                bare_[k] = bareOf(g.nodes[k]);
                if (softFrom_) softNodes_[k] = softOf(g.nodes[k]);
            }
        });
        if (softFrom_) softSent(g);
    }
    // Where an outline may be: 1, a cell that is none smooth and the eight about it; 2, those about these, whose pixels it looks at.
    std::vector<std::uint8_t> edgeCells_;
    void edgesAbout(unsigned cw, unsigned ch, unsigned step, unsigned threads) {
        // (A pixel looks at those two from it; with cells smaller than that, everywhere.)
        edgeCells_.assign(cells_.size(), step < 3 ? 1 : 0);
        if (step < 3) return;
        parallel(threads, ch, [&](size_t j) {
            for (long dy = -2; dy <= 2; ++dy) {
                const long y = long(j) + dy;
                if (y < 0 || y >= long(ch)) continue;
                const std::uint8_t* from = &cells_[size_t(y) * cw];
                std::uint8_t* to = &edgeCells_[j * cw];
                for (long i = 0; i < long(cw); ++i) {
                    if (!from[i]) continue;
                    for (long x = std::max(0l, i - 2); x <= std::min(long(cw) - 1, i + 2); ++x)
                        if (std::abs(dy) < 2 && std::abs(x - i) < 2) to[x] = 1;
                        else if (!to[x]) to[x] = 2;
                }
            }
        });
    }
    std::function<void()> gridMeanwhile_;  // done while the card is at the grid's points (draw)
    bool fading_ = false;      // some of a grid's surfaces the store has not seen (hybridFadeGrid)
    bool wholeNodes_ = false;  // each of a grid's nodes has a colour of its own (draw)
    // The fine grid's broad light is in rows (wide_), of any of its nodes (broad_), and the store has seen them all; and its nodes are in
    // short already (lightGrid).
    bool gathered_ = false, broad_ = false, bareMade_ = false;
    // The fine grid's smoothed broad reflections, for the pixels between its nodes (softAt).
    static xpu2::interactive::rhealight::Soft softOf(const Node& o) {
        xpu2::interactive::rhealight::Soft to;
        if (o.kind != 1 || !o.light || !(o.rough > 0)) return to;
        to.w = float(o.w), to.rough = o.rough, to.obj = o.obj;
        for (int ch = 0; ch < 3; ++ch) to.back[ch] = o.back[ch], to.soft[ch] = o.soft[ch];
        return to;
    }
    void softJob(unsigned threads) {
        if (!softFrom_) return;
        const Grid& g = *softFrom_;
        softNodes_.resize(g.nodes.size());
        parallel(threads, g.gh, [&](size_t j) {
            for (size_t k = j * g.gw; k < (j + 1) * g.gw; ++k) softNodes_[k] = softOf(g.nodes[k]);
        });
        softSent(g);
    }
    void softSent(const Grid& g) {
        job_.s.soft = softNodes_.data(), job_.s.softW = int(g.gw), job_.s.softH = int(g.gh), job_.s.softStep = float(g.step), job_.softMade = ++tablesMade_;
    }
    // What a call's points took (rhea_light_core.h finish), added up a row of them at a time.
    struct Tally {
        struct Row {
            std::uint64_t rays = 0, matters = 0;
            unsigned longest = 0;
            void add(const xpu2::interactive::rhealight::Lit& l) {
                const unsigned n = (l.flags >> xpu2::interactive::rhealight::RaysShift) & xpu2::interactive::rhealight::RaysBits;
                rays += n, matters += (l.flags >> xpu2::interactive::rhealight::MatterShift) & xpu2::interactive::rhealight::MatterBits, longest = std::max(longest, n);
            }
        };
        std::mutex lock;
        Row all;
        void add(const Row& r) {
            std::lock_guard<std::mutex> hold(lock);
            all.rays += r.rays, all.matters += r.matters, all.longest = std::max(all.longest, r.longest);
        }
    };
    void tallied(const Tally& t) { lightRays += t.all.rays, lightMatters += t.all.matters, lightLongest += t.all.longest; }
    // The settings of a call of points so many pixels apart.
    void lightTurn(unsigned grain) {
        if (!job_.s.tolds) return;
        job_.s.grain = float(std::max(1u, grain)), job_.s.turn = toldTurn_++;
        job_.s.lampRays = grain > 1 ? std::clamp(op.lightShadowLamps, 0, 64) : std::min(1, op.lightShadowLamps);
        job_.s.farRays = grain > 1 ? std::clamp(op.lightShadowFar, 0, 64) : std::min(1, op.lightShadowFar);
    }
    // Points shaded: by the card (its answers where they came back, there until the next call), or on the CPU by the same
    // source; null: not taken. grain: how far apart they stand, in pixels. meanwhile: done while the card is at them (left
    // undone on the CPU). taking: takes them as they come, after that (not called where they come together).
    const xpu2::interactive::rhealight::Lit* lightNow(const async::CpuScene& scene, const xpu2::interactive::rhealight::Ask* asks, size_t count, unsigned threads,
                                                      unsigned grain, const std::function<void()>& meanwhile = {}, const Taking& taking = {}) {
        namespace rl = xpu2::interactive::rhealight;
        const auto began = std::chrono::steady_clock::now();
        const rl::Lit* back = nullptr;
        lightTurn(grain);
        if (op.lightCore) {
            lits_.resize(count);
            rl::Lit* out = lits_.data();
            back = out;
            constexpr size_t Chunk = 32;
            rl::Own* own = nullptr;
            if (job_.s.tolds) {
                coreOwn_.resize(count);
                own = coreOwn_.data();
                parallel(threads, (count + Chunk - 1) / Chunk, [&](size_t c) {
                    async::CpuBackend backend{scene};
                    for (size_t k = c * Chunk; k < std::min(count, (c + 1) * Chunk); ++k) {
                        surface::Ray ray;
                        own[k] = rl::Own{};
                        float x = asks[k].x, y = asks[k].y;
                        rl::throughLens(job_.s, x, y);
                        if (surface::cameraSampleAt(*job_.camera, x, y, 0.0f, 0.0f, ray) != surface::CameraResult::Made) continue;
                        ray.mask = 1u;
                        rl::ownOf(backend, job_.s, ray, asks[k], own[k]);
                    }
                });
            }
            parallel(threads, (count + Chunk - 1) / Chunk, [&](size_t c) {
                async::CpuBackend backend{scene};
                for (size_t k = c * Chunk; k < std::min(count, (c + 1) * Chunk); ++k) {
                    surface::Ray ray;
                    out[k] = rl::Lit{};
                    float x = asks[k].x, y = asks[k].y;
                    rl::throughLens(job_.s, x, y);
                    if (surface::cameraSampleAt(*job_.camera, x, y, 0.0f, 0.0f, ray) != surface::CameraResult::Made) {
                        out[k].geom = rl::NoRay;
                        continue;
                    }
                    ray.mask = 1u;
                    rl::shadePoint(backend, job_.s, ray, asks[k], out[k], own ? own + k : nullptr);
                }
            });
        } else if (!(back = cardLight(job_, asks, count, meanwhile, taking)))
            return nullptr;
        lightSeconds += std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
        lightPoints += count, ++lightCalls;
        return back;
    }
    // Points shaded: one after another, as they were asked for, or each where it is kept.
    struct Lits {
        const xpu2::interactive::rhealight::Lit* run = nullptr;
        const xpu2::interactive::rhealight::Lit* const* each = nullptr;
        explicit operator bool() const { return run || each; }
        const xpu2::interactive::rhealight::Lit& operator[](size_t k) const { return each ? *each[k] : run[k]; }
    };
    // What the card said of each place, by its key (the grid's: the node's number; the details': the pixel), in blocks that stay where
    // they are as more come. how: as it was asked for.
    struct Answers {
        using Lit = xpu2::interactive::rhealight::Lit;
        static constexpr unsigned Fold = 16;
        static constexpr size_t Block = size_t(1) << Fold, Most = size_t(3) << 20;
        std::vector<std::unique_ptr<Lit, void (*)(Lit*)>> blocks;
        std::vector<unsigned> how;
        std::vector<std::uint32_t> at;  // a key's place among them, counted from one (0: none)
        size_t held = 0, w = 0, h = 0;
        unsigned turn = 0;
        Lit* place(std::uint32_t k) const { return blocks[k >> Fold].get() + (k & (Block - 1)); }
        void lay(size_t keys, size_t wide, size_t high) { at.assign(keys, 0), held = 0, w = wide, h = high, turn = 0; }
        void room(size_t count) {
            while (blocks.size() * Block < count) {
                Lit* made = static_cast<Lit*>(std::malloc(Block * sizeof(Lit)));
                if (!made) throw std::bad_alloc();
                blocks.emplace_back(made, [](Lit* p) { std::free(p); });
            }
            if (how.size() < count) how.resize(count + count / 2);
        }
        void letGo() { *this = Answers{}; }
    } answers_[2];
    bool answered_ = false;  // they hold a picture's
    bool answersOnCard_ = false;  // and that one was drawn on the card, which has them (cardStep)
    int answering_ = 0;      // this picture's keepsAnswers
    std::vector<const xpu2::interactive::rhealight::Lit*> each_[2];
    std::vector<xpu2::interactive::rhealight::Ask> askNew_;
    std::vector<std::uint8_t> asked_;
    std::vector<size_t> askIn_, slotIn_;
    // Whether a place shows what it showed when it was shaded: the same object, as deep, facing the same way.
    static bool showsSame(const View& nv, const xpu2::interactive::rhealight::Met& m, const xpu2::interactive::rhealight::Lit& l) {
        namespace rl = xpu2::interactive::rhealight;
        if (l.geom == rl::NoRay || m.obj == rl::NoRay) return l.geom == rl::NoRay && m.obj == rl::NoRay;
        if (l.geom == ~0u || !m.obj) return l.geom == ~0u && !m.obj;
        if (m.obj != l.geom + 1) return false;
        const surface::V3 p{l.point[0], l.point[1], l.point[2]};
        const float w = float(nv.wOf(nv.depthOf(nv.camera(p))));
        if (!(std::fabs(w - m.w) <= 4e-5f * std::fabs(w))) return false;
        const D3 n = nv.toward(D3{l.normal[0], l.normal[1], l.normal[2]}, p);
        return n.x * m.n[0] + n.y * m.n[1] + n.z * m.n[2] > 0.9995;
    }
    // One in how many of the places that stand is shaded all the same at each step, by turns; 0: none. What is seen of them chiefly in a
    // mirror or through a pane may be another now: every one (by turns, the edge of what moves in a chrome rod was a row of dots). The
    // light of what the store does not know is an estimate that settles from step to step: one in four. What it knows stands till the
    // drag is over.
    static unsigned shadedAgain(const xpu2::interactive::rhealight::Lit& l) {
        namespace rl = xpu2::interactive::rhealight;
        if (l.geom == rl::NoRay || l.geom == ~0u) return 0;
        const auto lum = [](const float* v, const float* by) { return 0.2126f * v[0] * by[0] + 0.7152f * v[1] * by[1] + 0.0722f * v[2] * by[2]; };
        constexpr float One[3] = {1, 1, 1};
        const float shown = lum(l.add, One);
        if (shown > 0.25f * (shown + lum(l.mul, l.lit) + lum(l.wide, l.tint))) return 1;
        return l.flags & rl::Seen ? 0 : 4;
    }
    // The points in asks_, those of a picture whose answers are kept (keepsAnswers) shaded only where they show something else than they
    // did: what each shows now is asked first, by rays alone (cardMet). To read a surface's material can be most of a step: a tester's
    // connector has a hundred procedural maps on each, 0.25 s of the 0.32 of a cutter's step for 770,000 places, few of them another
    // than the step before.
    Lits lightKept(int kind, const View& nv, const async::CpuScene& scene, size_t count, unsigned w, unsigned h, unsigned threads, unsigned grain,
                   const std::function<void()>& meanwhile, const Taking& taking = {}) {
        namespace rl = xpu2::interactive::rhealight;
        if (!answering_ || op.lightCore || !cardMet) return Lits{lightNow(scene, asks_.data(), count, threads, grain, meanwhile, taking)};
        Answers& a = answers_[kind];
        const size_t keys = kind ? size_t(w) * h : count;
        bool stand = answering_ == 2 && answered_ && !answersOnCard_ && a.w == w && a.h == h && a.at.size() == keys && a.held + count <= Answers::Most;
        const rl::Met* met = stand ? cardMet(job_, asks_.data(), count) : nullptr;
        if (!met) a.lay(keys, w, h), stand = false;
        ++a.turn;
        const auto keyOf = [&](size_t k) { return kind ? size_t(asks_[k].y) * w + size_t(asks_[k].x) : k; };
        constexpr size_t Part = 4096;
        const size_t parts = (count + Part - 1) / Part;
        // Which are to be shaded, and which have no place yet.
        asked_.resize(count), askIn_.assign(parts + 1, 0), slotIn_.assign(parts + 1, 0), each_[kind].resize(count);
        parallel(threads, parts, [&](size_t part) {
            size_t fresh = 0, placed = 0;
            for (size_t k = part * Part; k < std::min(count, (part + 1) * Part); ++k) {
                const size_t key = keyOf(k);
                const std::uint32_t slot = a.at[key];
                std::uint8_t ask = 1;  // 0: it stands; 1: another place; 2: the same, shaded again
                if (stand && slot && a.how[slot - 1] == asks_[k].how && showsSame(nv, met[k], *a.place(slot - 1))) {
                    const unsigned one = shadedAgain(*a.place(slot - 1)), step = kind ? 1u : std::max(1u, stride);
                    ask = one && (unsigned(asks_[k].x) / step + 2u * (unsigned(asks_[k].y) / step) + a.turn) % one == 0 ? 2 : 0;
                }
                asked_[k] = ask, fresh += ask != 0, placed += !slot;
            }
            askIn_[part + 1] = fresh, slotIn_[part + 1] = placed;
        });
        for (size_t part = 0; part < parts; ++part) askIn_[part + 1] += askIn_[part], slotIn_[part + 1] += slotIn_[part];
        const size_t fresh = askIn_[parts], before = a.held;
        try {
            a.room(before + slotIn_[parts]);
        } catch (const std::bad_alloc&) {  // no memory for it: as if nothing were kept
            letGoAnswers(), answering_ = 0;
            return Lits{lightNow(scene, asks_.data(), count, threads, grain, meanwhile)};
        }
        askNew_.resize(fresh);
        parallel(threads, parts, [&](size_t part) {
            size_t to = askIn_[part];
            for (size_t k = part * Part; k < std::min(count, (part + 1) * Part); ++k)
                if (asked_[k]) askNew_[to++] = asks_[k];
        });
        const rl::Lit* back = fresh ? lightNow(scene, askNew_.data(), fresh, threads, grain, meanwhile) : nullptr;
        if (fresh && !back) return Lits{};
        if (!fresh && meanwhile) meanwhile();
        a.held = before + slotIn_[parts], answered_ = true, answersOnCard_ = false;
        parallel(threads, parts, [&](size_t part) {
            size_t from = askIn_[part];
            std::uint32_t next = std::uint32_t(before + slotIn_[part]);
            for (size_t k = part * Part; k < std::min(count, (part + 1) * Part); ++k) {
                std::uint32_t& slot = a.at[keyOf(k)];
                if (!slot) slot = ++next;
                rl::Lit* own = a.place(slot - 1);
                each_[kind][k] = own;
                if (!asked_[k]) continue;
                const rl::Lit& now = back[from++];
                // (An estimate goes half the way to the new one: side by side as they came, the two were seen as a pattern of dots.)
                const bool settles = asked_[k] == 2 && !((own->flags | now.flags) & rl::Seen);
                float lit[3], fit[3];
                for (int ch = 0; settles && ch < 3; ++ch) lit[ch] = 0.5f * (own->lit[ch] + now.lit[ch]), fit[ch] = 0.5f * (own->fit[ch] + now.fit[ch]);
                std::memcpy(static_cast<void*>(own), &now, sizeof now), a.how[slot - 1] = asks_[k].how;
                for (int ch = 0; settles && ch < 3; ++ch) own->lit[ch] = lit[ch], own->fit[ch] = fit[ch];
            }
        });
        answersTaken += count - fresh;
        return Lits{nullptr, each_[kind].data()};
    }
    // Rows of raster places in one call: their points in lits, a row's k-th at askPlace. Rows of one length (a grid whole)
    // go in blocks of 8 by 4, so that the card's threads side by side are at one surface.
    size_t askBlocks_ = 0, askRows_ = 0;  // those rows' length (0: a row after another) and count
    size_t askPlace(size_t r, size_t k) const {
        if (!askBlocks_) return askAt_[r] + k;
        const size_t top = r & ~size_t(3), left = k & ~size_t(7);
        return top * askBlocks_ + std::min<size_t>(4, askRows_ - top) * left + (r - top) * std::min<size_t>(8, askBlocks_ - left) + (k - left);
    }
    bool shadeTogether(const View& nv, const async::CpuScene& scene, const std::vector<Batch>& rowsOf, unsigned w, unsigned h, unsigned threads, Lits& lits) {
        namespace rl = xpu2::interactive::rhealight;
        askAt_.assign(rowsOf.size() + 1, 0);
        for (size_t r = 0; r < rowsOf.size(); ++r) askAt_[r + 1] = askAt_[r] + rowsOf[r].to.size();
        const size_t count = askAt_.back();
        if (!count) return true;
        asks_.resize(count);
        askRows_ = rowsOf.size(), askBlocks_ = rowsOf[0].to.size();
        for (const Batch& b : rowsOf)
            if (b.to.size() != askBlocks_) askBlocks_ = 0;
        parallel(threads, rowsOf.size(), [&](size_t r) {
            const Batch& b = rowsOf[r];
            for (size_t k = 0; k < b.to.size(); ++k) {
                const Node& o = *b.to[k];
                rl::Ask& a = asks_[askPlace(r, k)];
                a.x = o.at[0], a.y = o.at[1], a.how = o.phase & rl::PhaseBits;
                // (A grid shaded whole: as many rays over a lobe at each node. A coarser grid's nodes, seen alone at first,
                // take up to four times as many, one after another, and the whole call waited for them.)
                const int more = op.lightWide > 0 && !softFrom_ && !wholeFine_ ? 1 << std::clamp(int(o.fold) - strideFold_, 0, 2) : 1;
                a.how |= unsigned(more) << rl::MoreShift;
                if (!softFrom_) continue;
                a.how |= rl::UseSoft;
                // Beside what the store has not seen its light is eased into the estimate (lightGrid's share of the nodes about it).
                for (const Node* c : corners(*softFrom_, unsigned(o.at[0]), unsigned(o.at[1])))
                    if (c->kind == 1 && c->share >= 0 && c->share < 0.999f) a.how |= rl::WantGuess;
            }
        });
        const unsigned grain = softFrom_ ? 1 : stride;
        const std::function<void()> meanwhile = std::exchange(gridMeanwhile_, nullptr);
        lits = wholeFine_ ? lightKept(0, nv, scene, count, w, h, threads, grain, meanwhile) : Lits{lightNow(scene, asks_.data(), count, threads, grain, meanwhile)};
        return bool(lits);
    }
    // A node from its point's parts, as lightNode leaves it.
    void takeLit(const View& nv, const xpu2::interactive::rhealight::Lit& l, Node& o) const {
        namespace rl = xpu2::interactive::rhealight;
        o.kind = 1, o.obj = l.geom + 1;
        const surface::V3 p{l.point[0], l.point[1], l.point[2]};
        const double d = nv.depthOf(nv.camera(p));
        o.depth = float(d), o.w = nv.wOf(d);
        const D3 nn = nv.toward(D3{l.normal[0], l.normal[1], l.normal[2]}, p);
        o.n[0] = float(nn.x), o.n[1] = float(nn.y), o.n[2] = float(nn.z);
        o.back[0] = l.backX, o.back[1] = l.backY, o.back[2] = l.backZ;
        o.light = true, o.seen = (l.flags & rl::Seen) != 0, o.guessed = (l.flags & rl::Guessed) != 0, o.kept = (l.flags & rl::Kept) != 0;
        for (int ch = 0; ch < 3; ++ch) {
            o.lit[ch] = l.lit[ch], o.fit[ch] = l.fit[ch], o.mul[ch] = l.mul[ch], o.add[ch] = l.add[ch], o.a[ch] = l.mul[ch];
            o.wide[ch] = o.soft[ch] = l.wide[ch], o.tint[ch] = l.tint[ch];
        }
        o.rough = l.rough, o.learned = l.learned;
        o.known = o.seen, o.weight = 1.0f, o.conf = o.seen ? l.conf : 0.0f;
        lightColour(o);
        for (int ch = 0; ch < 3; ++ch) o.raw[ch] = o.rgb[ch];
    }
    // The estimated light of a grid's nodes that are eased into it (fades), in one call.
    std::vector<size_t> guessNodes_;
    void guessTogether(const View&, const async::CpuScene& scene, Grid& g, unsigned threads) {
        namespace rl = xpu2::interactive::rhealight;
        guessNodes_.clear();
        for (size_t k = 0; k < g.nodes.size(); ++k)
            if (fades(g.nodes[k])) guessNodes_.push_back(k);
        if (guessNodes_.empty()) return;
        asks_.resize(guessNodes_.size());
        for (size_t k = 0; k < guessNodes_.size(); ++k) {
            const Node& o = g.nodes[guessNodes_[k]];
            asks_[k].x = o.at[0], asks_[k].y = o.at[1], asks_[k].how = rl::GuessOnly;
        }
        const rl::Lit* lits = lightNow(scene, asks_.data(), guessNodes_.size(), threads, stride);
        if (!lits) return;  // (the CPU's then, a node at a time)
        for (size_t k = 0; k < guessNodes_.size(); ++k) {
            Node& o = g.nodes[guessNodes_[k]];
            const rl::Lit& l = lits[k];
            o.guessed = true;
            if (l.geom + 1 != o.obj || l.geom == ~0u) continue;
            for (int ch = 0; ch < 3; ++ch) o.fit[ch] = l.fit[ch];
        }
    }
    void guessBeside(const View& nv, const async::CpuScene& scene, const async::CpuBackend& backend, const ObjectStore& store, double angle, Node& o) const {
        surface::Ray ray;
        if (!nv.ray(o.at[0], o.at[1], ray)) return;
        ray.mask = 1u;
        const resume::Hit hit = backend.trace(ray);
        if (hit.geom == ~0u || hit.geom + 1 != o.obj) return;
        const double foot = ObjectStore::footprint(nv, angle, nv.depthOf(nv.camera(hit.point)));
        guessAt(scene, backend, store, hit, ray.direction, foot, foot, o.fit);
    }
    // The lights a ray crosses before far (none of the environment's: those where it leaves the scene, meets), as a mirror
    // shows them.
    static void lightsAlong(const async::CpuScene& scene, const surface::V3& p, const surface::V3& way, float far, double out[3]) {
        namespace xl = xpu2::interactive::lights;
        for (const xl::Light& l : scene.plan->lights) {
            if (l.type == xl::Env) continue;
            xl::Hit h{};
            if (!xl::intersect(l, p, nullptr, way, far, h)) continue;
            float pdf = 0;
            const surface::V3 c = xl::eval(l, p, way, h, pdf);
            if (std::isfinite(c.x + c.y + c.z)) out[0] += c.x, out[1] += c.y, out[2] += c.z;
        }
    }
    // The environment along a way blurred by how wide the ray has spread (cone): by rough surfaces' own shape where it is
    // wide (RoughSky), eased into it from half its first roughness.
    bool skyAlong(const async::CpuScene& scene, const surface::V3& p, const surface::V3& way, double cone, double out[3]) const {
        const double rough = std::sqrt(std::tan(0.5 * std::clamp(cone, 0.0, 1.5))), first = RoughSky::Rough[0];
        if (rough >= first && roughSky.at(way, rough, out)) return true;
        float sky[3];
        const bool any = ObjectStore::environment(*scene.plan, p, way, sky, cone);
        double wide[3];
        const double t = rough > 0.5 * first && any && roughSky.at(way, first, wide) ? rough / (0.5 * first) - 1.0 : 0.0;
        for (int ch = 0; ch < 3; ++ch) out[ch] = sky[ch] + (t > 0 ? t * (wide[ch] - sky[ch]) : 0.0);
        return any;
    }
    // What a ray from a surface comes to: the environment where it leaves the scene (blurred by cone, how wide the
    // reflection has spread), the lights it crosses where it is narrow, or the surface it meets as this view would show it:
    // the store's light on its diffuse colour, its glow, its own reflection (traced on while bounces last, where it is
    // strong) and what lies behind it where it is glass (panes surfaces at most). foot: the ray's width where it starts.
    // open: told whether it leaves the scene, no light given then (spread's).
    // A mesh's colours as broad reflections need them (Options::lightPlain): the mean of its first hits', kept until a
    // material is edited (plainStale). Cleared at every view, each step of a drag read some thousands of materials for it
    // again, and the means, a few hits' chance, changed from step to step.
    struct Plain {
        static constexpr std::uint32_t Least = 48, Busy = 0x80000000u;
        std::atomic<std::uint32_t> seen{0};
        float sum[15] = {};
    };
    std::unique_ptr<Plain[]> plain_;
    size_t plains_ = 0;
    void plainFresh(size_t meshes) {
        if (plains_ != meshes) plain_ = std::make_unique<Plain[]>(meshes), plains_ = meshes;
        for (size_t i = 0; i < plains_; ++i) plain_[i].seen.store(0, std::memory_order_relaxed), std::fill(plain_[i].sum, plain_[i].sum + 15, 0.0f);
    }
    bool plainOf(const resume::Hit& hit, const surface::V3& way, Matter& m) const {
        if (hit.geom >= plains_ || plain_[hit.geom].seen.load(std::memory_order_acquire) != Plain::Least) return false;
        const float* s = plain_[hit.geom].sum;
        constexpr float Each = 1.0f / Plain::Least;
        for (int ch = 0; ch < 3; ++ch) m.diffuse[ch] = s[ch] * Each, m.emission[ch] = s[3 + ch] * Each, m.mirror[0].k[ch] = s[6 + ch] * Each, m.mirror[1].k[ch] = s[9 + ch] * Each;
        m.mirror[0].rough = s[12] * Each, m.mirror[1].rough = s[13] * Each;
        m.diffused = lum3d(m.diffuse) > MatterDiffuse, m.under = s[14] * Each > 0.5f;
        const float dot = way.x * hit.normal.x + way.y * hit.normal.y + way.z * hit.normal.z;
        m.back = surface::V3{way.x - 2 * dot * hit.normal.x, way.y - 2 * dot * hit.normal.y, way.z - 2 * dot * hit.normal.z};
        return surface::normalize(m.back, m.back);
    }
    void plainLearn(std::uint32_t geom, const Matter& m) const {
        if (geom >= plains_) return;
        Plain& p = plain_[geom];
        std::uint32_t at = p.seen.load(std::memory_order_relaxed);
        if (at >= Plain::Least || !p.seen.compare_exchange_strong(at, at | Plain::Busy, std::memory_order_acquire)) return;  // (known, or another thread at it)
        for (int ch = 0; ch < 3; ++ch) p.sum[ch] += float(m.diffuse[ch]), p.sum[3 + ch] += float(m.emission[ch]), p.sum[6 + ch] += float(m.mirror[0].k[ch]), p.sum[9 + ch] += float(m.mirror[1].k[ch]);
        p.sum[12] += float(m.mirror[0].rough), p.sum[13] += float(m.mirror[1].rough), p.sum[14] += m.under ? 1.0f : 0.0f;
        p.seen.store(at + 1, std::memory_order_release);
    }
    // The light a surface gets where the store has none for it: the environment by as much of it as stands open, along
    // count directions spread by the cosine about its normal, and the scene's lamps from their middles, each past a shadow
    // ray; where something stands in the way, a third of every object's light as that faces (what comes off it, roughly), or,
    // the sky alone lighting the scene, two fifths of the place's own (rhea_light_core.h guessDone).
    void guessLight(const async::CpuScene& scene, const async::CpuBackend& backend, const ObjectStore& store, const resume::Hit& hit, const surface::V3& way,
                    int count, float out[3]) const {
        namespace xl = xpu2::interactive::lights;
        surface::V3 n = hit.normal;
        if (n.x * way.x + n.y * way.y + n.z * way.z > 0) n = surface::V3{-n.x, -n.y, -n.z};
        double sum[3] = {0, 0, 0};
        const surface::V3 up = std::fabs(n.y) < 0.9f ? surface::V3{0, 1, 0} : surface::V3{1, 0, 0};
        surface::V3 a, b;
        out[0] = out[1] = out[2] = 0;
        if (!surface::normalize(surface::cross(up, n), a)) return;
        b = surface::cross(n, a);
        int blocked = 0;
        for (int q = 0; q < count; ++q) {
            const double u = (q + 0.5) / count, s = std::sqrt(u), c = std::sqrt(1.0 - u), f = 2.39996322972865 * q;
            const surface::V3 to = surface::add(surface::mul(n, float(c)), surface::add(surface::mul(a, float(s * std::cos(f))), surface::mul(b, float(s * std::sin(f)))));
            if (!backend.visible(hit.origin, to, 0.0f, 3.4e38f)) {
                ++blocked;
                continue;
            }
            double sky[3];
            if (roughSky.at(to, 0.5, sky))
                for (int ch = 0; ch < 3; ++ch) sum[ch] += sky[ch];
        }
        for (double& v : sum) v /= std::max(1, count);
        const std::uint32_t lamps = std::uint32_t(scene.plan->lights.size()), set = backend.lightSet(hit.geom);
        bool lamp = false;
        for (std::uint32_t i = 0; i < lamps; ++i) {
            const xl::Light& L = backend.light(i);
            lamp = lamp || L.type != xl::Env;
            if (L.type == xl::Env || !backend.inSet(set, i)) continue;
            const float r[3] = {0.5f, 0.5f, 0.5f};
            surface::V3 wi;
            xl::Hit lh;
            if (!xl::sample(L, hit.point, &n, r, wi, lh)) continue;
            float pdf = 0;
            const surface::V3 li = xl::eval(L, hit.point, wi, lh, pdf);
            const double cosine = double(n.x) * wi.x + double(n.y) * wi.y + double(n.z) * wi.z;
            if (!(pdf > 0) || !(cosine > 0) || !std::isfinite(li.x + li.y + li.z)) continue;
            const double k = cosine / (3.14159265358979 * pdf), c[3] = {li.x * k, li.y * k, li.z * k};
            if (!(lum3d(c) > 1e-4)) continue;
            const float near = std::max(0.0f, L.minShadowDistance), far = std::isfinite(lh.distance) ? xl::HitEpsilonEnd * lh.distance : 3.4e38f;
            if (!backend.visible(hit.origin, wi, near, std::max(near, far))) continue;
            for (int ch = 0; ch < 3; ++ch) sum[ch] += c[ch];
        }
        float mean[3];
        if (blocked && !lamp)
            for (double& v : sum) v /= 1.0 - 0.4 * blocked / count;
        else if (blocked && store.facingLight(0, D3{n.x, n.y, n.z}, mean))
            for (int ch = 0; ch < 3; ++ch) sum[ch] += 0.33 * mean[ch] * blocked / count;
        for (int ch = 0; ch < 3; ++ch) out[ch] = float(std::isfinite(sum[ch]) ? sum[ch] : 0.0);
    }
    // That light kept by place, a patch of an object at a time (its cube some eight pixels wide, by the side it faces, each
    // axis against it, along it or neither): worked out where a ray first met it, then blended over the eight cubes about each hit as far as
    // they have it, so that neither a ray's chance nor a patch's edge shows. Made again for another scene, or once the store
    // knows twice as much as when it was made (guessFresh: what stands in the way is lit by the store).
    struct Guess {
        std::atomic<std::uint64_t> key{0};  // 0: free
        std::atomic<std::uint32_t> there{0};
        float light[3] = {0, 0, 0};
    };
    static constexpr size_t Guesses = size_t(1) << 17;
    std::unique_ptr<Guess[]> guess_;
    bool toldStale_ = false;  // a material is another
    mutable std::atomic<size_t> guesses_{0};
    size_t guessCells_ = 0;
    std::uint64_t guessScene_ = 0;
public:
    bool guessStale = false;  // the scene is another, or edited (Realtime::reset)
    bool plainStale = true;   // so, or materials were (Realtime::materialsEdited)
    bool lampsStale = false;  // the scene is another, or edited: the lamps the camera sees are looked at anew
    size_t guessesKept() const { return guesses_.load(); }
private:
    void guessFresh(const xpu2::interactive::cpu::Plan& plan, const ObjectStore& store) {
        std::uint64_t scene = 1469598103934665603ull;
        auto mix = [&](const void* p, size_t n) {
            const unsigned char* b = static_cast<const unsigned char*>(p);
            for (size_t i = 0; i < n; ++i) scene = (scene ^ b[i]) * 1099511628211ull;
        };
        for (const xpu2::interactive::lights::Light& l : plan.lights) mix(&l, sizeof l);
        const size_t meshes = plan.meshes.size(), cells = store.cells();
        mix(&meshes, sizeof meshes);
        // (What was asked for ahead stays while the store grows: what a ray meets that the store has none of was lit by the lamps.)
        if (guessStale || toldStale_ || scene != toldScene_) {
            toldKept_ = toldMade_ && op.lightShadowKeep > 0 && meshes == toldMeshes_ && plan.lights.size() == toldLights_;
            ++toldMade_, toldScene_ = scene, toldMeshes_ = meshes, toldLights_ = plan.lights.size(), toldStale_ = false;
            if (!toldKept_) toldTurn_ = 0;
        }
        if (guess_ && !guessStale && scene == guessScene_ && cells >= guessCells_ / 2 && cells <= 2 * guessCells_ + 4096 && guesses_.load() < Guesses / 2) return;
        if (!guess_) guess_ = std::make_unique<Guess[]>(Guesses);
        else
            parallel(std::max(1u, op.threads), Guesses / 4096, [&](size_t part) {
                for (size_t i = part * 4096; i < (part + 1) * 4096; ++i) guess_[i].key.store(0, std::memory_order_relaxed), guess_[i].there.store(0, std::memory_order_relaxed);
            });
        guesses_ = 0, guessCells_ = cells, guessScene_ = scene, guessStale = false, ++guessMade_;
    }
    bool guessAt(const async::CpuScene& scene, const async::CpuBackend& backend, const ObjectStore& store, const resume::Hit& hit, const surface::V3& way,
                 double foot, double wide, float out[3]) const {
        surface::V3 n = hit.normal;
        if (n.x * way.x + n.y * way.y + n.z * way.z > 0) n = surface::V3{-n.x, -n.y, -n.z};
        const double size = std::max(wide, std::min(8.0 * wide, 8.0 * foot + 0.01 * double(hit.t)));
        if (!guess_ || !(size > 0) || !std::isfinite(size)) return guessLight(scene, backend, store, hit, way, op.lightGuess, out), true;
        const int level = int(std::ceil(std::log2(size))), bin = (n.x > 0.35f) - (n.x < -0.35f) + 1 + 3 * ((n.y > 0.35f) - (n.y < -0.35f) + 1) + 9 * ((n.z > 0.35f) - (n.z < -0.35f) + 1);
        const double cube = std::ldexp(1.0, level), at[3] = {hit.point.x / cube, hit.point.y / cube, hit.point.z / cube};
        const long long home[3] = {(long long)std::floor(at[0]), (long long)std::floor(at[1]), (long long)std::floor(at[2])};
        double sum[3] = {0, 0, 0}, weight = 0;
        // Its own cube first: worked out here if nobody has.
        for (int q = -1; q < 8; ++q) {
            long long c[3];
            double w = 1;
            for (int i = 0; i < 3; ++i) {
                const double base = std::floor(at[i] - 0.5), part = at[i] - 0.5 - base;
                c[i] = q < 0 ? home[i] : (long long)base + ((q >> i) & 1);
                if (q >= 0) w *= ((q >> i) & 1) ? part : 1.0 - part;
            }
            if (q >= 0 && !(w > 1e-4)) continue;
            const std::uint64_t key = ObjectStore::placeKey(c[0], c[1], c[2], level, bin, hit.geom + 1) | 1u;
            Guess* g = nullptr;
            for (size_t i = size_t(key >> 20) & (Guesses - 1), k = 0; k < 64; ++k, i = (i + 1) & (Guesses - 1)) {
                std::uint64_t had = guess_[i].key.load(std::memory_order_acquire);
                if (!had) {
                    if (q >= 0) break;
                    if (guess_[i].key.compare_exchange_strong(had, key, std::memory_order_acq_rel)) {
                        guesses_.fetch_add(1, std::memory_order_relaxed);
                        guessLight(scene, backend, store, hit, way, op.lightGuess, guess_[i].light);
                        guess_[i].there.store(1, std::memory_order_release);
                        g = &guess_[i];
                        break;
                    }
                }
                if (had == key) {
                    g = &guess_[i];
                    break;
                }
            }
            if (q < 0) {
                if (!g) return guessLight(scene, backend, store, hit, way, op.lightGuess, out), true;  // (a full table)
                // (Another thread's at it: some 100 us; not for ever, whatever became of it.)
                for (int wait = 0; wait < 4000 && !g->there.load(std::memory_order_acquire); ++wait) std::this_thread::yield();
                continue;
            }
            if (!g || !g->there.load(std::memory_order_acquire)) continue;
            for (int ch = 0; ch < 3; ++ch) sum[ch] += w * g->light[ch];
            weight += w;
        }
        if (!(weight > 1e-4)) return guessLight(scene, backend, store, hit, way, op.lightGuess, out), true;
        for (int ch = 0; ch < 3; ++ch) out[ch] = float(sum[ch] / weight);
        return true;
    }
    // Hair, fur or grass: no rays for what light reaches a strand (rhea_light_core.h strandsAt).
    static bool strandsOf(const cpu::Plan& plan, unsigned geom) { return geom < plan.meshes.size() && plan.meshes[geom].data && plan.meshes[geom].data->curveBasis; }
    void meets(const async::CpuScene& scene, const async::CpuBackend& backend, const ObjectStore& store, const surface::V3& from,
               const surface::V3& way, unsigned mask, double foot, double cone, int bounces, int panes, double out[3], bool* open = nullptr,
               bool plain = false) const {
        out[0] = out[1] = out[2] = 0;
        surface::Ray r{};
        r.origin = from, r.direction = way, r.nearT = 0.0f, r.farT = 3.4e38f, r.mask = mask;
        {
            // Its neighbours' rays, as wide apart as it has spread: the textures it meets are filtered by them.
            const surface::V3 up = std::fabs(way.y) < 0.9f ? surface::V3{0, 1, 0} : surface::V3{1, 0, 0};
            surface::V3 a, b;
            if (!surface::normalize(surface::cross(up, way), a)) return;
            b = surface::cross(way, a);
            const float s = float(std::clamp(cone, 1e-4, 0.5)), f = float(foot);
            if (!surface::normalize(surface::add(way, surface::mul(a, s)), r.dx) || !surface::normalize(surface::add(way, surface::mul(b, s)), r.dy)) return;
            r.ox = surface::mul(a, f), r.oy = surface::mul(b, f);
        }
        const resume::Hit hit = backend.trace(r);
        static thread_local unsigned rays = 0;
        if ((++rays & 63u) == 0) meetsRays.fetch_add(64, std::memory_order_relaxed);
        if (cone <= coneOf(op.lightGlint)) lightsAlong(scene, from, way, hit.geom == ~0u ? 3.4e38f : hit.t, out);
        if (hit.geom == ~0u) {
            double sky[3];
            if (open) *open = true;
            else if (skyAlong(scene, from, way, cone, sky))
                for (int ch = 0; ch < 3; ++ch) out[ch] += sky[ch];
            return;
        }
        Matter m;
        if (!(op.lightAngles && angles.matter(backend, r, hit, m)) && (!plain || !plainOf(hit, way, m))) {
            matterOf(backend, r, hit, m);
            if (plain) plainLearn(hit.geom, m);
        }
        const D3 n{hit.normal.x, hit.normal.y, hit.normal.z}, d{way.x, way.y, way.z};
        const double wide = foot + cone * hit.t;
        const std::uint32_t obj = hit.geom + 1;
        double here[3] = {m.emission[0], m.emission[1], m.emission[2]};
        float e[3], conf = 0;
        bool lit = false;  // e is the light its diffuse colour gets
        if (m.diffused) {
            int up = 0;
            bool known = store.lookup(hit.point, n, d, wide, e, conf, &up, op.lookupUp, obj);
            const float told = !known ? 0.0f : up == 0 && conf >= 0.5f ? 1.0f : store.toldAt(hit.point, n, d, wide, obj);
            float fit[3];
            if (told < 0.999f && op.lightGuess > 0 && !strandsOf(*scene.plan, hit.geom) && guessAt(scene, backend, store, hit, way, foot, wide, fit)) {
                for (int ch = 0; ch < 3; ++ch) e[ch] = known ? fit[ch] + told * (e[ch] - fit[ch]) : fit[ch];
                known = true;
            }
            lit = known;
            if (known || store.facingLight(obj, n, e))
                for (int ch = 0; ch < 3; ++ch) here[ch] += m.diffuse[ch] * e[ch];
        } else if (m.under && store.has(obj | ObjectStore::SeenAs) && (store.lookup(hit.point, n, d, wide, e, conf, nullptr, op.lookupUp, obj | ObjectStore::SeenAs) ||
                                         store.facingLight(obj | ObjectStore::SeenAs, n, e)))
            for (int ch = 0; ch < 3; ++ch) here[ch] += e[ch];
        double got[3];
        // (What is its reflections alone has a ray for them however faint: rhea_light_core.h nextParts.)
        const double least = m.diffused || (m.presence < 0.999f && panes > 0) || lum3d(m.through) > 0.01 ? 0.1 : 0.01;
        for (const Matter::Mirror& k : m.mirror) {
            const double much = lum3d(k.k);
            if (!(much > 0.01)) continue;
            const double wider = cone + coneOf(k.rough);
            // Inside glass a ray that cannot leave goes on inside it: a pane's turn, not a bounce's.
            const bool inside = panes < op.lightPanes && much > 0.5;
            if (inside && panes > 0) meets(scene, backend, store, hit.origin, m.back, mask, wide, wider, bounces, panes - 1, got);
            else if (bounces > 0 && much > least) meets(scene, backend, store, hit.origin, m.back, mask, wide, wider, bounces - 1, panes, got);
            else {
                if (!skyAlong(scene, hit.point, m.back, wider, got)) continue;
                // (No ray sent that way: as much of the sky as the place's own light tells of, rhea_light_core.h openAt.)
                double whole[3];
                const float turn = n.x * d.x + n.y * d.y + n.z * d.z > 0 ? -1.0f : 1.0f;
                if (lit && roughSky.at(surface::mul(hit.normal, turn), 1.0, whole) && lum3d(whole) > 1e-6)
                    for (double& v : got) v *= std::clamp(lum3(e) / lum3d(whole), 0.0, 1.0);
            }
            for (int ch = 0; ch < 3; ++ch) here[ch] += k.k[ch] * got[ch];
        }
        if (panes > 0 && lum3d(m.through) > 0.01 && (m.on.x != 0 || m.on.y != 0 || m.on.z != 0)) {
            meets(scene, backend, store, hit.below, m.on, mask, wide, cone + coneOf(m.throughRough), bounces, panes - 1, got);
            for (int ch = 0; ch < 3; ++ch) here[ch] += m.through[ch] * got[ch];
        }
        if (m.presence < 0.999f && panes > 0) {
            meets(scene, backend, store, hit.below, way, mask, wide, cone, bounces, panes - 1, got);
            for (int ch = 0; ch < 3; ++ch) here[ch] = m.presence * here[ch] + (1.0 - m.presence) * got[ch];
        }
        for (int ch = 0; ch < 3; ++ch)
            if (std::isfinite(here[ch])) out[ch] += here[ch];
    }
    // A broad reflection (Options::lightSpread): the environment by its own shape, as much of it as stands open over the
    // lobe, and what stands in the way as the rays there meet it. The rays at even shares of GGX's half vectors about the
    // mirror direction: every sixteenth of them, from the hit's phase on (phaseOf; smoothed over by wideGrid), or all the
    // same at every hit where nothing is smoothed.
    void spread(const async::CpuScene& scene, const async::CpuBackend& backend, const ObjectStore& store, const resume::Hit& hit, const surface::V3& back,
                const D3& face, double rough, unsigned mask, double foot, unsigned phase, int more, double out[3]) const {
        out[0] = out[1] = out[2] = 0;
        const int count = std::clamp(op.lightSpread * more, 1, 64);
        const surface::V3 up = std::fabs(back.y) < 0.9f ? surface::V3{0, 1, 0} : surface::V3{1, 0, 0};
        surface::V3 a, b;
        if (!surface::normalize(surface::cross(up, back), a)) return;
        b = surface::cross(back, a);
        const double alpha = rough * rough, cone = coneOf(rough) / std::sqrt(double(count));
        double met[3] = {0, 0, 0};
        int open = 0;
        for (int q = 0; q < count; ++q) {
            const bool phased = op.lightWide > 0;
            const double at = phased ? q * 16.0 + phase : q;
            const double u = phased ? (at + 0.5) / (16.0 * count) : count > 1 ? (q + 0.5) / count : 0.0;
            const double t = std::min(2.0 * std::atan(alpha * std::sqrt(u / (1.0 - u))), 1.5), f = 2.39996322972865 * at;
            const float s = float(std::sin(t) * std::cos(f)), r = float(std::sin(t) * std::sin(f)), c = float(std::cos(t));
            surface::V3 way = surface::add(surface::mul(back, c), surface::add(surface::mul(a, s), surface::mul(b, r)));
            const double under = way.x * face.x + way.y * face.y + way.z * face.z;
            if (under < 0.02) {  // into the surface: turned back out of it
                const float g = float(0.04 - 2.0 * std::min(0.0, under));
                way = surface::add(way, surface::V3{float(face.x) * g, float(face.y) * g, float(face.z) * g});
                if (!surface::normalize(way, way)) continue;
            }
            bool left = false;
            double got[3];
            meets(scene, backend, store, hit.origin, way, mask, foot, cone, 0, 0, got, &left, rough >= op.lightPlain);
            if (left) ++open;
            else
                for (int ch = 0; ch < 3; ++ch) met[ch] += got[ch];
        }
        double sky[3] = {0, 0, 0};
        if (open) skyAlong(scene, hit.point, back, coneOf(rough), sky);
        for (int ch = 0; ch < 3; ++ch) out[ch] = (met[ch] + open * sky[ch]) / count;
    }
    // The scene's lights in a hit's broad reflections (rougher than Options::lightGlint; a narrower one meets them as a
    // mirror does): each light by directions over the lobe and by one toward the light's middle, weighed together
    // (the balance heuristic), then one shadow ray along the brightest. The same directions at every hit: no noise, and none
    // that crawls as the view moves.
    // st: the shading state its lobes, the backend's still, were made with (matterAt). out: the narrower lobes' (Matter's
    // first mirror), broad: the rest's (not worked out where noBroad).
    bool glints(const async::CpuScene& scene, const async::CpuBackend& backend, const xpu2::interactive::shade::State& st, const resume::Hit& hit, unsigned phase, int more,
                bool noBroad, double out[3], double broad[3]) const {
        namespace xl = xpu2::interactive::lights;
        namespace sh = xpu2::interactive::shade;
        out[0] = out[1] = out[2] = broad[0] = broad[1] = broad[2] = 0.0;
        const std::uint32_t count = std::uint32_t(scene.plan->lights.size());
        if (hit.geom == ~0u || !count) return false;
        const sh::Bsdf& bsdf = backend.bsdf();
        const sh::Slice slice{st.Ng, st.wo, sh::AllLobeTypes, false, true, st.entering};
        const std::uint32_t set = backend.lightSet(hit.geom);
        const int over = std::clamp(op.lightLobes * more, 1, 16);
        struct Way {
            surface::V3 wi;
            sh::Color f;
            float pdf;
        } ways[16];
        bool any = false;
        for (std::uint32_t q = 0; q < bsdf.topCount; ++q) {
            const std::uint32_t record = bsdf.top[q];
            const sh::Lobe& lobe = sh::topLobe(bsdf, q);
            if (!(lobe.type & sh::Glossy) || !(lobe.type & sh::Reflection)) continue;
            float u = 0, v = 0;
            sh::lobeRoughness(bsdf, record, u, v);
            if (!(0.5f * (u + v) > float(op.lightGlint))) continue;
            const bool wide = 0.5f * (u + v) > float(MatterBroad);
            if (wide && noBroad) continue;
            const sh::Color much = sh::lobeAlbedo(bsdf, record, slice);
            if (!(0.2126f * much.x + 0.7152f * much.y + 0.0722f * much.z > 0.004f)) continue;
            int made = 0;
            for (int k = 0; k < over; ++k) {
                Way& w = ways[made];
                const bool phased = op.lightWide > 0 && wide;
                const float at = phased ? k * 16.0f + phase : float(k);
                const float r1 = (at + 0.5f) / (phased ? 16.0f * over : float(over)), r2 = std::fmod(0.5f + 0.6180339887f * at, 1.0f);
                sh::lobeSample(bsdf, record, slice, r1, r2, w.wi, w.pdf);
                if (!(w.pdf > 0) || !std::isfinite(w.pdf)) continue;
                w.f = sh::lobeEval(bsdf, record, slice, w.wi, w.pdf);
                if (!(w.pdf > 0) || !sh::finite3(w.f)) continue;
                ++made;
            }
            for (std::uint32_t i = 0; i < count; ++i) {
                const xl::Light& L = backend.light(i);
                if (L.type == xl::Env || !backend.inSet(set, i)) continue;
                double sum[3] = {0, 0, 0}, best = 0;
                surface::V3 toward{0, 0, 0};
                float distance = 0;
                auto take = [&](const surface::V3& wi, const xl::Hit& lh, const surface::V3& li, const sh::Color& f, double weight) {
                    const double c[3] = {li.x * f.x * weight, li.y * f.y * weight, li.z * f.z * weight};
                    if (!std::isfinite(c[0] + c[1] + c[2])) return;
                    for (int ch = 0; ch < 3; ++ch) sum[ch] += c[ch];
                    if (lum3d(c) > best) best = lum3d(c), toward = wi, distance = lh.distance;
                };
                {
                    const float r[3] = {0.5f, 0.5f, 0.5f};
                    surface::V3 wi;
                    xl::Hit lh;
                    if (xl::sample(L, st.P, &st.N, r, wi, lh)) {
                        float pdfL = 0, pdf = 0;
                        const surface::V3 li = xl::eval(L, st.P, wi, lh, pdfL);
                        const sh::Color f = sh::lobeEval(bsdf, record, slice, wi, pdf);
                        if (pdfL > 0 && sh::finite3(f)) take(wi, lh, li, f, 1.0 / (double(pdfL) + over * double(std::max(0.0f, pdf))));
                    }
                }
                for (int k = 0; k < made; ++k) {
                    xl::Hit lh{};
                    if (!xl::intersect(L, st.P, &st.N, ways[k].wi, 3.4e38f, lh)) continue;
                    float pdfL = 0;
                    const surface::V3 li = xl::eval(L, st.P, ways[k].wi, lh, pdfL);
                    take(ways[k].wi, lh, li, ways[k].f, 1.0 / (std::max(0.0, double(pdfL)) + over * double(ways[k].pdf)));
                }
                if (!(best > 1e-4)) continue;
                float near = std::max(0.0f, L.minShadowDistance), far = std::isfinite(distance) ? xl::HitEpsilonEnd * distance : INFINITY;
                far = std::max(far - (L.clearRadiusFalloff > 0.0f ? 0.0f : L.clearRadius), near);
                static thread_local unsigned rays = 0;
                if ((++rays & 63u) == 0) glintsRays.fetch_add(64, std::memory_order_relaxed);
                if (!backend.visible(hit.origin, toward, near, far)) continue;
                for (int ch = 0; ch < 3; ++ch) (wide ? broad : out)[ch] += sum[ch];
                any = true;
            }
        }
        return any;
    }
public:
    // What a hit shows beside its diffuse light (Options::light): its glow, its reflections and what lies behind it, as this
    // view has them.
    struct Rest {
        double glow[3] = {0, 0, 0}, shown[3] = {0, 0, 0};
        // Its broad reflections apart: the light they gather, how much of it they give back, how rough they are (0: none).
        double wide[3] = {0, 0, 0}, tint[3] = {0, 0, 0}, rough = 0;
    };
    void restOf(const async::CpuScene& scene, const async::CpuBackend& backend, const ObjectStore& store, const surface::Ray& ray, const resume::Hit& hit,
                const D3& nn, double foot, const Matter& m, const xpu2::interactive::shade::State& st, unsigned phase, int more, const float* soft, Rest& r) const {
        // rdl2's visibility: what mirror reflections and mirror transmissions meet.
        constexpr unsigned Mirrored = 64u, Through = 128u;
        r = Rest{};
        double got[3], much[3] = {lum3d(m.mirror[0].k), lum3d(m.mirror[1].k), lum3d(m.through)};
        const double all = much[0] + much[1] + much[2];
        for (int ch = 0; ch < 3; ++ch) r.glow[ch] = m.emission[ch];
        static thread_local unsigned turn = 0;
        const bool timed = (++turn & 15u) == 0;
        auto clock = timed ? std::chrono::steady_clock::now() : std::chrono::steady_clock::time_point{};
        auto lap = [&](std::atomic<long long>& into) {
            if (!timed) return;
            const auto t = std::chrono::steady_clock::now();
            into.fetch_add(16 * std::chrono::duration_cast<std::chrono::nanoseconds>(t - clock).count(), std::memory_order_relaxed), clock = t;
        };
        // The lights first, from the lobes the material was just read from (the reflections shade other surfaces).
        // soft: the broad ones' light known already (softAt).
        const bool broad = (much[0] > 0.004 && m.mirror[0].rough > op.lightGlint) || (much[1] > 0.004 && !soft);
        if (much[1] > 0.004) {
            r.rough = std::max(0.01, double(m.mirror[1].rough));
            for (int ch = 0; ch < 3; ++ch) r.tint[ch] = std::max(double(m.mirror[1].k[ch]), 0.02 * much[1]), r.wide[ch] = soft ? soft[ch] : 0.0;
        }
        double wide[3];
        if (broad && op.lightGlints && m.shaded && glints(scene, backend, st, hit, phase, more, soft != nullptr, got, wide))
            for (int ch = 0; ch < 3; ++ch) {
                r.shown[ch] += got[ch];
                if (r.rough > 0 && !soft) r.wide[ch] += wide[ch] / r.tint[ch];
            }
        lap(glintsNs);
        for (int q = 0; q < 2; ++q) {
            const Matter::Mirror& k = m.mirror[q];
            if (!(much[q] > 0.004)) continue;
            if (q == 1) {
                if (soft) continue;
                if (op.lightSpread > 0) spread(scene, backend, store, hit, m.back, nn, k.rough, Mirrored, foot, phase, more, got);
                else meets(scene, backend, store, hit.origin, m.back, Mirrored, foot, std::max(0.01, coneOf(k.rough)), op.lightBounces, op.lightPanes, got);
                for (int ch = 0; ch < 3; ++ch) r.wide[ch] += got[ch];
                continue;
            }
            meets(scene, backend, store, hit.origin, m.back, Mirrored, foot, std::max(0.01, coneOf(k.rough)), op.lightBounces, op.lightPanes, got);
            for (int ch = 0; ch < 3; ++ch) r.shown[ch] += k.k[ch] * got[ch];
        }
        if (op.lightPanes > 0 && much[2] > 0.004 && (m.on.x != 0 || m.on.y != 0 || m.on.z != 0)) {
            meets(scene, backend, store, hit.below, m.on, Through, foot, std::max(0.005, coneOf(m.throughRough)), op.lightBounces, op.lightPanes - 1, got);
            for (int ch = 0; ch < 3; ++ch) r.shown[ch] += m.through[ch] * got[ch];
        }
        lap(meetsNs);
    }

private:
    // A hit's node (Options::light): o.rgb is the store's light there where found.
    void lightNode(const async::CpuScene& scene, const async::CpuBackend& backend, const ObjectStore& store, const surface::Ray& ray,
                   const resume::Hit& hit, const D3& nn, double foot, bool found, Node& o) const {
        const D3 way{ray.direction.x, ray.direction.y, ray.direction.z};
        {
            const double along = way.x * nn.x + way.y * nn.y + way.z * nn.z;
            o.back[0] = float(way.x - 2 * along * nn.x), o.back[1] = float(way.y - 2 * along * nn.y), o.back[2] = float(way.z - 2 * along * nn.z);
        }
        Matter m;
        xpu2::interactive::shade::State st;
        {
            static thread_local unsigned turn = 0;
            const bool timed = (++turn & 15u) == 0;
            const auto began = timed ? std::chrono::steady_clock::now() : std::chrono::steady_clock::time_point{};
            // (Not looked up where lamps are to be seen in its reflections: those are made from its lobes, glints.)
            if (!(op.lightAngles && angles.matter(backend, ray, hit, m, &st)) ||
                (op.lightGlints && lamps_ && ((lum3d(m.mirror[0].k) > 0.004 && m.mirror[0].rough > op.lightGlint) || lum3d(m.mirror[1].k) > 0.004)))
                matterOf(backend, ray, hit, m, &st);
            if (timed)
                matterNs.fetch_add(16 * std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now() - began).count(), std::memory_order_relaxed);
        }
        o.light = true, o.seen = found;
        // Nothing in the store: what light it would get (guessAt); its object's mean by the way it faces where that is off.
        o.guessed = strandsOf(*scene.plan, hit.geom);
        const bool guessed = !o.guessed && !found && m.diffused && op.lightGuess > 0 && op.lightFirst && guessAt(scene, backend, store, hit, ray.direction, foot, foot, o.fit);
        if (!guessed && !store.facingLight(o.obj, nn, o.fit))
            for (int ch = 0; ch < 3; ++ch) o.fit[ch] = found ? o.rgb[ch] : 0.5f;
        for (int ch = 0; ch < 3; ++ch) o.lit[ch] = found ? o.rgb[ch] : o.fit[ch];
        Rest r;
        float soft[3];
        const bool beside = softFrom_ && lum3d(m.mirror[1].k) > 0.004 && softAt(*softFrom_, o, std::max(0.01f, float(m.mirror[1].rough)), soft);
        const int more = op.lightWide > 0 && !softFrom_ ? 1 << std::clamp(int(o.fold) - strideFold_, 0, 2) : 1;
        restOf(scene, backend, store, ray, hit, nn, foot, m, st, o.phase, more, beside ? soft : nullptr, r);
        float e[3], conf = 0;
        const double strength = std::clamp(op.lightStrength, 0.0, 1.0);
        double rest[3], got[3];
        for (int ch = 0; ch < 3; ++ch) rest[ch] = r.glow[ch] + strength * r.shown[ch];
        if (!m.diffused) {
            // No diffuse colour of its own (a mirror, glass, black paint): nothing the store does not know of it.
            if (m.under && store.has(o.obj | ObjectStore::SeenAs) &&
                (store.lookup(hit.point, nn, way, foot, e, conf, nullptr, op.lookupUp, o.obj | ObjectStore::SeenAs) || store.facingLight(o.obj | ObjectStore::SeenAs, nn, e)))
                for (int ch = 0; ch < 3; ++ch) rest[ch] += e[ch];
            o.seen = true, o.conf = 1.0f;
        }
        const double here = m.presence;
        if (here < 0.999) {
            // Partly there: what lies straight behind it shows through.
            meets(scene, backend, store, hit.below, ray.direction, ray.mask, foot, 0.002, op.lightBounces, op.lightPanes, got);
            for (int ch = 0; ch < 3; ++ch) rest[ch] = here * rest[ch] + (1.0 - here) * got[ch];
        }
        for (int ch = 0; ch < 3; ++ch) {
            o.mul[ch] = float(m.diffused ? here * m.diffuse[ch] : 0.0), o.add[ch] = float(std::isfinite(rest[ch]) ? std::max(0.0, rest[ch]) : 0.0);
            o.a[ch] = float(m.diffuse[ch]);
            o.wide[ch] = o.soft[ch] = float(std::isfinite(r.wide[ch]) ? std::max(0.0, r.wide[ch]) : 0.0), o.tint[ch] = float(strength * here * r.tint[ch]);
        }
        o.rough = float(r.rough);
        lightColour(o);
        for (int ch = 0; ch < 3; ++ch) o.raw[ch] = o.rgb[ch];
        o.known = o.seen, o.weight = 1.0f;
        if (!o.seen) o.conf = 0.0f;
    }
    // A cell's reflectance for a channel: its specular light over the brightness of the light it reflected, not over that
    // channel's own (where one channel of the reflected light was all but none, its ratio went far past the others: purple,
    // green and blue specks in a machine's reflections, 2026-12-16). The specular light gives the tint, so a coloured
    // metal keeps its colour. Held to most; none where nothing was reflected.
    static double reflectance(const ObjectStore::Parts& parts, int ch, double most) {
        const double lum = 0.2126 * parts.reflected[0] + 0.7152 * parts.reflected[1] + 0.0722 * parts.reflected[2];
        if (!(lum > 1e-4)) return 0.0;
        return std::min(most, std::max(0.0, double(parts.specular[ch]) / lum));
    }
    float draftLight_[3] = {1, 1, 1};
    bool draftLightSet_ = false;
    std::unordered_map<std::uint32_t, std::array<float, 3>> objLight_;
    const float* fillLight(std::uint32_t obj) const {
        const auto it = objLight_.find(obj);
        return it != objLight_.end() ? it->second.data() : draftLight_;
    }
    void lightFills(Grid& g) {
        struct Sum { double l[3] = {0, 0, 0}; size_t n = 0; };
        std::unordered_map<std::uint32_t, Sum> sums;
        std::vector<float> all[3];
        for (const Node& o : g.nodes) {
            if (o.kind != 1 || !o.known || o.fill) continue;
            const double lum = 0.2126 * o.a[0] + 0.7152 * o.a[1] + 0.0722 * o.a[2];
            if (lum < 0.05) continue;
            Sum& s = sums[o.obj];
            for (int ch = 0; ch < 3; ++ch) {
                const float light = o.rgb[ch] / std::max(0.02f, o.a[ch]);
                s.l[ch] += light;
                all[ch].push_back(light);
            }
            ++s.n;
        }
        if (all[0].size() >= 64) {
            for (int ch = 0; ch < 3; ++ch) {
                auto mid = all[ch].begin() + all[ch].size() / 2;
                std::nth_element(all[ch].begin(), mid, all[ch].end());
                const float now = std::clamp(*mid, 0.05f, 50.0f);
                draftLight_[ch] = draftLightSet_ ? 0.5f * (draftLight_[ch] + now) : now;
            }
            draftLightSet_ = true;
        }
        for (const auto& [obj, s] : sums) {
            if (s.n < 8) continue;
            auto found = objLight_.find(obj);
            std::array<float, 3> now;
            for (int ch = 0; ch < 3; ++ch) now[ch] = float(std::clamp(s.l[ch] / double(s.n), 0.05, 50.0));
            if (found == objLight_.end()) objLight_.emplace(obj, now);
            else for (int ch = 0; ch < 3; ++ch) found->second[ch] = 0.5f * (found->second[ch] + now[ch]);
        }
        if (!draftLightSet_) return;
        // Those made before the view's light was known (the first view's): lit now.
        for (Node& o : g.nodes)
            if (o.fill && !o.fillLit) {
                const float* lightHere = fillLight(o.obj);
                for (int ch = 0; ch < 3; ++ch) o.rgb[ch] *= lightHere[ch];
                o.fillLit = true;
            }
    }
    // Rhea Draft's lines for this view (op.draft): on the card where it takes them, else the CPU's rays, the same test.
    size_t lineW_ = 0, lineH_ = 0;
    void findLines(const View& nv, const async::CpuScene& scene, unsigned w, unsigned h, unsigned threads) {
        namespace R = xpu2::interactive::rheastore;
        const auto began = std::chrono::steady_clock::now();
        R::LineSettings ls;
        ls.width = int(w), ls.height = int(h), ls.samples = std::clamp(op.lineSamples, 1, 4);
        ls.apart = float(op.lineApart > 0 ? op.lineApart : std::max(1.0, double(w) / 1100.0));
        ls.crease = float(op.lineCrease), ls.plane = float(op.linePlane);
        lines.assign(size_t(w) * h, 0.0f), lineW_ = w, lineH_ = h;
        // (Through a dwVintageCamera's lens on the processor: the card's lines are its own program's, which knows no lens.)
        linesOnCard = cardLines && !nv.lensView() && cardLines(nv.chief(), ls, lines.data());
        if (!linesOnCard)
            parallel(threads, h, [&](size_t y) {
                async::CpuBackend backend{scene};
                const int S = ls.samples;
                for (unsigned x = 0; x < w; ++x) {
                    float cover = 0;
                    for (int sy = 0; sy < S; ++sy)
                        for (int sx = 0; sx < S; ++sx) {
                            const double px = x + (sx + 0.5) / S, py = y + (sy + 0.5) / S;
                            const double at[3][2] = {{px, py}, {px + ls.apart, py}, {px, py + ls.apart}};
                            unsigned g[3];
                            float n3[3][3], p3[3][3], t[3];
                            bool made[3];
                            for (int k = 0; k < 3; ++k) {
                                surface::Ray r;
                                made[k] = nv.ray(at[k][0], at[k][1], r);
                                g[k] = ~0u, t[k] = 0;
                                if (!made[k]) continue;
                                r.mask = 1u;
                                const resume::Hit hh = backend.trace(r);
                                g[k] = hh.geom, t[k] = hh.t;
                                n3[k][0] = hh.normal.x, n3[k][1] = hh.normal.y, n3[k][2] = hh.normal.z;
                                p3[k][0] = hh.point.x, p3[k][1] = hh.point.y, p3[k][2] = hh.point.z;
                            }
                            if (!made[0]) continue;
                            const bool edge = (made[1] && R::draftEdge(g[0], n3[0], p3[0], t[0], g[1], n3[1], p3[1], t[1], ls.crease, ls.plane)) ||
                                              (made[2] && R::draftEdge(g[0], n3[0], p3[0], t[0], g[2], n3[2], p3[2], t[2], ls.crease, ls.plane));
                            cover += edge ? 1.0f : 0.0f;
                        }
                    lines[size_t(y) * w + x] = cover / float(S * S);
                }
            });
        lineSeconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
    }
    std::vector<xpu2::interactive::rheastore::SmoothNode> smoothNodes_;
    std::vector<float> smoothLight_, smoothOut_;
    // Nodes at multiples of the step, the last row and column at the picture's edge (the vectors kept, cleared).
    static void layGrid(Grid& g, unsigned step, unsigned w, unsigned h, unsigned threads) {
        g.step = step, g.gw = (w - 1) / step + 2, g.gh = (h - 1) / step + 2;
        g.nodes.resize(size_t(g.gw) * g.gh);
        parallel(threads, g.gh, [&](size_t j) { std::fill_n(&g.nodes[j * g.gw], g.gw, Node{}); });
    }
    // The colours of the nodes the store did not answer for with confidence, interpolated from those it did (pullPush, each
    // node by its weight: whole where trusted, a little where the store's answer came from coarse cells, none where it had
    // nothing): a surface's from the surfaces', the environment's from the environment's, so that neither bleeds into the
    // other at a silhouette. The colour interpolation first, the coarse cells only where no trusted node is near (the user,
    // 2026-11-22: "in coarse areas where the shading is unpredictable, that should just be handed over to an auto-color
    // interpolation"; "it should be first a color interpolation then generate the coarse-smooth area").
    // The surfaces' by depth (pullPushDepth, depth > 0: its tolerance), the environment's plainly.
    static void fillNodes(Grid& g, double depth, bool byObject = false) {
        for (std::uint8_t kind = 1; kind <= 2; ++kind) {
            std::vector<float> c(size_t(g.gw) * g.gh * 4, 0.0f);
            std::vector<float> z;
            std::vector<std::uint32_t> ids;
            const bool byDepth = kind == 1 && depth > 0;
            if (byDepth) z.assign(size_t(g.gw) * g.gh, 0.0f);
            if (byDepth && byObject) {
                ids.assign(size_t(g.gw) * g.gh, 0u);
                for (size_t k = 0; k < g.nodes.size(); ++k)
                    if (g.nodes[k].kind == 1) ids[k] = g.nodes[k].obj;
            }
            bool any = false, needed = false;
            for (size_t k = 0; k < g.nodes.size(); ++k) {
                const Node& o = g.nodes[k];
                if (o.kind != kind) continue;
                if (byDepth && o.w > 0) z[k] = float(o.w);
                if (o.weight > 0) {
                    c[k * 4] = o.rgb[0], c[k * 4 + 1] = o.rgb[1], c[k * 4 + 2] = o.rgb[2], c[k * 4 + 3] = std::min(1.0f, o.weight);
                    any = true;
                }
                if (o.weight < 1) needed = true;
            }
            if (!any || !needed) continue;
            if (byDepth) pullPushDepth(c, z, g.gw, g.gh, depth, ids.empty() ? nullptr : &ids);
            else pullPush(c, g.gw, g.gh);
            for (size_t k = 0; k < g.nodes.size(); ++k) {
                Node& o = g.nodes[k];
                if (o.kind == kind && o.weight < 1 && c[k * 4 + 3] > 0) o.rgb[0] = c[k * 4], o.rgb[1] = c[k * 4 + 1], o.rgb[2] = c[k * 4 + 2];
            }
        }
    }
    // A pixel's cell's four corners in a grid.
    static std::array<const Node*, 4> corners(const Grid& g, unsigned x, unsigned y) {
        const unsigned i = x / g.step, j = y / g.step;
        return {&g.nodes[size_t(j) * g.gw + i], &g.nodes[size_t(j) * g.gw + i + 1], &g.nodes[size_t(j + 1) * g.gw + i],
                &g.nodes[size_t(j + 1) * g.gw + i + 1]};
    }
};

}  // namespace rhea

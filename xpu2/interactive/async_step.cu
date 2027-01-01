// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// A view drawn by Rhea on the graphics card, from its points' light on (step_abi.h; rhea/DESIGN.md 71): plain CUDA kernels between the
// light's own launches, each what rhea/object_warp.h does on the processor, by the names given beside them. No shader: nothing here is
// compiled by OptiX.
#include "step_abi.h"
using namespace xpu2::interactive;
using rhealight::Ask;
using rhealight::Lit;
using rhealight::Met;
using rhealight::Soft;
using step::Args;
using step::Four;
using step::Node;

#define STEP_IN static __device__ __forceinline__

struct F3 {
    float x, y, z;
};
STEP_IN unsigned self() { return blockIdx.x * blockDim.x + threadIdx.x; }
STEP_IN float along(F3 a, F3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
STEP_IN F3 three(const float* p) { return {p[0], p[1], p[2]}; }
STEP_IN float held(float v, float a, float b) { return v < a ? a : v > b ? b : v; }
STEP_IN float least(float a, float b) { return a < b ? a : b; }
STEP_IN float most(float a, float b) { return a > b ? a : b; }
STEP_IN unsigned bitsOf(float v) { return __float_as_uint(v); }
STEP_IN float asFloat(unsigned v) { return __uint_as_float(v); }
STEP_IN float root(float v) { return sqrtf(held(v, 0.0f, 1.0f)); }

// A way and a place as the view's camera has them (rhealight::wayOf, cameraOf).
STEP_IN F3 wayOf(const Args& a, F3 d) {
    return {d.x * a.axes[0][0] + d.y * a.axes[1][0] + d.z * a.axes[2][0], d.x * a.axes[0][1] + d.y * a.axes[1][1] + d.z * a.axes[2][1],
            d.x * a.axes[0][2] + d.y * a.axes[1][2] + d.z * a.axes[2][2]};
}
STEP_IN F3 cameraOf(const Args& a, F3 p) { return wayOf(a, {(p.x - a.at[0]) - a.past[0], (p.y - a.at[1]) - a.past[1], (p.z - a.at[2]) - a.past[2]}); }
STEP_IN float liftedOf(const Args& a, float depth) { return a.flat > 0 ? 1.0f - depth / a.flat : 1.0f / depth; }
STEP_IN float depthOf(const Args& a, float w) { return a.flat > 0 ? (1.0f - w) * a.flat : 1.0f / w; }
// A surface's normal, one long, turned to face the camera (rhea::View::toward).
STEP_IN F3 toward(const Args& a, F3 n, F3 c) {
    const float l = sqrtf(along(n, n));
    if (!(l > 0)) return {0, 0, 0};
    const F3 u{n.x / l, n.y / l, n.z / l}, v = a.ortho ? F3{0, 0, -1} : F3{c.x - a.focal[0], c.y - a.focal[1], c.z - a.focal[2]};
    return along(wayOf(a, u), v) > 0 ? F3{-u.x, -u.y, -u.z} : u;
}
// Which of sixteen phases a raster place's rays over a lobe take (ObjectWarp::phaseOf).
STEP_IN unsigned phaseOf(unsigned a, unsigned b) {
    static const unsigned char Order[16] = {0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5};
    for (int k = 0; k < 4 && !((a | b) & 1u); ++k) a >>= 1, b >>= 1;
    return Order[(b & 3u) * 4 + (a & 3u)];
}
// Where a node's point lies in the call: in blocks of 8 by 4 (ObjectWarp::askPlace).
STEP_IN unsigned placeOf(const Args& a, unsigned k) {
    const unsigned r = k / a.gw, c = k % a.gw, top = r & ~3u, left = c & ~7u;
    const unsigned tall = a.gh - top < 4 ? a.gh - top : 4, wide = a.gw - left < 8 ? a.gw - left : 8;
    return top * a.gw + tall * left + (r - top) * wide + (c - left);
}
STEP_IN unsigned xOf(const Args& a, unsigned k) { const unsigned x = k % a.gw * a.step; return x < a.w - 1 ? x : a.w - 1; }
STEP_IN unsigned yOf(const Args& a, unsigned k) { const unsigned y = k / a.gw * a.step; return y < a.h - 1 ? y : a.h - 1; }

// --- Answers that stand (ObjectWarp::lightKept) -------------------------------------------------------------------------------
// One in how many of its like is asked for again at each step, by turns (ObjectWarp::shadedAgain).
STEP_IN unsigned againOf(const Lit& l) {
    if (l.geom == step::NoRay || l.geom == ~0u) return 0;
    const auto lum = [](float x, float y, float z) { return 0.2126f * x + 0.7152f * y + 0.0722f * z; };
    const float shown = lum(l.add[0], l.add[1], l.add[2]);
    const float all = shown + lum(l.mul[0] * l.lit[0], l.mul[1] * l.lit[1], l.mul[2] * l.lit[2]) + lum(l.wide[0] * l.tint[0], l.wide[1] * l.tint[1], l.wide[2] * l.tint[2]);
    return shown > 0.25f * all ? 1 : l.flags & rhealight::Seen ? 0 : 4;
}
// Whether a place shows what it did: the same object, as deep, facing the same way (ObjectWarp::showsSame).
STEP_IN bool same(const Met& m, unsigned obj, F3 n, float w) {
    if (m.obj != obj) return false;
    return !obj || (fabsf(w - m.w) <= 4e-5f * fabsf(w) && n.x * m.n[0] + n.y * m.n[1] + n.z * m.n[2] > 0.9995f);
}
STEP_IN bool turns(const Args& a, unsigned again, unsigned x, unsigned y) { return again && (x + 2 * y + a.turn) % again == 0; }
// The grid's points that are to be shaded, and where their answers go; and there, a new estimate half the way into the old.
extern "C" __global__ void stepStood(Args a) {
    const unsigned k = self();
    if (k >= a.gw * a.gh) return;
    const unsigned q = placeOf(a, k);
    const Lit& l = a.gridLit[q];
    bool stands = false, settles = false;
    if (l.geom != step::NoRay && a.met[q].obj != step::NoRay) {
        const F3 c = cameraOf(a, three(l.point));
        stands = l.geom == ~0u ? a.met[q].obj == 0 : same(a.met[q], l.geom + 1, toward(a, three(l.normal), c), liftedOf(a, -c.z));
        if (stands && turns(a, againOf(l), k % a.gw, k / a.gw)) stands = false, settles = true;
    }
    if (stands) return;
    const unsigned at = atomicAdd(&a.counts->asked, 1u);
    a.asks[at] = a.allAsks[q], a.list[at] = q;
    if (settles) a.asks[at].how |= step::Settles;
}
extern "C" __global__ void stepTaken(Args a) {
    const unsigned at = self();
    if (at >= a.count) return;
    Lit now = a.lit[at];
    Lit& own = a.gridLit[a.list[at]];
    if ((a.asks[at].how & step::Settles) && !((own.flags | now.flags) & rhealight::Seen))
        for (int c = 0; c < 3; ++c) now.lit[c] = 0.5f * (own.lit[c] + now.lit[c]), now.fit[c] = 0.5f * (own.fit[c] + now.fit[c]);
    own = now;
}
// The details' likewise: a pixel that stands is left as it is.
extern "C" __global__ void stepStand(Args a) {
    const unsigned k = self();
    if (k >= a.count) return;
    Ask q = a.allAsks[k];
    const unsigned x = unsigned(q.x), y = unsigned(q.y), p = y * a.w + x, was = a.kept[p];
    if ((was & step::KeptIs) && (was & step::KeptHow) == (q.how & step::KeptHow) && a.met[k].obj != step::NoRay && same(a.met[k], a.shows[p], three(&a.facing[p].x), a.facing[p].w)) {
        if (!turns(a, (was >> step::KeptAgain) & 15u, x, y)) {
            if (a.shows[p] && !(was & step::KeptSeen)) atomicAdd(&a.counts->unknown, 1u);
            return;
        }
        q.how |= step::Settles;
    }
    a.asks[atomicAdd(&a.counts->askedMore, 1u)] = q;
}

// --- The grid ------------------------------------------------------------------------------------------------------------
// Its points, asked for once a size of picture.
extern "C" __global__ void stepAsks(Args a) {
    const unsigned k = self();
    if (k >= a.gw * a.gh) return;
    const unsigned x = xOf(a, k), y = yOf(a, k);
    Ask& to = a.asks[placeOf(a, k)];
    to.x = float(x) + 0.5f, to.y = float(y) + 0.5f, to.how = (phaseOf(x, y) & rhealight::PhaseBits) | 1u << rhealight::MoreShift;
}

// Its nodes, from their points shaded (takeLit, WideLight::set).
extern "C" __global__ void stepNodes(Args a) {
    const unsigned k = self();
    if (k >= a.gw * a.gh) return;
    const Lit l = a.gridLit[placeOf(a, k)];
    Node o;
    Four way, rough, light;
    if (l.geom == step::NoRay) {
        o.kind = 3;
        atomicAdd(&a.counts->noRay, 1u);
    } else if (l.geom == ~0u) {
        o.kind = 2, o.conf = 1;
    } else {
        if (l.flags & rhealight::Undone) atomicAdd(&a.counts->undone, 1u);
        const F3 c = cameraOf(a, three(l.point)), n = toward(a, three(l.normal), c);
        o.kind = 1, o.obj = l.geom + 1, o.depth = -c.z, o.w = liftedOf(a, -c.z), o.n[0] = n.x, o.n[1] = n.y, o.n[2] = n.z;
        o.seen = (l.flags & rhealight::Seen) != 0, o.guessed = (l.flags & rhealight::Guessed) != 0, o.sure = o.seen && !(l.flags & rhealight::Kept);
        o.conf = o.seen ? l.conf : 0.0f;
        atomicAdd(&a.counts->surfaces, 1u);
        if (!o.seen) atomicAdd(&a.counts->unseen, 1u), atomicAdd(&a.counts->unknown, 1u);
        if (l.rough > 0 && a.soft) {
            const F3 b{l.backX, l.backY, l.backZ};
            const float far = sqrtf(along(b, b)), width = held(l.rough * l.rough, 0.01f, 0.6f);
            way = far > 0 ? Four{b.x / far, b.y / far, b.z / far, 1.0f} : Four{};
            rough = Four{l.rough, o.w, -0.5f / (width * width), asFloat(o.obj)}, light = Four{l.wide[0], l.wide[1], l.wide[2], 0};
        }
    }
    o.rank = (unsigned short)(o.kind == 1 && o.obj < a.rankCount ? a.ranks[o.obj] : a.rankLast);
    a.nodes[k] = o, a.kinds[k] = o.kind;
    a.fadeAt[0][k] = o.seen ? 1.0f : 0.0f;
    if (a.soft) a.ways[k] = way, a.roughs[k] = rough, a.broad[0][k] = light;
}

// The light in their broad reflections smoothed over their surfaces, a pass (rhea/wide_light.h).
extern "C" __global__ void stepBroad(Args a) {
    static const float H[5] = {0.0625f, 0.25f, 0.375f, 0.25f, 0.0625f};
    const unsigned k = self();
    if (k >= a.gw * a.gh) return;
    const Four *from = a.broad[a.pass & 1u], had = from[k], r = a.roughs[k];
    Four* to = a.broad[(a.pass & 1u) ^ 1u];
    const unsigned obj = bitsOf(r.w);
    if (!obj) {
        to[k] = had;
        return;
    }
    const Four way = a.ways[k];
    const int i = int(k % a.gw), j = int(k / a.gw), reach = 1 << a.pass;
    float sum[3] = {0, 0, 0}, all = 0;
    for (int dy = -2; dy <= 2; ++dy) {
        const int jj = j + dy * reach;
        if (jj < 0 || jj >= int(a.gh)) continue;
        for (int dx = -2; dx <= 2; ++dx) {
            const int ii = i + dx * reach;
            if (ii < 0 || ii >= int(a.gw)) continue;
            const unsigned q = unsigned(jj) * a.gw + unsigned(ii);
            const Four s = a.roughs[q];
            if (bitsOf(s.w) != obj || fabsf(s.x - r.x) > 0.12f || fabsf(s.y - r.y) > 0.15f * r.y) continue;
            const Four v = a.ways[q], g = from[q];
            const float weight = H[dx + 2] * H[dy + 2] * expf(r.z * (v.w * way.w - (v.x * way.x + v.y * way.y + v.z * way.z)));
            sum[0] += weight * g.x, sum[1] += weight * g.y, sum[2] += weight * g.z, all += weight;
        }
    }
    to[k] = all > 0 ? Four{sum[0] / all, sum[1] / all, sum[2] / all, 0} : had;
}

// What the store has seen eased into what it has not: a pass to the side, and one up and down (hybridFadeGrid).
extern "C" __global__ void stepFade(Args a) {
    const unsigned k = self();
    if (k >= a.gw * a.gh) return;
    const float* from = a.fadeAt[a.pass];
    const Node& o = a.nodes[k];
    const unsigned obj = o.kind == 1 ? o.obj : 0u;
    if (!obj) {
        a.fadeAt[a.pass ^ 1u][k] = from[k];
        return;
    }
    const int stride = a.pass ? int(a.gw) : 1, here = int(a.pass ? k / a.gw : k % a.gw), last = int(a.pass ? a.gh : a.gw) - 1;
    const float near = 0.1f * o.w;
    float sum = 0, all = 0;
    for (int d = here < a.reach ? -here : -a.reach; d <= a.reach && here + d <= last; ++d) {
        const unsigned q = unsigned(int(k) + d * stride);
        const Node& c = a.nodes[q];
        if (c.kind != 1 || c.obj != obj || fabsf(c.w - o.w) > near) continue;
        const float weight = a.fade[d < 0 ? -d : d];
        sum += weight * from[q], all += weight;
    }
    a.fadeAt[a.pass ^ 1u][k] = all > 0 ? sum / all : from[k];
}

// How much of its own light each node shows, and those beside what the store has not seen, whose estimated light is asked for (fades,
// guessTogether).
extern "C" __global__ void stepShares(Args a) {
    const unsigned k = self();
    if (k >= a.gw * a.gh) return;
    Node& o = a.nodes[k];
    if (!a.fades) {
        o.share = -1;
        return;
    }
    const float u = held((a.fadeAt[0][k] - 0.5f) / 0.5f, 0.0f, 1.0f), share = o.seen ? u * u * (3.0f - 2.0f * u) : 0.0f;
    o.share = share;
    if (!a.guesses || o.kind != 1 || !o.seen || o.guessed || !(share < 0.999f)) return;
    const float* mul = a.gridLit[placeOf(a, k)].mul;
    if (!(0.2126f * mul[0] + 0.7152f * mul[1] + 0.0722f * mul[2] > 0.002f)) return;
    const unsigned at = atomicAdd(&a.counts->guesses, 1u);
    a.list[at] = k;
    Ask& to = a.asks[at];
    to.x = float(xOf(a, k)) + 0.5f, to.y = float(yOf(a, k)) + 0.5f, to.how = rhealight::GuessOnly;
}
extern "C" __global__ void stepGuessed(Args a) {
    const unsigned at = self();
    if (at >= a.count) return;
    const unsigned k = a.list[at];
    const Lit& l = a.lit[at];
    a.nodes[k].guessed = 1;
    if (l.geom == ~0u || l.geom + 1 != a.nodes[k].obj) return;
    Lit& own = a.gridLit[placeOf(a, k)];
    for (int c = 0; c < 3; ++c) own.fit[c] = l.fit[c];
}

// A point's colour from its parts (lightColour). share: of the store's own light (less than none: all of it).
STEP_IN void coloured(const Lit& l, bool seen, float share, const float* soft, float* rgb) {
    const float k = seen ? share >= 0 ? share : 1.0f : 0.0f;
    for (int c = 0; c < 3; ++c) rgb[c] = l.mul[c] * (l.fit[c] + k * (l.lit[c] - l.fit[c])) + (l.add[c] + l.tint[c] * soft[c]);
}

// Their colours, and what the next launch takes of them for the pixels between (bareOf, softOf). pass: where the smoothed light lies.
extern "C" __global__ void stepColours(Args a) {
    const unsigned k = self();
    if (k >= a.gw * a.gh) return;
    Node& o = a.nodes[k];
    Soft to;
    if (o.kind == 1) {
        const Lit& l = a.gridLit[placeOf(a, k)];
        const bool broad = a.soft && bitsOf(a.roughs[k].w);
        const Four s = broad ? a.broad[a.pass & 1u][k] : Four{l.wide[0], l.wide[1], l.wide[2], 0};
        const float soft[3] = {s.x, s.y, s.z};
        coloured(l, o.seen, o.share, soft, o.rgb);
        for (int c = 0; c < 3; ++c) o.even[c] = root(o.rgb[c] - l.tint[c] * soft[c]);
        if (l.rough > 0) {
            to.w = o.w, to.rough = l.rough, to.obj = o.obj, to.back[0] = l.backX, to.back[1] = l.backY, to.back[2] = l.backZ;
            for (int c = 0; c < 3; ++c) to.soft[c] = soft[c];
        }
    }
    if (a.soft) a.softs[k] = to;
}

// --- Which cells are one smooth surface (bareAlike, smoothBare) -------------------------------------------------------------
STEP_IN bool alike(const Args& a, const Node& p, const Node& q) {
    if (p.obj != q.obj) return false;
    const F3 m = three(p.n), n = three(q.n);
    return along(m, n) >= a.crease || (m.x == 0 && m.y == 0 && m.z == 0) || (n.x == 0 && n.y == 0 && n.z == 0);
}
STEP_IN bool smooth(const Args& a, const Node& p, const Node& q, const Node& r, const Node& s) {
    if ((p.kind != 1 && p.kind != 2) || q.kind != p.kind || r.kind != p.kind || s.kind != p.kind) return false;
    if (p.kind == 2) return true;
    const float lo = least(least(p.w, q.w), least(r.w, s.w)), hi = most(most(p.w, q.w), most(r.w, s.w));
    if (!(lo > 0) || !(hi - lo <= a.jump * hi) || !alike(a, p, q) || !alike(a, p, r) || !alike(a, p, s)) return false;
    if (a.contrast > 0)
        for (int c = 0; c < 3; ++c)
            if (!(most(most(p.even[c], q.even[c]), most(r.even[c], s.even[c])) - least(least(p.even[c], q.even[c]), least(r.even[c], s.even[c])) <= a.contrast)) return false;
    return true;
}
extern "C" __global__ void stepCells(Args a) {
    const unsigned at = self();
    if (at >= a.cw * a.ch) return;
    const unsigned i = at % a.cw, j = at / a.cw;
    a.cells[at] = 0, a.cellRanks[at] = (unsigned short)a.rankLast;
    if (i * a.step >= a.w || j * a.step >= a.h) return;
    const Node* c = a.nodes + j * a.gw + i;
    const Node four[4] = {c[0], c[1], c[a.gw], c[a.gw + 1]};
    unsigned sky = 0;
    for (int q = 0; q < 4; ++q) sky += four[q].kind == 2;
    unsigned to = (sky ? step::CellSky : 0u) | (sky == 4 ? step::CellAllSky : 0u);
    if (!smooth(a, four[0], four[1], four[2], four[3])) {
        unsigned how = 5, rank = ~0u;
        for (int q = 0; q < 4; ++q) {
            const Node& o = four[q];
            if (o.kind == 1 && o.share >= 0 && o.share < 0.999f) how = 3;
            else if (o.kind == 1 && !o.sure && how == 5) how = 1;
            rank = o.rank < rank ? o.rank : rank;
        }
        to |= how, a.cellRanks[at] = (unsigned short)rank;
    }
    a.cells[at] = (unsigned char)to;
}
// Where an outline may be: a cell that is none smooth, and the eight about it (edgesAbout).
extern "C" __global__ void stepNear(Args a) {
    const unsigned at = self();
    if (at >= a.cw * a.ch) return;
    const int i = int(at % a.cw), j = int(at / a.cw);
    unsigned char any = a.step < 3;  // (a pixel looks at those two from it; with cells smaller than that, everywhere)
    for (int dy = -1; dy <= 1 && !any; ++dy)
        for (int dx = -1; dx <= 1; ++dx) {
            const int x = i + dx, y = j + dy;
            if (x >= 0 && y >= 0 && x < int(a.cw) && y < int(a.ch) && (a.cells[y * int(a.cw) + x] & step::CellBits)) any = 1;
        }
    a.nearCells[at] = any;
}

// --- The picture (ringTogether) -------------------------------------------------------------------------------------------
// The details' points: a cell's pixels one after another.
extern "C" __global__ void stepDetails(Args a) {
    const unsigned t = self(), all = a.step * a.step;
    if (t >= a.count * all) return;
    const step::Detail d = a.details[t / all];
    const unsigned x0 = d.cell % a.cw * a.step, y0 = d.cell / a.cw * a.step, dx = t % all % a.step, dy = t % all / a.step;
    const unsigned wide = a.w - x0 < a.step ? a.w - x0 : a.step;
    if (dx >= wide || y0 + dy >= a.h) return;
    const unsigned x = x0 + dx, y = y0 + dy, how = a.cells[d.cell] & step::CellBits;
    Ask& to = a.asks[d.at + dy * wide + dx];
    to.x = float(x) + 0.5f, to.y = float(y) + 0.5f;
    to.how = (phaseOf(x, y) & rhealight::PhaseBits) | 1u << rhealight::MoreShift | (a.soft ? rhealight::UseSoft : 0u) |
             (a.soft && how == 3 ? rhealight::WantGuess : how == 5 ? rhealight::Sure : 0u);
}
STEP_IN void shown(const Args& a, unsigned p, unsigned obj, F3 n, float w) { a.shows[p] = obj, a.facing[p] = Four{n.x, n.y, n.z, obj ? w : -1.0f}; }
// The environment's colour at a pixel, where the processor has worked its cell out; false: it has not.
STEP_IN bool behind(const Args& a, unsigned x, unsigned y, Four& to) {
    const unsigned i = x / a.step, j = y / a.step, block = a.behindAt[j * a.cw + i];
    if (!block) return false;
    const float* rgb = a.behind + (size_t(block - 1) * a.step * a.step + (y - j * a.step) * a.step + (x - i * a.step)) * 3;
    to = Four{rgb[0], rgb[1], rgb[2], 1.0f};
    return true;
}
// The smooth cells' pixels, bilinear between their corners, and the environment's.
extern "C" __global__ void stepSmooth(Args a) {
    const unsigned p = self();
    if (p >= a.w * a.h) return;
    const unsigned x = p % a.w, y = p / a.w, i = x / a.step, j = y / a.step, cell = a.cells[j * a.cw + i];
    if (cell & step::CellBits) return;
    if (a.kept) a.kept[p] = 0;
    if (cell & step::CellAllSky) {
        Four to;
        behind(a, x, y, to);
        a.bare[p] = to;
        shown(a, p, 0u, {0, 0, 0}, -1.0f);
        return;
    }
    const Node* c = a.nodes + j * a.gw + i;
    const Node &e = c[0], &f = c[1], &g = c[a.gw], &o = c[a.gw + 1];
    const unsigned x0 = i * a.step, y0 = j * a.step;
    const float broad = float(x0 + a.step < a.w - 1 ? x0 + a.step : a.w - 1) - float(x0), tall = float(y0 + a.step < a.h - 1 ? y0 + a.step : a.h - 1) - float(y0);
    const float tx = broad > 0 ? held(float(x - x0) / broad, 0.0f, 1.0f) : 0.0f, ty = tall > 0 ? held(float(y - y0) / tall, 0.0f, 1.0f) : 0.0f;
    const auto between = [&](float ee, float ff, float gg, float oo) {
        const float left = ee + ty * (gg - ee), right = ff + ty * (oo - ff);
        return left + tx * (right - left);
    };
    a.bare[p] = Four{between(e.rgb[0], f.rgb[0], g.rgb[0], o.rgb[0]), between(e.rgb[1], f.rgb[1], g.rgb[1], o.rgb[1]),
                        between(e.rgb[2], f.rgb[2], g.rgb[2], o.rgb[2]), between(e.conf, f.conf, g.conf, o.conf)};
    const Node& near = c[(2 * (x - x0) >= a.step ? 1 : 0) + (2 * (y - y0) >= a.step ? a.gw : 0)];
    shown(a, p, near.obj, three(near.n), near.w);
}
// The details' pixels from their points shaded (finishEdge): each one's light eased into the estimate as the node beside it on its object is.
extern "C" __global__ void stepLay(Args a) {
    const unsigned at = self();
    if (at >= a.count) return;
    const Lit l = a.lit[at];
    const unsigned x = unsigned(a.asks[at].x), y = unsigned(a.asks[at].y), p = y * a.w + x, how = a.asks[at].how, was = a.kept ? a.kept[p] : 0u;
    if (a.kept) a.kept[p] = (how & step::KeptHow) | againOf(l) << step::KeptAgain | (l.flags & rhealight::Seen ? step::KeptSeen : 0u) | step::KeptIs;
    if (l.geom == step::NoRay || l.geom == ~0u) {
        if (l.geom == step::NoRay) atomicAdd(&a.counts->noRay, 1u);
        Four to;
        if (!behind(a, x, y, to)) a.list[atomicAdd(&a.counts->skyless, 1u)] = p;
        a.bare[p] = to;
        shown(a, p, 0u, {0, 0, 0}, -1.0f);
        return;
    }
    if (l.flags & rhealight::Undone) atomicAdd(&a.counts->undone, 1u);
    const F3 c = cameraOf(a, three(l.point)), n = toward(a, three(l.normal), c);
    const float w = liftedOf(a, -c.z);
    const unsigned obj = l.geom + 1;
    const bool seen = (l.flags & rhealight::Seen) != 0;
    const Node* four = a.nodes + y / a.step * a.gw + x / a.step;
    float apart = 0, share = -1;
    bool any = false;
    for (int q = 0; q < 4; ++q) {
        const Node& o = four[(q & 1) + (q & 2 ? a.gw : 0)];
        if (o.kind != 1 || o.obj != obj || (any && !(fabsf(o.w - w) < apart))) continue;
        any = true, apart = fabsf(o.w - w), share = o.share;
    }
    Four to;
    float rgb[3];
    coloured(l, seen, share >= 0 ? seen ? share : 0.0f : -1.0f, l.wide, rgb);
    to.x = rgb[0], to.y = rgb[1], to.z = rgb[2], to.w = seen ? l.conf : 0.0f;
    if (!seen) atomicAdd(&a.counts->unknown, 1u);
    if ((how & step::Settles) && !seen && !(was & step::KeptSeen)) {  // (an estimate goes half the way to the new one)
        const Four had = a.bare[p];
        to.x = 0.5f * (had.x + to.x), to.y = 0.5f * (had.y + to.y), to.z = 0.5f * (had.z + to.z);
    }
    a.bare[p] = to;
    shown(a, p, obj, n, w);
}
// The environment's colour at the pixels that see it where no corner of their cell does.
extern "C" __global__ void stepSkies(Args a) {
    const unsigned at = self();
    if (at >= a.count) return;
    a.bare[a.list[at]] = Four{a.skies[3 * at], a.skies[3 * at + 1], a.skies[3 * at + 2], 1.0f};
}
// What lies over a pixel's colour: the lamps the camera sees before its surface (LampsSeen::over), and what a lens lets through there
// (LensFrame::dims).
STEP_IN void over(const Args& a, unsigned x, unsigned y, bool surface, float depth, float* rgb) {
    for (unsigned k = 0; surface && k < a.lampCount; ++k) {
        const step::Lamp o = a.lamps[k];
        if (x < o.x0 || x >= o.x1 || y < o.y0 || y >= o.y1) continue;
        const Four s = o.seen[size_t(y - o.y0) * (o.x1 - o.x0) + (x - o.x0)];
        if (s.w > 0 && s.w < depth) rgb[0] += s.x, rgb[1] += s.y, rgb[2] += s.z;
    }
    if (!a.glass) return;
    const float dx = float(x) + 0.5f - a.axis[0], dy = float(y) + 0.5f - a.axis[1], t2 = a.per[0] * dx * dx + a.per[1] * dx * dy + a.per[2] * dy * dy;
    const float at = held(sqrtf(most(0.0f, t2)) / a.slopeMost, 0.0f, 1.0f) * float(step::GlassSteps);
    const int k = int(at) < step::GlassSteps - 1 ? int(at) : step::GlassSteps - 1;
    for (int c = 0; c < 3; ++c) rgb[c] *= a.through[k][c] + (at - float(k)) * (a.through[k + 1][c] - a.through[k][c]);
}
extern "C" __global__ void stepOver(Args a) {
    const unsigned p = self();
    if (p >= a.w * a.h) return;
    const Four had = a.bare[p];
    float rgb[3] = {had.x, had.y, had.z};
    over(a, p % a.w, p / a.w, a.shows[p] != 0, a.shows[p] ? depthOf(a, a.facing[p].w) : 0.0f, rgb);
    a.picture[p] = Four{rgb[0], rgb[1], rgb[2], had.w};
}

// --- Its outlines (coverEdges) ----------------------------------------------------------------------------------------------
STEP_IN float facing(Four m, Four n) { return m.x * n.x + m.y * n.y + m.z * n.z; }
// The pixels on one: beside another object, more than a step's depth off the line its neighbours' depths make, or across a crease; and
// not where the colours about it are as good as one.
extern "C" __global__ void stepOutlines(Args a) {
    const unsigned p = self();
    if (p >= a.w * a.h) return;
    const unsigned x = p % a.w, y = p / a.w;
    if (!a.nearCells[y / a.step * a.cw + x / a.step]) return;
    const unsigned obj = a.shows[p];
    const Four own = a.facing[p];
    bool edge = false;
    for (int down = 0; down < 2 && !edge; ++down) {
        const bool before = down ? y > 0 : x > 0, after = down ? y + 1 < a.h : x + 1 < a.w;
        const unsigned to = down ? a.w : 1;
        float beside[2] = {0, 0};
        for (int q = 0; q < 2; ++q) {
            if (!(q ? after : before)) continue;
            const unsigned o = q ? p + to : p - to;
            const Four f = a.facing[o];
            beside[q] = f.w;
            if (a.shows[o] != obj || (obj && facing(own, f) < a.edgeCrease)) edge = true;
        }
        if (!edge && obj && before && after && fabsf(beside[0] + beside[1] - 2.0f * own.w) > a.jump * own.w) edge = true;
    }
    if (!edge) return;
    if (a.edgeContrast > 0) {
        float lo[3] = {1e30f, 1e30f, 1e30f}, hi[3] = {-1e30f, -1e30f, -1e30f};
        for (int dy = -1; dy <= 1; ++dy)
            for (int dx = -1; dx <= 1; ++dx) {
                const int xx = int(x) + dx, yy = int(y) + dy;
                if (xx < 0 || yy < 0 || xx >= int(a.w) || yy >= int(a.h)) continue;
                const Four c = a.picture[unsigned(yy) * a.w + unsigned(xx)];
                lo[0] = least(lo[0], c.x), lo[1] = least(lo[1], c.y), lo[2] = least(lo[2], c.z), hi[0] = most(hi[0], c.x), hi[1] = most(hi[1], c.y), hi[2] = most(hi[2], c.z);
            }
        if (!(root(hi[0]) - root(lo[0]) > a.edgeContrast || root(hi[1]) - root(lo[1]) > a.edgeContrast || root(hi[2]) - root(lo[2]) > a.edgeContrast)) return;
    }
    a.edges[atomicAdd(&a.counts->edges, 1u)] = p;
}
extern "C" __global__ void stepOutlineAsks(Args a) {
    const unsigned t = self(), rays = unsigned(a.rays);
    if (t >= a.count * rays) return;
    const unsigned p = a.edges[t / rays], k = t % rays;
    Ask& to = a.asks[t];
    to.x = float(p % a.w) + a.px[k], to.y = float(p / a.w) + a.py[k], to.how = 0;
}
// Each of their rays takes the colour of the pixel about it that shows the same surface: its object, at its depth, facing its way, near.
extern "C" __global__ void stepOutlined(Args a) {
    const unsigned e = self();
    if (e >= a.count) return;
    constexpr float Most = 4.0f;
    const unsigned p = a.edges[e], x = p % a.w, y = p / a.w;
    Four sum;
    for (int k = 0; k < a.rays; ++k) {
        const Met s = a.met[e * unsigned(a.rays) + unsigned(k)];
        const Four n{s.n[0], s.n[1], s.n[2], s.w};
        const float deep = s.obj ? 1.0f / (a.jump * most(1e-12f, s.w)) : 0.0f;
        float cheapest = Most;
        unsigned from = 0;
        for (int c = 0; c < step::BesideAll; ++c) {
            const step::Beside b = a.beside[k * step::BesideAll + c];
            if (cheapest < Most && (c == step::BesideNear || b.far >= cheapest)) break;
            const int xx = int(x) + b.dx, yy = int(y) + b.dy;
            if (xx < 0 || yy < 0 || xx >= int(a.w) || yy >= int(a.h)) continue;
            const unsigned j = unsigned(yy) * a.w + unsigned(xx);
            if (a.shows[j] != s.obj) continue;
            float cost = b.far;
            if (s.obj) {
                const Four o = a.facing[j];
                cost += fabsf(o.w - s.w) * deep + 4.0f * (1.0f - facing(o, n));
            }
            if (cost < cheapest) cheapest = cost, from = j;
        }
        if (cheapest < Most) {
            const Four c = a.picture[from];
            sum.x += c.x, sum.y += c.y, sum.z += c.z;
        } else if (s.obj && s.obj != step::NoRay)
            a.lost[atomicAdd(&a.counts->lost, 1u)] = e * unsigned(a.rays) + unsigned(k);
        else
            a.lostSky[atomicAdd(&a.counts->lostSky, 1u)] = e * unsigned(a.rays) + unsigned(k);
    }
    a.mixed[e] = sum;
}
// The rays no pixel about them has a colour for: shaded as points of their own (asked for, and taken into their pixels), or the
// environment's.
extern "C" __global__ void stepLostAsks(Args a) {
    const unsigned t = self();
    if (t >= a.count) return;
    const unsigned r = a.lost[t], k = r % unsigned(a.rays), p = a.edges[r / unsigned(a.rays)];
    Ask& to = a.asks[t];
    to.x = float(p % a.w) + a.px[k], to.y = float(p / a.w) + a.py[k], to.how = (k & rhealight::PhaseBits) | 1u << rhealight::MoreShift | (a.soft ? rhealight::UseSoft : 0u);
}
STEP_IN void into(Four& to, const float* rgb) { atomicAdd(&to.x, rgb[0]), atomicAdd(&to.y, rgb[1]), atomicAdd(&to.z, rgb[2]); }
extern "C" __global__ void stepLost(Args a) {
    const unsigned t = self();
    if (t >= a.count) return;
    const unsigned e = a.lost[t] / unsigned(a.rays), p = a.edges[e];
    const Lit l = a.lit[t];
    float rgb[3] = {a.picture[p].x, a.picture[p].y, a.picture[p].z};
    if (l.geom != ~0u && l.geom != step::NoRay && !(l.flags & rhealight::Undone)) {
        coloured(l, (l.flags & rhealight::Seen) != 0, -1.0f, l.wide, rgb);
        over(a, p % a.w, p / a.w, true, -cameraOf(a, three(l.point)).z, rgb);
    }
    into(a.mixed[e], rgb);
}
extern "C" __global__ void stepLostSky(Args a) {
    const unsigned t = self();
    if (t >= a.count) return;
    const unsigned e = a.lostSky[t] / unsigned(a.rays), p = a.edges[e];
    float rgb[3] = {a.skies[3 * t], a.skies[3 * t + 1], a.skies[3 * t + 2]};
    over(a, p % a.w, p / a.w, false, 0.0f, rgb);
    into(a.mixed[e], rgb);
}
// Theirs, and those on a surface, as the processor has them: lamps, lens and all.
extern "C" __global__ void stepMixedIn(Args a) {
    const unsigned t = self();
    if (t < a.count) into(a.mixed[a.lost[t] / unsigned(a.rays)], a.skies + 3 * size_t(t));
}
extern "C" __global__ void stepOutlinesIn(Args a) {
    const unsigned e = self();
    if (e >= a.count) return;
    const Four sum = a.mixed[e];
    Four& to = a.picture[a.edges[e]];
    const float rays = float(a.rays);
    to.x = sum.x / rays, to.y = sum.y / rays, to.z = sum.z / rays;
}

// --- What leaves the card ---------------------------------------------------------------------------------------------------
// The picture through the display's table (DisplayTable::row), ready to draw, rows top to bottom.
extern "C" __global__ void stepPaint(Args a) {
    const unsigned p = self();
    if (p >= a.w * a.h) return;
    const Four c = a.picture[p];
    const float v[3] = {c.x, c.y, c.z}, last = float(a.tableSize - 1);
    unsigned at[3];
    float part[3];
    for (int k = 0; k < 3; ++k) {
        const float s = v[k] > 0 ? held(log2f(1.0f + a.tableK * v[k]) * a.tableStep, 0.0f, last) : 0.0f;  // (negatives and what is no number: black)
        at[k] = unsigned(s) < a.tableSize - 2 ? unsigned(s) : a.tableSize - 2, part[k] = s - float(at[k]);
    }
    const unsigned *from = a.table + (at[2] * a.tableSize + at[1]) * a.tableSize + at[0], up = a.tableSize, deep = up * up;
    unsigned to = 255u << 24;
    const unsigned q[8] = {from[0], from[1], from[up], from[up + 1], from[deep], from[deep + 1], from[deep + up], from[deep + up + 1]};
    for (unsigned shift = 0; shift < 24; shift += 8) {
        const auto of = [&](int k) { return float((q[k] >> shift) & 255u); };
        const float c00 = of(0) + (of(1) - of(0)) * part[0], c10 = of(2) + (of(3) - of(2)) * part[0];
        const float c01 = of(4) + (of(5) - of(4)) * part[0], c11 = of(6) + (of(7) - of(6)) * part[0];
        const float c0 = c00 + (c10 - c00) * part[1], c1 = c01 + (c11 - c01) * part[1];
        to |= unsigned(c0 + (c1 - c0) * part[2] + 0.5f) << shift;
    }
    a.drawn[(a.h - 1 - p / a.w) * a.w + p % a.w] = to;
}
// The picture in numbers, for whoever reads it on the processor.
extern "C" __global__ void stepHome(Args a) {
    const unsigned p = self();
    if (p >= a.w * a.h) return;
    const Four c = a.picture[p];
    float* to = a.home + size_t(p) * 5;
    to[0] = c.x, to[1] = c.y, to[2] = c.z, to[3] = c.w, to[4] = a.facing[p].w;
}

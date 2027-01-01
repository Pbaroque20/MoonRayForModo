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

STEP_IN unsigned char touchedOf(const Lit& l) {
    return (unsigned char)((l.flags >> step::TouchedShift & step::TouchedBits) | (l.flags & rhealight::Near ? step::TouchedNear : 0u) | (l.flags & rhealight::Moving ? step::TouchedMoving : 0u));
}
// A point's colour with the light it had before something moved, where that came with it (rhealight::Stood): of one the store knows in the estimate's place,
// of one that is estimated in the store's.
STEP_IN void stoodColour(const Lit& l, const float* soft, float* rgb) {
    const float* light = l.flags & rhealight::Seen ? l.fit : l.lit;
    for (int c = 0; c < 3; ++c) rgb[c] = l.mul[c] * light[c] + (l.add[c] + l.tint[c] * soft[c]);
}
STEP_IN unsigned char leftOf(const Lit& l) {
    float now = 0, was = 0;
    const float much[3] = {0.2126f, 0.7152f, 0.0722f}, *is = l.flags & rhealight::Seen ? l.lit : l.fit, *stood = l.flags & rhealight::Seen ? l.fit : l.lit;
    for (int c = 0; c < 3; ++c) {
        const float rest = l.add[c] + l.tint[c] * l.wide[c];
        now += much[c] * (l.mul[c] * is[c] + rest), was += much[c] * (l.mul[c] * stood[c] + rest);
    }
    return (unsigned char)held(128.5f + 24.0f * log2f(most(now, 1e-6f) / most(was, 1e-6f)), 1.0f, 255.0f);
}

// And what is asked of them besides in a view from where the camera stays while things are pulled (Args::trails).
extern "C" __global__ void stepStays(Args a) {
    const unsigned q = self();
    if (q >= a.gw * a.gh) return;
    const bool own = !(a.gridLit[q].flags & (rhealight::Touched | rhealight::Mirrors | rhealight::Near));
    a.asks[q].how = (a.asks[q].how & 0xffffu) | (!a.trails ? 0u : rhealight::OfGrid | (a.trails == 1 ? rhealight::Leaves : own ? rhealight::MayStay : 0u));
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
        o.touched = touchedOf(l);
        if (l.flags & rhealight::Stood) o.left = leftOf(l), o.touched |= step::TouchedStood;
        if (o.touched & (step::TouchedNear | 2u)) atomicAdd(&a.counts->beside, 1u);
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
    own.flags &= ~rhealight::Stood, a.nodes[k].touched &= ~step::TouchedStood;  // (what stood there lay in its place)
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
        for (int c = 0; c < 3; ++c) o.even[c] = root(o.rgb[c] - l.tint[c] * soft[c]), o.once[c] = o.rgb[c];
        if (o.touched & step::TouchedStood) {
            if (o.seen) coloured(l, true, -1.0f, soft, o.rgb);
            stoodColour(l, soft, o.once);
        }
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
// Whether what moved has left more of its light in one place than in another, about a cell of one surface. A wiper's shadow is narrower than a cell, and
// was dashes along those nodes that it fell on.
STEP_IN bool uneven(const Args& a, unsigned i, unsigned j, unsigned obj) {
    int lo = 255, hi = 0;
    for (unsigned y = j ? j - 1 : 0; y < a.gh && y <= j + 2; ++y)
        for (unsigned x = i ? i - 1 : 0; x < a.gw && x <= i + 2; ++x) {
            const Node& o = a.nodes[y * a.gw + x];
            if (o.kind != 1 || o.obj != obj) continue;
            lo = o.left < lo ? o.left : lo, hi = o.left > hi ? o.left : hi;
        }
    // (Under a lamp that was pulled it is another nearly everywhere: where a shadow of it ends then, by a tenth of the light.)
    return hi - lo > (a.pulled ? 25 : 1);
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
    const bool even = smooth(a, four[0], four[1], four[2], four[3]), near = (four[0].touched | four[1].touched | four[2].touched | four[3].touched) & (step::TouchedNear | 2u);
    if (!even || (near && a.counts->beside <= step::NearMost) || (four[0].kind == 1 && uneven(a, i, j, four[0].obj))) {
        unsigned how = even ? 7 : 5, rank = ~0u;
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
    if (!a.trails) return;
    // (One that is there from before, where nothing was another: and nothing is at the nodes about it, whose broad reflections it shows.)
    const Node* c = a.nodes + d.cell / a.cw * a.gw + d.cell % a.cw;
    const unsigned p = y * a.w + x;
    if (a.trails == 1) to.how |= rhealight::Leaves;
    else if ((a.kept[p] & step::KeptIs) && !a.touched[p] && !(c[0].touched | c[1].touched | c[a.gw].touched | c[a.gw + 1].touched)) to.how |= rhealight::MayStay;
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
    if (a.touched) a.touched[p] = 0;
    if (cell & step::CellAllSky) {
        Four to;
        behind(a, x, y, to);
        a.bare[p] = to;
        shown(a, p, 0u, {0, 0, 0}, -1.0f);
        return;
    }
    const Node* c = a.nodes + j * a.gw + i;
    const Node &e = c[0], &f = c[1], &g = c[a.gw], &o = c[a.gw + 1];
    unsigned how = 0;
    bool stood = false;
    if (a.touched) {
        // (What it had before is told where it is of every node that has changed at all.)
        const auto told = [](const Node& q) { return !(q.touched & 3u) || (q.touched & step::TouchedStood); };
        how = (e.touched | f.touched | g.touched | o.touched) & ~step::TouchedStood, stood = (how & 3u) && told(e) && told(f) && told(g) && told(o);
        a.touched[p] = (unsigned char)(how | (how & (2u | step::TouchedNear) ? step::TouchedMaybe : 0u) | (stood ? step::TouchedStood : 0u));
    }
    const unsigned x0 = i * a.step, y0 = j * a.step;
    const float broad = float(x0 + a.step < a.w - 1 ? x0 + a.step : a.w - 1) - float(x0), tall = float(y0 + a.step < a.h - 1 ? y0 + a.step : a.h - 1) - float(y0);
    const float tx = broad > 0 ? held(float(x - x0) / broad, 0.0f, 1.0f) : 0.0f, ty = tall > 0 ? held(float(y - y0) / tall, 0.0f, 1.0f) : 0.0f;
    const auto between = [&](float ee, float ff, float gg, float oo) {
        const float left = ee + ty * (gg - ee), right = ff + ty * (oo - ff);
        return left + tx * (right - left);
    };
    a.bare[p] = Four{between(e.rgb[0], f.rgb[0], g.rgb[0], o.rgb[0]), between(e.rgb[1], f.rgb[1], g.rgb[1], o.rgb[1]),
                        between(e.rgb[2], f.rgb[2], g.rgb[2], o.rgb[2]), between(e.conf, f.conf, g.conf, o.conf)};
    if (stood) a.onto[p] = Four{between(e.once[0], f.once[0], g.once[0], o.once[0]), between(e.once[1], f.once[1], g.once[1], o.once[1]), between(e.once[2], f.once[2], g.once[2], o.once[2]), 1.0f};
    if (a.clear) a.clear[p] = 0;
    const Node& near = c[(2 * (x - x0) >= a.step ? 1 : 0) + (2 * (y - y0) >= a.step ? a.gw : 0)];
    shown(a, p, near.obj, three(near.n), near.w);
}
// The details' pixels from their points shaded (finishEdge): each one's light eased into the estimate as the node beside it on its object is.
extern "C" __global__ void stepLay(Args a) {
    const unsigned at = self();
    if (at >= a.count) return;
    const Lit l = a.lit[at];
    const unsigned x = unsigned(a.asks[at].x), y = unsigned(a.asks[at].y), p = y * a.w + x, how = a.asks[at].how, was = a.kept ? a.kept[p] : 0u;
    if (l.flags == rhealight::Same) {
        atomicAdd(&a.counts->still, 1u);
        if (a.shows[p] && !(was & step::KeptSeen)) atomicAdd(&a.counts->unknown, 1u);
        return;
    }
    if (a.kept) a.kept[p] = (how & step::KeptHow) | againOf(l) << step::KeptAgain | (l.flags & rhealight::Seen ? step::KeptSeen : 0u) | step::KeptIs;
    bool stood = a.touched && (l.flags & rhealight::Stood);
    if (a.clear) a.clear[p] = l.geom != step::NoRay && l.geom != ~0u && !(l.mul[0] + l.mul[1] + l.mul[2] > 0);
    if (a.touched) {
        // (Its broad reflections are the nodes' about it: where those are another for what moved, so is it, and by more than its own light.)
        const Node* c = a.nodes + y / a.step * a.gw + x / a.step;
        bool broad = false;
        for (int q = 0; q < 4 && a.soft && l.rough > 0; ++q) {
            const Node& o = c[(q & 1) + (q & 2 ? a.gw : 0)];
            broad = broad || (o.kind == 1 && o.obj == l.geom + 1 && (o.touched & 1u) && !(o.touched & step::TouchedStood));
        }
        stood = stood && !broad;
        a.touched[p] = (unsigned char)(touchedOf(l) | (stood ? step::TouchedStood : 0u) | (broad ? 1u : 0u));
    }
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
    if (stood) {
        stoodColour(l, l.wide, rgb);
        a.onto[p] = Four{rgb[0], rgb[1], rgb[2], 1.0f}, share = -1;
    }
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
// A pixel of a mirror or of glass that is under a third as light as both beside it, of the same: a ray that grazes the edge of what is seen there shows what
// lies past it, and no outline's rays are sent for that. A wheel behind the windscreen had black dots all along its rim. It takes the mean of those two.
STEP_IN bool lone(const Args& a, unsigned p, float* rgb) {
    const unsigned x = p % a.w, y = p / a.w;
    const auto light = [&](unsigned q) { return 0.2126f * a.bare[q].x + 0.7152f * a.bare[q].y + 0.0722f * a.bare[q].z; };
    const float own = light(p);
    for (int down = 0; down < 2; ++down) {
        if (down ? !(y > 0 && y + 1 < a.h) : !(x > 0 && x + 1 < a.w)) continue;
        const unsigned to = down ? a.w : 1, u = p - to, v = p + to;
        if (a.shows[u] != a.shows[p] || a.shows[v] != a.shows[p] || !(own < 0.33f * least(light(u), light(v)))) continue;
        const Four m = a.bare[u], n = a.bare[v];
        rgb[0] = 0.5f * (m.x + n.x), rgb[1] = 0.5f * (m.y + n.y), rgb[2] = 0.5f * (m.z + n.z);
        return true;
    }
    return false;
}
extern "C" __global__ void stepOver(Args a) {
    const unsigned p = self();
    if (p >= a.w * a.h) return;
    const Four had = a.bare[p];
    float rgb[3] = {had.x, had.y, had.z};
    if (a.clear && a.clear[p]) lone(a, p, rgb);
    over(a, p % a.w, p / a.w, a.shows[p] != 0, a.shows[p] ? depthOf(a, a.facing[p].w) : 0.0f, rgb);
    a.picture[p] = Four{rgb[0], rgb[1], rgb[2], had.w};
    if (!a.touched || !(a.touched[p] & step::TouchedStood)) return;
    float once[3] = {a.onto[p].x, a.onto[p].y, a.onto[p].z};
    over(a, p % a.w, p / a.w, true, depthOf(a, a.facing[p].w), once);
    a.onto[p] = Four{once[0], once[1], once[2], 1.0f};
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
    if (a.touched) a.touched[a.edges[e]] &= ~step::TouchedStood;  // (what it had before is mixed as well: in the view as it was)
    const float rays = float(a.rays);
    to.x = sum.x / rays, to.y = sum.y / rays, to.z = sum.z / rays;
}

// --- Laid on the picture that was there (rhea/DESIGN.md 73) ---------------------------------------------------------------------
STEP_IN unsigned faceOf(Four f) {  // (to be told whether it is the same one, and no more)
    unsigned h = bitsOf(f.x) * 0x9e3779b1u;
    h = (h ^ h >> 15 ^ bitsOf(f.y)) * 0x85ebca77u, h = (h ^ h >> 13 ^ bitsOf(f.z)) * 0xc2b2ae3du, h = (h ^ h >> 16 ^ bitsOf(f.w)) * 0x27d4eb2fu;
    return h ^ h >> 15;
}
// Whether a lamp itself is seen at a pixel (over).
STEP_IN bool lampOver(const Args& a, unsigned p) {
    const unsigned x = p % a.w, y = p / a.w;
    for (unsigned k = 0; a.shows[p] && k < a.lampCount; ++k) {
        const step::Lamp o = a.lamps[k];
        if (x < o.x0 || x >= o.x1 || y < o.y0 || y >= o.y1) continue;
        const float w = o.seen[size_t(y - o.y0) * (o.x1 - o.x0) + (x - o.x0)].w;
        if (w > 0 && w < depthOf(a, a.facing[p].w)) return true;
    }
    return false;
}
// The view as Rhea draws it before anything changes, and what each of its pixels shows.
extern "C" __global__ void stepWas(Args a) {
    const unsigned p = self();
    if (p >= a.w * a.h) return;
    const Four c = a.picture[p];
    a.was[3 * p] = c.x, a.was[3 * p + 1] = c.y, a.was[3 * p + 2] = c.z;
    a.wasShows[p] = a.shows[p], a.wasFaces[p] = faceOf(a.facing[p]);
    if (a.wasDeep) a.wasDeep[p] = a.facing[p].w;
    if (a.wasLamp) {
        const int x = int(p % a.w), y = int(p / a.w);
        unsigned char seen = lampOver(a, p);
        for (int k = 0; k < 8 && !(seen & 2u); ++k) {
            const int xx = x + 3 * ((k < 3) - (k >= 5)), yy = y + 3 * ((k == 0 || k == 3 || k == 5) - (k == 2 || k == 4 || k == 7));
            if (xx >= 0 && yy >= 0 && xx < int(a.w) && yy < int(a.h) && lampOver(a, unsigned(yy) * a.w + unsigned(xx))) seen |= 2u;
        }
        a.wasLamp[p] = seen;
    }
    if (a.shows[p] > a.meshes) return;
    float* to = a.tones + 6 * size_t(a.shows[p]);
    for (int k = 0; k < 3; ++k) atomicAdd(&to[k], held(a.under[3 * p + k], 0.0f, 4.0f)), atomicAdd(&to[3 + k], held(a.was[3 * p + k], 0.0f, 4.0f));
}
// How far a pixel of hers is from what it was: a part of the larger of the two, in the channel where it is the most.
STEP_IN float apartAt(const Args& a, unsigned p) {
    const Four c = a.picture[p];
    const float is[3] = {c.x, c.y, c.z}, *was = a.was + 3 * size_t(p);
    float apart = 0;
    for (int k = 0; k < 3; ++k)
        if (is[k] != was[k]) apart = most(apart, fabsf(is[k] - was[k]) / most(1e-6f, most(is[k], was[k])));
    return apart;
}
// Whether a pixel shows another place than it did: something that moved, or a part that bent of something, now or then.
// (Or a lamp that was pulled itself, before the things in the view or the environment.)
STEP_IN bool elsewhere(const Args& a, unsigned p) {
    const unsigned is = a.shows[p], was = a.wasShows[p];
    if (is != was) return true;
    if (a.pulled) return is ? lampOver(a, p) != ((a.wasLamp[p] & 1u) != 0) : apartAt(a, p) > 0.5f * step::SeenFrom;
    const unsigned how = is && is <= a.meshes ? a.moved[is - 1] : 0u;
    return how == 1 || (how == 2 && faceOf(a.facing[p]) != a.wasFaces[p]);
}
// Through a lens with depth of field the picture has some of a thing as far about it as that is blurred, and hers, which is sharp everywhere, has none of it
// there: so far about a pixel that shows another place, by the nearer of the two things seen in it, the picture is another. Three runs: how far, along the
// rows, and up and down; above 0 in the second field then.
extern "C" __global__ void stepSpread(Args a) {
    const unsigned p = self();
    if (p >= a.w * a.h) return;
    const int x = int(p % a.w), y = int(p / a.w);
    float most_ = 0;
    if (a.pass == 0) {
        if (elsewhere(a, p)) {
            const float nearer = a.wasDeep ? most(most(a.facing[p].w, a.wasDeep[p]), 0.0f) : a.sharp;
            most_ = 1.5f + least(a.blur * fabsf(nearer - a.sharp), float(step::SpreadMost));
        }
        // (A lamp that was pulled, now or then, and its image in something smooth: the picture has a halo about it, for no surface is that smooth, and hers has none.)
        if (a.pulled && (most_ > 0 || (a.touched[p] && apartAt(a, p) > ((a.touched[p] & 2u) ? 0.5f : 0.75f)))) most_ = most(most_, step::LampHalo);
        a.spread[1][p] = most_ * most_;
        return;
    }
    const float* from = a.spread[a.pass & 1u];
    for (int d = -step::SpreadMost - 1; d <= step::SpreadMost + 1; ++d) {
        const int xx = a.pass == 1 ? x + d : x, yy = a.pass == 1 ? y : y + d;
        if (xx < 0 || yy < 0 || xx >= int(a.w) || yy >= int(a.h)) continue;
        most_ = most(most_, from[size_t(yy) * a.w + size_t(xx)] - float(d * d));
    }
    a.spread[(a.pass & 1u) ^ 1u][p] = most_;
}
// Her colour where another thing is seen than was, in the picture's own tone: as light, and of the tint, that the picture is beside hers where both show what
// looks like it near by and nothing is another (16 pixels to either side). Where there is none, a thing in a place of its own, by no more than a quarter
// lighter or darker, as all of it was: of its colours that says nothing, whose parts can be of any (the plate a coffee jug had stood on, which is red for
// the light that comes through it, turned orange by the tone of its rim).
// (Her cabin is greyer than XPU2's, her mirror brighter: what a wheel had hidden stood in it as a grey band, and the mirror turned light with a wiper in it.)
// The pixels of a cell go by the same ones of each cell about it, and by a few of them little: each by its own, one in sixteen that could be gone by gave
// every cell about it a dot in its place.
// moving: of something that moved, seen in a mirror or behind glass: of what lies about it nothing is like it, and what looks so gave it patches.
// Where lamps were pulled the light is another everywhere: by all that looked like it did (is: what it was), for the picture and hers were alike then.
STEP_IN void toneOf(const Args& a, int x, int y, unsigned obj, const float* is, bool moving, float* tone) {
    constexpr float Dark = 2e-3f;
    float sum[2][3] = {{0, 0, 0}, {0, 0, 0}}, all = 0;
    // (Where all that is near by is another, as in the halo of a lamp that is gone, by what is three times as far.)
    for (int at = 0; at < (a.blur > 0 || a.pulled ? 162 : 81) && !(at == 81 && all >= 8.0f); ++at) {
        const int by = at < 81 ? 4 : 12, dx = at % 9 - 4, dy = at / 9 % 9 - 4, xx = (x & ~3) + 2 + by * dx, yy = (y & ~3) + 2 + by * dy;
        if (xx < 0 || yy < 0 || xx >= int(a.w) || yy >= int(a.h)) continue;
        const size_t q = size_t(yy) * a.w + size_t(xx);
        if (a.shows[q] != obj || a.wasShows[q] != obj || ((a.blur > 0 || a.pulled) && a.spread[1][q] > 0) || (a.pulled && a.wasLamp[q])) continue;
        const float *was = a.was + 3 * q, *under = a.under + 3 * q, now[3] = {a.picture[q].x, a.picture[q].y, a.picture[q].z};
        float off = 0, apart = 0;
        for (int k = 0; k < 3; ++k) {
            const float stops = log2f((most(is[k], 0.0f) + Dark) / (most(was[k], 0.0f) + Dark));
            off += stops * stops, apart = most(apart, fabsf(now[k] - was[k]) - 0.05f * was[k]);
        }
        if (apart > 1e-4f && !a.pulled) continue;
        const float weight = moving ? 1.0f : expf(-off);
        for (int k = 0; k < 3; ++k) sum[0][k] += weight * held(under[k], 0.0f, 4.0f), sum[1][k] += weight * held(was[k], 0.0f, 4.0f);
        all += weight;
    }
    const float* whole = obj <= a.meshes ? a.tones + 6 * size_t(obj) : nullptr;
    const float near = held((all - 1.0f) / 7.0f, 0.0f, 1.0f), light = whole ? 0.2126f * whole[3] + 0.7152f * whole[4] + 0.0722f * whole[5] : 0.0f;
    const float own = light > 0.01f ? held((0.2126f * whole[0] + 0.7152f * whole[1] + 0.0722f * whole[2]) / light, 0.8f, 1.25f) : 1.0f;
    for (int k = 0; k < 3; ++k) {
        const float by = sum[1][k] > 1e-5f * all ? sum[0][k] / sum[1][k] : 1.0f;
        // (Out of focus the picture has some of a lamp as far about it as that is blurred, and hers, which is sharp, has not.)
        tone[k] = near * (a.blur > 0 ? held(by, 0.8f * own, 1.25f * own) : held(by, 0.25f, 4.0f)) + (1.0f - near) * own;
    }
}
STEP_IN float eased(float v, float from, float to) {
    const float t = held((v - from) / (to - from), 0.0f, 1.0f);
    return t * t * (3.0f - 2.0f * t);
}
// How far the picture about a pixel is off that tone, in stops, over five by five of the same surface: in the soft rim of a shadow that fell there, which
// hers has with a hard edge, and along the edge of what was seen there.
STEP_IN float offTone(const Args& a, int x, int y, unsigned obj, const float* tone) {
    float sum[2][3] = {{0, 0, 0}, {0, 0, 0}}, off = 0, all = 0;
    for (int dy = -2; dy <= 2; ++dy)
        for (int dx = -2; dx <= 2; ++dx) {
            const int xx = x + dx, yy = y + dy;
            if (xx < 0 || yy < 0 || xx >= int(a.w) || yy >= int(a.h)) continue;
            const size_t q = size_t(yy) * a.w + size_t(xx);
            if (a.wasShows[q] != obj) continue;
            for (int k = 0; k < 3; ++k) sum[0][k] += held(a.under[3 * q + k], 0.0f, 4.0f), sum[1][k] += held(a.was[3 * q + k], 0.0f, 4.0f);
            all += 1;
        }
    // (What is next to black in both is no shadow's rim.)
    for (int k = 0; k < 3; ++k)
        if (most(sum[0][k], sum[1][k] * tone[k]) > 4e-3f * all) off = most(off, fabsf(log2f(most(sum[0][k], 1e-3f * all) / most(sum[1][k] * tone[k], 1e-3f * all))));
    return off;
}
// How many pixels to every side what is seen at one is spread over, out of focus; 0: it is sharp, or is the thing that is pulled, which is shown sharp.
STEP_IN float blurAt(const Args& a, size_t q) {
    // (A lamp that was pulled is sharp as well.)
    if (a.pulled && a.blur > 0 && a.shows[q] && lampOver(a, unsigned(q)) && !(a.wasLamp[q] & 1u)) return 0.0f;
    const unsigned is = a.shows[q], how = is && is <= a.meshes ? a.moved[is - 1] : 0u;
    if (!(a.blur > 0) || how == 1 || (how == 2 && (is != a.wasShows[q] || faceOf(a.facing[q]) != a.wasFaces[q]))) return 0.0f;
    const float w = is ? most(a.facing[q].w, 0.0f) : 0.0f;
    return least(a.blur * fabsf(w - a.sharp), float(step::SpreadMost));
}
// What a pixel out of focus takes of the picture about it: hers as it is and as it was, and the picture's own where that stands, each over as many places
// of the disk it is spread over, and how many of those were hers and how many the picture's. Nothing of what is sharp and lies before it.
struct Blurred {
    float is[3] = {0, 0, 0}, was[3] = {0, 0, 0}, stands[3] = {0, 0, 0}, hers = 0, its = 0;
    bool touched = false;
};
STEP_IN void blurred(const Args& a, int x, int y, float wide, bool apart, Blurred& b) {
    const unsigned p = unsigned(y) * a.w + unsigned(x);
    const float deep = a.shows[p] ? a.facing[p].w : 0.0f;
    const int count = int(apart ? held(4.0f * wide * wide, 16.0f, 96.0f) : held(2.0f * wide * wide, 8.0f, 56.0f));
    for (int i = 0; i < count; ++i) {
        const float far = wide * sqrtf((float(i) + 0.5f) / float(count)), turn = 2.3999632f * float(i);
        const int xx = x + int(floorf(far * cosf(turn) + 0.5f)), yy = y + int(floorf(far * sinf(turn) + 0.5f));
        if (xx < 0 || yy < 0 || xx >= int(a.w) || yy >= int(a.h)) continue;
        const size_t q = size_t(yy) * a.w + size_t(xx);
        const float own = blurAt(a, q), w = a.shows[q] ? a.facing[q].w : 0.0f;
        // (Nor of a lamp, which is drawn over what lies behind it: how far that is blurred is not told by this.)
        if ((w > deep * 1.02f && own + 1.0f < far) || (a.wasLamp && (a.wasLamp[q] & 1u)) || (a.pulled && lampOver(a, unsigned(q)))) continue;
        const bool replaced = a.spread[1][q] > 0;
        b.touched = b.touched || (a.touched[q] && !replaced);
        if (apart && !replaced) {
            for (int k = 0; k < 3; ++k) b.stands[k] += a.under[3 * q + k];
            b.its += 1.0f;
            continue;
        }
        if (!apart && replaced) continue;
        const Four c = a.picture[q];
        b.is[0] += c.x, b.is[1] += c.y, b.is[2] += c.z, b.hers += 1.0f;
        for (int k = 0; k < 3; ++k) b.was[k] += a.was[3 * q + k];
    }
}
// Each pixel: the picture's own where nothing that moved comes near what is seen there; by as much more or less as hers is now where the light is
// another; and hers where another place is seen, and beside that, for an outline's pixel has some of both. So it is in a reflection that is clearly
// another: the picture's has what moved in it, as sharp as it was, and hers of then is not that to the pixel.
extern "C" __global__ void stepOnto(Args a) {
    const unsigned p = self();
    if (p >= a.w * a.h) return;
    const int x = int(p % a.w), y = int(p / a.w);
    const bool spreads = a.blur > 0 || a.pulled;
    bool other = spreads && a.spread[1][p] > 0;
    for (int dy = -1; dy <= 1 && !other && !spreads; ++dy)
        for (int dx = -1; dx <= 1; ++dx) {
            const int xx = x + dx, yy = y + dy;
            if (xx >= 0 && yy >= 0 && xx < int(a.w) && yy < int(a.h) && elsewhere(a, unsigned(yy) * a.w + unsigned(xx))) other = true;
        }
    const Four c = a.picture[p];
    float tone[3];
    if (other) {
        const float hers[3] = {c.x, c.y, c.z};
        const bool lamp = a.pulled && (!a.shows[p] || lampOver(a, p));
        if (!lamp) toneOf(a, x, y, a.shows[p], a.pulled && a.shows[p] == a.wasShows[p] && !(a.wasLamp[p] & 1u) ? a.was + 3 * size_t(p) : hers, a.touched[p] & step::TouchedMoving, tone);
        else tone[0] = tone[1] = tone[2] = 1.0f;  // (its own light is hers to the last bit)
        float shown[3] = {c.x * tone[0], c.y * tone[1], c.z * tone[2]};
        // (What the thing uncovers is as far out of focus as the picture about it: of that, and of hers where it stood.)
        if (const float wide = blurAt(a, p); wide >= 1.0f) {
            Blurred b;
            blurred(a, x, y, wide, true, b);
            if (b.hers + b.its > 0)
                for (int k = 0; k < 3; ++k) shown[k] = (b.stands[k] + b.is[k] * tone[k]) / (b.hers + b.its);
        }
        a.onto[p] = Four{shown[0], shown[1], shown[2], c.w}, a.other[p] = 2;
        atomicAdd(&a.counts->others, 1u);
        return;
    }
    unsigned how = a.touched[p];
    const Four once = a.onto[p];
    const float stood[3] = {once.x, once.y, once.z}, *under = a.under + 3 * size_t(p), *was = how & step::TouchedStood ? stood : a.was + 3 * size_t(p);
    float is[3] = {c.x, c.y, c.z};
    Blurred b;
    // (Out of focus a shadow's edge is as blurred as what it falls on: as much less of the light as there is over all that the pixel takes.)
    if (const float wide = blurAt(a, p); wide >= 1.0f) {
        blurred(a, x, y, wide, false, b);
        if (b.touched && b.hers > 0) {
            for (int k = 0; k < 3; ++k) is[k] = b.is[k] / b.hers, b.was[k] /= b.hers;
            was = b.was, how = (how | 1u) & ~unsigned(step::TouchedStood);
        }
    }
    float to[3] = {under[0], under[1], under[2]}, apart = 0;
    bool same = true, seen = how & step::TouchedMaybe;  // (XPU2 is to look)
    for (int k = 0; k < 3 && how; ++k) {
        if (is[k] == was[k]) continue;
        // (Less of it in the same measure, so that a shadow keeps what is drawn in the picture; more of it as much as there is.)
        to[k] = is[k] < was[k] ? under[k] * most(is[k], 0.0f) / was[k] : under[k] + (is[k] - was[k]);
        same = false, apart = most(apart, fabsf(is[k] - was[k]) / most(1e-6f, most(is[k], was[k])));
    }
    // (What is seen in a mirror or through glass is another where it is beside this pixel too: the finished picture's outline of it lies over both.)
    float mirrored = 0;
    for (int dy = -1; dy <= 1; ++dy)
        for (int dx = -1; dx <= 1; ++dx) {
            const int xx = x + dx, yy = y + dy;
            if (xx < 0 || yy < 0 || xx >= int(a.w) || yy >= int(a.h)) continue;
            const unsigned q = unsigned(yy) * a.w + unsigned(xx);
            if (a.touched[q] & 2u) mirrored = most(mirrored, apartAt(a, q));
        }
    // (Under lamps that were pulled whatever is clearly another is hers as well, in the picture's tone: the shadows in it lie elsewhere now.)
    // (And what lies beside that: the rim of a shadow that was there is softer in the picture than in hers, and would stay as a line.)
    const bool lit = a.pulled && how;
    if (lit)
        for (int k = 0; k < 16; ++k) {
            const int far = k < 8 ? 2 : 5, skew = k < 8 ? 2 : 4, i = k & 7;
            const int dx = i == 0 ? far : i == 1 ? -far : i < 4 ? 0 : (i & 1 ? -skew : skew), dy = i < 2 ? 0 : i == 2 ? far : i == 3 ? -far : i < 6 ? skew : -skew;
            const int xx = x + dx, yy = y + dy;
            if (xx >= 0 && yy >= 0 && xx < int(a.w) && yy < int(a.h) && a.shows[unsigned(yy) * a.w + unsigned(xx)] == a.shows[p]) apart = most(apart, apartAt(a, unsigned(yy) * a.w + unsigned(xx)));
        }
    float take = most(eased(mirrored, 0.1f, 0.4f), lit ? eased(apart, 0.1f, 0.4f) : 0.0f);
    if (a.blur > 0 && !a.pulled && a.wasLamp && a.wasLamp[p]) how &= ~unsigned(step::TouchedNear), take = 0;  // (at a lamp's edge the picture is the lamp's, out of focus)
    if (take > 0 || lit || (how & step::TouchedNear)) {
        toneOf(a, x, y, a.shows[p], lit ? was : is, how & step::TouchedMoving, tone);
        if (take < 1 && (lit || (how & step::TouchedNear))) take = most(take, eased(offTone(a, x, y, a.shows[p], tone), 0.4f, 1.0f));
        for (int k = 0; k < 3; ++k) to[k] += take * (is[k] * tone[k] - to[k]);
    }
    for (int k = 0; k < 3; ++k) seen = seen || fabsf(to[k] - under[k]) > step::SeenFrom * most(fabsf(under[k]), fabsf(to[k]));
    a.onto[p] = Four{to[0], to[1], to[2], 1.0f}, a.other[p] = seen ? 2 : same ? 0 : 1;
    if (seen || !same) atomicAdd(seen ? &a.counts->others : &a.counts->shifted, 1u);
}

// --- Where something lies that has another pose -------------------------------------------------------------------------------------
STEP_IN int ordered(float v) {
    const int i = __float_as_int(v);
    return i ^ (i >> 31 & 0x7fffffff);
}
extern "C" __global__ void stepBentNone(step::Bent a) {
    const unsigned t = self();
    if (t < step::BentRuns * 12) a.least[t] = ordered(t / 3 % 2 ? -__int_as_float(0x7f800000) : __int_as_float(0x7f800000));
}
extern "C" __global__ void stepBent(step::Bent a) {
    const unsigned t = self(), threads = a.count < step::BentThreads ? a.count : step::BentThreads;
    if (t >= threads) return;
    const unsigned from = unsigned((unsigned long long)a.count * t / threads), to = unsigned((unsigned long long)a.count * (t + 1) / threads);
    float lo[2][3], hi[2][3];
    bool any = false;
    for (unsigned k = from; k < to; ++k) {
        const unsigned* of = a.triangles + 3 * size_t(k);
        bool other = false;
        for (int c = 0; c < 3 && !other; ++c)
            for (int i = 0; i < 3; ++i) other = other || a.now[3 * size_t(of[c]) + i] != a.was[3 * size_t(of[c]) + i];
        if (!other) continue;
        for (int c = 0; c < 3; ++c)
            for (int i = 0; i < 3; ++i) {
                const float v[2] = {a.now[3 * size_t(of[c]) + i], a.was[3 * size_t(of[c]) + i]};
                for (int q = 0; q < 2; ++q) {
                    if (!any && !c) lo[q][i] = hi[q][i] = v[q];
                    else lo[q][i] = least(lo[q][i], v[q]), hi[q][i] = most(hi[q][i], v[q]);
                }
            }
        any = true;
    }
    if (!any) return;
    int* box = a.least + 12 * size_t((unsigned long long)t * step::BentRuns / threads);
    for (int q = 0; q < 2; ++q)
        for (int i = 0; i < 3; ++i) atomicMin(box + 6 * q + i, ordered(lo[q][i])), atomicMax(box + 6 * q + 3 + i, ordered(hi[q][i]));
}
extern "C" __global__ void stepBentSaid(step::Bent a) {
    const unsigned t = self();
    if (t >= step::BentRuns * 2) return;
    const int* from = a.least + 12 * (t / 2) + 6 * (t & 1);
    rhealight::Bounds& to = (t & 1 ? a.boxWas : a.boxNow)[t / 2];
    float side = 0, away = 0;
    for (int i = 0; i < 3; ++i) {
        to.lo[i] = __int_as_float(ordered(__int_as_float(from[i]))), to.hi[i] = __int_as_float(ordered(__int_as_float(from[3 + i])));
        side = most(side, to.hi[i] - to.lo[i]), away = most(away, most(fabsf(to.lo[i]), fabsf(to.hi[i])));
    }
    if (to.lo[0] > to.hi[0]) return;  // (nothing of this run lies otherwise)
    const float more = 1e-4f * side + 1e-5f * away + 1e-6f + a.reach;
    for (int i = 0; i < 3; ++i) to.lo[i] -= more, to.hi[i] += more;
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

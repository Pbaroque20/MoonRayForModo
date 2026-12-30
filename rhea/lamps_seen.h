// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The lamps the camera sees before a surface (rhea/DESIGN.md 59). XPU2 lays the light of every lamp its camera sees over what
// stands behind it (async_integrator.h visibleLightRadiance). A drag's picture is made of the surfaces its rays meet, so a
// softbox before a backdrop was gone from it for as long as anything was pulled.
//
// Each lamp by itself: the pixels it covers, how much of its light each has (its edges looked at sixteen times a pixel) and how
// far it is there; ObjectWarp lays it over a pixel whose surface lies farther. What is seen past every surface has the lamps'
// light already (ObjectStore::beyond).
//
// Eight by eight pixels at a time, since a softbox may fill half the picture: a tile outside a flat lamp's four corners is
// passed over, one whose own corners all meet a lamp of one brightness is filled between them (every such lamp is convex), and
// only the others are looked at pixel by pixel. Each kept until it or the camera moves: with one lamp pulled, the three
// softboxes of the user's coffee maker took 12 ms of every step to be found where they had been (2026-12-30).
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>
#include "light_core.h"

namespace rhea {

struct LampsSeen {
    struct Lamp {
        unsigned x0 = 0, y0 = 0, x1 = 0, y1 = 0;  // the pixels it may cover: from x0 up to x1, from y0 up to y1
        std::vector<float> seen;                  // four each: its light, and how far it is (View::depthOf; 0: not there)
        double corner[4][2] = {};                 // a flat one's corners in the picture, in turn
        bool flat = false;
        std::uint64_t key = 0;                    // what it was looked at as: the view, and the light itself (0: not to be kept)
    };
    std::vector<Lamp> lamps;
    static constexpr unsigned Tile = 8;

    // view: rhea::View. widthOf(ray): its width (ObjectStore::widthOf). each(count, of): of(0 .. count - 1), on every thread.
    template <class View, class Lights, class Width, class Each>
    void look(const View& view, const Lights& lights, unsigned w, unsigned h, const Width& widthOf, const Each& each) {
        namespace L = xpu2::interactive::lights;
        const auto mixed = [](std::uint64_t key, const void* p, size_t n) {
            const unsigned char* b = static_cast<const unsigned char*>(p);
            for (size_t i = 0; i < n; ++i) key = (key ^ b[i]) * 1099511628211ull;
            return key;
        };
        const std::uint64_t seenFrom = mixed(mixed(mixed(1469598103934665603ull, &w, sizeof w), &h, sizeof h), &view.lens(), sizeof view.lens());
        std::uint64_t key = seenFrom;
        std::vector<std::uint64_t> own;  // each one's (0: not a lamp the camera sees)
        size_t shown = 0;
        for (const L::Light& l : lights) {
            const bool lamp = l.visibleInCamera && l.type != L::Env && l.type != L::Distant;
            own.push_back(lamp ? std::max<std::uint64_t>(1, mixed(seenFrom, &l, sizeof l)) : 0);
            if (lamp) key = mixed(key, &l, sizeof l), ++shown;
        }
        if (!shown) {
            lamps.clear(), key_ = 0;
            return;
        }
        if (key == key_) return;
        key_ = key, ++looked;
        std::vector<Lamp> before;
        before.swap(lamps);
        std::vector<std::vector<float>> spare;  // (the memory of those that are not as they were, used again)
        for (Lamp& o : before)
            if (!o.key || std::find(own.begin(), own.end(), o.key) == own.end()) spare.push_back(std::move(o.seen)), o.key = 0;
        size_t room = 4 * size_t(w) * h;  // (pixels in all: many lamps as large as the picture are not looked at)
        size_t at = 0;
        for (const L::Light& l : lights) {
            Lamp o;
            const std::uint64_t mine = own[at++];
            if (!l.visibleInCamera || !about(view, l, w, h, o)) continue;
            const unsigned wide = o.x1 - o.x0, tall = o.y1 - o.y0;
            if (size_t(wide) * tall > room) continue;
            room -= size_t(wide) * tall;
            o.key = mine;
            const auto same = std::find_if(before.begin(), before.end(), [&](const Lamp& b) { return b.key && b.key == mine; });
            if (same != before.end()) {
                lamps.push_back(std::move(*same)), same->key = 0, ++kept;
                continue;
            }
            if (!spare.empty()) o.seen = std::move(spare.back()), spare.pop_back();
            o.seen.resize(size_t(wide) * tall * 4);  // (each tile clears its own)
            const auto meets = [&](double x, double y, float out[4]) {
                xpu2::interactive::surface::Ray r;
                L::Hit m{};
                if (!view.ray(x, y, r) || !L::intersect(l, r.origin, nullptr, r.direction, 3.4028234663852886e+38f, m, false, true)) return false;
                float pdf = 0;
                const auto c = L::eval(l, r.origin, r.direction, m, pdf, widthOf(r), true);
                const auto at = xpu2::interactive::surface::add(r.origin, xpu2::interactive::surface::mul(r.direction, m.distance));
                out[0] = c.x, out[1] = c.y, out[2] = c.z, out[3] = float(view.depthOf(view.camera(at)));
                return std::isfinite(c.x + c.y + c.z) && std::isfinite(out[3]) && out[3] > 0;
            };
            // Whether its edges may pass between the corners of a pixel; whether what lies between places of it is of it; whether
            // it is as bright there.
            const bool small = std::min(wide, tall) <= Tile, convex = l.type != L::Mesh, plain = !l.image && !(l.spread < 1.0f) && l.type != L::Spot;
            const unsigned across = (wide + Tile - 1) / Tile, down = (tall + Tile - 1) / Tile;
            each(size_t(across) * down, [&](size_t t) {
                const unsigned a0 = unsigned(t % across) * Tile, b0 = unsigned(t / across) * Tile, a1 = std::min(a0 + Tile, wide), b1 = std::min(b0 + Tile, tall);
                const double x0 = o.x0 + a0, y0 = o.y0 + b0, x1 = o.x0 + a1, y1 = o.y0 + b1;
                for (unsigned b = b0; b < b1; ++b) std::fill_n(&o.seen[(size_t(b) * wide + a0) * 4], size_t(a1 - a0) * 4, 0.0f);
                if (o.flat && outside(o, x0, y0, x1, y1)) return;
                float at[4][4];
                bool whole = convex && !small;
                for (int k = 0; k < 4 && whole; ++k) whole = meets(k & 1 ? x1 : x0, k & 2 ? y1 : y0, at[k]);
                if (whole && plain) {
                    for (unsigned b = b0; b < b1; ++b)
                        for (unsigned a = a0; a < a1; ++a) {
                            const float s = (a - a0 + 0.5f) / float(a1 - a0), v = (b - b0 + 0.5f) / float(b1 - b0);
                            float* to = &o.seen[(size_t(b) * wide + a) * 4];
                            for (int c = 0; c < 3; ++c) to[c] = (1 - v) * ((1 - s) * at[0][c] + s * at[1][c]) + v * ((1 - s) * at[2][c] + s * at[3][c]);
                            to[3] = 1.0f / ((1 - v) * ((1 - s) / at[0][3] + s / at[1][3]) + v * ((1 - s) / at[2][3] + s / at[3][3]));
                        }
                    return;
                }
                bool there[(Tile + 1) * (Tile + 1)] = {};
                for (unsigned b = 0; b <= b1 - b0 && !whole; ++b)
                    for (unsigned a = 0; a <= a1 - a0; ++a) there[b * (Tile + 1) + a] = meets(x0 + a, y0 + b, at[0]);
                for (unsigned b = b0; b < b1; ++b)
                    for (unsigned a = a0; a < a1; ++a) {
                        float* to = &o.seen[(size_t(b) * wide + a) * 4];
                        const bool middle = meets(o.x0 + a + 0.5, o.y0 + b + 0.5, to);
                        const bool* c = &there[(b - b0) * (Tile + 1) + (a - a0)];
                        const int about = c[0] + c[1] + c[Tile + 1] + c[Tile + 2];
                        if (whole ? middle : !small && about == (middle ? 4 : 0)) {
                            if (!middle) to[0] = to[1] = to[2] = to[3] = 0;
                            continue;
                        }
                        // One of its edges, or a lamp so small that a pixel's middle and corners may all miss it.
                        float sum[4] = {0, 0, 0, 0}, one[4];
                        int count = 0;
                        for (int q = 0; q < 16; ++q)
                            if (meets(o.x0 + a + (q % 4 + 0.5) / 4, o.y0 + b + (q / 4 + 0.5) / 4, one)) {
                                for (int k = 0; k < 4; ++k) sum[k] += one[k];
                                ++count;
                            }
                        for (int k = 0; k < 3; ++k) to[k] = sum[k] / 16;
                        to[3] = count ? sum[3] / float(count) : 0.0f;
                    }
            });
            lamps.push_back(std::move(o));
        }
    }
    bool any() const { return !lamps.empty(); }
    // Their light over a pixel's colour whose surface is so far.
    // Whether one lies in these rows of the picture.
    bool within(unsigned y0, unsigned y1) const {
        for (const Lamp& o : lamps)
            if (o.x0 < o.x1 && o.y0 < y1 && o.y1 > y0) return true;
        return false;
    }
    void over(unsigned x, unsigned y, float depth, float rgb[3]) const {
        for (const Lamp& o : lamps) {
            if (x < o.x0 || x >= o.x1 || y < o.y0 || y >= o.y1) continue;
            const float* s = &o.seen[(size_t(y - o.y0) * (o.x1 - o.x0) + (x - o.x0)) * 4];
            if (s[3] > 0 && s[3] < depth)
                for (int c = 0; c < 3; ++c) rgb[c] += s[c];
        }
    }
    // The scene is another, or its lamps were edited: a picture on one, or a lamp's shape, may be another under the same address.
    void forget() {
        key_ = 0;
        for (Lamp& o : lamps) o.key = 0;
    }
    size_t looked = 0;  // how often the lamps were looked at anew
    size_t kept = 0;    // how many of them were then as they had been

private:
    std::uint64_t key_ = 0;
    // Whether a tile lies wholly beyond one side of a flat lamp's four corners.
    static bool outside(const Lamp& o, double x0, double y0, double x1, double y1) {
        double turned = 0;  // which way round they go
        for (int k = 0; k < 4; ++k) turned += o.corner[k][0] * o.corner[(k + 1) & 3][1] - o.corner[(k + 1) & 3][0] * o.corner[k][1];
        const double sign = turned < 0 ? -1.0 : 1.0;
        for (int k = 0; k < 4; ++k) {
            const double *p = o.corner[k], *q = o.corner[(k + 1) & 3], ex = q[0] - p[0], ey = q[1] - p[1];
            bool all = true;
            for (int c = 0; c < 4 && all; ++c) all = sign * (ex * ((c & 2 ? y1 : y0) - p[1]) - ey * ((c & 1 ? x1 : x0) - p[0])) < 0;
            if (all) return true;
        }
        return false;
    }
    // The pixels a lamp may cover; false: none, or one that is only seen past every surface.
    template <class View>
    static bool about(const View& view, const xpu2::interactive::lights::Light& l, unsigned w, unsigned h, Lamp& o) {
        namespace L = xpu2::interactive::lights;
        using V3 = xpu2::interactive::surface::V3;
        V3 half{0, 0, 0}, middle{0, 0, 0};
        bool turned = true;  // (half and middle in its own space)
        switch (l.type) {
        case L::Rect: half = V3{l.halfWidth, l.halfHeight, 0}; break;
        case L::Spot: half = V3{l.lensRadius, l.lensRadiusY, 0}; break;
        case L::Disk: half = V3{1, 1, 0}; break;
        case L::Cylinder: half = V3{l.localRadius, l.localHalfHeight, l.localRadius}; break;
        case L::Sphere: half = V3{l.radius, l.radius, l.radius}, turned = false; break;
        case L::Mesh: {
            if (!l.mesh || !l.mesh->nodeCount) return false;
            const float r = l.mesh->nodes[0].radius;
            half = V3{r, r, r}, middle = l.mesh->nodes[0].center;
            break;
        }
        default: return false;
        }
        double lo[2] = {1e30, 1e30}, hi[2] = {-1e30, -1e30};
        bool whole = view.kind == View::Directional;
        for (int k = 0; k < 8 && !whole; ++k) {
            const V3 c{middle.x + (k & 1 ? half.x : -half.x), middle.y + (k & 2 ? half.y : -half.y), middle.z + (k & 4 ? half.z : -half.z)};
            const V3 p = xpu2::interactive::surface::add(turned ? L::rows(l.local2Render, c) : c, l.position);
            double x, y, far;
            if (!view.lift(p, x, y, far)) whole = true;  // (some of it is behind the camera)
            else {
                lo[0] = std::min(lo[0], x), lo[1] = std::min(lo[1], y), hi[0] = std::max(hi[0], x), hi[1] = std::max(hi[1], y);
                if (k < 4) o.corner[k ^ (k >> 1)][0] = x, o.corner[k ^ (k >> 1)][1] = y;  // (0, 1, 3, 2: in turn)
            }
        }
        if (whole) {
            o.x1 = w, o.y1 = h;
            return w > 0 && h > 0;
        }
        o.flat = l.type == L::Rect || l.type == L::Spot || l.type == L::Disk;
        const auto held = [](double v, unsigned most) { return unsigned(std::clamp(v, 0.0, double(most))); };
        o.x0 = held(std::floor(lo[0]) - 1, w), o.x1 = held(std::ceil(hi[0]) + 1, w), o.y0 = held(std::floor(lo[1]) - 1, h), o.y1 = held(std::ceil(hi[1]) + 1, h);
        return o.x0 < o.x1 && o.y0 < o.y1;
    }
};

}  // namespace rhea

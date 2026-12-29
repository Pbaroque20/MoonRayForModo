// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The light in a grid's broad reflections smoothed over their surfaces (ObjectWarp::wideGrid), a-trous: each node looked
// along a few directions of its lobe, those about it along the rest. Over one object, as far as its mirror directions part by
// about its lobe's width, not to another roughness or another depth.
//
// Eight nodes at a time (GCC's own vectors, as in rough_sky.h): every node looks at the same twenty-five places about it, so
// eight side by side read eight side by side. A node at a time this was 8 ms of a drag's step of 130 (Sponza, 208 x 208
// nodes, twelve threads). Each node's own arithmetic is the plain loop's, in its order: tests/test_rhea_wide_light.py.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <vector>

namespace rhea {

struct WideLight {
    typedef float F8 __attribute__((vector_size(32), aligned(4), may_alias));
    typedef std::int32_t I8 __attribute__((vector_size(32), aligned(4), may_alias));
    static constexpr int MostPasses = 6;
    static float turnOf(float rough) {  // of 1 - the mirror directions' cosine: exp(-turn * that), at a lobe's width (2 alpha) 1 / e
        const float alpha = std::clamp(rough * rough, 0.01f, 0.6f);
        return 0.5f / (alpha * alpha);
    }

    // The grid's nodes, each kind of number a row after another, with room about every row for the farthest node looked at.
    int gw = 0, gh = 0, side = 0, row = 0;
    std::vector<float> x, y, z, whole;    // its mirror direction, one long (whole 0: it has none)
    std::vector<float> rough, w, turn;    // turn: less than nothing (what expDown takes)
    std::vector<std::int32_t> obj;        // 0: no broad reflection there
    std::vector<float> light[3], next[3];

    // passes: how many the smoothing is to have. Every node is then to be set (or left out: none) before smooth().
    void lay(int width, int height, int passes) {
        gw = width, gh = height, side = passes > 0 ? 2 << (std::min(passes, MostPasses) - 1) : 0;
        row = (gw + 2 * side + 15) & ~7;
        const size_t n = size_t(row) * gh;
        for (std::vector<float>* v : {&x, &y, &z, &whole, &rough, &w, &turn, &light[0], &light[1], &light[2], &next[0], &next[1], &next[2]}) v->resize(n);
        obj.resize(n);
        // (The room beside the rows belongs to no object. What else is there is read, and never counted.)
        for (int j = 0; j < gh; ++j) {
            std::int32_t* o = &obj[size_t(j) * row];
            std::fill(o, o + side, 0), std::fill(o + side + gw, o + row, 0);
        }
    }
    size_t at(int i, int j) const { return size_t(j) * row + side + i; }
    void none(int i, int j) {
        const size_t k = at(i, j);
        obj[k] = 0, x[k] = y[k] = z[k] = whole[k] = rough[k] = w[k] = turn[k] = 0;
        for (int c = 0; c < 3; ++c) light[c][k] = 0;
    }
    void set(int i, int j, std::uint32_t object, const float back[3], float roughness, float depth, const float rgb[3]) {
        const size_t k = at(i, j);
        const float l = std::sqrt(back[0] * back[0] + back[1] * back[1] + back[2] * back[2]);
        whole[k] = l > 0 ? 1.0f : 0.0f, x[k] = l > 0 ? back[0] / l : 0.0f, y[k] = l > 0 ? back[1] / l : 0.0f, z[k] = l > 0 ? back[2] / l : 0.0f;
        rough[k] = roughness, w[k] = depth, turn[k] = -turnOf(roughness);
        std::memcpy(&obj[k], &object, sizeof object);
        for (int c = 0; c < 3; ++c) light[c][k] = rgb[c];
    }

    // (Not a template: a type loses its aligned(4) as a template's argument, and SSE's own moves then fault.)
    static const F8& eight(const std::vector<float>& v, size_t k) { return *reinterpret_cast<const F8*>(v.data() + k); }
    static const I8& eight(const std::vector<std::int32_t>& v, size_t k) { return *reinterpret_cast<const I8*>(v.data() + k); }
    static F8 kept(F8 v, I8 where) { return F8(I8(v) & where); }
    static F8 magnitude(F8 v) { return F8(I8(v) & 0x7fffffff); }
    // e to the x of x to 0, to 1.4e-4 of it (Windows' own is a call).
    static F8 expDown(F8 v) {
        const F8 zero = {};
        const F8 t = kept(v, v < zero) * 1.44269504f;
        const I8 low = I8(t > -23.1f), i = (__builtin_convertvector(kept(t, low), I8)) - 1;
        const F8 f = kept(t, low) - __builtin_convertvector(i, F8), whole2 = F8((i + 127) << 23);
        return kept(whole2 * (1.0f + f * (0.696f + f * (0.224138275f + f * 0.079861725f))), low & I8(v > -16.0f));
    }

    // Row j of one pass, from light into next.
    void line(int j, int pass) {
        static constexpr float H[5] = {0.0625f, 0.25f, 0.375f, 0.25f, 0.0625f};
        const int step = 1 << pass;
        const F8 zero = {};
        for (int i = 0; i < gw; i += 8) {
            const size_t k = at(i, j);
            const I8 o = eight(obj, k), on = o != 0;
            const F8 ox = eight(x, k), oy = eight(y, k), oz = eight(z, k), oall = eight(whole, k), orough = eight(rough, k);
            const F8 ow = eight(w, k), oturn = eight(turn, k), deep = 0.15f * ow;
            F8 r = {}, g = {}, b = {}, all = {};
            for (int dy = -2; dy <= 2; ++dy) {
                const int jj = j + dy * step;
                if (jj < 0 || jj >= gh) continue;
                for (int dx = -2; dx <= 2; ++dx) {
                    const size_t q = size_t(jj) * row + size_t(side + i + dx * step);
                    const I8 like = I8(eight(obj, q) == o) & I8(magnitude(eight(rough, q) - orough) <= 0.12f) & I8(magnitude(eight(w, q) - ow) <= deep);
                    // (1 less their directions' cosine; none where one has no direction)
                    const F8 apart = eight(whole, q) * oall - (eight(x, q) * ox + eight(y, q) * oy + eight(z, q) * oz);
                    const F8 weight = kept(H[dx + 2] * H[dy + 2] * expDown(oturn * apart), like);
                    r += weight * eight(light[0], q), g += weight * eight(light[1], q), b += weight * eight(light[2], q), all += weight;
                }
            }
            const I8 some = on & I8(all > zero);
            const F8 by = F8((I8(all) & some) | (I8(zero + 1.0f) & ~some));
            const F8 made[3] = {r / by, g / by, b / by};
            for (int c = 0; c < 3; ++c) {
                const F8 had = eight(light[c], k), is = F8((I8(made[c]) & some) | (I8(had) & ~some));
                std::memcpy(next[c].data() + k, &is, sizeof is);
            }
        }
    }
    // rows(count, each): each(j) for every row, over the caller's threads.
    template <class Rows>
    void smooth(int passes, const Rows& rows) {
        for (int pass = 0; pass < std::min(passes, MostPasses); ++pass) {
            rows(gh, [&](size_t j) { line(int(j), pass); });
            for (int c = 0; c < 3; ++c) light[c].swap(next[c]);
        }
    }
};

}  // namespace rhea

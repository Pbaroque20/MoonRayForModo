// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// What the haze, the dust and the filters of a dwVintageCamera's lens spread over a picture (rhea/DESIGN.md 62, 63). Traced ray by
// ray it is a grain that hardly ends where a lamp is in the picture: one ray in several hundred meets the lamp, and that one is
// a few hundred times as bright as white. Realtime's rays go straight through the glass instead (lenstrace::Table::clear), and
// what the lens spreads is worked out here from the picture they give. It goes far (lens_view.h says where to), so a coarse
// picture tells it: every cell's light, sent to every other cell, laid over the picture smoothly. What lies beside the picture is
// taken for what its edge has, without its lamps.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <vector>
#include "lens_view.h"

namespace rhea {

class LensGlow {
public:
    enum { Most = 32 };  // cells along the picture's longer side

    // The cells for a picture as the clean glass gives it (step floats a pixel, its colour first), v the lens as it is over it.
    // each(n, f): f(0) to f(n - 1), on any threads. False: this camera's lens spreads nothing.
    template <class Each>
    bool of(const LensFrame& v, const float* color, size_t step, unsigned w, unsigned h, const Each& each) {
        if (!ready(v, w, h)) return false;
        each(size_t(gh), [&](size_t j) {
            const unsigned y0 = unsigned(j) * size, y1 = std::min(h, y0 + size);
            for (unsigned i = 0; i < gw; ++i) {
                const unsigned x0 = i * size, x1 = std::min(w, x0 + size);
                float sum[3] = {};
                for (unsigned y = y0; y < y1; ++y) {
                    const float* p = color + (size_t(y) * w + x0) * step;
                    for (unsigned x = x0; x < x1; ++x, p += step) {
                        // (A pixel that is no number tells nothing: it would be one everywhere.)
                        const float all = p[0] + p[1] + p[2];
                        if (all > 0 && all < 1e30f) sum[0] += p[0], sum[1] += p[1], sum[2] += p[2];
                    }
                }
                take(j * gw + i, sum);
            }
        });
        spread(each);
        return true;
    }

    // The same in steps, for a picture that stays on the graphics card (MoonLightIPR's drags: moonlightipr/src/picture/picture.cu). The cells for
    // it: size pixels a side, across x down of them. False: this camera's lens spreads nothing.
    bool ready(const LensFrame& v, unsigned w, unsigned h) {
        const LensView* lens = v.glass.get();
        if (!lens || !lens->spreads || !w || !h) return false;
        lay(v, *lens, w, h);
        return true;
    }
    unsigned cell() const { return size; }
    unsigned across() const { return gw; }
    unsigned down() const { return gh; }
    // What of the picture's own light stays where it is, and what is laid over it from the light of each cell, added up over its pixels
    // (three floats a cell): as many again, between the cells' middles as row lays them.
    const float* stays() const { return kept; }
    template <class Each>
    const float* laid(const float* sums, const Each& each) {
        for (size_t cell = 0; cell < size_t(gw) * gh; ++cell) take(cell, sums + cell * 3);
        spread(each);
        return more.data();
    }

    // A row of the picture as the lens leaves it (three floats a pixel), from that row of the clean one.
    void row(unsigned y, const float* clean, size_t step, float* out) const {
        const float at = std::clamp((float(y) + 0.5f) / float(size) - 0.5f, 0.0f, float(gh - 1));
        const unsigned j = std::min(unsigned(at), gh > 1 ? gh - 2 : 0u), next = gh > 1 ? 1u : 0u;
        const float f = at - float(j);
        const float *a = &more[size_t(j) * gw * 3], *b = a + size_t(next) * gw * 3;
        float line[(Most + 1) * 3];  // the cells at this row's height
        for (unsigned k = 0; k < gw * 3; ++k) line[k] = a[k] + f * (b[k] - a[k]);
        std::copy_n(&line[(gw - 1) * 3], 3, &line[gw * 3]);
        for (unsigned x = 0; x < width; ++x, out += 3, clean += step) {
            const float* l = &line[size_t(left[x]) * 3];
            const float g = way[x];
            for (int c = 0; c < 3; ++c) out[c] = clean[c] * kept[c] + l[c] + g * (l[3 + c] - l[c]);
        }
    }

private:
    unsigned size = 0, gw = 0, gh = 0, width = 0, height = 0, number = 0;  // a cell's pixels; the cells; what they were laid for
    double axis[3] = {};
    float kept[3] = {1, 1, 1};  // of the clean picture's light, what stays where it is
    std::vector<float> kernel[3], lit[3], more, way;
    std::vector<float> through, part, none;  // what the glass alone lets through at a cell; how much of one it is, past the hood; what lands from beside the picture
    std::vector<unsigned> left;
    std::vector<size_t> edge;

    // A cell's light as it comes to the glass, past the hood, times how much of a cell it is: none where the lens lets next to nothing
    // through (part).
    void take(size_t cell, const float* sum) {
        const float* much = &through[cell * 3];
        for (int c = 0; c < 3; ++c) {
            const float mean = part[cell] > 0 ? sum[c] * kept[c] / (float(size * size) * much[c]) : 0.0f;
            lit[c][cell] = mean > 0 && mean < 1e30f ? mean : 0.0f;
        }
    }

    // Every cell's light sent to every other.
    template <class Each>
    void spread(const Each& each) {
        const size_t cells = size_t(gw) * gh;
        const auto bright = [&](size_t k) { return 0.2126f * lit[0][k] + 0.7152f * lit[1][k] + 0.0722f * lit[2][k]; };
        // Beside the picture: its edge's cells, those more than twice as bright as the one in the middle of them all left out.
        float beside[3] = {};
        edge.clear();
        const auto lum = [&](size_t k) { return bright(k) / part[k]; };
        for (size_t k = 0; k < cells; ++k) {
            const size_t i = k % gw, j = k / gw;
            if (part[k] > 0.05f && (i == 0 || j == 0 || i + 1 == gw || j + 1 == gh)) edge.push_back(k);
        }
        if (!edge.empty()) {
            std::nth_element(edge.begin(), edge.begin() + std::ptrdiff_t(edge.size() / 2), edge.end(), [&](size_t a, size_t b) { return lum(a) < lum(b); });
            const float limit = 2.0f * lum(edge[edge.size() / 2]);
            float all = 0;
            for (size_t k : edge)
                if (lum(k) <= limit) {
                    all += part[k];
                    for (int c = 0; c < 3; ++c) beside[c] += lit[c][k];
                }
            for (int c = 0; c < 3; ++c) beside[c] = all > 0 ? beside[c] / all : 0.0f;
        }
        each(size_t(gh), [&](size_t j) {
            float sum[Most + 1];
            for (int c = 0; c < 3; ++c) {
                land(kernel[c], lit[c], j, sum);
                for (size_t i = 0; i < gw; ++i) more[(j * gw + i) * 3 + c] = through[(j * gw + i) * 3 + c] * (sum[i] + none[(j * gw + i) * 3 + c] * beside[c]);
            }
        });
    }

    // What a row of cells has of the light of them all.
    void land(const std::vector<float>& kernel, const std::vector<float>& from, size_t row, float* sum) const {
        const size_t across = 2 * size_t(gw) - 1;
        std::fill_n(sum, size_t(gw), 0.0f);
        for (size_t j = 0; j < gh; ++j)
            for (size_t i = 0; i < gw; ++i) {
                const float light = from[j * gw + i];
                if (!(light > 0)) continue;
                const float* k = &kernel[(row + gh - 1 - j) * across + (gw - 1 - i)];
                for (size_t to = 0; to < gw; ++to) sum[to] += k[to] * light;
            }
    }

    // The cells, how the lens dims each, and what of a cell's light lands in one so many to the side and so many down. Kept while
    // the lens and the picture's size stay.
    void lay(const LensFrame& v, const LensView& lens, unsigned w, unsigned h) {
        const double now[3] = {v.slope2(1, 0), v.slope2(0, 1), v.slope2(1, 1)};
        if (number == lens.number && width == w && height == h && std::equal(now, now + 3, axis)) return;
        number = lens.number, width = w, height = h, std::copy_n(now, 3, axis), std::copy_n(lens.kept, 3, kept);
        size = std::max(1u, (std::max(w, h) + Most - 1) / Most), gw = (w + size - 1) / size, gh = (h + size - 1) / size;
        const size_t cells = size_t(gw) * gh, across = 2 * size_t(gw) - 1, down = 2 * size_t(gh) - 1;
        for (auto& l : lit) l.assign(cells, 0.0f);
        part.assign(cells, 0.0f), through.assign(cells * 3, 0.0f), none.assign(cells * 3, 0.0f), more.assign(cells * 3, 0.0f);
        for (size_t k = 0; k < cells; ++k) {
            const double x = (double(k % gw) + 0.5) * size, y = (double(k / gw) + 0.5) * size;
            float much[3] = {1, 1, 1};
            const float* open = &through[k * 3];
            v.dims(x, y, much), v.dimsOpen(x, y, &through[k * 3]);
            const double wide = std::min<double>(w, (k % gw + 1.0) * size) - double(k % gw) * size, high = std::min<double>(h, (k / gw + 1.0) * size) - double(k / gw) * size;
            if (std::min({open[0], open[1], open[2]}) > 0.01f) part[k] = std::clamp(much[1] / open[1], 0.0f, 1.0f) * float(wide * high / (double(size) * size));
        }
        left.resize(w), way.resize(w);
        for (unsigned x = 0; x < w; ++x) {
            const float at = std::clamp((float(x) + 0.5f) / float(size) - 0.5f, 0.0f, float(gw - 1));
            left[x] = std::min(unsigned(at), gw > 1 ? gw - 2 : 0u), way[x] = at - float(left[x]);
        }
        const double skew = 0.5 * (now[2] - now[0] - now[1]), area = std::sqrt(std::max(0.0, now[0] * now[1] - skew * skew)) * size * size;
        for (auto& k : kernel) k.assign(across * down, 0.0f);
        for (size_t j = 0; j < down; ++j)
            for (size_t i = 0; i < across; ++i) {
                const double dx = double(i) - (double(gw) - 1), dy = double(j) - (double(gh) - 1);
                const int parts = std::fabs(dx) < 2.5 && std::fabs(dy) < 2.5 ? 12 : 2;
                double sum[3] = {};
                for (int k = 0; k < parts * parts; ++k) {
                    float lands[3];
                    lens.lands(v.slope2((dx + (k % parts + 0.5) / parts - 0.5) * size, (dy + (k / parts + 0.5) / parts - 0.5) * size), lands);
                    for (int c = 0; c < 3; ++c) sum[c] += lands[c];
                }
                for (int c = 0; c < 3; ++c) kernel[c][j * across + i] = float(sum[c] * area / (parts * parts));
            }
        for (int c = 0; c < 3; ++c)
            for (size_t j = 0; j < gh; ++j) {
                float sum[Most + 1];
                land(kernel[c], part, j, sum);
                for (size_t i = 0; i < gw; ++i) none[(j * gw + i) * 3 + c] = std::max(0.0f, lens.aside[c] - sum[i]);
            }
    }
};

}  // namespace rhea

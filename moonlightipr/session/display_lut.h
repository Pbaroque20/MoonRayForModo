// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The kit's display transform as a table (display_table.py), applied to a followed drag's pictures here: they are sent
// ready to draw (8-bit RGBA, rows top to bottom), so the kit shows them without converting them, one turn of Modo's
// event loop a picture rather than two (the user's drags, 2026-12-16: about 105 ms a picture, of which the conversion
// itself was 25 ms). The table is made by the kit's own display processor from a lattice of colours, so at its points it
// is the display transform itself; between them it is interpolated. A picture at rest is still converted whole.
//
// File: "MLT1", the lattice's size n (uint32), the shaper's k and top (floats), then n^3 RGBA bytes, red fastest. A
// value v is looked up at log2(1 + k v) / log2(1 + k top), so that the darks have their share of the lattice.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <string>
#include <thread>
#include <vector>
#ifdef __SSE4_1__
#include <smmintrin.h>
#endif

class DisplayTable {
    uint32_t n = 0;
    float k = 0, scale = 0;
    std::vector<uint8_t> rgba;
    std::string loaded;     // the file read, so that it is not read again with every scene
    uint64_t which = 0;     // a number of its own for each table read

    float shaped(float v) const {
        if (!(v > 0)) return 0.0f;     // negatives and NaN: black, as the display processor clamps them
        return std::min(1.0f, std::log2(1.0f + k * v) * scale) * float(n - 1);
    }

public:
    bool ready() const { return n >= 2; }
    void clear() { n = 0; rgba.clear(); loaded.clear(); }

    bool holds(const std::string& path) const { return ready() && path == loaded; }

    // What a row of many pixels at once needs of it (vintage/film_picture.ispc): the lattice, its size, the shaper's k, and
    // the places of the lattice one unit of ln(1 + k v) is.
    const uint8_t* colors() const { return rgba.data(); }
    uint32_t size() const { return n; }
    float shaper() const { return k; }
    float steps() const { return scale * float(n - 1) * 1.442695041f; }
    // And what a card's program needs beside them (Renderer::readDrawn): the side of the lattice one step of log2 is, and which table it is.
    float across() const { return scale; }
    uint64_t number() const { return which; }

    // Loads the table at path; false (and none loaded) where it cannot be read.
    bool load(const std::string& path) {
        if (ready() && path == loaded) return true;
        std::ifstream in(std::filesystem::u8path(path), std::ios::binary);     // (paths come as UTF-8)
        return read(in, path);
    }
    // The table of a file already opened, path its name.
    bool read(std::istream& in, const std::string& path) {
        clear();
        char tag[4];
        uint32_t size = 0;
        float shaperK = 0, top = 0;
        if (!in.read(tag, 4) || std::memcmp(tag, "MLT1", 4) != 0) return false;
        if (!in.read(reinterpret_cast<char*>(&size), 4) || !in.read(reinterpret_cast<char*>(&shaperK), 4) ||
            !in.read(reinterpret_cast<char*>(&top), 4)) return false;
        if (size < 2 || size > 129 || !(shaperK > 0) || !(top > 0)) return false;
        std::vector<uint8_t> table(size_t(size) * size * size * 4);
        if (!in.read(reinterpret_cast<char*>(table.data()), std::streamsize(table.size()))) return false;
        rgba.swap(table);
        static uint64_t tables = 0;
        which = ++tables;
        n = size;
        loaded = path;
        k = shaperK;
        scale = 1.0f / std::log2(1.0f + shaperK * top);
        return true;
    }

    // One row, for a caller with threads of its own (XPU2's session): the first three of every stride floats, to RGBA bytes.
    // As apply, but its logarithm a polynomial (the library's is a call for each channel, most of the time a picture takes).
    void row(const float* px, size_t stride, unsigned width, uint8_t* to) const {
        const float most = float(n - 1), step = scale * most;
        const size_t up = size_t(n) * 4, deep = up * n;
#ifdef __SSE4_1__
        const __m128 one = _mm_set1_ps(1.0f), ks = _mm_set1_ps(k), steps = _mm_set1_ps(step), mosts = _mm_set1_ps(most), half = _mm_set1_ps(0.5f);
        const __m128i lasts = _mm_set1_epi32(int(n - 2)), bias = _mm_set1_epi32(127), low = _mm_set1_epi32(0x7fffff);
        const __m128i sizes = _mm_set_epi32(0, int(deep), int(up), 4);
        auto colour = [](const uint8_t* q) {
            int four;
            std::memcpy(&four, q, 4);
            return _mm_cvtepi32_ps(_mm_cvtepu8_epi32(_mm_cvtsi32_si128(four)));
        };
        auto between = [](__m128 a, __m128 b, __m128 f) { return _mm_add_ps(a, _mm_mul_ps(_mm_sub_ps(b, a), f)); };
        for (unsigned x = 0; x < width; ++x, px += stride, to += 4) {
            // (Negatives and NaN: black, the maximum's second value where one is no number.)
            const __m128 v = _mm_add_ps(one, _mm_mul_ps(ks, _mm_max_ps(_mm_set_ps(0.0f, px[2], px[1], px[0]), _mm_setzero_ps())));
            const __m128i bits = _mm_castps_si128(v);
            const __m128 m = _mm_or_ps(_mm_castsi128_ps(_mm_and_si128(bits, low)), one);
            __m128 p = _mm_set1_ps(Log[5]);
            for (int d = 4; d >= 0; --d) p = _mm_add_ps(_mm_mul_ps(p, m), _mm_set1_ps(Log[d]));
            const __m128 log = _mm_add_ps(_mm_cvtepi32_ps(_mm_sub_epi32(_mm_srli_epi32(bits, 23), bias)), _mm_mul_ps(p, _mm_sub_ps(m, one)));
            const __m128 s = _mm_max_ps(_mm_min_ps(_mm_mul_ps(log, steps), mosts), _mm_setzero_ps());
            const __m128i at = _mm_min_epi32(_mm_cvttps_epi32(s), lasts), places = _mm_mullo_epi32(at, sizes);
            const __m128 part = _mm_sub_ps(s, _mm_cvtepi32_ps(at));
            const __m128i pairs = _mm_add_epi32(places, _mm_shuffle_epi32(places, 0x4e));
            const uint8_t* from = &rgba[size_t(_mm_cvtsi128_si32(_mm_add_epi32(pairs, _mm_shuffle_epi32(pairs, 0xb1))))];
            const __m128 fr = _mm_shuffle_ps(part, part, 0x00), fg = _mm_shuffle_ps(part, part, 0x55), fb = _mm_shuffle_ps(part, part, 0xaa);
            auto along = [&](const uint8_t* q) { return between(colour(q), colour(q + 4), fr); };
            const __m128 all = between(between(along(from), along(from + up), fg), between(along(from + deep), along(from + deep + up), fg), fb);
            const __m128i whole = _mm_cvttps_epi32(_mm_add_ps(all, half));
            const int four = _mm_cvtsi128_si32(_mm_packus_epi16(_mm_packus_epi32(whole, whole), whole));
            std::memcpy(to, &four, 4);
            to[3] = 255;
        }
#else
        for (unsigned x = 0; x < width; ++x, px += stride, to += 4) {
            unsigned at[3];
            float part[3];
            for (int c = 0; c < 3; ++c) {
                const float v = px[c] > 0 ? 1.0f + k * px[c] : 1.0f;    // negatives and NaN: black
                uint32_t bits, mantissa;
                std::memcpy(&bits, &v, 4);
                mantissa = (bits & 0x7fffffu) | 0x3f800000u;
                float m, p = Log[5];
                std::memcpy(&m, &mantissa, 4);
                for (int d = 4; d >= 0; --d) p = p * m + Log[d];
                const float s = std::max(0.0f, std::min((float(int(bits >> 23) - 127) + p * (m - 1.0f)) * step, most));
                at[c] = std::min(unsigned(s), n - 2), part[c] = s - float(at[c]);
            }
            const uint8_t* from = &rgba[at[2] * deep + at[1] * up + size_t(at[0]) * 4];
            for (int c = 0; c < 3; ++c) {
                auto along = [&](const uint8_t* q) { return float(q[c]) + (float(q[c + 4]) - float(q[c])) * part[0]; };
                const float c00 = along(from), c10 = along(from + up), c01 = along(from + deep), c11 = along(from + deep + up);
                const float c0 = c00 + (c10 - c00) * part[1], c1 = c01 + (c11 - c01) * part[1];
                to[c] = uint8_t(c0 + (c1 - c0) * part[2] + 0.5f);
            }
            to[3] = 255;
        }
#endif
    }
    // log2(m) / (m - 1) for m of 1 to 2, to 4e-6.
    static constexpr float Log[6] = {3.1157899f, -3.3241990f, 2.5988452f, -1.2315303f, 3.1821337e-1f, -3.4436006e-2f};

    // rgb (floats, rows bottom to top as the renderer reads them) to out (RGBA bytes, rows top to bottom), on every core.
    void apply(const float* rgb, unsigned width, unsigned height, uint8_t* out) const {
        const unsigned cores = std::max(1u, std::thread::hardware_concurrency());
        auto rows = [&](unsigned first, unsigned last) {
            for (unsigned y = first; y < last; ++y) {
                const float* source = rgb + size_t(height - 1 - y) * width * 3;
                uint8_t* target = out + size_t(y) * width * 4;
                for (unsigned x = 0; x < width; ++x) {
                    const float r = shaped(source[x * 3]), g = shaped(source[x * 3 + 1]), b = shaped(source[x * 3 + 2]);
                    const unsigned r0 = std::min(unsigned(r), n - 2), g0 = std::min(unsigned(g), n - 2), b0 = std::min(unsigned(b), n - 2);
                    const float fr = r - float(r0), fg = g - float(g0), fb = b - float(b0);
                    for (int c = 0; c < 3; ++c) {
                        auto at = [&](unsigned i, unsigned j, unsigned l) {
                            return float(rgba[((size_t(l) * n + j) * n + i) * 4 + c]);
                        };
                        const float c00 = at(r0, g0, b0) + (at(r0 + 1, g0, b0) - at(r0, g0, b0)) * fr;
                        const float c10 = at(r0, g0 + 1, b0) + (at(r0 + 1, g0 + 1, b0) - at(r0, g0 + 1, b0)) * fr;
                        const float c01 = at(r0, g0, b0 + 1) + (at(r0 + 1, g0, b0 + 1) - at(r0, g0, b0 + 1)) * fr;
                        const float c11 = at(r0, g0 + 1, b0 + 1) + (at(r0 + 1, g0 + 1, b0 + 1) - at(r0, g0 + 1, b0 + 1)) * fr;
                        const float c0 = c00 + (c10 - c00) * fg, c1 = c01 + (c11 - c01) * fg;
                        target[x * 4 + c] = uint8_t(std::clamp(c0 + (c1 - c0) * fb + 0.5f, 0.0f, 255.0f));
                    }
                    target[x * 4 + 3] = 255;
                }
            }
        };
        if (cores == 1 || height < 64) { rows(0, height); return; }
        std::vector<std::thread> workers;
        const unsigned band = (height + cores - 1) / cores;
        for (unsigned first = 0; first < height; first += band) workers.emplace_back(rows, first, std::min(height, first + band));
        for (std::thread& worker : workers) worker.join();
    }
};

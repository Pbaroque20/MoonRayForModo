#pragma once
// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// How deep what each pixel of a drag's picture shows lies, handed over after the picture itself (modo_shared_image.h, its key
// display8z_...), for the kit's preview to move the picture on with the camera while the next one is drawn (moved_picture.py). And of a picture at
// rest once, by itself (its key depths8z_...), for the first picture of the drag that may follow.
//
// This, and then width x height numbers of two bytes, rows top to bottom as the picture's: one over the depth along the view, as a share of
// nearest (65535: as near as that or nearer; 0: nothing is there, the environment). By one over the depth, for that is what a pixel moves by as
// the camera does: a step of these numbers is the same small part of a pixel's way wherever it lies. Each is that of the nearest of a pixel and
// the eight about it: a pixel right beside something nearer has some of its colour (the picture's edges are smooth), and is to go with it, else
// it stays behind as a dotted line. As large as the picture, or smaller.
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <vector>

struct PictureDepths {
    std::uint32_t width = 0, height = 0;
    float nearest = 0;          // one over the depth that 65535 stands for
    std::uint32_t none = 0;

    static std::size_t bytes(std::uint32_t width, std::uint32_t height) { return sizeof(PictureDepths) + std::size_t(width) * height * 2; }
    // What 65535 is to stand for, from some of the picture's numbers (one over each depth, 0 where nothing is): as near as all but one in two
    // hundred. A thing right before the camera would take the room of all the others.
    static float closest(std::vector<float>& some) {
        some.erase(std::remove_if(some.begin(), some.end(), [](float v) { return !(v > 0) || !std::isfinite(v); }), some.end());
        if (some.empty()) return 0;
        const std::size_t at = some.size() - 1 - some.size() / 200;
        std::nth_element(some.begin(), some.begin() + std::ptrdiff_t(at), some.end());
        return some[at];
    }
    // Those of a picture whose depths are there as they are (depth(pixel), a row after another from the picture's last; 0 or less: nothing is there),
    // rows(count, work) giving its rows to threads.
    template <class Depth, class Rows>
    static void write(void* to, std::uint32_t width, std::uint32_t height, const Depth& depth, const Rows& rows) {
        const std::size_t pixels = std::size_t(width) * height, count = std::min<std::size_t>(4096, pixels);
        const auto inverse = [&](std::size_t i) {
            const float d = depth(i);
            return d > 1e-6f && d < 1e15f ? 1.0f / d : 0.0f;
        };
        std::vector<float> some(count);
        for (std::size_t k = 0; k < count; ++k) some[k] = inverse(k * pixels / count);
        PictureDepths head;
        head.width = width, head.height = height, head.nearest = closest(some);
        *static_cast<PictureDepths*>(to) = head;
        std::uint16_t* const numbers = reinterpret_cast<std::uint16_t*>(static_cast<char*>(to) + sizeof(PictureDepths));
        static thread_local std::vector<std::uint16_t> kept;
        kept.resize(pixels);
        std::uint16_t* const own = kept.data();
        // Each row, the nearest of three side by side; and then of three such rows.
        rows(height, [&](std::size_t top) {
            const std::size_t from = (height - 1 - top) * width;
            std::uint16_t* const row = own + top * width;
            // (Each number by itself, then the nearest of three: several at a time, where a chain from each to the next took them one by one.)
            static thread_local std::vector<std::uint16_t> alone;
            alone.assign(std::size_t(width) + 2, 0);
            std::uint16_t* const at = alone.data() + 1;
            const float by = head.nearest > 0 ? 65535.0f / head.nearest : 0.0f;
            for (std::size_t x = 0; x < width; ++x) {
                const float d = depth(from + x), share = by / d + 0.5f;
                at[x] = std::uint16_t(int(d > 1e-6f && d < 1e15f ? (share < 65535.0f ? share : 65535.0f) : 0.0f));
            }
            for (std::size_t x = 0; x < width; ++x) row[x] = std::max(at[x], std::max(at[x - 1], at[x + 1]));
        });
        rows(height, [&](std::size_t top) {
            const std::uint16_t *row = own + top * width, *above = top ? row - width : row, *below = top + 1 < height ? row + width : row;
            std::uint16_t* const out = numbers + top * width;
            for (std::size_t x = 0; x < width; ++x) out[x] = std::max(row[x], std::max(above[x], below[x]));
        });
    }
    static std::uint16_t number(float inverse, float nearest) {
        const float share = nearest > 0 && inverse > 0 ? inverse / nearest * 65535.0f + 0.5f : 0.0f;
        return std::uint16_t(share < 65535.0f ? share : 65535.0f);
    }
};
static_assert(sizeof(PictureDepths) == 16, "as the kit reads it");

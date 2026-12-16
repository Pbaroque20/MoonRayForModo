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
#include <fstream>
#include <string>
#include <thread>
#include <vector>

class DisplayTable {
    uint32_t n = 0;
    float k = 0, scale = 0;
    std::vector<uint8_t> rgba;
    std::string loaded;     // the file read, so that it is not read again with every scene

    float shaped(float v) const {
        if (!(v > 0)) return 0.0f;     // negatives and NaN: black, as the display processor clamps them
        return std::min(1.0f, std::log2(1.0f + k * v) * scale) * float(n - 1);
    }

public:
    bool ready() const { return n >= 2; }
    void clear() { n = 0; rgba.clear(); loaded.clear(); }

    // Loads the table at path; false (and none loaded) where it cannot be read.
    bool load(const std::string& path) {
        if (ready() && path == loaded) return true;
        clear();
        std::ifstream in(path, std::ios::binary);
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
        n = size;
        loaded = path;
        k = shaperK;
        scale = 1.0f / std::log2(1.0f + shaperK * top);
        return true;
    }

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

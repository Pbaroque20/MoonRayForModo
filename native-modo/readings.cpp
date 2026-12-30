// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// A finished render's noise and samples (xpu2/interactive/readings_core.h) out of the two files MoonRay wrote of it, for the
// Diagnostics of the preview window (moonray_modo/render_noise.py): 0.13 s for 1920 by 1080 pixels here, where the kit's image
// tool, which does the same where this cannot, takes a second. XPU2 hands its own over as it ends a render.
//
// Of OpenEXR's files only the kind the kit asks MoonRay for is read: one part of scan lines, in floats or halves, not
// compressed or as zip has it. Nothing of Modo's is asked.
#include "../xpu2/interactive/readings_core.h"
#include <libdeflate.h>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <memory>
#include <string>

namespace {

float fromHalf(std::uint16_t h) {
    const std::uint32_t sign = std::uint32_t(h & 0x8000) << 16, exponent = (h >> 10) & 31, fraction = h & 1023;
    std::uint32_t bits = sign;
    if (exponent == 31) bits |= 0x7f800000u | fraction << 13;
    else if (exponent) bits |= (exponent + 112) << 23 | fraction << 13;
    else if (fraction) {
        const float small = std::ldexp(float(fraction), -24);
        return sign ? -small : small;
    }
    float v;
    std::memcpy(&v, &bits, 4);
    return v;
}

// A file's bytes in turn; what would go past its end is nothing, and says so (whole).
struct Bytes {
    const std::vector<unsigned char>& held;
    std::size_t at = 0;
    bool whole = true;
    template <class T>
    T take() {
        T v{};
        if (at + sizeof v > held.size()) whole = false;
        else std::memcpy(&v, &held[at], sizeof v), at += sizeof v;
        return v;
    }
    std::string word() {
        std::string found;
        for (char c; whole && (c = take<char>());) found += c;
        return found;
    }
};

struct Picture {
    struct Channel {
        std::string name;
        int size;                    // of a number, in bytes: a half's or a float's
        std::size_t place;           // in a line
    };
    std::vector<unsigned char> file;
    std::vector<Channel> channels;
    std::vector<std::uint64_t> blocks;
    int left = 0, top = 0, wide = 0, high = 0, lines = 1;   // lines: how many a block has
    std::size_t line = 0;                                   // the bytes of one
    bool packed = false;

    bool open(const wchar_t* path) {
        std::FILE* in = _wfopen(path, L"rb");
        if (!in) return false;
        _fseeki64(in, 0, SEEK_END);
        const long long size = _ftelli64(in);
        _fseeki64(in, 0, SEEK_SET);
        bool all = size > 8;
        if (all) file.resize(std::size_t(size)), all = std::fread(file.data(), 1, file.size(), in) == file.size();
        std::fclose(in);
        return all && head();
    }

    bool head() {
        Bytes from{file};
        // (Its version, 2, with nothing said of tiles, depth or parts; long names are none of its kinds.)
        if (from.take<std::uint32_t>() != 20000630u || (from.take<std::uint32_t>() & ~0x400u) != 2u) return false;
        int right = -1, bottom = -1;
        for (std::string name; from.whole && !(name = from.word()).empty();) {
            from.word();
            const std::int32_t size = from.take<std::int32_t>();
            const std::size_t next = from.at + std::size_t(size);
            if (size < 0 || next > file.size()) return false;
            if (name == "channels") {
                for (std::string channel; from.whole && !(channel = from.word()).empty();) {
                    const std::int32_t kind = from.take<std::int32_t>();
                    from.take<std::uint32_t>();
                    const std::int32_t x = from.take<std::int32_t>(), y = from.take<std::int32_t>();
                    if (kind < 0 || kind > 2 || x != 1 || y != 1) return false;
                    channels.push_back({channel, kind == 1 ? 2 : 4, line});
                    if (!kind) channels.back().name.clear();   // whole numbers: none that are asked for
                    line += std::size_t(channels.back().size);
                }
            } else if (name == "compression") {
                const int kind = from.take<unsigned char>();   // none, or zip by one line or by sixteen
                if (kind != 0 && kind != 2 && kind != 3) return false;
                packed = kind != 0;
                lines = kind == 3 ? 16 : 1;
            } else if (name == "dataWindow") {
                left = from.take<std::int32_t>();
                top = from.take<std::int32_t>();
                right = from.take<std::int32_t>();
                bottom = from.take<std::int32_t>();
            }
            from.at = next;
        }
        const long long across = (long long)right - left + 1, up = (long long)bottom - top + 1;
        if (!from.whole || across < 1 || up < 1 || across > 65536 || up > 65536 || !line) return false;
        wide = int(across);
        high = int(up);
        for (Channel& c : channels) c.place *= std::size_t(wide);
        line *= std::size_t(wide);
        for (int k = 0; k < (high + lines - 1) / lines; ++k) blocks.push_back(from.take<std::uint64_t>());
        return from.whole;
    }

    const Channel* channel(const char* name) const {
        for (const Channel& c : channels)
            if (c.name == name) return &c;
        return nullptr;
    }

    // A block's lines, unpacked.
    bool block(std::size_t k, libdeflate_decompressor* tool, std::vector<unsigned char>& out, std::vector<unsigned char>& room) const {
        const std::size_t bytes = line * std::size_t(std::min(lines, high - int(k) * lines));
        if (blocks[k] > file.size() || file.size() - blocks[k] < 8) return false;
        std::int32_t head[2];
        std::memcpy(head, &file[blocks[k]], 8);
        const unsigned char* from = &file[blocks[k]] + 8;
        if (head[0] != top + int(k) * lines || head[1] < 0 || std::size_t(head[1]) > file.size() - blocks[k] - 8) return false;
        out.resize(bytes);
        if (std::size_t(head[1]) == bytes) {   // (what zip would not have made smaller is written as it is)
            std::memcpy(out.data(), from, bytes);
            return true;
        }
        if (!packed) return false;
        room.resize(bytes);
        std::size_t made = 0;
        if (libdeflate_zlib_decompress(tool, from, std::size_t(head[1]), room.data(), bytes, &made) != LIBDEFLATE_SUCCESS || made != bytes) return false;
        // Each byte as its difference from the one before, and every second one of them after all the others.
        for (std::size_t i = 1; i < bytes; ++i) room[i] = (unsigned char)(room[i - 1] + room[i] - 128);
        const unsigned char *even = room.data(), *odd = even + (bytes + 1) / 2;
        for (std::size_t i = 0; i < bytes; ++i) out[i] = i & 1 ? odd[i / 2] : even[i / 2];
        return true;
    }

    // A channel's numbers in one line of a block.
    void numbers(const Channel& c, const unsigned char* row, float* out, int apart) const {
        const unsigned char* at = row + c.place;
        for (int x = 0; x < wide; ++x, at += c.size) {
            if (c.size == 4) std::memcpy(&out[x * apart], at, 4);
            else {
                std::uint16_t h;
                std::memcpy(&h, at, 2);
                out[x * apart] = fromHalf(h);
            }
        }
    }
};

}  // namespace

// beauty, readings: the picture and the file with its samples ("weight") and every second one of them ("beauty_aux"), of a render
// of width by height. errors, taken: written, the two small pictures of readings_core.h, fine dots across a spot. Returns 1, or 0 for
// files of another kind, which are the image tool's to read.
extern "C" __declspec(dllexport) int MR_render_dots(const wchar_t* beauty, const wchar_t* readings, int width, int height, int fine, float* errors,
                                                    float* taken) {
    if (width < 1 || height < 1 || (fine != 1 && fine != 2 && fine != 4)) return 0;
    try {
        Picture picture, known;
        if (!picture.open(beauty) || !known.open(readings)) return 0;
        if (picture.left != known.left || picture.top != known.top || picture.wide != known.wide || picture.high != known.high ||
            picture.lines != known.lines)
            return 0;
        const Picture::Channel* from[7] = {picture.channel("R"), picture.channel("G"), picture.channel("B"), known.channel("weight"),
                                           known.channel("beauty_aux.R"), known.channel("beauty_aux.G"), known.channel("beauty_aux.B")};
        for (const Picture::Channel* c : from)
            if (!c) return 0;
        // The dots of each block apart, added up in turn afterwards: the same to the last digit whichever thread had which.
        struct Part {
            int first = 0;
            std::unique_ptr<readings::Dots> dots;
        };
        std::vector<Part> parts(picture.blocks.size());
        std::atomic<std::size_t> next{0};
        std::atomic<bool> whole{true};
        const auto work = [&] {
            libdeflate_decompressor* tool = libdeflate_alloc_decompressor();
            try {
                std::vector<unsigned char> pixels, half, room;
                std::vector<float> mean(std::size_t(picture.wide) * 3), second(mean.size()), samples(picture.wide);
                for (std::size_t k; whole && (k = next.fetch_add(1)) < parts.size();) {
                    if (!tool || !picture.block(k, tool, pixels, room) || !known.block(k, tool, half, room)) {
                        whole = false;
                        break;
                    }
                    const int down = picture.top + int(k) * picture.lines, count = std::min(picture.lines, picture.high - int(k) * picture.lines);
                    // Its rows from the picture's bottom, from the spot the lowest is in.
                    const int low = std::max(0, height - down - count), high = std::min(height, height - down);
                    if (high <= low) continue;
                    Part& part = parts[k];
                    part.first = low / readings::Spot;
                    part.dots = std::make_unique<readings::Dots>(width, high - part.first * readings::Spot, fine);
                    for (int row = 0; row < count; ++row) {
                        const int y = height - 1 - (down + row);
                        if (y < 0 || y >= height) continue;
                        for (int c = 0; c < 3; ++c) {
                            picture.numbers(*from[c], &pixels[picture.line * std::size_t(row)], &mean[c], 3);
                            known.numbers(*from[4 + c], &half[known.line * std::size_t(row)], &second[c], 3);
                        }
                        known.numbers(*from[3], &half[known.line * std::size_t(row)], samples.data(), 1);
                        for (int x = std::max(0, -picture.left); x < picture.wide && picture.left + x < width; ++x)
                            part.dots->add(picture.left + x, y - part.first * readings::Spot, &mean[std::size_t(x) * 3], &second[std::size_t(x) * 3], samples[x]);
                    }
                }
            } catch (const std::exception&) {
                whole = false;
            }
            libdeflate_free_decompressor(tool);
        };
        readings::crew(int(parts.size()), work);
        if (!whole) return 0;
        readings::Dots all(width, height, fine);
        for (const Part& part : parts) {
            if (!part.dots) continue;
            const std::size_t at = std::size_t(part.first * fine) * all.wide * 3;
            for (std::size_t i = 0; i < part.dots->errors.size() && at + i < all.errors.size(); ++i)
                all.errors[at + i] += part.dots->errors[i], all.taken[at + i] += part.dots->taken[i];
        }
        std::copy(all.errors.begin(), all.errors.end(), errors);
        std::copy(all.taken.begin(), all.taken.end(), taken);
        return 1;
    } catch (const std::exception&) {
        return 0;
    }
}

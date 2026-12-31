// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// An array on disk in runs of 4 MB, each packed by itself (zstd at its quickest), so that several threads unpack one array at
// once: the kept tessellations (kept_meshes.h). A hard disk took ten seconds to read a car's, 806 MB; so they are 313, and Sponza's 96
// of 357. Taken from memory they take some hundredths of a second longer than before.
//
// An array goes as it is or with its numbers' bytes sorted, all their first bytes, then all the second and so on, whichever leaves
// less of its beginning. What stands at the corners of triangles comes again and again and packs as it is; positions, normals
// and derivatives at vertices, whose neighbours are alike and never the same, only sorted.
#pragma once
#include <zstd.h>
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <memory>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace xpu2::interactive::packed {

constexpr size_t Run = size_t(4) << 20, Tried = size_t(1) << 20;
enum class Way : unsigned char { AsIs = 1, Sorted = 2 };

inline void sortBytes(const unsigned char* from, unsigned char* to, size_t bytes) {
    const size_t numbers = bytes / 4;
    for (size_t b = 0; b < 4; ++b)
        for (size_t k = 0; k < numbers; ++k) to[b * numbers + k] = from[4 * k + b];
}
inline void unsortBytes(const unsigned char* from, unsigned char* to, size_t bytes) {
    const size_t numbers = bytes / 4;
    const unsigned char *a = from, *b = from + numbers, *c = from + 2 * numbers, *d = from + 3 * numbers;
    for (size_t k = 0; k < numbers; ++k) {
        to[4 * k] = a[k];
        to[4 * k + 1] = b[k];
        to[4 * k + 2] = c[k];
        to[4 * k + 3] = d[k];
    }
}

inline size_t sound(size_t result, const char* what) {
    if (ZSTD_isError(result)) throw std::runtime_error(std::string(what) + ": " + ZSTD_getErrorName(result));
    return result;
}

// Writes arrays, one after another, to a stream that can go back (a file).
class Writer {
    std::unique_ptr<ZSTD_CCtx, size_t (*)(ZSTD_CCtx*)> tool_{ZSTD_createCCtx(), ZSTD_freeCCtx};
    std::vector<unsigned char> sorted_;
    std::vector<char> packed_, other_;
    size_t pack(const unsigned char* from, size_t bytes, Way way, std::vector<char>& to) {
        if (way == Way::Sorted) {
            sorted_.resize(std::max(sorted_.size(), bytes));
            sortBytes(from, sorted_.data(), bytes);
            from = sorted_.data();
        }
        to.resize(std::max(to.size(), ZSTD_compressBound(bytes)));
        return sound(ZSTD_compress2(tool_.get(), to.data(), to.size(), from, bytes), "Packing");
    }

public:
    Writer() {
        if (!tool_) throw std::bad_alloc();
        sound(ZSTD_CCtx_setParameter(tool_.get(), ZSTD_c_compressionLevel, 1), "Packing");
        // Each run is checked as it is unpacked: a file spoiled on the disk is made anew, not drawn.
        sound(ZSTD_CCtx_setParameter(tool_.get(), ZSTD_c_checksumFlag, 1), "Packing");
    }
    // Its size in bytes; and where it has any, its way, the packed size of each run, and the runs. on(), asked before each run, is
    // whether to go on: false, and what is written of it is of no use, where it said no.
    template <class Stream, class On>
    bool write(Stream& f, const void* data, uint64_t bytes, const On& on) {
        f.write(reinterpret_cast<const char*>(&bytes), 8);
        if (!bytes) return true;
        const auto* from = static_cast<const unsigned char*>(data);
        Way way = Way::AsIs;
        size_t first = 0;       // the packed size of the whole array, where trying was packing it
        if (bytes % 4 == 0) {
            const size_t some = size_t(std::min<uint64_t>(bytes, Tried));
            const size_t asIs = pack(from, some, Way::AsIs, packed_), sorted = pack(from, some, Way::Sorted, other_);
            if (sorted < asIs) {
                way = Way::Sorted;
                std::swap(packed_, other_);
            }
            if (some == bytes) first = std::min(asIs, sorted);
        }
        f.write(reinterpret_cast<const char*>(&way), 1);
        std::vector<uint32_t> sizes(size_t((bytes + Run - 1) / Run));
        const auto table = f.tellp();
        f.write(reinterpret_cast<const char*>(sizes.data()), std::streamsize(sizes.size() * 4));
        for (size_t k = 0; k < sizes.size(); ++k) {
            if (!on()) return false;
            const uint64_t at = uint64_t(k) * Run;
            sizes[k] = uint32_t(first ? first : pack(from + at, size_t(std::min<uint64_t>(Run, bytes - at)), way, packed_));
            f.write(packed_.data(), std::streamsize(sizes[k]));
        }
        const auto end = f.tellp();
        f.seekp(table);
        f.write(reinterpret_cast<const char*>(sizes.data()), std::streamsize(sizes.size() * 4));
        f.seekp(end);
        return true;
    }
};

// A run as it was read, to be unpacked by whatever thread to where its array has it.
struct Packed {
    std::vector<char> held;
    unsigned char* to = nullptr;
    size_t bytes = 0;
    Way way = Way::AsIs;
};
// False for one that is not what it was.
inline bool unpack(const Packed& run) {
    thread_local std::unique_ptr<ZSTD_DCtx, size_t (*)(ZSTD_DCtx*)> tool{ZSTD_createDCtx(), ZSTD_freeDCtx};
    thread_local std::vector<unsigned char> sorted;
    if (!tool) throw std::bad_alloc();
    unsigned char* to = run.to;
    if (run.way == Way::Sorted) {
        sorted.resize(std::max(sorted.size(), run.bytes));
        to = sorted.data();
    }
    if (ZSTD_decompressDCtx(tool.get(), to, run.bytes, run.held.data(), run.held.size()) != run.bytes) return false;
    if (run.way == Way::Sorted) unsortBytes(to, run.to, run.bytes);
    return true;
}

// An array of T as Writer wrote it, from a file of so many bytes: into gets its size, and take each run of it as it is read. False
// where the file ends too soon or does not hold one, found out before any memory is asked for.
template <class T, class Stream, class Take>
bool read(Stream& f, uint64_t size, std::vector<T>& into, const Take& take) {
    uint64_t bytes = 0;
    f.read(reinterpret_cast<char*>(&bytes), 8);
    if (!f || bytes % sizeof(T)) return false;
    into.clear();
    if (!bytes) return true;
    Way way{};
    f.read(reinterpret_cast<char*>(&way), 1);
    if (!f || (way != Way::AsIs && !(way == Way::Sorted && bytes % 4 == 0)) || (bytes - 1) / Run >= size / 4) return false;
    std::vector<uint32_t> sizes(size_t((bytes + Run - 1) / Run));
    f.read(reinterpret_cast<char*>(sizes.data()), std::streamsize(sizes.size() * 4));
    const uint64_t here = f ? uint64_t(f.tellg()) : size;
    uint64_t packed = 0;
    for (uint32_t one : sizes) {
        if (!one) return false;  // (a file whose end the disk never got is noughts from there)
        packed += one;
    }
    if (!f || here > size || packed > size - here) return false;
    into.resize(size_t(bytes / sizeof(T)));
    for (size_t k = 0; k < sizes.size(); ++k) {
        Packed run;
        const uint64_t at = uint64_t(k) * Run;
        run.held.resize(sizes[k]);
        f.read(run.held.data(), std::streamsize(sizes[k]));
        if (!f) return false;
        run.to = reinterpret_cast<unsigned char*>(into.data()) + at;
        run.bytes = size_t(std::min<uint64_t>(Run, bytes - at));
        run.way = way;
        take(std::move(run));
    }
    return true;
}

}  // namespace xpu2::interactive::packed

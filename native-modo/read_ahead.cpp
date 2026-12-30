// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// What a renderer's start on a scene reads from the disk, read into Windows' memory before it asks (moonray_modo/read_ahead.py).
//
// A renderer looks for much of it piece by piece, and a hard disk takes a hundredth of a second to find each:
//
// - A texture made for the renderers (.tx, a TIFF) holds its picture at every size, the full one first and each smaller one after
//   it. It is opened by going from the directory of one size to the next, through the whole file: 240 ms a texture, one texture
//   after another. The sizes up to 1024 pixels, all that realtime reads, are the file's last tenth or less: read here in one go,
//   with the directories before them.
// - The graphics driver keeps XPU2's compiled programs in a file of its own (optix7cache.db, an SQLite file), those of every
//   release before beside today's, and reads a program of 50 MB in pieces of 64 KB. Those used lately are read here, a few runs
//   of the file, and the others left alone.
// - Any other file is read whole.
//
// Read from Python instead, each piece would wait for Python's lock, which Modo's thread holds up to a tenth of a second at a time
// while it opens a scene. Nothing of Modo's is asked here, and nothing is kept: that Windows has the bytes is all there is to it.
#define WIN32_LEAN_AND_MEAN
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <algorithm>
#include <atomic>
#include <cstdint>
#include <cstring>
#include <cwchar>
#include <string>
#include <system_error>
#include <thread>
#include <unordered_map>
#include <vector>

namespace {

constexpr std::size_t Block = std::size_t(1) << 20, Head = 4096;
// The programs read of the driver's cache: those used within a day of the one used last (its times are in seconds).
constexpr std::int64_t Lately = 24 * 60 * 60;

struct File {
    HANDLE held;
    std::int64_t size = 0;

    // low: what is read of it comes after everything else asked of its disk (Modo's own reading of the scene, for one).
    File(const std::wstring& path, bool low) {
        held = CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING,
                           FILE_ATTRIBUTE_NORMAL, nullptr);
        LARGE_INTEGER bytes{};
        if (held == INVALID_HANDLE_VALUE || !GetFileSizeEx(held, &bytes)) return;
        size = bytes.QuadPart;
        if (low) {
            FILE_IO_PRIORITY_HINT_INFO hint{};
            hint.PriorityHint = IoPriorityHintVeryLow;
            SetFileInformationByHandle(held, FileIoPriorityHintInfo, &hint, sizeof hint);
        }
    }
    ~File() { if (held != INVALID_HANDLE_VALUE) CloseHandle(held); }
    File(const File&) = delete;
    File& operator=(const File&) = delete;

    // How many of the bytes from a place on could be had.
    std::size_t read(std::int64_t place, void* to, std::size_t count) const {
        if (place < 0 || place >= size) return 0;
        OVERLAPPED at{};
        at.Offset = DWORD(std::uint64_t(place));
        at.OffsetHigh = DWORD(std::uint64_t(place) >> 32);
        DWORD got = 0;
        return ReadFile(held, to, DWORD(std::min<std::uint64_t>(count, std::uint64_t(size - place))), &got, &at) ? got : 0;
    }
};

template <class T>
T number(const unsigned char* from) {
    T v;
    std::memcpy(&v, from, sizeof v);
    return v;
}

// Where the picture's sizes of at most side pixels begin in a texture's file, and those of at most past. What is read on the way,
// each larger size's directory with its lists of tiles, is what a renderer reads as it opens the file. False for a file that is no
// such texture. One without so small a size begins at its smallest.
bool places(const File& file, int side, int past, std::vector<unsigned char>& room, std::int64_t& from, std::int64_t& to) {
    unsigned char* at = room.data();
    if (file.read(0, at, Head) < 16 || at[0] != 'I' || at[1] != 'I') return false;
    const std::uint16_t kind = number<std::uint16_t>(at + 2);
    if (kind != 42 && kind != 43) return false;
    const bool big = kind == 43;       // a TIFF of more than 4 GB counts in eight bytes
    const std::size_t counted = big ? 8 : 2, entry = big ? 20 : 12, field = big ? 12 : 8, word = big ? 8 : 4;
    std::int64_t directory = big ? number<std::int64_t>(at + 8) : std::int64_t(number<std::uint32_t>(at + 4));
    from = to = -1;
    std::int64_t last = 0;
    for (int level = 0; directory > 0 && level < 32; ++level) {
        const std::size_t got = file.read(directory, at, Head);
        if (got < counted) return false;
        const std::uint64_t entries = big ? number<std::uint64_t>(at) : number<std::uint16_t>(at);
        if (entries > (Head - counted - word) / entry || got < counted + entries * entry + word) return false;
        std::uint64_t width = 0, height = 0, tiles = 0;
        std::int64_t first = 0;
        for (std::uint64_t k = 0; k < entries; ++k) {
            const unsigned char* e = at + counted + k * entry;
            const std::uint16_t tag = number<std::uint16_t>(e), type = number<std::uint16_t>(e + 2);
            const std::uint64_t count = big ? number<std::uint64_t>(e + 4) : number<std::uint32_t>(e + 4);
            const auto value = [&](const unsigned char* v) -> std::uint64_t {
                return type == 3 ? number<std::uint16_t>(v) : type == 4 ? number<std::uint32_t>(v) : type == 16 ? number<std::uint64_t>(v) : 0;
            };
            if (tag == 256) width = value(e + field);
            else if (tag == 257) height = value(e + field);
            else if (tag == 324 && count) {
                // Where its tiles are: a list of its own, but for a single one.
                tiles = count;
                if (count * (type == 16 ? 8 : 4) <= word) first = std::int64_t(value(e + field));
                else {
                    unsigned char one[8] = {};
                    if (!file.read(big ? number<std::int64_t>(e + field) : std::int64_t(number<std::uint32_t>(e + field)), one, sizeof one)) return false;
                    first = std::int64_t(value(one));
                }
            }
        }
        if (!width || !height || first <= 0 || first >= file.size) return false;
        const std::int64_t next = big ? number<std::int64_t>(at + counted + entries * entry)
                                      : std::int64_t(number<std::uint32_t>(at + counted + entries * entry));
        const std::uint64_t large = std::max(width, height);
        last = std::min(directory, first);
        if (past > 0 && to < 0 && large <= std::uint64_t(past)) to = last;
        if (side > 0 && from < 0 && large <= std::uint64_t(side)) from = last;
        if ((side <= 0 || from >= 0) && (past <= 0 || to >= 0)) break;
        // Its lists of tiles, where each is and how long, beside its directory.
        const std::int64_t lists = std::int64_t(std::min<std::uint64_t>(tiles, 1u << 24) * word * 2);
        for (std::int64_t place = directory + std::int64_t(Head), end = place + lists; place < end;) {
            const std::size_t some = file.read(place, room.data(), std::size_t(std::min<std::int64_t>(end - place, std::int64_t(Block))));
            if (!some) break;
            place += std::int64_t(some);
        }
        directory = next;
    }
    if (side <= 0) from = 0;
    else if (from < 0) from = last;
    if (past <= 0) to = file.size;
    else if (to < 0) to = last;
    return true;
}

// The driver's program cache, as SQLite lays a file out: pages of one size, a table's rows in a tree of them, and what a row holds
// past a page's room, a program, in a chain of pages, each naming the next.
class Programs {
public:
    // may(bytes): whether so many more may be read, asked before each reading.
    template <class May>
    Programs(const File& file, std::vector<unsigned char>& room, const May& may) : file_(file), room_(room) {
        unsigned char head[100];
        if (file.read(0, head, sizeof head) < sizeof head || std::memcmp(head, "SQLite format 3", 16) != 0) return;
        const std::size_t size = std::size_t(head[16]) << 8 | head[17];
        page_ = size == 1 ? 65536 : size;
        if (page_ < 512 || page_ > 65536 || (page_ & (page_ - 1)) || head[20] > page_ - 480) return;
        usable_ = page_ - head[20];
        most_ = std::uint32_t(std::min<std::int64_t>(file.size / std::int64_t(page_), 0x7fffffff));
        // A page of a table's by itself; of a chain, whose next is nearly always the one after, many at a time.
        const auto held = [&](std::uint32_t n, std::size_t some) -> const unsigned char* {
            if (!n || n > most_) return nullptr;
            if (n < first_ || n >= first_ + count_) {
                if (!may((long long)(some))) return nullptr;
                count_ = std::uint32_t(file_.read(std::int64_t(n - 1) * std::int64_t(page_), room_.data(), some) / page_);
                first_ = n;
                if (!count_) return nullptr;
            }
            return room_.data() + std::size_t(n - first_) * page_;
        };
        const auto page = [&](std::uint32_t n) { return held(n, page_); };
        std::uint32_t info = 0, data = 0;
        if (!rows(1, page, [&](const Row& row) {
                if (row.text(1) == "cache_info") info = std::uint32_t(row.integer(3));
                if (row.text(1) == "cache_data") data = std::uint32_t(row.integer(3));
            }) || !info || !data) return;
        std::unordered_map<std::string, std::int64_t> used;
        std::int64_t last = 0;
        if (!rows(info, page, [&](const Row& row) { last = std::max(last, used[row.text(0)] = row.integer(4)); }) || !last) return;
        std::vector<std::uint32_t> chains;
        if (!rows(data, page, [&](const Row& row) {
                const auto one = used.find(row.text(0));
                if (one != used.end() && one->second > last - Lately && row.over) chains.push_back(row.over);
            })) return;
        found = true;
        for (std::uint32_t n : chains)
            for (std::uint32_t turn = 0; n && turn < most_; ++turn) {
                const unsigned char* at = held(n, Block);
                if (!at) break;
                n = word(at);
            }
    }
    // Whether the file is such a cache, and was read as one.
    bool found = false;

private:
    struct Row {
        std::string columns[5];
        std::uint64_t kinds[5] = {};
        std::uint32_t over = 0;
        const std::string& text(int k) const { return columns[k]; }
        std::int64_t integer(int k) const {
            if (kinds[k] == 9) return 1;
            if (!kinds[k] || kinds[k] > 6) return 0;
            std::uint64_t v = 0;
            for (char c : columns[k]) v = v << 8 | (unsigned char)(c);
            return std::int64_t(v);     // (times and pages, none below nothing)
        }
    };

    static std::uint32_t word(const unsigned char* at) { return std::uint32_t(at[0]) << 24 | std::uint32_t(at[1]) << 16 | std::uint32_t(at[2]) << 8 | at[3]; }

    // SQLite's numbers of one to nine bytes. False past the end.
    static bool take(const unsigned char*& at, const unsigned char* end, std::uint64_t& v) {
        v = 0;
        for (int k = 0; k < 9; ++k) {
            if (at >= end) return false;
            const unsigned char c = *at++;
            if (k == 8) { v = v << 8 | c; return true; }
            v = v << 7 | (c & 127);
            if (c < 128) return true;
        }
        return false;
    }

    // Each row of the table that begins at a page, its first five columns as far as its page holds them.
    template <class Page, class Told>
    bool rows(std::uint32_t root, const Page& page, const Told& told) const {
        std::vector<std::uint32_t> todo{root};
        std::vector<unsigned char> held(page_);
        for (std::uint32_t seen = 0; !todo.empty();) {
            const std::uint32_t n = todo.back();
            todo.pop_back();
            const unsigned char* at = ++seen > most_ ? nullptr : page(n);
            if (!at) return false;
            std::memcpy(held.data(), at, page_);
            const unsigned char *whole = held.data(), *b = whole + (n == 1 ? 100 : 0), *end = whole + usable_;
            const bool leaf = b[0] == 13;
            if (!leaf && b[0] != 5) return false;
            const std::size_t cells = std::size_t(b[3]) << 8 | b[4];
            const unsigned char* list = b + (leaf ? 8 : 12);
            if (list + cells * 2 > end) return false;
            if (!leaf) todo.push_back(word(b + 8));
            for (std::size_t k = 0; k < cells; ++k) {
                const unsigned char* cell = whole + (std::size_t(list[2 * k]) << 8 | list[2 * k + 1]);
                if (cell + 4 > end) return false;
                if (!leaf) { todo.push_back(word(cell)); continue; }
                std::uint64_t size, row;
                if (!take(cell, end, size) || !take(cell, end, row)) return false;
                std::uint64_t here = size;
                if (size > usable_ - 35) {
                    const std::uint64_t least = (usable_ - 12) * 32 / 255 - 23;
                    here = least + (size - least) % (usable_ - 4);
                    if (here > usable_ - 35) here = least;
                }
                Row found;
                if (here > std::uint64_t(end - cell)) return false;
                const unsigned char *stop = cell + here, *kinds = cell;
                if (size > here) {
                    if (stop + 4 > end) return false;
                    found.over = word(stop);
                }
                std::uint64_t header;
                if (!take(kinds, stop, header) || header > here) return false;
                const unsigned char *kindsEnd = cell + header, *value = kindsEnd;
                for (int c = 0; c < 5 && kinds < kindsEnd; ++c) {
                    if (!take(kinds, kindsEnd, found.kinds[c])) return false;
                    static constexpr std::uint8_t lengths[12] = {0, 1, 2, 3, 4, 6, 8, 8, 0, 0, 0, 0};
                    const std::uint64_t t = found.kinds[c], length = t < 12 ? lengths[t] : (t - 12) / 2;
                    if (length > std::uint64_t(stop - value)) break;
                    found.columns[c].assign(reinterpret_cast<const char*>(value), std::size_t(length));
                    value += length;
                }
                told(found);
            }
        }
        return true;
    }

    const File& file_;
    std::vector<unsigned char>& room_;
    std::size_t page_ = 0, usable_ = 0;
    std::uint32_t most_ = 0, first_ = 0, count_ = 0;
};

}  // namespace

// The files read through by so many threads, a file at a time each, in the order given: paths, each with a line's end after it, and
// two numbers for each. Of a texture, its sizes of at most the first many pixels (0: every size) but those of at most the second,
// read before (0: none); of the driver's program cache, the programs used lately, and any other file whole, but nothing of either
// where the second number says that they were read before; of whatever file its first bytes alone where the first number is below 0.
// Not past most bytes together, nor once told[0] is set; told[1] is then how many of the files, from the first on, need not be read
// again. How many bytes were read.
extern "C" __declspec(dllexport) long long MR_read_ahead(const wchar_t* files, const int* sides, long long most, int hands, int low,
                                                         volatile int* told) {
    try {
        std::vector<std::wstring> paths;
        for (const wchar_t* at = files; at && *at;) {
            const wchar_t* end = std::wcschr(at, L'\n');
            if (!end) end = at + std::wcslen(at);
            paths.emplace_back(at, end);
            at = *end ? end + 1 : end;
        }
        std::atomic<std::size_t> next{0};
        std::atomic<long long> left{most}, done{0};
        std::vector<unsigned char> ended(paths.size());      // each by the thread that has it
        const auto over = [&] { return told[0] != 0; };
        // So many more bytes taken of those there is room for.
        const auto take = [&](long long bytes) {
            if (over()) return false;
            if (left.fetch_sub(bytes) >= bytes) return true;
            left += bytes;
            return false;
        };
        const auto work = [&] {
            try {
                std::vector<unsigned char> room(Block);
                for (std::size_t k; !over() && (k = next.fetch_add(1)) < paths.size();) {
                    const File file(paths[k], low != 0);
                    ended[k] = 1;                       // unless told to stop on the way
                    if (file.size <= 0) continue;       // gone since
                    const int side = sides[2 * k], past = sides[2 * k + 1];
                    std::int64_t from = 0, to = file.size;
                    if (side < 0) to = std::min<std::int64_t>(to, 65536);
                    else if (!places(file, side, past, room, from, to)) {
                        if (past > 0) continue;
                        const Programs programs(file, room, [&](long long bytes) { if (!take(bytes)) return false; done += bytes; return true; });
                        if (over()) ended[k] = 0;
                        if (programs.found) continue;
                        from = 0; to = file.size;
                    }
                    if (to <= from || !take(to - from)) continue;
                    while (from < to && !over()) {
                        const std::size_t got = file.read(from, room.data(), std::size_t(std::min<std::int64_t>(to - from, std::int64_t(Block))));
                        if (!got) break;
                        from += std::int64_t(got);
                        done += (long long)(got);
                    }
                    if (from < to && over()) ended[k] = 0;
                }
            } catch (const std::exception&) {}      // no memory for a block: the others go on
        };
        std::vector<std::thread> others;
        try {
            for (int i = 1; i < std::min<int>(hands, int(paths.size())); ++i) others.emplace_back(work);
        } catch (const std::system_error&) {}       // fewer, then
        work();
        for (std::thread& each : others) each.join();
        told[1] = int(std::find(ended.begin(), ended.end(), 0) - ended.begin());
        return done;
    } catch (const std::exception&) {
        return 0;
    }
}

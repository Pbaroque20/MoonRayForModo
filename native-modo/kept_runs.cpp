// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The Scene cache's files (runs.py: a pickle and the long runs of numbers beside it), packed: each run in blocks of 4 MB, packed one by one by
// the machine's threads (zstd at its quickest) with its numbers laid out as they pack best. A car left 1.8 GB for each time its scene had been
// saved (the user, 2026-12-31: "Should I change the kit so that it keeps only the newest version of each scene, compressed?" "yes, as long as
// it's safe").
//
// Safe: a file is written beside the one it takes the place of, read back and compared with what is in memory before it counts; its table and
// each of its blocks are checked as they are read, and a file that is not what it was is refused, not used (its scene is read from Modo then,
// as if nothing had been kept).
//
// The file: "MRRUNS2\n", how many runs and how many blocks (uint32 each), its whole size (uint64); for each run its kind (Python's letter for
// it), its way (Way) and its size in bytes (uint64); each block's packed size (uint32); the CRC-32 of all that; the blocks, one after another.
//
// Nothing here is Modo's: tests compile it by itself.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <libdeflate.h>
#include <zstd.h>

#include <algorithm>
#include <atomic>
#include <condition_variable>
#include <cstdint>
#include <cstring>
#include <deque>
#include <memory>
#include <mutex>
#include <new>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

namespace {

constexpr size_t BLOCK = size_t(4) << 20, TRIED = size_t(256) << 10;
constexpr char MAGIC[9] = "MRRUNS2\n";
// As they are; or their bytes sorted, all their first ones, then all the second and so on: of the numbers themselves, or of how each differs from
// the one before it, or from the one two, three or four before (corners run on; points and texture coordinates are like their neighbours').
enum Way : unsigned char { AsIs = 0, Sorted = 1, Steps1 = 2, Steps2 = 3, Steps3 = 4, Steps4 = 5, Ways = 6 };

int stride(unsigned char way) { return way >= Steps1 ? way - Steps1 + 1 : 0; }

struct Failed : std::runtime_error {
    using std::runtime_error::runtime_error;
};

size_t sound(size_t result, const char* what) {
    if (ZSTD_isError(result)) throw Failed(std::string(what) + ": " + ZSTD_getErrorName(result));
    return result;
}

// Numbers of four bytes laid out by a way, and back. What is left over at a block's end (no whole number) goes along as it is.
void lay(const unsigned char* from, unsigned char* to, size_t bytes, unsigned char way) {
    const size_t numbers = bytes / 4, back = size_t(stride(way));
    unsigned char *a = to, *b = to + numbers, *c = to + 2 * numbers, *d = to + 3 * numbers;
    for (size_t k = 0; k < numbers; ++k) {
        uint32_t value, before = 0;
        std::memcpy(&value, from + 4 * k, 4);
        if (back && k >= back) std::memcpy(&before, from + 4 * (k - back), 4);
        value -= before;
        a[k] = (unsigned char)value, b[k] = (unsigned char)(value >> 8), c[k] = (unsigned char)(value >> 16), d[k] = (unsigned char)(value >> 24);
    }
    std::memcpy(to + 4 * numbers, from + 4 * numbers, bytes - 4 * numbers);
}

void unlay(const unsigned char* from, unsigned char* to, size_t bytes, unsigned char way) {
    const size_t numbers = bytes / 4, back = size_t(stride(way));
    const unsigned char *a = from, *b = from + numbers, *c = from + 2 * numbers, *d = from + 3 * numbers;
    for (size_t k = 0; k < numbers; ++k) {
        uint32_t value = uint32_t(a[k]) | uint32_t(b[k]) << 8 | uint32_t(c[k]) << 16 | uint32_t(d[k]) << 24, before = 0;
        if (back && k >= back) std::memcpy(&before, to + 4 * (k - back), 4);
        value += before;
        std::memcpy(to + 4 * k, &value, 4);
    }
    std::memcpy(to + 4 * numbers, from + 4 * numbers, bytes - 4 * numbers);
}

struct Packer {
    std::unique_ptr<ZSTD_CCtx, size_t (*)(ZSTD_CCtx*)> tool{ZSTD_createCCtx(), ZSTD_freeCCtx};
    std::vector<unsigned char> laid;
    Packer() {
        if (!tool) throw std::bad_alloc();
        sound(ZSTD_CCtx_setParameter(tool.get(), ZSTD_c_compressionLevel, 1), "packing");
        sound(ZSTD_CCtx_setParameter(tool.get(), ZSTD_c_checksumFlag, 1), "packing");     // (each block is checked as it is unpacked)
    }
    size_t pack(const unsigned char* from, size_t bytes, unsigned char way, std::vector<char>& to) {
        if (way != AsIs) {
            laid.resize(std::max(laid.size(), bytes));
            lay(from, laid.data(), bytes, way);
            from = laid.data();
        }
        to.resize(ZSTD_compressBound(bytes));
        const size_t made = sound(ZSTD_compress2(tool.get(), to.data(), to.size(), from, bytes), "packing");
        to.resize(made);
        return made;
    }
};

struct Unpacker {
    std::unique_ptr<ZSTD_DCtx, size_t (*)(ZSTD_DCtx*)> tool{ZSTD_createDCtx(), ZSTD_freeDCtx};
    std::vector<unsigned char> laid;
    Unpacker() {
        if (!tool) throw std::bad_alloc();
    }
    void unpack(const std::vector<char>& packed, unsigned char* to, size_t bytes, unsigned char way) {
        unsigned char* first = to;
        if (way != AsIs) laid.resize(std::max(laid.size(), bytes)), first = laid.data();
        if (sound(ZSTD_decompressDCtx(tool.get(), first, bytes, packed.data(), packed.size()), "unpacking") != bytes) throw Failed("a block is not whole");
        if (way != AsIs) unlay(first, to, bytes, way);
    }
};

struct File {
    HANDLE handle = INVALID_HANDLE_VALUE;
    explicit File(HANDLE held) : handle(held) {}
    File(const File&) = delete;
    File& operator=(const File&) = delete;
    ~File() { close(); }
    void close() {
        if (handle != INVALID_HANDLE_VALUE) CloseHandle(handle);
        handle = INVALID_HANDLE_VALUE;
    }
    void write(const void* data, size_t bytes) {
        for (const char* at = static_cast<const char*>(data); bytes;) {
            DWORD done = 0;
            if (!WriteFile(handle, at, DWORD(std::min(bytes, size_t(64) << 20)), &done, nullptr) || !done) throw Failed("it cannot be written");
            at += done, bytes -= done;
        }
    }
    void read(void* data, size_t bytes) {
        for (char* at = static_cast<char*>(data); bytes;) {
            DWORD done = 0;
            if (!ReadFile(handle, at, DWORD(std::min(bytes, size_t(64) << 20)), &done, nullptr) || !done) throw Failed("it is cut short");
            at += done, bytes -= done;
        }
    }
};

struct Run {
    char kind = 0;
    unsigned char way = AsIs;
    uint64_t bytes = 0;
};

// A block: which run it is of, where in it, and how long.
struct Block {
    uint32_t run;
    uint64_t at;
    size_t bytes;
};

std::vector<Block> blocksOf(const std::vector<Run>& runs) {
    std::vector<Block> blocks;
    for (size_t r = 0; r < runs.size(); ++r)
        for (uint64_t at = 0; at < runs[r].bytes; at += BLOCK) blocks.push_back({uint32_t(r), at, size_t(std::min<uint64_t>(BLOCK, runs[r].bytes - at))});
    return blocks;
}

unsigned hands() {
    const unsigned machine = std::max(1u, std::thread::hardware_concurrency());
    // (Two left to Modo and whatever else is at work.)
    return std::max(1u, std::min(16u, machine > 3 ? machine - 2 : machine));
}

// A thread behind Modo's own and the renderers', for as long as this lives: nobody waits for a file to be kept.
struct Quietly {
    const int before = GetThreadPriority(GetCurrentThread());
    Quietly() { SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_BELOW_NORMAL); }
    Quietly(const Quietly&) = delete;
    Quietly& operator=(const Quietly&) = delete;
    ~Quietly() {
        if (before != THREAD_PRIORITY_ERROR_RETURN) SetThreadPriority(GetCurrentThread(), before);
    }
};

// Work on numbers 0 to count - 1 by several threads (quietly), the first failure told once all have stopped.
template <class Each>
void together(size_t count, unsigned threads, const Each& each) {
    std::atomic<size_t> next{0};
    std::atomic<bool> stop{false};
    std::mutex telling;
    std::string wrong;
    const auto work = [&] {
        const Quietly quiet;
        try {
            each([&]() -> size_t {
                const size_t k = stop ? count : next++;
                return std::min(k, count);
            });
        } catch (const std::exception& error) {
            std::lock_guard<std::mutex> lock(telling);
            if (wrong.empty()) wrong = error.what();
            stop = true;
        }
    };
    std::vector<std::thread> others;
    try {
        for (unsigned t = 1; t < threads && t < count; ++t) others.emplace_back(work);
    } catch (const std::exception&) {
        // (no more threads to be had: those there are do it)
    }
    work();
    for (std::thread& thread : others) thread.join();
    if (stop) throw Failed(wrong);
}

template <class T>
void put(std::vector<char>& to, const T& value) {
    to.insert(to.end(), reinterpret_cast<const char*>(&value), reinterpret_cast<const char*>(&value) + sizeof(T));
}

// A file's table: its runs, and each block's packed size.
struct Table {
    std::vector<Run> runs;
    std::vector<uint32_t> sizes;

    static size_t bytes(size_t runs, size_t blocks) { return 8 + 4 + 4 + 8 + runs * 10 + blocks * 4 + 4; }
    std::vector<char> written() const {
        std::vector<char> made(MAGIC, MAGIC + 8);
        uint64_t whole = bytes(runs.size(), sizes.size());
        for (uint32_t size : sizes) whole += size;
        put(made, uint32_t(runs.size())), put(made, uint32_t(sizes.size())), put(made, whole);
        for (const Run& run : runs) put(made, run.kind), put(made, run.way), put(made, run.bytes);
        for (uint32_t size : sizes) put(made, size);
        put(made, uint32_t(libdeflate_crc32(0, made.data(), made.size())));
        return made;
    }
    // Throws where the file is not one, or not whole.
    void read(File& file) {
        LARGE_INTEGER size;
        if (!GetFileSizeEx(file.handle, &size)) throw Failed("its size cannot be told");
        char head[24];
        if (uint64_t(size.QuadPart) < sizeof head) throw Failed("it is cut short");
        file.read(head, sizeof head);
        if (std::memcmp(head, MAGIC, 8)) throw Failed("it is not one of these");
        uint32_t count = 0, blocks = 0;
        uint64_t whole = 0;
        std::memcpy(&count, head + 8, 4), std::memcpy(&blocks, head + 12, 4), std::memcpy(&whole, head + 16, 8);
        if (whole != uint64_t(size.QuadPart) || bytes(count, blocks) > whole) throw Failed("it is cut short");
        std::vector<char> rest(bytes(count, blocks) - sizeof head);
        file.read(rest.data(), rest.size());
        uint32_t told = 0;
        std::memcpy(&told, rest.data() + rest.size() - 4, 4);
        if (libdeflate_crc32(libdeflate_crc32(0, head, sizeof head), rest.data(), rest.size() - 4) != told) throw Failed("its table is spoiled");
        const char* at = rest.data();
        runs.resize(count);
        for (Run& run : runs) {
            run.kind = at[0], run.way = (unsigned char)at[1];
            std::memcpy(&run.bytes, at + 2, 8);
            at += 10;
            if (run.way >= Ways) throw Failed("a run is laid out in a way that is not known here");
        }
        sizes.resize(blocks);
        if (blocks) std::memcpy(sizes.data(), at, size_t(blocks) * 4);
        if (blocksOf(runs).size() != sizes.size()) throw Failed("its table does not hold together");
        uint64_t all = bytes(count, blocks);
        for (uint32_t one : sizes) all += one;
        if (all != whole) throw Failed("its table does not hold together");
    }
};

// Each block of a file read in its order by one thread (a hard disk), each handed to one of the others as it comes. take(tool, k, packed).
template <class Take>
void unpacked(File& file, const std::vector<uint32_t>& sizes, bool quiet, const Take& take) {
    const unsigned threads = unsigned(std::min<size_t>(hands(), std::max<size_t>(1, sizes.size())));
    std::mutex mutex;
    std::condition_variable came, went;
    std::deque<std::pair<size_t, std::vector<char>>> waiting;
    bool over = false;
    std::string wrong;
    const auto failed = [&](const char* what) {
        std::lock_guard<std::mutex> lock(mutex);
        if (wrong.empty()) wrong = what;
        over = true;
        came.notify_all(), went.notify_all();
    };
    const auto work = [&] {
        const std::unique_ptr<Quietly> quietly(quiet ? new Quietly : nullptr);
        try {
            Unpacker tool;
            for (;;) {
                std::pair<size_t, std::vector<char>> block;
                {
                    std::unique_lock<std::mutex> lock(mutex);
                    came.wait(lock, [&] { return over || !waiting.empty(); });
                    if (waiting.empty() || !wrong.empty()) return;
                    block = std::move(waiting.front());
                    waiting.pop_front();
                }
                went.notify_one();
                take(tool, block.first, block.second);
            }
        } catch (const std::exception& error) {
            failed(error.what());
        }
    };
    std::vector<std::thread> others;
    try {
        for (unsigned t = 0; t < threads; ++t) others.emplace_back(work);
    } catch (const std::exception&) {
        if (others.empty()) throw;
    }
    try {
        for (size_t k = 0; k < sizes.size(); ++k) {
            std::vector<char> packed(sizes[k]);
            file.read(packed.data(), packed.size());
            std::unique_lock<std::mutex> lock(mutex);
            went.wait(lock, [&] { return over || waiting.size() < 4 * others.size(); });
            if (over) break;
            waiting.emplace_back(k, std::move(packed));
            lock.unlock();
            came.notify_one();
        }
    } catch (const std::exception& error) {
        failed(error.what());
    }
    {
        std::lock_guard<std::mutex> lock(mutex);
        over = true;
    }
    came.notify_all();
    for (std::thread& thread : others) thread.join();
    if (!wrong.empty()) throw Failed(wrong);
}

File reading(const wchar_t* path) {
    // (One that another program holds open to write is refused; one being deleted meanwhile is read to its end.)
    return File(CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING, FILE_FLAG_SEQUENTIAL_SCAN, nullptr));
}

void keep(const wchar_t* path, int count, const void* const* data, const uint64_t* bytes, const char* kinds) {
    const Quietly quiet;
    Table table;
    table.runs.resize(size_t(count));
    for (int r = 0; r < count; ++r) table.runs[r].kind = kinds[r], table.runs[r].bytes = bytes[r];
    // How each packs best, by its beginning and its middle.
    together(size_t(count), hands(), [&](const auto& next) {
        Packer tool;
        std::vector<char> packed;
        for (size_t r; (r = next()) < size_t(count);) {
            const auto* from = static_cast<const unsigned char*>(data[r]);
            const size_t all = size_t(bytes[r]), some = std::min(all, TRIED);
            size_t least = SIZE_MAX;
            for (unsigned char way = AsIs; way < Ways; ++way) {
                if (some < 64 && way != AsIs) break;
                size_t made = tool.pack(from, some, way, packed);
                if (all > 4 * some) made += tool.pack(from + all / 2 / 48 * 48, some, way, packed);
                if (made < least) least = made, table.runs[r].way = way;
            }
        }
    });
    const std::vector<Block> blocks = blocksOf(table.runs);
    table.sizes.assign(blocks.size(), 0);
    {
        File file(CreateFileW(path, GENERIC_WRITE, 0, nullptr, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr));
        if (file.handle == INVALID_HANDLE_VALUE) throw Failed("it cannot be made");
        // Its table's place first: how large the blocks are is known once they are packed.
        const std::vector<char> room = table.written();
        file.write(room.data(), room.size());
        // Packed a batch at a time by all, written in order.
        const size_t batch = 4 * hands();
        std::vector<std::vector<char>> packed(std::min(batch, std::max<size_t>(1, blocks.size())));
        for (size_t first = 0; first < blocks.size(); first += batch) {
            const size_t some = std::min(batch, blocks.size() - first);
            together(some, hands(), [&](const auto& next) {
                Packer tool;
                for (size_t k; (k = next()) < some;) {
                    const Block& block = blocks[first + k];
                    tool.pack(static_cast<const unsigned char*>(data[block.run]) + block.at, block.bytes, table.runs[block.run].way, packed[k]);
                }
            });
            for (size_t k = 0; k < some; ++k) table.sizes[first + k] = uint32_t(packed[k].size()), file.write(packed[k].data(), packed[k].size());
        }
        const std::vector<char> written = table.written();
        LARGE_INTEGER start = {};
        if (!SetFilePointerEx(file.handle, start, nullptr, FILE_BEGIN)) throw Failed("it cannot be written");
        file.write(written.data(), written.size());
        if (!FlushFileBuffers(file.handle)) throw Failed("it cannot be written");
    }
    // Read back, and every byte of it compared with what it was made from.
    File file = reading(path);
    if (file.handle == INVALID_HANDLE_VALUE) throw Failed("it cannot be read back");
    Table back;
    back.read(file);
    unpacked(file, back.sizes, true, [&](Unpacker& tool, size_t k, const std::vector<char>& one) {
        thread_local std::vector<unsigned char> made;
        const Block& block = blocks[k];
        made.resize(std::max(made.size(), block.bytes));
        tool.unpack(one, made.data(), block.bytes, back.runs[block.run].way);
        if (std::memcmp(made.data(), static_cast<const unsigned char*>(data[block.run]) + block.at, block.bytes)) throw Failed("it does not read back as it was");
    });
}

struct Opened {
    File file;
    Table table;
};

void tell(char* why, int room, const char* what) {
    if (why && room > 0) std::strncpy(why, what, size_t(room) - 1), why[room - 1] = 0;
}

}  // namespace

// Runs of numbers written to a file (one of its own, beside the one it is to take the place of), packed, and read back. 1: it is there and right;
// 0: why it is not, and there is none.
extern "C" __declspec(dllexport) int MR_runs_keep(const wchar_t* path, int count, const void* const* data, const uint64_t* bytes, const char* kinds, char* why, int room) {
    try {
        keep(path, count, data, bytes, kinds);
        return 1;
    } catch (const std::exception& error) {
        tell(why, room, error.what());
    } catch (...) {
        tell(why, room, "it failed");
    }
    DeleteFileW(path);
    return 0;
}

// Such a file opened and its table read: what MR_runs_take takes, or null and why. runs: how many it holds.
extern "C" __declspec(dllexport) void* MR_runs_open(const wchar_t* path, int* runs, char* why, int room) {
    try {
        std::unique_ptr<Opened> held(new Opened{reading(path), {}});
        if (held->file.handle == INVALID_HANDLE_VALUE) throw Failed("it cannot be opened");
        held->table.read(held->file);
        *runs = int(held->table.runs.size());
        return held.release();
    } catch (const std::exception& error) {
        tell(why, room, error.what());
    } catch (...) {
        tell(why, room, "it failed");
    }
    return nullptr;
}

// How many bytes each of its runs has, and their kinds.
extern "C" __declspec(dllexport) void MR_runs_table(void* opened, uint64_t* bytes, char* kinds) {
    const Opened& held = *static_cast<const Opened*>(opened);
    for (size_t r = 0; r < held.table.runs.size(); ++r) bytes[r] = held.table.runs[r].bytes, kinds[r] = held.table.runs[r].kind;
}

// Its runs unpacked, each into the memory given for it; and it is let go of. into: null to let it go alone. 1: all of them, as they were kept.
extern "C" __declspec(dllexport) int MR_runs_take(void* opened, void* const* into, char* why, int room) {
    const std::unique_ptr<Opened> held(static_cast<Opened*>(opened));
    if (!into) return 1;
    try {
        const std::vector<Block> blocks = blocksOf(held->table.runs);
        unpacked(held->file, held->table.sizes, false, [&](Unpacker& tool, size_t k, const std::vector<char>& packed) {
            const Block& block = blocks[k];
            tool.unpack(packed, static_cast<unsigned char*>(into[block.run]) + block.at, block.bytes, held->table.runs[block.run].way);
        });
        return 1;
    } catch (const std::exception& error) {
        tell(why, room, error.what());
    } catch (...) {
        tell(why, room, "it failed");
    }
    return 0;
}

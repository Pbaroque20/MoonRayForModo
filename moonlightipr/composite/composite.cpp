// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 Raphael Tobar.
// modo_composite: runs a compositor graph, already turned into steps by the plugin (compositor.py), over the
// buffers of a finished render. On the graphics card where there is one, otherwise on the processor; both run the
// same code for every pixel (ops.h), so they give the same picture.
//
//   modo_composite <steps file> [--cpu] [--ptx <MoonLightIPRComposite.ptx>]
//   modo_composite --serve [--cpu] [--ptx <MoonLightIPRComposite.ptx>]
//
// The steps, a line each:
//   size <width> <height>               0 0: as large as the first picture read
//   kernel <taps> <weight>...          a blur kernel; numbered from 0 in the order given
//   load <slot> <picture>              a buffer, three channels (or one, taken for all three): a PFM, or an uncompressed
//                                      float TIFF as the image tool writes one
//   step <kind> <a> <b> <m> <out> <i0> <i1> <f0> ... <f5>
//   save <slot> <picture.pfm>
//   table <file>                       how the screen shows a picture, as a table (display_table.py, session/display_lut.h)
//   draw <slot> <memory:name>          the picture through that table, ready to draw: 8-bit RGBA, rows from the top
// A picture may be "memory:<name>" in place of a file: a named file mapping of the caller's, a PFM's bytes in it.
// It says on standard output which it ran on: "@@COMPOSITE gpu <name>" or "@@COMPOSITE cpu <threads>".
//
// --serve: it stays, for a graph that is being edited (live_composite.py). It takes, on standard input,
//   run <number> <lines>               the steps follow, as many lines
//   forget                             every picture kept is let go of
//   quit
// and answers "@@COMPOSITE DONE <number> <gpu|cpu> <milliseconds>" or "@@COMPOSITE FAILED <number> <why>". A picture it has
// loaded is kept under its name, and is not read again: another picture has to have another name. An edit then takes what
// its steps take, milliseconds, where starting this program and reading and writing the pictures took a second or two (the
// user, 2026-12-26: "a preview update takes about 1-2 seconds").
#include "ops.h"
#include "../session/display_lut.h"

#include <windows.h>

#include <cuda_runtime.h>

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

namespace {

using composite::Step;

struct Plan {
    int width = 0, height = 0;
    std::vector<float> kernels;
    std::vector<std::pair<int, std::string>> loads, saves, draws;
    std::string table;
    std::vector<Step> steps;
    int slots = 0;
};

// Memory this program and its caller both see ("memory:<name>"), a PFM's bytes in it.
const std::string Memory = "memory:";
bool inMemory(const std::string& path) { return path.compare(0, Memory.size(), Memory) == 0; }

class Shared {
public:
    explicit Shared(const std::string& path) {
        const std::string name = path.substr(Memory.size());
        std::wstring wide(size_t(std::max(1, MultiByteToWideChar(CP_UTF8, 0, name.c_str(), -1, nullptr, 0))), L'\0');
        MultiByteToWideChar(CP_UTF8, 0, name.c_str(), -1, &wide[0], int(wide.size()));
        mapping_ = OpenFileMappingW(FILE_MAP_READ | FILE_MAP_WRITE, FALSE, wide.c_str());
        if (mapping_) bytes_ = static_cast<char*>(MapViewOfFile(mapping_, FILE_MAP_READ | FILE_MAP_WRITE, 0, 0, 0));
        MEMORY_BASIC_INFORMATION region{};
        if (!bytes_ || !VirtualQuery(bytes_, &region, sizeof(region))) {
            close();
            throw std::runtime_error("Cannot open " + path);
        }
        size_ = region.RegionSize;
    }
    ~Shared() { close(); }
    Shared(const Shared&) = delete;
    Shared& operator=(const Shared&) = delete;
    char* bytes() const { return bytes_; }
    size_t size() const { return size_; }

private:
    void close() {
        if (bytes_) UnmapViewOfFile(bytes_);
        if (mapping_) CloseHandle(mapping_);
        bytes_ = nullptr;
        mapping_ = nullptr;
    }
    HANDLE mapping_ = nullptr;
    char* bytes_ = nullptr;
    size_t size_ = 0;
};

// A picture as it lies in a file or in memory: where each of its rows begins, from the top.
struct Raw {
    int width = 0, height = 0, channels = 0;
    bool swapped = false;                   // big-endian numbers
    std::vector<char> file;                 // the file's bytes, where it is one
    std::unique_ptr<Shared> memory;
    std::vector<const char*> rows;          // none where it is laid out in tiles
    std::vector<char> laid;                 // a tiled one's rows, put together
};

std::vector<char> wholeFile(const std::string& path) {
    std::ifstream in(std::filesystem::u8path(path), std::ios::binary | std::ios::ate);
    if (!in) throw std::runtime_error("Cannot read " + path);
    std::vector<char> bytes(size_t(in.tellg()));
    in.seekg(0);
    in.read(bytes.data(), std::streamsize(bytes.size()));
    if (!in) throw std::runtime_error("Cannot read " + path);
    return bytes;
}

// A PFM's head: its size and channels, and where its rows begin.
size_t pfmHead(const char* bytes, size_t size, const std::string& path, Raw& raw) {
    std::istringstream in(std::string(bytes, std::min<size_t>(size, 96)));
    std::string kind;
    float scale = 0;
    if (!(in >> kind >> raw.width >> raw.height >> scale) || (kind != "PF" && kind != "Pf") || raw.width <= 0 || raw.height <= 0)
        throw std::runtime_error("Not a picture this program reads: " + path);
    in.get();
    raw.channels = kind == "PF" ? 3 : 1;
    raw.swapped = scale > 0;
    return size_t(in.tellg());
}

// An uncompressed float TIFF of one or three channels, as the image tool writes it, in strips or in tiles.
void readTiff(const std::string& path, Raw& raw) {
    const char* const bytes = raw.file.data();
    const size_t size = raw.file.size();
    auto get = [&](size_t at, int count) -> uint64_t {
        if (at + count > size) throw std::runtime_error("The TIFF is cut short: " + path);
        uint64_t value = 0;
        std::memcpy(&value, bytes + at, size_t(count));
        return value;
    };
    if (bytes[0] != 'I' || get(2, 2) != 42) throw std::runtime_error("Not a little-endian classic TIFF: " + path);
    std::map<int, std::vector<uint64_t>> tags;
    const size_t directory = size_t(get(4, 4));
    for (size_t i = 0, count = size_t(get(directory, 2)); i < count; ++i) {
        const size_t entry = directory + 2 + 12 * i;
        const int kind = int(get(entry + 2, 2)), wide = kind == 1 || kind == 2 ? 1 : kind == 3 ? 2 : kind == 4 ? 4 : kind == 16 ? 8 : 0;
        const size_t number = size_t(get(entry + 4, 4));
        if (!wide || number > size) continue;
        const size_t where = number * wide <= 4 ? entry + 8 : size_t(get(entry + 8, 4));
        std::vector<uint64_t>& held = tags[int(get(entry, 2))];
        for (size_t k = 0; k < number; ++k) held.push_back(get(where + k * wide, wide));
    }
    auto one = [&](int tag, uint64_t otherwise) { const auto found = tags.find(tag); return found == tags.end() || found->second.empty() ? otherwise : found->second[0]; };
    raw.width = int(one(256, 0)), raw.height = int(one(257, 0)), raw.channels = int(one(277, 1));
    if (raw.width <= 0 || raw.height <= 0 || (raw.channels != 1 && raw.channels != 3)) throw std::runtime_error("Not a picture of one or three channels: " + path);
    if (one(259, 1) != 1 || one(284, 1) != 1 || one(274, 1) != 1 || one(258, 32) != 32 || one(339, 3) != 3)
        throw std::runtime_error("Not an uncompressed TIFF of 32-bit floats: " + path);
    const size_t pixel = size_t(raw.channels) * 4, row = size_t(raw.width) * pixel;
    const std::vector<uint64_t>&starts = tags[tags.count(273) ? 273 : 324], &lengths = tags[tags.count(273) ? 279 : 325];
    if (starts.empty() || starts.size() != lengths.size()) throw std::runtime_error("The TIFF has neither strips nor tiles: " + path);
    raw.rows.assign(size_t(raw.height), nullptr);
    if (tags.count(273)) {
        size_t y = 0;
        for (size_t i = 0; i < starts.size(); ++i) {
            if (starts[i] + lengths[i] > size) throw std::runtime_error("The TIFF is cut short: " + path);
            for (size_t k = 0; k + row <= lengths[i] && y < size_t(raw.height); k += row) raw.rows[y++] = bytes + starts[i] + k;
        }
        if (y != size_t(raw.height)) throw std::runtime_error("The TIFF is cut short: " + path);
        return;
    }
    const size_t tileWide = size_t(one(322, 0)), tileHigh = size_t(one(323, 0));
    if (!tileWide || !tileHigh) throw std::runtime_error("The TIFF's tiles have no size: " + path);
    const size_t across = (size_t(raw.width) + tileWide - 1) / tileWide;
    raw.laid.assign(row * size_t(raw.height), 0);
    for (size_t i = 0; i < starts.size(); ++i) {
        const size_t x0 = (i % across) * tileWide, y0 = (i / across) * tileHigh;
        if (y0 >= size_t(raw.height)) break;
        if (lengths[i] < tileWide * tileHigh * pixel || starts[i] + lengths[i] > size) throw std::runtime_error("The TIFF is cut short: " + path);
        const size_t keep = std::min(tileWide, size_t(raw.width) - x0) * pixel;
        for (size_t y = 0; y < std::min(tileHigh, size_t(raw.height) - y0); ++y)
            std::memcpy(raw.laid.data() + (y0 + y) * row + x0 * pixel, bytes + starts[i] + y * tileWide * pixel, keep);
    }
    for (int y = 0; y < raw.height; ++y) raw.rows[size_t(y)] = raw.laid.data() + size_t(y) * row;
}

Raw openPicture(const std::string& path) {
    Raw raw;
    const char* bytes = nullptr;
    size_t size = 0;
    if (inMemory(path)) {
        raw.memory.reset(new Shared(path));
        bytes = raw.memory->bytes(), size = raw.memory->size();
    } else {
        raw.file = wholeFile(path);
        bytes = raw.file.data(), size = raw.file.size();
        if (size > 8 && ((bytes[0] == 'I' && bytes[1] == 'I') || (bytes[0] == 'M' && bytes[1] == 'M'))) {
            readTiff(path, raw);
            return raw;
        }
    }
    const size_t start = pfmHead(bytes, size, path, raw), row = size_t(raw.width) * raw.channels * sizeof(float);
    if (size < start || (size - start) / row < size_t(raw.height)) throw std::runtime_error("The picture is cut short: " + path);
    // A PFM keeps its bottom row first.
    for (int y = 0; y < raw.height; ++y) raw.rows.push_back(bytes + start + size_t(raw.height - 1 - y) * row);
    return raw;
}

Plan readPlan(std::istream& in) {
    Plan plan;
    std::string line;
    while (std::getline(in, line)) {
        std::istringstream words(line);
        std::string what;
        if (!(words >> what)) continue;
        if (what == "size") {
            words >> plan.width >> plan.height;
        } else if (what == "kernel") {
            int taps = 0;
            words >> taps;
            for (int i = 0; i < taps; ++i) { float w = 0; words >> w; plan.kernels.push_back(w); }
        } else if (what == "table") {
            words >> std::ws;
            std::getline(words, plan.table);
        } else if (what == "load" || what == "save" || what == "draw") {
            int slot = -1;
            words >> slot >> std::ws;
            std::string file;
            std::getline(words, file);
            if (slot < 0 || file.empty()) throw std::runtime_error("Cannot read the line: " + line);
            (what == "load" ? plan.loads : what == "save" ? plan.saves : plan.draws).push_back({slot, file});
            plan.slots = std::max(plan.slots, slot + 1);
        } else if (what == "step") {
            Step s{};
            words >> s.kind >> s.a >> s.b >> s.m >> s.out >> s.i0 >> s.i1;
            for (float& f : s.f) words >> f;
            plan.steps.push_back(s);
            plan.slots = std::max({plan.slots, s.a + 1, s.b + 1, s.m + 1, s.out + 1});
        } else {
            throw std::runtime_error("Unknown line in the steps: " + line);
        }
        if (!words && !words.eof()) throw std::runtime_error("Cannot read the line: " + line);
    }
    if (plan.width <= 0 || plan.height <= 0) {
        // Of the render: the first picture read says (Engine::run).
        if (plan.loads.empty()) throw std::runtime_error("The steps give no size and read no picture");
        plan.width = plan.height = 0;
    }
    if (plan.kernels.empty()) plan.kernels.push_back(1.0f);
    for (const auto& drawn : plan.draws)
        if (plan.table.empty() || !inMemory(drawn.second)) throw std::runtime_error("Nothing says how, or where, to draw a picture");
    for (const Step& step : plan.steps) {
        const int largest = (step.kind == composite::MEDIAN) ? step.i0 * step.i0 : 0;
        if (largest > 169) throw std::runtime_error("A median wider than 13 pixels");
        if ((step.kind == composite::BLUR_X || step.kind == composite::BLUR_Y) && (step.i1 < 0 || size_t(step.i1 + step.i0) > plan.kernels.size()))
            throw std::runtime_error("A blur kernel that is not there");
        if (step.out < 0) throw std::runtime_error("A step that makes no picture");
        for (const auto& loaded : plan.loads)
            if (loaded.first == step.out) throw std::runtime_error("A step that writes over a picture loaded");
    }
    return plan;
}

// As many threads as the machine has, each with its share of the rows.
template <typename Work> void eachRow(int height, const Work& work) {
    const int threads = std::max(1, std::min(height, int(std::thread::hardware_concurrency())));
    std::vector<std::thread> workers;
    for (int t = 0; t < threads; ++t)
        workers.emplace_back([&, t]() { for (int y = t; y < height; y += threads) work(y); });
    for (auto& worker : workers) worker.join();
}

// The picture as the steps take it: three floats a pixel, rows from the top, what is not a number made black.
std::vector<float> threeFloats(const Raw& raw) {
    std::vector<float> out(size_t(raw.width) * raw.height * 3);
    eachRow(raw.height, [&](int y) {
        const char* from = raw.rows[size_t(y)];
        float* to = out.data() + size_t(y) * raw.width * 3;
        for (int x = 0; x < raw.width; ++x)
            for (int c = 0; c < 3; ++c) {
                char b[4];
                std::memcpy(b, from + (size_t(x) * raw.channels + (raw.channels == 3 ? c : 0)) * 4, 4);
                if (raw.swapped) std::swap(b[0], b[3]), std::swap(b[1], b[2]);
                float v;
                std::memcpy(&v, b, 4);
                *to++ = composite::finite(v) ? v : 0.0f;
            }
    });
    return out;
}

void check(cudaError_t result, const char* what) {
    if (result != cudaSuccess) throw std::runtime_error(std::string(what) + ": " + cudaGetErrorString(result));
}

// What runs the steps, and keeps from one run to the next the pictures it has read and its room on the graphics card.
class Engine {
public:
    Engine(bool cpu, const std::string& ptx) : cpu_(cpu), ptx_(ptx) {}
    ~Engine() { forget(); }

    // Runs the steps and hands the pictures over. Returns what it ran on, "gpu <name>" or "cpu <threads>".
    std::string run(Plan plan) {
        ++run_;
        if (plan.width <= 0) {
            const Held& first = held(plan.loads.front().second);
            plan.width = first.width, plan.height = first.height;
        }
        for (const auto& loaded : plan.loads) {
            const Held& picture = held(loaded.second);
            if (picture.width != plan.width || picture.height != plan.height)
                throw std::runtime_error("Not a picture of the render's size: " + loaded.second);
        }
        if (!plan.draws.empty() && !table_of_.holds(plan.table)) {
            std::ifstream in(std::filesystem::u8path(plan.table), std::ios::binary);
            if (!table_of_.read(in, plan.table)) throw std::runtime_error("Cannot read the display's table: " + plan.table);
        }
        std::string on;
        if (!cpu_) {
            try {
                on = onGraphicsCard(plan);
            } catch (const std::exception& error) {
                std::cerr << "Graphics card compositing failed (" << error.what() << "); the processor does it." << std::endl;
                releaseCard();
                // Once may be the renderer beside it having all of the card's memory; what goes wrong again stays wrong.
                if (++failures_ > 1) cpu_ = true;
            }
        }
        if (on.empty()) on = onProcessor(plan);
        trim();
        return on;
    }

    void forget() {
        releaseCard();
        pictures_.clear();
    }

private:
    // Which of the engine's own pictures each slot is in: one made by a step nothing takes any more is written over by a later
    // step, so that a long graph needs the room of a few pictures, not of one a step. -1: the slot's picture was loaded.
    struct Layout {
        std::vector<int> place;
        std::vector<int> cleared;           // the places of slots nothing is ever put in: black
        int places = 0;
    };

    static Layout layout(const Plan& plan) {
        const int never = int(plan.steps.size()), none = -2;
        std::vector<int> last(size_t(plan.slots), -1), free;
        for (int i = 0; i < never; ++i)
            for (int slot : {plan.steps[size_t(i)].a, plan.steps[size_t(i)].b, plan.steps[size_t(i)].m})
                if (slot >= 0) last[size_t(slot)] = i;
        for (const auto& saved : plan.saves) last[size_t(saved.first)] = never;
        for (const auto& drawn : plan.draws) last[size_t(drawn.first)] = never;
        Layout made;
        made.place.assign(size_t(plan.slots), none);
        for (const auto& loaded : plan.loads) made.place[size_t(loaded.first)] = -1;
        std::vector<bool> written(size_t(plan.slots), false);
        for (const Step& step : plan.steps) written[size_t(step.out)] = true;
        for (int slot = 0; slot < plan.slots; ++slot)
            if (made.place[size_t(slot)] == none && !written[size_t(slot)]) made.cleared.push_back(made.places), made.place[size_t(slot)] = made.places++;
        for (int i = 0; i < never; ++i) {
            const Step& step = plan.steps[size_t(i)];
            if (made.place[size_t(step.out)] < 0) {
                // (Never where one of its own pictures is: a blur reads its neighbours after they would be written.)
                if (free.empty()) free.push_back(made.places++);
                made.place[size_t(step.out)] = free.back();
                free.pop_back();
            }
            std::vector<int> over;
            for (int slot : {step.a, step.b, step.m, step.out})
                if (slot >= 0 && written[size_t(slot)] && last[size_t(slot)] <= i && std::find(over.begin(), over.end(), slot) == over.end()) over.push_back(slot);
            for (int slot : over) free.push_back(made.place[size_t(slot)]);
        }
        return made;
    }

    struct Held {
        int width = 0, height = 0;
        std::vector<float> pixels;
        float* device = nullptr;
        uint64_t used = 0;
        size_t bytes() const { return size_t(width) * height * 3 * sizeof(float); }
    };

    Held& held(const std::string& name) {
        Held& picture = pictures_[name];
        if (!picture.width) {
            try {
                const Raw raw = openPicture(name);
                picture.pixels = threeFloats(raw);
                picture.width = raw.width, picture.height = raw.height;
            } catch (...) {
                pictures_.erase(name);
                throw;
            }
        }
        picture.used = run_;
        return picture;
    }

    // The pictures no run has taken for a while, let go of once those kept are many: an edit back and forth reads none again.
    void trim() {
        const size_t most = size_t(768) << 20;
        size_t all = 0;
        for (const auto& picture : pictures_) all += picture.second.bytes();
        while (all > most) {
            auto oldest = pictures_.end();
            for (auto it = pictures_.begin(); it != pictures_.end(); ++it)
                if (it->second.used < run_ && (oldest == pictures_.end() || it->second.used < oldest->second.used)) oldest = it;
            if (oldest == pictures_.end()) break;
            all -= oldest->second.bytes();
            if (oldest->second.device) cudaFree(oldest->second.device);
            pictures_.erase(oldest);
        }
    }

    // On the graphics card: nothing where there is none, or it cannot be used, so that the processor does it.
    std::string onGraphicsCard(const Plan& plan) {
        if (!kernel_) {
            int count = 0;
            if (cudaGetDeviceCount(&count) != cudaSuccess || count == 0) return cpu_ = true, "";
            std::ifstream file(std::filesystem::u8path(ptx_), std::ios::binary);
            const std::string ptx((std::istreambuf_iterator<char>(file)), std::istreambuf_iterator<char>());
            if (ptx.empty() || cudaLibraryLoadData(&library_, ptx.c_str(), nullptr, nullptr, 0, nullptr, nullptr, 0) != cudaSuccess)
                return library_ = nullptr, cpu_ = true, "";
            check(cudaLibraryGetKernel(&kernel_, library_, "compositeStep"), "Finding the compositor's program");
            cudaDeviceProp properties{};
            cudaGetDeviceProperties(&properties, 0);
            card_ = properties.name;
        }
        const size_t size = size_t(plan.width) * plan.height * 3 * sizeof(float);
        if (size != roomSize_) {
            for (float* place : room_) cudaFree(place);
            room_.clear();
            if (taken_) cudaFreeHost(taken_);
            taken_ = nullptr;
            roomSize_ = size;
        }
        // One more than the steps need, for a picture turned over as a PFM has it.
        const Layout laid = layout(plan);
        while (room_.size() < size_t(laid.places) + 1) {
            float* made = nullptr;
            check(cudaMalloc(reinterpret_cast<void**>(&made), size), "Room for a picture on the graphics card");
            room_.push_back(made);
        }
        std::vector<float*> slots(size_t(plan.slots), nullptr);
        for (const auto& loaded : plan.loads) {
            Held& picture = held(loaded.second);
            if (!picture.device) {
                float* made = nullptr;
                check(cudaMalloc(reinterpret_cast<void**>(&made), size), "Room for a picture on the graphics card");
                picture.device = made;
                check(cudaMemcpy(made, picture.pixels.data(), size, cudaMemcpyHostToDevice), "Sending a picture");
            }
            slots[size_t(loaded.first)] = picture.device;
        }
        for (size_t i = 0; i < slots.size(); ++i)
            if (laid.place[i] >= 0) slots[i] = room_[size_t(laid.place[i])];
        for (int place : laid.cleared) check(cudaMemset(room_[size_t(place)], 0, size), "Clearing a picture");
        slots.push_back(room_[size_t(laid.places)]);
        const size_t tableBytes = slots.size() * sizeof(float*), kernelBytes = plan.kernels.size() * sizeof(float);
        if (tableBytes + kernelBytes > tableSize_) {
            if (table_) cudaFree(table_);
            table_ = nullptr;
            tableSize_ = 2 * (tableBytes + kernelBytes);
            check(cudaMalloc(reinterpret_cast<void**>(&table_), tableSize_), "Room for the picture table");
        }
        check(cudaMemcpy(table_, slots.data(), tableBytes, cudaMemcpyHostToDevice), "Sending the picture table");
        check(cudaMemcpy(table_ + tableBytes, plan.kernels.data(), kernelBytes, cudaMemcpyHostToDevice), "Sending the blur kernels");
        composite::Pictures device{reinterpret_cast<float**>(table_), reinterpret_cast<float*>(table_ + tableBytes), plan.width, plan.height};
        const dim3 block(16, 16), grid((unsigned(plan.width) + 15) / 16, (unsigned(plan.height) + 15) / 16);
        auto launch = [&](Step step) {
            void* args[] = {&step, &device};
            check(cudaLaunchKernel(reinterpret_cast<const void*>(kernel_), grid, block, args, 0, nullptr), "Running a step");
        };
        for (const Step& step : plan.steps) launch(step);
        for (const auto& drawn : plan.draws) {
            check(cudaDeviceSynchronize(), "Finishing the steps");
            if (!taken_) check(cudaMallocHost(reinterpret_cast<void**>(&taken_), size), "Room for a picture on its way back");
            check(cudaMemcpy(taken_, slots[size_t(drawn.first)], size, cudaMemcpyDeviceToHost), "Taking a picture back");
            draw(drawn.second, plan.width, plan.height, taken_);
        }
        for (const auto& saved : plan.saves) {
            Step turned{};
            turned.kind = composite::FLIP, turned.a = saved.first, turned.b = turned.m = -1, turned.out = int(slots.size()) - 1, turned.i0 = 2;
            launch(turned);
            check(cudaDeviceSynchronize(), "Finishing the steps");
            handOver(saved.second, plan.width, plan.height, [&](char* rows) {
                check(cudaMemcpy(rows, slots.back(), size, cudaMemcpyDeviceToHost), "Taking a picture back");
            });
        }
        return "gpu " + card_;
    }

    std::string onProcessor(const Plan& plan) {
        const size_t size = size_t(plan.width) * plan.height * 3;
        const Layout laid = layout(plan);
        std::vector<std::vector<float>> made(size_t(laid.places), std::vector<float>(size, 0.0f));
        std::vector<float*> slots(size_t(plan.slots), nullptr);
        for (const auto& loaded : plan.loads) slots[size_t(loaded.first)] = held(loaded.second).pixels.data();
        for (size_t i = 0; i < slots.size(); ++i)
            if (laid.place[i] >= 0) slots[i] = made[size_t(laid.place[i])].data();
        const composite::Pictures host{slots.data(), plan.kernels.data(), plan.width, plan.height};
        for (const Step& step : plan.steps)
            eachRow(plan.height, [&](int y) {
                float* out = slots[size_t(step.out)] + size_t(y) * plan.width * 3;
                for (int x = 0; x < plan.width; ++x, out += 3) {
                    float value[3];
                    composite::evaluate(step, host, x, y, value);
                    out[0] = value[0]; out[1] = value[1]; out[2] = value[2];
                }
            });
        const size_t row = size_t(plan.width) * 3 * sizeof(float);
        for (const auto& drawn : plan.draws) draw(drawn.second, plan.width, plan.height, slots[size_t(drawn.first)]);
        for (const auto& saved : plan.saves)
            handOver(saved.second, plan.width, plan.height, [&](char* rows) {
                for (int y = 0; y < plan.height; ++y)
                    std::memcpy(rows + size_t(plan.height - 1 - y) * row, reinterpret_cast<const char*>(slots[size_t(saved.first)]) + size_t(y) * row, row);
            });
        return "cpu " + std::to_string(std::max(1u, std::thread::hardware_concurrency()));
    }

    // A picture, its rows from the top, through the display's table into the caller's memory.
    void draw(const std::string& path, int width, int height, const float* pixels) const {
        const Shared to(path);
        if (to.size() < size_t(width) * height * 4) throw std::runtime_error("No room for the picture in " + path);
        uint8_t* const out = reinterpret_cast<uint8_t*>(to.bytes());
        eachRow(height, [&](int y) { table_of_.row(pixels + size_t(y) * width * 3, 3, unsigned(width), out + size_t(y) * width * 4); });
    }

    // A picture as a PFM, in a file or in memory; fill puts its rows in, the bottom one first.
    template <typename Fill> static void handOver(const std::string& path, int width, int height, const Fill& fill) {
        const std::string head = "PF\n" + std::to_string(width) + " " + std::to_string(height) + "\n-1.0\n";
        const size_t size = size_t(width) * height * 3 * sizeof(float);
        if (inMemory(path)) {
            const Shared to(path);
            if (to.size() < head.size() + size) throw std::runtime_error("No room for the picture in " + path);
            std::memcpy(to.bytes(), head.data(), head.size());
            fill(to.bytes() + head.size());
            return;
        }
        std::vector<char> rows(size);
        fill(rows.data());
        std::ofstream out(std::filesystem::u8path(path), std::ios::binary);
        out.write(head.data(), std::streamsize(head.size()));
        out.write(rows.data(), std::streamsize(rows.size()));
        if (!out) throw std::runtime_error("Cannot write " + path);
    }

    void releaseCard() {
        for (auto& picture : pictures_) {
            if (picture.second.device) cudaFree(picture.second.device);
            picture.second.device = nullptr;
        }
        for (float* place : room_) cudaFree(place);
        room_.clear();
        if (taken_) cudaFreeHost(taken_);
        taken_ = nullptr;
        roomSize_ = 0;
        if (table_) cudaFree(table_);
        table_ = nullptr;
        tableSize_ = 0;
        if (library_) cudaLibraryUnload(library_);
        library_ = nullptr;
        kernel_ = nullptr;
    }

    bool cpu_;
    std::string ptx_, card_;
    int failures_ = 0;
    uint64_t run_ = 0;
    std::map<std::string, Held> pictures_;
    cudaLibrary_t library_ = nullptr;
    cudaKernel_t kernel_ = nullptr;
    std::vector<float*> room_;              // the pictures the steps make, kept for the next run
    size_t roomSize_ = 0;
    DisplayTable table_of_;                 // how the screen shows a picture (draw)
    float* taken_ = nullptr;                // a picture back from the card, on its way to the screen: memory the card writes into
    char* table_ = nullptr;                 // the picture table, then the blur kernels
    size_t tableSize_ = 0;
};

int serve(Engine& engine) {
    // Beside a preview being worked in: Modo comes first.
    SetPriorityClass(GetCurrentProcess(), BELOW_NORMAL_PRIORITY_CLASS);
    std::string line;
    while (std::getline(std::cin, line)) {
        std::istringstream words(line);
        std::string what, number = "0";
        size_t lines = 0;
        if (!(words >> what)) continue;
        if (what == "quit") break;
        if (what == "forget") {
            engine.forget();
            continue;
        }
        try {
            if (what != "run" || !(words >> number >> lines)) throw std::runtime_error("An unknown command: " + line);
            std::stringstream steps;
            for (size_t i = 0; i < lines && std::getline(std::cin, line); ++i) {
                if (!line.empty() && line.back() == '\r') line.pop_back();
                steps << line << '\n';
            }
            const auto began = std::chrono::steady_clock::now();
            const std::string on = engine.run(readPlan(steps));
            char took[32];
            std::snprintf(took, sizeof(took), "%.1f", std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - began).count());
            std::cout << "@@COMPOSITE DONE " << number << " " << on.substr(0, 3) << " " << took << std::endl;
        } catch (const std::exception& error) {
            std::string why = error.what();
            std::replace(why.begin(), why.end(), '\n', ' ');
            std::cout << "@@COMPOSITE FAILED " << number << " " << why << std::endl;
        }
    }
    return 0;
}

}  // namespace

int main(int argc, char** argv) {
    try {
        if (argc < 2) throw std::runtime_error("modo_composite <steps file> | --serve [--cpu] [--ptx <file>]");
        bool cpu = false;
        std::string ptx;
        for (int i = 2; i < argc; ++i) {
            const std::string arg = argv[i];
            if (arg == "--cpu") cpu = true;
            else if (arg == "--ptx" && i + 1 < argc) ptx = argv[++i];
        }
        if (ptx.empty()) {
            // Beside this program, wherever it was started from.
            std::wstring self(32768, L'\0');
            self.resize(GetModuleFileNameW(nullptr, &self[0], DWORD(self.size())));
            ptx = (std::filesystem::path(self).parent_path() / "MoonLightIPRComposite.ptx").u8string();
        }
        Engine engine(cpu, ptx);
        if (std::string(argv[1]) == "--serve") return serve(engine);
        std::ifstream in(argv[1]);
        if (!in) throw std::runtime_error("Cannot read the steps: " + std::string(argv[1]));
        const std::string on = engine.run(readPlan(in));
        std::cout << "@@COMPOSITE " << on << std::endl;
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "modo_composite: " << error.what() << std::endl;
        return 1;
    }
}

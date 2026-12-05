// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The XPU2 session's side of Rhea's neural radiance cache (rhea/DESIGN.md 54): rhea_nrc.dll loaded at run time
// (LoadLibrary; only its C interface, rhea_nrc.h, crosses), trained on a thread of its own from each frame's samples
// (rhea_nrc_samples.h) so that a frame never waits on it, and asked by Rhea's phase one for what its store does not know.
// Training and asking share the one network under a lock.
#pragma once

#include <windows.h>

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <filesystem>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include "rhea_nrc.h"
#include "rhea_nrc_samples.h"

namespace rhea {

class NrcClient {
public:
    using Sample = xpu2::interactive::rheanrc::Sample;
    ~NrcClient() { close(); }
    // The DLL from folder and a network on the first graphics card; false with the reason (no DLL, another version, a
    // card without tensor cores).
    bool open(const std::filesystem::path& folder, std::string& why) {
        if (net_) return true;
        const std::filesystem::path dll = folder / "rhea_nrc.dll";
        if (!std::filesystem::exists(dll)) return why = "rhea_nrc.dll is not in " + folder.string(), false;
        library_ = LoadLibraryExW(dll.wstring().c_str(), nullptr, LOAD_WITH_ALTERED_SEARCH_PATH);
        if (!library_) return why = "rhea_nrc.dll did not load (" + std::to_string(GetLastError()) + ")", false;
        auto get = [&](const char* name) { return reinterpret_cast<void*>(GetProcAddress(library_, name)); };
        version_ = reinterpret_cast<int (*)()>(get("rhea_nrc_version"));
        create_ = reinterpret_cast<RheaNrc* (*)(const char*, char*, int)>(get("rhea_nrc_create"));
        destroy_ = reinterpret_cast<void (*)(RheaNrc*)>(get("rhea_nrc_destroy"));
        train_ = reinterpret_cast<int (*)(RheaNrc*, const float*, const float*, unsigned, float*)>(get("rhea_nrc_train"));
        infer_ = reinterpret_cast<int (*)(RheaNrc*, const float*, float*, unsigned)>(get("rhea_nrc_infer"));
        reset_ = reinterpret_cast<void (*)(RheaNrc*)>(get("rhea_nrc_reset"));
        error_ = reinterpret_cast<const char* (*)(const RheaNrc*)>(get("rhea_nrc_error"));
        if (!version_ || !create_ || !destroy_ || !train_ || !infer_ || !reset_ || !error_) return fail("rhea_nrc.dll lacks a function", why);
        if (version_() != RHEA_NRC_VERSION) return fail("rhea_nrc.dll is of another version", why);
        char reason[512] = {};
        net_ = create_(nullptr, reason, sizeof reason);
        if (!net_) return fail(std::string("no network: ") + reason, why);
        quit_ = false;
        worker_ = std::thread([this] { loop(); });
        return true;
    }
    bool ready() const { return net_ != nullptr; }
    // A frame's samples handed over (moved): trained on in batches by the worker; samples not yet trained on when the next
    // come are replaced (the newest light wins).
    void feed(std::vector<Sample>&& samples) {
        if (!net_ || samples.empty()) return;
        {
            std::lock_guard<std::mutex> lock(mutex_);
            waiting_ = std::move(samples);
        }
        wake_.notify_all();
    }
    // The network's light for n samples' inputs (each RHEA_NRC_INPUTS floats), RHEA_NRC_OUTPUTS floats each out. False
    // where it has not trained enough yet (minSteps) or the call failed.
    bool infer(const float* in, float* out, unsigned n, unsigned long long minSteps = 64) {
        if (!net_ || !n || steps_.load() < minSteps) return false;
        std::lock_guard<std::mutex> lock(netMutex_);
        return infer_(net_, in, out, n) != 0;
    }
    // Forgotten (a new scene): the weights made again, the waiting samples dropped.
    void reset() {
        if (!net_) return;
        {
            std::lock_guard<std::mutex> lock(mutex_);
            waiting_.clear();
        }
        std::lock_guard<std::mutex> lock(netMutex_);
        reset_(net_);
        steps_ = 0;
    }
    unsigned long long steps() const { return steps_.load(); }
    float loss() const { return loss_.load(); }
    double trainSeconds() const { return trainSeconds_.load(); }
    void close() {
        if (worker_.joinable()) {
            {
                std::lock_guard<std::mutex> lock(mutex_);
                quit_ = true;
            }
            wake_.notify_all();
            worker_.join();
        }
        if (net_) destroy_(net_), net_ = nullptr;
        if (library_) FreeLibrary(library_), library_ = nullptr;
    }

private:
    static constexpr unsigned Batch = 1u << 14;  // samples a training step
    static constexpr unsigned MostSteps = 8;     // steps a frame's samples (the rest left)
    bool fail(const std::string& what, std::string& why) {
        why = what;
        if (library_) FreeLibrary(library_), library_ = nullptr;
        return false;
    }
    void loop() {
        std::vector<float> in, target;
        for (;;) {
            std::vector<Sample> batch;
            {
                std::unique_lock<std::mutex> lock(mutex_);
                wake_.wait(lock, [&] { return quit_ || !waiting_.empty(); });
                if (quit_) return;
                batch.swap(waiting_);
            }
            const auto began = std::chrono::steady_clock::now();
            const size_t steps = std::min<size_t>(MostSteps, (batch.size() + Batch - 1) / Batch);
            for (size_t k = 0; k < steps; ++k) {
                const size_t from = k * Batch, n = std::min<size_t>(Batch, batch.size() - from);
                if (!n) break;
                in.resize(n * RHEA_NRC_INPUTS), target.resize(n * RHEA_NRC_OUTPUTS);
                for (size_t i = 0; i < n; ++i) {
                    const Sample& s = batch[from + i];
                    for (int j = 0; j < RHEA_NRC_INPUTS; ++j) in[i * RHEA_NRC_INPUTS + j] = s.in[j];
                    for (int j = 0; j < RHEA_NRC_OUTPUTS; ++j) target[i * RHEA_NRC_OUTPUTS + j] = s.L[j];
                }
                float l = 0;
                std::lock_guard<std::mutex> lock(netMutex_);
                if (!train_(net_, in.data(), target.data(), unsigned(n), k + 1 == steps ? &l : nullptr)) {
                    std::printf("MoonRay XPU2: Rhea's neural cache: training failed: %s\n", error_(net_));
                    std::fflush(stdout);
                    return;
                }
                ++steps_;
                if (k + 1 == steps) loss_ = l;
            }
            trainSeconds_ = std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
        }
    }
    HMODULE library_ = nullptr;
    RheaNrc* net_ = nullptr;
    int (*version_)() = nullptr;
    RheaNrc* (*create_)(const char*, char*, int) = nullptr;
    void (*destroy_)(RheaNrc*) = nullptr;
    int (*train_)(RheaNrc*, const float*, const float*, unsigned, float*) = nullptr;
    int (*infer_)(RheaNrc*, const float*, float*, unsigned) = nullptr;
    void (*reset_)(RheaNrc*) = nullptr;
    const char* (*error_)(const RheaNrc*) = nullptr;
    std::thread worker_;
    std::mutex mutex_, netMutex_;
    std::condition_variable wake_;
    std::vector<Sample> waiting_;
    bool quit_ = false;
    std::atomic<unsigned long long> steps_{0};
    std::atomic<float> loss_{0};
    std::atomic<double> trainSeconds_{0};
};

}  // namespace rhea

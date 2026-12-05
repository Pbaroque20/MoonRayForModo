// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// rhea_nrc.dll loaded as the XPU2 session will load it (MinGW, LoadLibrary, the C interface only), taught a smooth
// glossy-looking function of its inputs, and checked to have learned it: the error on samples it never trained on falls
// well below where it began. Prints JSON lines; exits non-zero on a failed check, 2 when the DLL or card is missing.
// Usage: nrc_selftest <folder of rhea_nrc.dll>
#include <windows.h>

#include <cmath>
#include <cstdio>
#include <random>
#include <string>
#include <vector>

#include "rhea_nrc.h"

namespace {
struct Api {
    int (*version)();
    RheaNrc* (*create)(const char*, char*, int);
    void (*destroy)(RheaNrc*);
    int (*train)(RheaNrc*, const float*, const float*, unsigned, float*);
    int (*infer)(RheaNrc*, const float*, float*, unsigned);
    const char* (*error)(const RheaNrc*);
};

// A target with what NRC is for: a sharp highlight that moves with the view direction, over a position-varying colour.
void target(const float* in, float* out) {
    const float hx = in[3] - in[5], hy = in[4] - in[6];
    const float rough = 0.05f + 0.3f * in[7];
    const float lobe = std::exp(-(hx * hx + hy * hy) / (rough * rough));
    for (int c = 0; c < 3; ++c)
        out[c] = in[8 + c] * (0.5f + 0.5f * std::sin(6.0f * in[c] + c)) + in[11 + c] * 4.0f * lobe;
}
}  // namespace

int main(int argc, char** argv) {
    const std::string folder = argc > 1 ? argv[1] : ".";
    SetDllDirectoryA(folder.c_str());
    HMODULE dll = LoadLibraryA((folder + "\\rhea_nrc.dll").c_str());
    if (!dll) {
        std::printf("{\"check\": \"loaded\", \"ok\": false, \"code\": %lu}\n", GetLastError());
        return 2;
    }
    Api a{};
    a.version = reinterpret_cast<int (*)()>(GetProcAddress(dll, "rhea_nrc_version"));
    a.create = reinterpret_cast<RheaNrc* (*)(const char*, char*, int)>(GetProcAddress(dll, "rhea_nrc_create"));
    a.destroy = reinterpret_cast<void (*)(RheaNrc*)>(GetProcAddress(dll, "rhea_nrc_destroy"));
    a.train = reinterpret_cast<int (*)(RheaNrc*, const float*, const float*, unsigned, float*)>(GetProcAddress(dll, "rhea_nrc_train"));
    a.infer = reinterpret_cast<int (*)(RheaNrc*, const float*, float*, unsigned)>(GetProcAddress(dll, "rhea_nrc_infer"));
    a.error = reinterpret_cast<const char* (*)(const RheaNrc*)>(GetProcAddress(dll, "rhea_nrc_error"));
    int failed = 0;
    auto check = [&](const char* name, bool ok) {
        std::printf("{\"check\": \"%s\", \"ok\": %s}\n", name, ok ? "true" : "false");
        if (!ok) ++failed;
    };
    check("every function found", a.version && a.create && a.destroy && a.train && a.infer && a.error);
    if (failed) return 1;
    check("its version", a.version() == RHEA_NRC_VERSION);
    char why[512] = {};
    RheaNrc* nrc = a.create(nullptr, why, sizeof why);
    if (!nrc) {
        std::printf("{\"check\": \"made\", \"ok\": false, \"why\": \"%s\"}\n", why);
        return 2;
    }
    std::mt19937 rng(7);
    std::uniform_real_distribution<float> u(0.0f, 1.0f);
    auto batch = [&](unsigned n, std::vector<float>& in, std::vector<float>& out) {
        in.resize(size_t(n) * RHEA_NRC_INPUTS), out.resize(size_t(n) * RHEA_NRC_OUTPUTS);
        for (unsigned i = 0; i < n; ++i) {
            for (int k = 0; k < RHEA_NRC_INPUTS; ++k) in[size_t(i) * RHEA_NRC_INPUTS + k] = u(rng);
            target(&in[size_t(i) * RHEA_NRC_INPUTS], &out[size_t(i) * RHEA_NRC_OUTPUTS]);
        }
    };
    std::vector<float> testIn, testOut, got;
    batch(5000, testIn, testOut);  // not a multiple of the batch granularity: padded inside
    got.resize(testOut.size());
    auto error = [&] {
        if (!a.infer(nrc, testIn.data(), got.data(), 5000)) return -1.0;
        double e = 0, t = 0;
        for (size_t i = 0; i < got.size(); ++i) e += (got[i] - testOut[i]) * (got[i] - testOut[i]), t += testOut[i] * testOut[i];
        return std::sqrt(e / t);
    };
    const double before = error();
    std::vector<float> in, out;
    const DWORD began = GetTickCount();
    float loss = 0;
    bool trained = true;
    for (int step = 0; step < 2000 && trained; ++step) {
        batch(1 << 14, in, out);
        trained = a.train(nrc, in.data(), out.data(), 1 << 14, step % 500 == 0 ? &loss : nullptr) != 0;
    }
    const DWORD ms = GetTickCount() - began;
    const double after = error();
    std::printf("{\"error_before\": %.4f, \"error_after\": %.4f, \"train_ms\": %lu, \"why\": \"%s\"}\n", before, after, ms, a.error(nrc));
    check("trained without an error", trained);
    check("inferred", after >= 0 && before >= 0);
    check("learned: unseen error a quarter or less of where it began", after >= 0 && after <= 0.25 * before);
    a.destroy(nrc);
    FreeLibrary(dll);
    return failed ? 1 : 0;
}

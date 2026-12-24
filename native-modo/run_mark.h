// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// A run of numbers' mark: 128 bits that say what it holds, equal for equal runs. For telling a scene's lists apart, not
// for security: about ten times as fast as BLAKE2b, which took a fifth of a second over a car's 126 MB.
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>

// One run of numbers handed over in memory, and its mark (mesh_reader.cpp, scene_meshes.cpp).
struct MeshRun {
    const void* data;
    long long bytes;
    unsigned long long mark[2];
};

// Four lanes of 64 bits, each word mixed in by multiply and rotate, so that a change in any one of them shows.
inline void markOf(const void* data, std::size_t bytes, unsigned long long mark[2]) {
    const std::uint64_t P = 0x9E3779B185EBCA87ull, Q = 0xC2B2AE3D27D4EB4Full, R = 0x165667B19E3779F9ull;
    const auto turn = [](std::uint64_t v, int by) { return (v << by) | (v >> (64 - by)); };
    std::uint64_t lane[4] = {P + Q, Q, 0, 0 - P};
    const char* at = static_cast<const char*>(data);
    std::size_t left = bytes;
    const auto step = [&](const char* from) {
        std::uint64_t word[4];
        std::memcpy(word, from, 32);
        for (int i = 0; i < 4; ++i) lane[i] = turn(lane[i] + word[i] * Q, 31) * P;
    };
    for (; left >= 32; at += 32, left -= 32) step(at);
    char last[32] = {};
    if (left) std::memcpy(last, at, left);
    step(last);
    std::uint64_t a = std::uint64_t(bytes) * R, b = a ^ Q;
    for (int i = 0; i < 4; ++i) { a = turn(a ^ (lane[i] * Q), 27) * P + R; b = turn(b + turn(lane[i], 11 + 7 * i), 33) * Q + P; }
    a ^= a >> 33; a *= Q; a ^= a >> 29; b ^= b >> 31; b *= P; b ^= b >> 32;
    mark[0] = a; mark[1] = b;
}

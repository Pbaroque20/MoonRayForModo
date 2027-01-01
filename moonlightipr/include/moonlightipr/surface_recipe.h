#pragma once
// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 Raphael Tobar. MoonLightIPR is not affiliated with DreamWorks Animation; see moonlightipr/NOTICE.md.
// How a surface comes of its cage: each of its vertices is a fixed mix of a few points, round by round of its subdivision
// (session/subdivide.h). A joint pulled, a morph or any deformer of Modo's moves the cage's points and changes nothing else of a mesh, so the
// surface of a pose is the same mix of other points: worked out on the graphics card in a moment (Renderer::poseMesh), where subdividing the
// mesh anew takes a character a second or two.
#include <cstddef>
#include <cstdint>
#include <vector>

namespace moonlightipr {

struct SurfaceRecipe {
    // One round: the points it starts from, and those it leaves. These are its own, mixed of the ones before and of its faces' middles, and
    // after them those middles, mixed of the points before alone.
    struct Round {
        uint32_t before = 0, own = 0, faces = 0;
        // A row each, the faces' first: from first[row] up to the next row's, which points (from before on: a face's middle); and from
        // shareAt[row] on how much of each. All but a few rows have the shares of many others, which are there once.
        std::vector<uint32_t> first, of, shareAt;
        std::vector<float> share;
        uint32_t points() const { return own + faces; }
    };
    uint32_t cage = 0;              // how many points the cage has
    std::vector<Round> rounds;      // (none: the surface has the cage's points)
    uint32_t vertices() const { return rounds.empty() ? cage : rounds.back().points(); }

    // The surface of a cage's points, three numbers each, worked out on the processor.
    std::vector<float> surface(const float* points) const {
        std::vector<float> from(points, points + size_t(cage) * 3);
        for (const Round& round : rounds) {
            std::vector<float> to(size_t(round.points()) * 3, 0.0f);
            for (size_t row = 0; row + 1 < round.first.size(); ++row) {
                float* sum = &to[(row < round.faces ? size_t(round.own) + row : row - round.faces) * 3];
                float added[3] = {0.0f, 0.0f, 0.0f};
                for (uint32_t k = round.first[row]; k < round.first[row + 1]; ++k) {
                    const uint32_t at = round.of[k];
                    const float* p = at < round.before ? &from[size_t(at) * 3] : &to[(size_t(round.own) + (at - round.before)) * 3];
                    const float much = round.share[round.shareAt[row] + (k - round.first[row])];
                    for (int axis = 0; axis < 3; ++axis) added[axis] += p[axis] * much;
                }
                for (int axis = 0; axis < 3; ++axis) sum[axis] = added[axis];
            }
            from = std::move(to);
        }
        return from;
    }
};

}

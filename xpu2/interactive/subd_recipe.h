// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// How a tessellation's vertices come of its cage's (xpu2_geom.h, X2SubdRecipe), made of the tables its net was kept with (subd_keep.h):
// OpenSubdiv's own refinement as sums over the cage's vertices, and for each vertex the shares of its patch's points that MoonRay's
// evalLimitSurface asks OpenSubdiv for. A joint turned in a drag then needs none of MoonRay's tessellation again.
//
// Included by xpu2_geom.cc, after subd_keep.h.
#pragma once

#include <opensubdiv/far/patchMap.h>
#include <opensubdiv/far/patchTable.h>
#include <opensubdiv/far/stencilTable.h>
#include <opensubdiv/far/stencilTableFactory.h>
#include <tbb/parallel_for.h>

#include <algorithm>
#include <array>
#include <cstring>
#include <memory>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <vector>

namespace moonray {
namespace geom {
namespace internal {

inline void recipeOf(const KeptNet& net, X2SubdRecipe& out) {
    namespace Far = OpenSubdiv::Far;
    constexpr unsigned Most = 20;  // the points of a patch (OpenSubdiv's Gregory patch), as evalLimitSurface has them
    using Row = std::array<float, X2_SUBD_ROW>;
    static_assert(X2_SUBD_ROW == 8 * Most + 2, "a row's numbers");
    struct Bytes {
        size_t operator()(const Row& r) const {
            unsigned long long h = 0xcbf29ce484222325ull;
            for (const float f : r) {
                unsigned u;
                std::memcpy(&u, &f, sizeof u);
                h = (h ^ u) * 0x100000001b3ull;
                h ^= h >> 29;
            }
            return size_t(h);
        }
    };
    struct Same {
        bool operator()(const Row& a, const Row& b) const { return !std::memcmp(a.data(), b.data(), sizeof a); }
    };
    using Rows = std::unordered_map<Row, unsigned, Bytes, Same>;
    const Far::TopologyRefiner& refiner = *net.refiner;
    const Far::PatchTable& patches = *net.patches;
    const auto checked = [](bool fine, const char* what) {
        if (!fine) throw std::runtime_error(what);
    };
    // The patches' points: the cage's vertices, every level's refined ones, then those of the patches about an irregular vertex.
    const size_t cage = size_t(refiner.GetLevel(0).GetNumVertices()), refined = size_t(refiner.GetNumVerticesTotal()), local = size_t(patches.GetNumLocalPoints());
    checked(cage == net.vertexCount, "the cage has other vertices than its net");
    Far::StencilTableFactory::Options options;
    options.interpolationMode = Far::StencilTableFactory::INTERPOLATE_VERTEX;
    options.generateOffsets = true;
    options.generateIntermediateLevels = true;
    options.factorizeIntermediateLevels = true;
    options.maxLevel = unsigned(refiner.GetMaxLevel());
    std::unique_ptr<const Far::StencilTable> mixes(Far::StencilTableFactory::Create(refiner, options));
    if (local) mixes.reset(Far::StencilTableFactory::AppendLocalPointStencilTable(refiner, mixes.get(), patches.GetLocalPointStencilTable()));
    checked(mixes && size_t(mixes->GetNumStencils()) == refined - cage + local, "OpenSubdiv gave another number of points");
    // Each vertex's patch and shares. Most vertices of one patch have the same as those of another in the same place on it: each kept once.
    const size_t count = net.places.size(), many = size_t(patches.GetNumPatchesTotal());
    out.vertexCount = unsigned(count), out.patchCount = unsigned(many);
    out.patches = new unsigned[std::max<size_t>(many * Most, 1)]();
    out.vertexPatch = new unsigned[std::max<size_t>(count, 1)];
    out.vertexRow = new unsigned[std::max<size_t>(count, 1)];
    const Far::PatchMap map(patches);
    constexpr size_t Block = 8192;
    const size_t blocks = (count + Block - 1) / Block;
    std::vector<std::vector<Row>> own(blocks);
    std::vector<std::string> wrong(blocks);
    tbb::parallel_for(size_t(0), blocks, [&](size_t b) {
        Rows known;
        for (size_t i = b * Block, end = std::min(count, i + Block); i < end; ++i) {
            const KeptNet::Place& p = net.places[i];
            out.vertexPatch[i] = ~0u, out.vertexRow[i] = 0;
            if (p.face < 0) continue;
            const Far::PatchTable::PatchHandle* handle = map.FindPatch(p.face, p.u, p.v);
            if (!handle) {
                wrong[b] = "a vertex lies on no patch";
                return;
            }
            const auto points = patches.GetPatchVertices(*handle);
            if (points.size() > int(Most) || size_t(handle->patchIndex) >= many) {
                wrong[b] = "a patch of too many points";
                return;
            }
            // The place and its two directions; and what MoonRay makes a normal and directions of where those two all but coincide: how they
            // change, and the directions in the middle of the face, by the same patch.
            Row row{};
            float *w = row.data(), place[Most];
            patches.EvaluateBasis(*handle, p.u, p.v, w, w + Most, w + 2 * Most, w + 3 * Most, w + 4 * Most, w + 5 * Most);
            patches.EvaluateBasis(*handle, 0.5f, 0.5f, place, w + 6 * Most, w + 7 * Most);
            w[8 * Most] = p.u >= 1.0f ? -1.0f : 1.0f, w[8 * Most + 1] = p.v >= 1.0f ? -1.0f : 1.0f;
            const auto found = known.emplace(row, unsigned(own[b].size()));
            if (found.second) own[b].push_back(row);
            out.vertexPatch[i] = unsigned(handle->patchIndex), out.vertexRow[i] = found.first->second;
        }
    });
    for (const auto& w : wrong) checked(w.empty(), w.c_str());
    for (size_t i = 0; i < count; ++i) {
        if (out.vertexPatch[i] == ~0u) continue;
        const KeptNet::Place& p = net.places[i];
        unsigned* to = out.patches + size_t(out.vertexPatch[i]) * Most;
        if (to[0] || to[1]) continue;  // (written already; no patch has the same point twice at its start)
        const auto points = patches.GetPatchVertices(*map.FindPatch(p.face, p.u, p.v));
        for (int k = 0; k < points.size(); ++k) {
            checked(size_t(points[k]) < refined + local, "a patch's point that is none");
            to[k] = unsigned(points[k]);
        }
    }
    // The points themselves: the cage's, and of the others those that a patch with a vertex on it is made of (of a dragon's 740,000 refined ones
    // half are steps on the way to others, which their sums no longer need).
    std::vector<unsigned> place(refined + local, ~0u);
    for (size_t k = 0; k < cage; ++k) place[k] = unsigned(k);
    for (size_t k = 0; k < many * Most; ++k)
        if (out.patches[k] >= cage) place[out.patches[k]] = 0;
    const auto& sizes = mixes->GetSizes();
    const auto& of = mixes->GetControlIndices();
    const auto& weights = mixes->GetWeights();
    size_t points = cage, terms = 0;
    for (size_t k = 0; k < sizes.size(); ++k)
        if (place[cage + k] != ~0u) place[cage + k] = unsigned(points++), terms += size_t(sizes[k]);
    out.cageCount = unsigned(cage), out.pointCount = unsigned(points);
    out.mixFirst = new unsigned[points - cage + 1];
    out.mixOf = new unsigned[std::max<size_t>(terms, 1)];
    out.mixWeight = new float[std::max<size_t>(terms, 1)];
    size_t from = 0, at = 0, next = 0;
    for (size_t k = 0; k < sizes.size(); from += size_t(sizes[k++])) {
        if (place[cage + k] == ~0u) continue;
        out.mixFirst[next++] = unsigned(at);
        checked(from + size_t(sizes[k]) <= of.size() && from + size_t(sizes[k]) <= weights.size(), "OpenSubdiv's sums are short");
        for (size_t t = from; t < from + size_t(sizes[k]); ++t, ++at) {
            checked(size_t(of[t]) < cage, "a point is mixed of others than the cage's");
            out.mixOf[at] = unsigned(of[t]), out.mixWeight[at] = weights[t];
        }
    }
    out.mixFirst[next] = unsigned(at);
    for (size_t k = 0; k < many * Most; ++k) out.patches[k] = place[out.patches[k]];
    Rows all;
    std::vector<Row> rows;
    std::vector<std::vector<unsigned>> now(blocks);
    for (size_t b = 0; b < blocks; ++b)
        for (const Row& r : own[b]) {
            const auto found = all.emplace(r, unsigned(rows.size()));
            if (found.second) rows.push_back(r);
            now[b].push_back(found.first->second);
        }
    tbb::parallel_for(size_t(0), blocks, [&](size_t b) {
        for (size_t i = b * Block, end = std::min(count, i + Block); i < end; ++i)
            if (out.vertexPatch[i] != ~0u) out.vertexRow[i] = now[b][out.vertexRow[i]];
    });
    out.rowCount = unsigned(rows.size());
    out.rows = new float[std::max<size_t>(rows.size(), 1) * X2_SUBD_ROW]();
    if (!rows.empty()) std::memcpy(out.rows, rows.data(), rows.size() * sizeof(Row));
}

}  // namespace internal
}  // namespace geom
}  // namespace moonray

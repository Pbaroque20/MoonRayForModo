// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 Raphael Tobar. MoonLightIPR is not affiliated with DreamWorks Animation; see moonlightipr/NOTICE.md.
#include "subdivide.h"

#include <iterator>
#include <algorithm>
#include <cmath>
#include <stdexcept>
#include <unordered_map>

namespace moonlightipr {
namespace {

struct Edge {
    uint32_t a, b;                  // vertices, a < b
    uint32_t faces[2] = {0, 0};     // the faces either side
    uint32_t faceCount = 0;
    float sharpness = 0.0f;
};

// A mesh's edges, the faces beside each, and how sharp each is. An edge is found by the lower of its two vertices, each of which has those it
// is that of in a chain (held, next): a table of them all took most of a round's time.
struct Edges {
    std::vector<Edge> all;
    std::vector<uint32_t> held, next;
    explicit Edges(size_t vertices, size_t expected) : held(vertices, UINT32_MAX) { all.reserve(expected), next.reserve(expected); }
    uint32_t find(uint32_t a, uint32_t b) const {
        const uint32_t low = std::min(a, b), high = std::max(a, b);
        uint32_t at = held[low];
        while (at != UINT32_MAX && all[at].b != high) at = next[at];
        return at;
    }
    uint32_t take(uint32_t a, uint32_t b) {
        const uint32_t found = find(a, b);
        if (found != UINT32_MAX) return found;
        const uint32_t low = std::min(a, b), made = uint32_t(all.size());
        all.push_back({low, std::max(a, b)});
        next.push_back(held[low]);
        held[low] = made;
        return made;
    }
};

void add(float* out, const float* in, float weight = 1.0f) {
    for (int k = 0; k < 3; ++k) out[k] += in[k] * weight;
}

// One round of a texture coordinate set, to the quads' corners: Catmull-Clark over the set's own mesh, where a corner's
// vertex is its mesh vertex and its coordinates together, so that a seam is an open edge of it. As MoonRay's default
// (subd_fvar_linear "corners only", OpenSubdiv's): the coordinates move as the surface does, and only a corner of a
// piece of the map stays put. Carried across each face linearly they stayed as the surface moved inward: a texture
// stretched on a coarse cage, a bottle's cork.
void refineUvs(const Cage& cage, const std::vector<uint32_t>& faceStart, const std::vector<uint32_t>& cornerEdge,
               const std::vector<Edge>& meshEdges, const std::vector<float>& uv, std::vector<float>& out) {
    const size_t faceCount = cage.faceSizes.size(), cornerCount = cage.corners.size();
    // The set's vertices: a mesh vertex's corners with the same coordinates are one.
    const size_t meshVertices = cage.positions.size() / 3;
    std::vector<uint32_t> head(meshVertices, UINT32_MAX), next, vertexOf(cornerCount);
    std::vector<float> values;
    values.reserve(cornerCount);
    next.reserve(cornerCount);
    for (size_t c = 0; c < cornerCount; ++c) {
        const float u = uv[c * 2], v = uv[c * 2 + 1];
        uint32_t found = head[cage.corners[c]];
        while (found != UINT32_MAX && (values[size_t(found) * 2] != u || values[size_t(found) * 2 + 1] != v)) found = next[found];
        if (found == UINT32_MAX) {
            found = uint32_t(next.size());
            next.push_back(head[cage.corners[c]]);
            head[cage.corners[c]] = found;
            values.push_back(u);
            values.push_back(v);
        }
        vertexOf[c] = found;
    }
    const size_t count = next.size();
    // Its edges: a mesh edge whose two faces agree on the coordinates at both ends is one, else one each.
    std::vector<Edge> edges;
    edges.reserve(meshEdges.size());
    std::vector<uint32_t> firstOf(meshEdges.size(), UINT32_MAX), edgeOf(cornerCount);
    for (size_t f = 0; f < faceCount; ++f) {
        const uint32_t size = cage.faceSizes[f], start = faceStart[f];
        for (uint32_t i = 0; i < size; ++i) {
            const uint32_t a = vertexOf[start + i], b = vertexOf[start + (i + 1) % size], low = std::min(a, b), high = std::max(a, b);
            const uint32_t mesh = cornerEdge[start + i];
            uint32_t id = firstOf[mesh];
            if (id == UINT32_MAX || edges[id].a != low || edges[id].b != high) {
                const uint32_t made = uint32_t(edges.size());
                edges.push_back({low, high});
                edges.back().sharpness = meshEdges[mesh].sharpness;
                if (id == UINT32_MAX) firstOf[mesh] = made;
                id = made;
            }
            Edge& edge = edges[id];
            if (edge.faceCount < 2) edge.faces[edge.faceCount] = uint32_t(f);
            ++edge.faceCount;
            edgeOf[start + i] = id;
        }
    }
    // Face points, edge points and moved vertices, by the rule refine has for the positions.
    std::vector<float> facePoints(faceCount * 2, 0.0f), edgePoints(edges.size() * 2, 0.0f), moved(count * 2, 0.0f);
    std::vector<float> faceSum(count * 2, 0.0f), edgeSum(count * 2, 0.0f), sharpSum(count * 2, 0.0f), sharpTotal(count, 0.0f);
    std::vector<uint32_t> faceTouch(count, 0), edgeTouch(count, 0), sharpTouch(count, 0);
    for (size_t f = 0; f < faceCount; ++f) {
        const uint32_t size = cage.faceSizes[f], start = faceStart[f];
        for (uint32_t i = 0; i < size; ++i) {
            const uint32_t w = vertexOf[start + i];
            for (int k = 0; k < 2; ++k) facePoints[f * 2 + k] += values[size_t(w) * 2 + k] / size;
        }
        for (uint32_t i = 0; i < size; ++i) {
            const uint32_t w = vertexOf[start + i];
            for (int k = 0; k < 2; ++k) faceSum[size_t(w) * 2 + k] += facePoints[f * 2 + k];
            ++faceTouch[w];
        }
    }
    for (size_t e = 0; e < edges.size(); ++e) {
        const Edge& edge = edges[e];
        const bool open = edge.faceCount != 2;
        const float sharp = open ? 1.0f : std::min(edge.sharpness, 1.0f);
        for (int k = 0; k < 2; ++k) {
            const float middle = 0.5f * (values[size_t(edge.a) * 2 + k] + values[size_t(edge.b) * 2 + k]);
            const float smooth = open ? 0.0f : 0.5f * middle + 0.25f * (facePoints[size_t(edge.faces[0]) * 2 + k] + facePoints[size_t(edge.faces[1]) * 2 + k]);
            edgePoints[e * 2 + k] = sharp * middle + (1.0f - sharp) * smooth;
            edgeSum[size_t(edge.a) * 2 + k] += middle;
            edgeSum[size_t(edge.b) * 2 + k] += middle;
            if (open || edge.sharpness > 0.0f) {
                sharpSum[size_t(edge.a) * 2 + k] += values[size_t(edge.b) * 2 + k];
                sharpSum[size_t(edge.b) * 2 + k] += values[size_t(edge.a) * 2 + k];
            }
        }
        for (uint32_t w : {edge.a, edge.b}) {
            ++edgeTouch[w];
            if (open || edge.sharpness > 0.0f) {
                ++sharpTouch[w];
                sharpTotal[w] += sharp;
            }
        }
    }
    for (size_t w = 0; w < count; ++w) {
        const float n = float(edgeTouch[w]);
        for (int k = 0; k < 2; ++k) {
            const float p = values[w * 2 + k];
            if (!edgeTouch[w] || !faceTouch[w]) { moved[w * 2 + k] = p; continue; }
            const float smooth = faceSum[w * 2 + k] / (faceTouch[w] * n) + edgeSum[w * 2 + k] * 2.0f / (n * n) + p * (n - 3.0f) / n;
            if (sharpTouch[w] < 2) { moved[w * 2 + k] = smooth; continue; }
            const bool corner = sharpTouch[w] > 2 || (edgeTouch[w] == 2 && faceTouch[w] == 1);
            const float crease = corner ? p : 0.75f * p + 0.125f * sharpSum[w * 2 + k];
            const float sharp = std::min(sharpTotal[w] / sharpTouch[w], 1.0f);
            moved[w * 2 + k] = sharp * crease + (1.0f - sharp) * smooth;
        }
    }
    for (size_t f = 0; f < faceCount; ++f) {
        const uint32_t size = cage.faceSizes[f], start = faceStart[f];
        for (uint32_t i = 0; i < size; ++i) {
            const uint32_t previous = (i + size - 1) % size;
            float* to = &out[(size_t(start) + i) * 8];
            for (int k = 0; k < 2; ++k) {
                to[k] = moved[size_t(vertexOf[start + i]) * 2 + k];
                to[2 + k] = edgePoints[size_t(edgeOf[start + i]) * 2 + k];
                to[4 + k] = facePoints[f * 2 + k];
                to[6 + k] = edgePoints[size_t(edgeOf[start + previous]) * 2 + k];
            }
        }
    }
}

// What refine makes its points of, a row a point: the faces' middles, the vertices moved, the edges' points. Its own sums below, written out.
SurfaceRecipe::Round roundOf(const Cage& cage, const std::vector<uint32_t>& faceStart, const std::vector<Edge>& edges, const std::vector<uint32_t>& faceTouch,
                             const std::vector<uint32_t>& edgeTouch, const std::vector<uint32_t>& sharpTouch, const std::vector<float>& sharpTotal) {
    const size_t vertexCount = cage.positions.size() / 3, faceCount = cage.faceSizes.size();
    SurfaceRecipe::Round round;
    round.before = uint32_t(vertexCount), round.own = uint32_t(vertexCount + edges.size()), round.faces = uint32_t(faceCount);
    round.first.reserve(size_t(round.points()) + 1), round.shareAt.reserve(round.points());
    round.of.reserve(cage.corners.size() * 2 + edges.size() * 6 + vertexCount);
    // A row begins, its shares to be given (row) or those of an alike one (alike: where these begin, by what makes them so; none yet: they are to be given).
    const auto row = [&] { round.first.push_back(uint32_t(round.of.size())), round.shareAt.push_back(uint32_t(round.share.size())); };
    std::unordered_map<uint64_t, uint32_t> known;
    const auto alike = [&](uint64_t what) {
        const auto found = known.emplace(what, uint32_t(round.share.size()));
        round.first.push_back(uint32_t(round.of.size())), round.shareAt.push_back(found.first->second);
        return found.second;
    };
    const auto add = [&](uint32_t point, float share) { round.of.push_back(point), round.share.push_back(share); };
    for (size_t f = 0; f < faceCount; ++f) {
        const uint32_t size = cage.faceSizes[f];
        if (alike(size)) round.share.insert(round.share.end(), size, 1.0f / size);
        round.of.insert(round.of.end(), cage.corners.begin() + faceStart[f], cage.corners.begin() + faceStart[f] + size);
    }
    // The faces and the edges about each vertex, one after another.
    std::vector<uint32_t> faceFrom(vertexCount + 1, 0), edgeFrom(vertexCount + 1, 0), aboutFaces(cage.corners.size()), aboutEdges(edges.size() * 2);
    for (size_t v = 0; v < vertexCount; ++v) faceFrom[v + 1] = faceFrom[v] + faceTouch[v], edgeFrom[v + 1] = edgeFrom[v] + edgeTouch[v];
    {
        std::vector<uint32_t> faceAt(faceFrom.begin(), faceFrom.end() - 1), edgeAt(edgeFrom.begin(), edgeFrom.end() - 1);
        for (size_t f = 0; f < faceCount; ++f)
            for (uint32_t i = 0; i < cage.faceSizes[f]; ++i) aboutFaces[faceAt[cage.corners[faceStart[f] + i]]++] = uint32_t(f);
        for (size_t e = 0; e < edges.size(); ++e) aboutEdges[edgeAt[edges[e].a]++] = uint32_t(e), aboutEdges[edgeAt[edges[e].b]++] = uint32_t(e);
    }
    for (size_t v = 0; v < vertexCount; ++v) {
        if (!edgeTouch[v] || !faceTouch[v]) { row(), add(uint32_t(v), 1.0f); continue; }
        const float n = float(edgeTouch[v]);
        const bool creased = sharpTouch[v] >= 2, corner = sharpTouch[v] > 2 || (edgeTouch[v] == 2 && faceTouch[v] == 1);
        if (!creased) {
            // Smooth: itself, what its edges lead to, its faces' middles, by how many there are of each.
            if (alike(uint64_t(1) << 63 | uint64_t(edgeTouch[v]) << 32 | faceTouch[v])) {
                round.share.push_back((n - 3.0f) / n + 1.0f / n);  // (half of each of its edges' middles is the vertex itself)
                round.share.insert(round.share.end(), edgeTouch[v], 1.0f / (n * n));
                round.share.insert(round.share.end(), faceTouch[v], 1.0f / (faceTouch[v] * n));
            }
            round.of.push_back(uint32_t(v));
            for (uint32_t k = edgeFrom[v]; k < edgeFrom[v + 1]; ++k) round.of.push_back(edges[aboutEdges[k]].a == v ? edges[aboutEdges[k]].b : edges[aboutEdges[k]].a);
            for (uint32_t k = faceFrom[v]; k < faceFrom[v + 1]; ++k) round.of.push_back(round.before + aboutFaces[k]);
            continue;
        }
        row();
        const float sharp = std::min(sharpTotal[v] / sharpTouch[v], 1.0f), smooth = 1.0f - sharp;
        add(uint32_t(v), smooth * ((n - 3.0f) / n + 1.0f / n) + sharp * (corner ? 1.0f : 0.75f));
        for (uint32_t k = edgeFrom[v]; k < edgeFrom[v + 1]; ++k) {
            const Edge& edge = edges[aboutEdges[k]];
            const bool marked = edge.faceCount != 2 || edge.sharpness > 0.0f;
            const float share = smooth / (n * n) + (!corner && marked ? 0.125f * sharp : 0.0f);
            if (share != 0.0f) add(edge.a == v ? edge.b : edge.a, share);
        }
        for (uint32_t k = faceFrom[v]; smooth != 0.0f && k < faceFrom[v + 1]; ++k) add(round.before + aboutFaces[k], smooth / (faceTouch[v] * n));
    }
    for (const Edge& edge : edges) {
        const bool open = edge.faceCount != 2;
        const float sharp = open ? 1.0f : std::min(edge.sharpness, 1.0f), smooth = 1.0f - sharp;
        if (sharp == 0.0f) {
            if (alike(uint64_t(1) << 62)) round.share.insert(round.share.end(), 4, 0.25f);
            for (uint32_t of : {edge.a, edge.b, round.before + edge.faces[0], round.before + edge.faces[1]}) round.of.push_back(of);
            continue;
        }
        row();
        add(edge.a, 0.5f * sharp + 0.25f * smooth), add(edge.b, 0.5f * sharp + 0.25f * smooth);
        if (!open && smooth != 0.0f) add(round.before + edge.faces[0], 0.25f * smooth), add(round.before + edge.faces[1], 0.25f * smooth);
    }
    round.first.push_back(uint32_t(round.of.size()));
    return round;
}

// One round: every face becomes one quad per corner. made: how its points come of those before, where asked for.
Cage refine(const Cage& cage, SurfaceRecipe::Round* made = nullptr) {
    const size_t vertexCount = cage.positions.size() / 3, faceCount = cage.faceSizes.size();
    std::vector<uint32_t> faceStart(faceCount + 1, 0);
    for (size_t f = 0; f < faceCount; ++f) faceStart[f + 1] = faceStart[f] + cage.faceSizes[f];

    // Edges, the faces beside each, and how sharp each is.
    Edges net(vertexCount, cage.corners.size() / 2 + cage.corners.size() / 8 + 16);
    std::vector<Edge>& edges = net.all;
    std::vector<uint32_t> cornerEdge(cage.corners.size());
    for (size_t f = 0; f < faceCount; ++f) {
        const uint32_t size = cage.faceSizes[f];
        for (uint32_t i = 0; i < size; ++i) {
            const uint32_t found = net.take(cage.corners[faceStart[f] + i], cage.corners[faceStart[f] + (i + 1) % size]);
            Edge& edge = edges[found];
            if (edge.faceCount < 2) edge.faces[edge.faceCount] = uint32_t(f);
            ++edge.faceCount;
            cornerEdge[faceStart[f] + i] = found;
        }
    }
    for (size_t c = 0; c < cage.creaseSharpness.size(); ++c) {
        const uint32_t found = net.find(cage.creaseEdges[c * 2], cage.creaseEdges[c * 2 + 1]);
        if (found != UINT32_MAX) edges[found].sharpness = std::max(edges[found].sharpness, cage.creaseSharpness[c]);
    }

    Cage out;
    const size_t edgeCount = edges.size();
    // New vertices: the old ones moved, then one per edge, then one per face.
    out.positions.assign((vertexCount + edgeCount + faceCount) * 3, 0.0f);
    float* moved = out.positions.data();
    float* edgePoints = moved + vertexCount * 3;
    float* facePoints = edgePoints + edgeCount * 3;
    for (size_t f = 0; f < faceCount; ++f)
        for (uint32_t i = 0; i < cage.faceSizes[f]; ++i)
            add(facePoints + f * 3, &cage.positions[cage.corners[faceStart[f] + i] * 3], 1.0f / cage.faceSizes[f]);

    // What each vertex gathers for its own rule.
    std::vector<float> faceSum(vertexCount * 3, 0.0f), edgeSum(vertexCount * 3, 0.0f), sharpSum(vertexCount * 3, 0.0f);
    std::vector<uint32_t> faceTouch(vertexCount, 0), edgeTouch(vertexCount, 0), sharpTouch(vertexCount, 0);
    std::vector<float> sharpTotal(vertexCount, 0.0f);
    for (size_t f = 0; f < faceCount; ++f)
        for (uint32_t i = 0; i < cage.faceSizes[f]; ++i) {
            const uint32_t v = cage.corners[faceStart[f] + i];
            add(&faceSum[v * 3], facePoints + f * 3);
            ++faceTouch[v];
        }
    for (size_t e = 0; e < edgeCount; ++e) {
        const Edge& edge = edges[e];
        const float* a = &cage.positions[edge.a * 3];
        const float* b = &cage.positions[edge.b * 3];
        float middle[3] = {0, 0, 0}, smooth[3] = {0, 0, 0};
        add(middle, a, 0.5f);
        add(middle, b, 0.5f);
        // An open edge is as sharp as an edge gets.
        const bool open = edge.faceCount != 2;
        const float sharp = open ? 1.0f : std::min(edge.sharpness, 1.0f);
        if (!open) {
            add(smooth, middle, 0.5f);
            add(smooth, facePoints + edge.faces[0] * 3, 0.25f);
            add(smooth, facePoints + edge.faces[1] * 3, 0.25f);
        }
        add(edgePoints + e * 3, middle, sharp);
        add(edgePoints + e * 3, smooth, 1.0f - sharp);
        for (uint32_t v : {edge.a, edge.b}) {
            add(&edgeSum[v * 3], middle);
            ++edgeTouch[v];
            if (open || edge.sharpness > 0.0f) {
                add(&sharpSum[v * 3], v == edge.a ? b : a);
                ++sharpTouch[v];
                sharpTotal[v] += open ? 1.0f : std::min(edge.sharpness, 1.0f);
            }
        }
    }
    for (size_t v = 0; v < vertexCount; ++v) {
        const float* p = &cage.positions[v * 3];
        float* q = moved + v * 3;
        const float n = float(edgeTouch[v]);
        if (!edgeTouch[v] || !faceTouch[v]) { add(q, p); continue; }    // not part of any face
        float smooth[3] = {0, 0, 0};
        add(smooth, &faceSum[v * 3], 1.0f / (faceTouch[v] * n));
        add(smooth, &edgeSum[v * 3], 2.0f / (n * n));
        add(smooth, p, (n - 3.0f) / n);
        if (sharpTouch[v] < 2) { add(q, smooth); continue; }
        // The end of an open mesh's corner, or where three or more sharp edges meet, stays put.
        const bool corner = sharpTouch[v] > 2 || (edgeTouch[v] == 2 && faceTouch[v] == 1);
        float crease[3] = {0, 0, 0};
        if (corner) add(crease, p);
        else {
            add(crease, p, 0.75f);
            add(crease, &sharpSum[v * 3], 0.125f);
        }
        // A crease that is fading blends towards the smooth position.
        const float sharp = std::min(sharpTotal[v] / sharpTouch[v], 1.0f);
        add(q, crease, sharp);
        add(q, smooth, 1.0f - sharp);
    }

    if (made) *made = roundOf(cage, faceStart, edges, faceTouch, edgeTouch, sharpTouch, sharpTotal);

    // The new quads, and what rides on their corners.
    out.faceSizes.assign(cage.corners.size(), 4);
    out.corners.resize(cage.corners.size() * 4);
    if (!cage.faceMaterials.empty()) out.faceMaterials.resize(cage.corners.size());
    out.uvSets.assign(cage.uvSets.size(), std::vector<float>(cage.corners.size() * 8));
    for (size_t f = 0; f < faceCount; ++f) {
        const uint32_t size = cage.faceSizes[f], start = faceStart[f];
        for (uint32_t i = 0; i < size; ++i) {
            const uint32_t previous = (i + size - 1) % size, quad = start + i;
            uint32_t* corner = &out.corners[size_t(quad) * 4];
            corner[0] = cage.corners[start + i];
            corner[1] = uint32_t(vertexCount) + cornerEdge[start + i];
            corner[2] = uint32_t(vertexCount + edgeCount + f);
            corner[3] = uint32_t(vertexCount) + cornerEdge[start + previous];
            if (!cage.faceMaterials.empty()) out.faceMaterials[quad] = cage.faceMaterials[f];
        }
    }
    for (size_t s = 0; s < cage.uvSets.size(); ++s) refineUvs(cage, faceStart, cornerEdge, edges, cage.uvSets[s], out.uvSets[s]);
    // Each half of a creased edge is one level less sharp.
    for (size_t e = 0; e < edgeCount; ++e) {
        if (edges[e].sharpness <= 1.0f) continue;
        for (uint32_t end : {edges[e].a, edges[e].b}) {
            out.creaseEdges.push_back(end);
            out.creaseEdges.push_back(uint32_t(vertexCount + e));
            out.creaseSharpness.push_back(edges[e].sharpness - 1.0f);
        }
    }
    return out;
}

}

Triangles subdivide(Cage cage, uint32_t levels, SurfaceRecipe* recipe) {
    const size_t vertexCount = cage.positions.size() / 3;
    size_t total = 0;
    for (uint32_t size : cage.faceSizes) {
        if (size < 3) throw std::runtime_error("MoonLightIPR subdivision cage has a face with fewer than three corners");
        total += size;
    }
    if (total != cage.corners.size() || cage.creaseEdges.size() != cage.creaseSharpness.size() * 2
        || (!cage.faceMaterials.empty() && cage.faceMaterials.size() != cage.faceSizes.size()))
        throw std::runtime_error("MoonLightIPR subdivision cage lists do not agree");
    for (uint32_t corner : cage.corners)
        if (corner >= vertexCount) throw std::runtime_error("MoonLightIPR subdivision cage index is out of range");
    for (uint32_t end : cage.creaseEdges)
        if (end >= vertexCount) throw std::runtime_error("MoonLightIPR subdivision crease index is out of range");
    for (const std::vector<float>& set : cage.uvSets)
        if (set.size() != cage.corners.size() * 2) throw std::runtime_error("MoonLightIPR subdivision cage coordinates do not match its corners");

    if (recipe) recipe->cage = uint32_t(vertexCount), recipe->rounds.assign(levels, {});
    for (uint32_t level = 0; level < levels; ++level) cage = refine(cage, recipe ? &recipe->rounds[level] : nullptr);

    // Fans, which for the quads every round leaves are two triangles each.
    Triangles out;
    out.positions = std::move(cage.positions);
    out.uvSets.resize(cage.uvSets.size());
    size_t start = 0;
    for (size_t f = 0; f < cage.faceSizes.size(); ++f) {
        const uint32_t size = cage.faceSizes[f];
        for (uint32_t i = 1; i + 1 < size; ++i) {
            for (uint32_t corner : {uint32_t(0), i, i + 1}) {
                out.indices.push_back(cage.corners[start + corner]);
                for (size_t s = 0; s < cage.uvSets.size(); ++s) {
                    out.uvSets[s].push_back(cage.uvSets[s][(start + corner) * 2]);
                    out.uvSets[s].push_back(cage.uvSets[s][(start + corner) * 2 + 1]);
                }
            }
            if (!cage.faceMaterials.empty()) out.materialIds.push_back(cage.faceMaterials[f]);
        }
        start += size;
    }
    return out;
}

namespace {

// A round that leaves the points there are as they are, and after them the middle of each of these pairs.
SurfaceRecipe::Round middlesOf(size_t before, const std::vector<std::pair<uint32_t, uint32_t>>& pairs) {
    SurfaceRecipe::Round round;
    round.before = uint32_t(before), round.own = uint32_t(before + pairs.size()), round.share = {1.0f, 0.5f, 0.5f};
    round.first.reserve(round.own + 1), round.shareAt.reserve(round.own), round.of.reserve(before + pairs.size() * 2);
    for (uint32_t v = 0; v < round.before; ++v) round.first.push_back(uint32_t(round.of.size())), round.of.push_back(v), round.shareAt.push_back(0);
    for (const auto& [a, b] : pairs) round.first.push_back(uint32_t(round.of.size())), round.of.push_back(a), round.of.push_back(b), round.shareAt.push_back(1);
    round.first.push_back(uint32_t(round.of.size()));
    return round;
}

}

Triangles split(Triangles mesh, uint32_t levels, SurfaceRecipe* recipe) {
    for (uint32_t level = 0; level < levels; ++level) {
        const size_t triangles = mesh.indices.size() / 3, before = mesh.positions.size() / 3;
        std::vector<std::pair<uint32_t, uint32_t>> pairs;
        std::unordered_map<uint64_t, uint32_t> middles;
        auto middle = [&](uint32_t a, uint32_t b) {
            const uint64_t key = (uint64_t(std::min(a, b)) << 32) | std::max(a, b);
            auto found = middles.find(key);
            if (found != middles.end()) return found->second;
            const uint32_t made = uint32_t(mesh.positions.size() / 3);
            for (int axis = 0; axis < 3; ++axis)
                mesh.positions.push_back(0.5f * (mesh.positions[size_t(a) * 3 + axis] + mesh.positions[size_t(b) * 3 + axis]));
            middles.emplace(key, made);
            if (recipe) pairs.emplace_back(a, b);
            return made;
        };
        std::vector<uint32_t> indices;
        indices.reserve(triangles * 12);
        std::vector<uint32_t> materials;
        if (!mesh.materialIds.empty()) materials.reserve(triangles * 4);
        std::vector<std::vector<float>> sets(mesh.uvSets.size());
        for (std::vector<float>& set : sets) set.reserve(triangles * 24);
        for (size_t t = 0; t < triangles; ++t) {
            const uint32_t a = mesh.indices[t * 3], b = mesh.indices[t * 3 + 1], c = mesh.indices[t * 3 + 2];
            const uint32_t ab = middle(a, b), bc = middle(b, c), ca = middle(c, a);
            const uint32_t children[12] = {a, ab, ca, ab, b, bc, ca, bc, c, ab, bc, ca};
            indices.insert(indices.end(), children, children + 12);
            if (!mesh.materialIds.empty()) materials.insert(materials.end(), 4, mesh.materialIds[t]);
            for (size_t s = 0; s < sets.size(); ++s) {
                const float* uv = &mesh.uvSets[s][t * 6];
                const float ua[2] = {uv[0], uv[1]}, ub[2] = {uv[2], uv[3]}, uc[2] = {uv[4], uv[5]};
                const float uab[2] = {0.5f * (ua[0] + ub[0]), 0.5f * (ua[1] + ub[1])}, ubc[2] = {0.5f * (ub[0] + uc[0]), 0.5f * (ub[1] + uc[1])},
                            uca[2] = {0.5f * (uc[0] + ua[0]), 0.5f * (uc[1] + ua[1])};
                const float* corners[12] = {ua, uab, uca, uab, ub, ubc, uca, ubc, uc, uab, ubc, uca};
                for (const float* corner : corners) sets[s].insert(sets[s].end(), corner, corner + 2);
            }
        }
        mesh.indices = std::move(indices);
        mesh.materialIds = std::move(materials);
        mesh.uvSets = std::move(sets);
        if (recipe) recipe->rounds.push_back(middlesOf(before, pairs));
    }
    return mesh;
}


namespace {

// One pass of the distance split: the triangles marked to split, and those a neighbour's new points reach, refined.
struct Refined {
    Triangles mesh;
    std::vector<float> extra;
    bool changed = false;
    std::vector<std::pair<uint32_t, uint32_t>> pairs;   // the new points' (the middle of each)
};

float edgeLength(const std::vector<float>& p, uint32_t a, uint32_t b) {
    const float dx = p[size_t(a) * 3] - p[size_t(b) * 3], dy = p[size_t(a) * 3 + 1] - p[size_t(b) * 3 + 1], dz = p[size_t(a) * 3 + 2] - p[size_t(b) * 3 + 2];
    return std::sqrt(dx * dx + dy * dy + dz * dz);
}

Refined refineOnce(const Triangles& mesh, const std::vector<float>& extra, const float camera[3], float angle) {
    const size_t triangles = mesh.indices.size() / 3;
    auto key = [](uint32_t a, uint32_t b) { return (uint64_t(std::min(a, b)) << 32) | std::max(a, b); };
    // Which triangles a camera this far away needs finer: an edge longer than angle times the distance to its middle.
    std::vector<unsigned char> red(triangles, 0);
    std::unordered_map<uint64_t, uint32_t> middles;    // edges given a middle point (the vertex made later)
    for (size_t t = 0; t < triangles; ++t) {
        const uint32_t* v = &mesh.indices[t * 3];
        for (int e = 0; e < 3 && !red[t]; ++e) {
            const uint32_t a = v[e], b = v[(e + 1) % 3];
            float d2 = 0.0f;
            for (int axis = 0; axis < 3; ++axis) {
                const float mid = 0.5f * (mesh.positions[size_t(a) * 3 + axis] + mesh.positions[size_t(b) * 3 + axis]);
                d2 += (mid - camera[axis]) * (mid - camera[axis]);
            }
            if (edgeLength(mesh.positions, a, b) > angle * std::sqrt(d2)) red[t] = 1;
        }
        if (red[t])
            for (int e = 0; e < 3; ++e) middles.emplace(key(v[e], v[(e + 1) % 3]), 0u);
    }
    if (middles.empty()) return Refined{mesh, extra, false};
    // Closure: a triangle with two or three new points on its edges is split in four as well, until none is left
    // with two (a cut through one new point keeps the shape; through two it would not).
    for (bool more = true; more;) {
        more = false;
        for (size_t t = 0; t < triangles; ++t) {
            if (red[t]) continue;
            const uint32_t* v = &mesh.indices[t * 3];
            int count = 0;
            for (int e = 0; e < 3; ++e) count += middles.count(key(v[e], v[(e + 1) % 3])) ? 1 : 0;
            if (count >= 2) {
                red[t] = 1;
                more = true;
                for (int e = 0; e < 3; ++e) middles.emplace(key(v[e], v[(e + 1) % 3]), 0u);
            }
        }
    }
    Refined out;
    out.changed = true;
    out.mesh.positions = mesh.positions;
    out.extra = extra;
    const bool moving = !extra.empty();
    for (auto& entry : middles) {
        const uint32_t a = uint32_t(entry.first >> 32), b = uint32_t(entry.first & 0xffffffffu);
        entry.second = uint32_t(out.mesh.positions.size() / 3);
        out.pairs.emplace_back(a, b);
        for (int axis = 0; axis < 3; ++axis) {
            out.mesh.positions.push_back(0.5f * (mesh.positions[size_t(a) * 3 + axis] + mesh.positions[size_t(b) * 3 + axis]));
            if (moving) out.extra.push_back(0.5f * (extra[size_t(a) * 3 + axis] + extra[size_t(b) * 3 + axis]));
        }
    }
    out.mesh.uvSets.resize(mesh.uvSets.size());
    // A child of triangle t: its corners, and where each sits in t (barycentric, for its coordinates).
    auto emit = [&](size_t t, const uint32_t* v, const float* const* bary) {
        out.mesh.indices.insert(out.mesh.indices.end(), v, v + 3);
        if (!mesh.materialIds.empty()) out.mesh.materialIds.push_back(mesh.materialIds[t]);
        for (size_t s = 0; s < mesh.uvSets.size(); ++s) {
            const float* uv = &mesh.uvSets[s][t * 6];
            for (int k = 0; k < 3; ++k) {
                out.mesh.uvSets[s].push_back(bary[k][0] * uv[0] + bary[k][1] * uv[2] + bary[k][2] * uv[4]);
                out.mesh.uvSets[s].push_back(bary[k][0] * uv[1] + bary[k][1] * uv[3] + bary[k][2] * uv[5]);
            }
        }
    };
    static const float A[3] = {1, 0, 0}, B[3] = {0, 1, 0}, C[3] = {0, 0, 1};
    static const float AB[3] = {.5f, .5f, 0}, BC[3] = {0, .5f, .5f}, CA[3] = {.5f, 0, .5f};
    const uint32_t none = 0xffffffffu;
    for (size_t t = 0; t < triangles; ++t) {
        const uint32_t a = mesh.indices[t * 3], b = mesh.indices[t * 3 + 1], c = mesh.indices[t * 3 + 2];
        auto found = [&](uint32_t x, uint32_t y) {
            auto it = middles.find(key(x, y));
            return it == middles.end() ? none : it->second;
        };
        const uint32_t ab = found(a, b), bc = found(b, c), ca = found(c, a);
        if (red[t]) {
            const uint32_t kids[4][3] = {{a, ab, ca}, {ab, b, bc}, {ca, bc, c}, {ab, bc, ca}};
            const float* where[4][3] = {{A, AB, CA}, {AB, B, BC}, {CA, BC, C}, {AB, BC, CA}};
            for (int k = 0; k < 4; ++k) emit(t, kids[k], where[k]);
        } else if (ab != none) {
            // One new point: cut in two from the corner across from it, winding kept.
            const uint32_t kids[2][3] = {{a, ab, c}, {ab, b, c}};
            const float* where[2][3] = {{A, AB, C}, {AB, B, C}};
            for (int k = 0; k < 2; ++k) emit(t, kids[k], where[k]);
        } else if (bc != none) {
            const uint32_t kids[2][3] = {{a, b, bc}, {a, bc, c}};
            const float* where[2][3] = {{A, B, BC}, {A, BC, C}};
            for (int k = 0; k < 2; ++k) emit(t, kids[k], where[k]);
        } else if (ca != none) {
            const uint32_t kids[2][3] = {{a, b, ca}, {ca, b, c}};
            const float* where[2][3] = {{A, B, CA}, {CA, B, C}};
            for (int k = 0; k < 2; ++k) emit(t, kids[k], where[k]);
        } else {
            const uint32_t same[3] = {a, b, c};
            const float* where[3] = {A, B, C};
            emit(t, same, where);
        }
    }
    return out;
}

}

Triangles splitByDistance(Triangles mesh, std::vector<float>& extra, const float camera[3], float angle, uint32_t levels, size_t budget, SurfaceRecipe* recipe) {
    if (!(angle > 0.0f) || !std::isfinite(angle)) throw std::runtime_error("MoonLightIPR's distance split needs an angle above 0");
    // Finer first; widened until the triangles fit the budget.
    for (int attempt = 0; attempt < 12; ++attempt, angle *= 1.5f) {
        Triangles held = mesh;
        std::vector<float> moved = extra;
        std::vector<SurfaceRecipe::Round> rounds;
        bool fits = true;
        for (uint32_t level = 0; level < levels; ++level) {
            Refined next = refineOnce(held, moved, camera, angle);
            if (!next.changed) break;
            if (recipe) rounds.push_back(middlesOf(held.positions.size() / 3, next.pairs));
            held = std::move(next.mesh);
            moved = std::move(next.extra);
            if (held.indices.size() / 3 > budget) { fits = false; break; }
        }
        if (fits) {
            extra = std::move(moved);
            if (recipe) recipe->rounds.insert(recipe->rounds.end(), std::make_move_iterator(rounds.begin()), std::make_move_iterator(rounds.end()));
            return held;
        }
    }
    return mesh;    // nothing fits: as it came
}

}

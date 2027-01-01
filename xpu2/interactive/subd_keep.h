// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// What a subdivision mesh's tessellation leaves for the next one of the same net (xpu2_geom.cc). Of MoonRay's
// OpenSubdivMesh::tessellate, most of the time goes into what the faces' connections alone decide: its edge and vertex
// tables, OpenSubdiv's refinement and patches. A pose, a morph or an animated frame moves the points and changes none of
// it (a dragon's two meshes of 40,000 faces: 1.9 s a pose, 1.2 s of them that). Those are kept and handed to the next
// tessellation; all that reads the points runs as before.
//
// The function that uses them (KeptMesh::tessellateKept) is MoonRay's own, taken out of its OpenSubdivMesh.cc by
// build_geom.py with the statements that make those tables replaced by the ones below, and the arithmetic it calls is
// the library's own: the same quads, bit for bit. XPU2_SESSION_SUBD_KEEP=0: MoonRay's function as it stands; check: both,
// and their results compared.
//
// Included by xpu2_geom.cc, after MoonRay's headers.
#pragma once

namespace moonray {
namespace geom {
namespace internal {

// One net: what its connections are, and what was made of them.
struct KeptNet {
    struct Channel {
        int channel = -1, vertexCount = 0;
        SubdivisionMesh::IndexBuffer indices;
        std::unique_ptr<SubdTopologyIdLookup> lookup;
        std::vector<SubdQuadTopology> quads;
        bool made = false;
        bool sameNet(const Channel& o) const { return channel == o.channel && vertexCount == o.vertexCount && indices == o.indices; }
    };
    int scheme = 0, boundary = 0, fvarLinear = 0, textureRate = 0;
    size_t vertexCount = 0;
    bool hasTextureSt = false, noTessellation = false;
    SubdivisionMesh::FaceVertexCount faceVertexCount;
    SubdivisionMesh::IndexBuffer indices, creaseIndices, cornerIndices, holeIndices;
    SubdivisionMesh::SharpnessBuffer creaseSharpness, cornerSharpness;
    std::vector<char> assigned;      // each face's: whether anything is assigned to it
    std::vector<Channel> channels;   // the net itself (-1), then each face-varying attribute's
    // Its faces in pieces, for the edges' adaptive counts (factors), and each quad's edges in the control mesh.
    struct Piece {
        SubdivisionMesh::FaceVertexCount faceVertexCount;
        SubdivisionMesh::IndexBuffer indices;   // of the piece's own vertices
        std::vector<int> vertices;              // which those are
        size_t firstFace = 0, firstQuad = 0;
    };
    std::vector<Piece> pieces;
    std::vector<std::array<int, 2 * sQuadVertexCount>> edges;
    int edgeCount = 0;
    // OpenSubdiv's refinement of it and the patches, for one depth of refinement.
    std::unique_ptr<OpenSubdiv::Far::TopologyRefiner> refiner;
    std::unique_ptr<const OpenSubdiv::Far::PatchTable> patches;
    int depth = -1;
    // Where on the net each vertex of its last tessellation lies, and that tessellation's number, where one asked for them (KeptNets::placing):
    // what x2SubdRecipe makes its answer of.
    struct Place {
        int face;
        float u, v;
    };
    std::vector<Place> places;
    unsigned long long placed = 0;
    template <class Samples>
    void placesOf(const Samples& samples, unsigned long long number) {
        placed = number;
        places.clear();
        if (!number) return;
        places.reserve(samples.size());
        for (const auto& s : samples) places.push_back({int(s.mFaceId), s.mUv[0], s.mUv[1]});
    }
    size_t bytes = 0;
    unsigned long long used = 0;

    bool sameNet(const KeptNet& o) const {
        if (scheme != o.scheme || boundary != o.boundary || fvarLinear != o.fvarLinear || textureRate != o.textureRate || vertexCount != o.vertexCount ||
            hasTextureSt != o.hasTextureSt || noTessellation != o.noTessellation || channels.size() != o.channels.size() ||
            faceVertexCount != o.faceVertexCount || indices != o.indices || creaseIndices != o.creaseIndices || cornerIndices != o.cornerIndices ||
            holeIndices != o.holeIndices || creaseSharpness != o.creaseSharpness || cornerSharpness != o.cornerSharpness || assigned != o.assigned) return false;
        for (size_t k = 0; k < channels.size(); ++k) if (!channels[k].sameNet(o.channels[k])) return false;
        return true;
    }
    Channel& of(int channel) {
        for (Channel& c : channels) if (c.channel == channel) return c;
        throw std::runtime_error("a face-varying channel the net has not");
    }
    // tessellate's tables, made once. The edges' (a hash of every edge) serve the quads alone, and go with them.
    template <class... Args>
    const SubdTopologyIdLookup& lookup(int channel, const Args&... args) {
        Channel& c = of(channel);
        if (!c.lookup) c.lookup = std::make_unique<SubdTopologyIdLookup>(args...);
        return *c.lookup;
    }
    template <class... Args>
    const std::vector<SubdQuadTopology>& quads(const OpenSubdivMesh& mesh, int channel, const Args&... args) {
        Channel& c = of(channel);
        if (!c.made) {
            c.quads = mesh.generateSubdQuadTopology(args...);
            decltype(c.lookup->mEdgeIds)().swap(c.lookup->mEdgeIds);
            c.made = true;
        }
        return c.quads;
    }
    void cut(const OpenSubdivMesh& mesh, const scene_rdl2::rdl2::Layer* layer) {
        const SubdTopologyIdLookup control(int(vertexCount), faceVertexCount, indices, noTessellation);
        const std::vector<SubdQuadTopology> of = mesh.generateSubdQuadTopology(layer, control, faceVertexCount, indices, noTessellation);
        edges.resize(of.size());
        for (size_t q = 0; q < of.size(); ++q)
            for (size_t e = 0; e < sQuadVertexCount; ++e) {
                edges[q][e] = of[q].mEdgeId0[e], edges[q][sQuadVertexCount + e] = of[q].mEdgeId1[e];
                edgeCount = std::max(edgeCount, std::max(of[q].mEdgeId0[e], of[q].mEdgeId1[e]) + 1);
            }
        const size_t faces = faceVertexCount.size(), count = std::max<size_t>(1, std::min<size_t>(tbb::this_task_arena::max_concurrency(), faces / 1024));
        std::vector<int> own(vertexCount, -1);
        std::vector<Piece> all;
        size_t face = 0, index = 0, quad = 0;
        for (size_t k = 0; k < count; ++k) {
            Piece p;
            p.firstFace = face, p.firstQuad = quad;
            for (const size_t end = faces * (k + 1) / count; face < end; ++face) {
                const size_t n = faceVertexCount[face];
                p.faceVertexCount.push_back(faceVertexCount[face]);
                for (size_t v = 0; v < n; ++v, ++index) {
                    int& at = own[indices[index]];
                    if (at < 0) at = int(p.vertices.size()), p.vertices.push_back(int(indices[index]));
                    p.indices.push_back(at);
                }
                quad += n == sQuadVertexCount ? 1 : n;
            }
            for (const int v : p.vertices) own[v] = -1;
            all.push_back(std::move(p));
        }
        pieces = std::move(all);  // whole or none
    }
    // computeSubdTessellationFactor: how many vertices each edge takes. By the camera (adaptive), MoonRay's own function
    // works on the pieces side by side, and an edge two of them share takes the larger count, as it does of all its faces.
    std::vector<SubdTessellationFactor> factors(const OpenSubdivMesh& mesh, const SubdivisionMesh::VertexBuffer& all, float adaptiveError,
                                                int resolution, const scene_rdl2::rdl2::Layer* layer,
                                                const std::vector<mcrt_common::Frustum>& frustums, const std::vector<mcrt_common::Fishtum>& fishtums,
                                                bool displacement, bool none) {
        if (none || adaptiveError <= scene_rdl2::math::sEpsilon || (frustums.empty() && fishtums.empty()) || faceVertexCount.size() < 2048)
            return mesh.computeSubdTessellationFactor(layer, frustums, fishtums, displacement, none);
        if (pieces.empty()) cut(mesh, layer);
        const size_t steps = all.get_time_steps();
        std::vector<std::vector<SubdTessellationFactor>> made(pieces.size());
        tbb::parallel_for(size_t(0), pieces.size(), [&](size_t k) {
            const Piece& p = pieces[k];
            SubdivisionMesh::VertexBuffer vertices(p.vertices.size(), steps);
            for (size_t t = 0; t < steps; ++t)
                for (size_t v = 0; v < p.vertices.size(); ++v) vertices(v, t) = all(p.vertices[v], t);
            std::vector<int> ids(p.faceVertexCount.size());
            for (size_t f = 0; f < ids.size(); ++f) ids[f] = mesh.getControlFaceAssignmentId(int(p.firstFace + f));
            OpenSubdivMesh part(SubdivisionMesh::Scheme(scheme), SubdivisionMesh::FaceVertexCount(p.faceVertexCount), SubdivisionMesh::IndexBuffer(p.indices),
                                std::move(vertices), LayerAssignmentId(std::move(ids)), shading::PrimitiveAttributeTable());
            part.setMeshResolution(resolution);
            part.setAdaptiveError(adaptiveError);
            made[k] = part.computeSubdTessellationFactor(layer, frustums, fishtums, displacement, none);
        });
        std::vector<int> most(size_t(edgeCount), 0);
        const auto counts = [](SubdTessellationFactor& f, size_t e) -> int& { return e < sQuadVertexCount ? f.mEdge0Factor[e] : f.mEdge1Factor[e - sQuadVertexCount]; };
        std::vector<SubdTessellationFactor> result(edges.size());
        for (size_t k = 0; k < pieces.size(); ++k) {
            const size_t end = k + 1 < pieces.size() ? pieces[k + 1].firstQuad : edges.size();
            if (made[k].size() != end - pieces[k].firstQuad) throw std::runtime_error("a piece of a subdivision mesh gave another number of quads");
            for (size_t q = pieces[k].firstQuad; q < end; ++q)
                for (size_t e = 0; e < 2 * sQuadVertexCount; ++e)
                    if (const int id = edges[q][e]; id >= 0) most[id] = std::max(most[id], counts(made[k][q - pieces[k].firstQuad], e));
        }
        for (size_t q = 0; q < edges.size(); ++q)
            for (size_t e = 0; e < 2 * sQuadVertexCount; ++e) counts(result[q], e) = edges[q][e] >= 0 ? most[edges[q][e]] : 0;
        return result;
    }
    // The refinement's depth, as tessellate takes it from the edges' resolution.
    static int depthOf(int resolution) { return scene_rdl2::math::log2i(resolution); }
    bool refined(int resolution) const { return patches && depth == depthOf(resolution); }
    void refinedTo(OpenSubdiv::Far::TopologyRefiner* r, const OpenSubdiv::Far::PatchTable* p, int resolution) {
        refiner.reset(r);
        patches.reset(p);
        depth = depthOf(resolution);
    }
    // About what it holds: a refined face with its edges and vertices, a patch with its control points.
    size_t size() const {
        size_t n = faceVertexCount.size() * 9 + indices.size() * 12 + creaseIndices.size() * 8 + cornerIndices.size() * 8 + edges.size() * sizeof edges[0] +
                   places.size() * sizeof(Place);
        for (const Channel& c : channels) n += c.indices.size() * 4 + c.quads.size() * sizeof(SubdQuadTopology);
        const size_t fvar = channels.size() - 1 + (hasTextureSt ? 1 : 0);
        if (refiner) n += size_t(refiner->GetNumFacesTotal()) * (144 + 48 * fvar) + size_t(refiner->GetNumEdgesTotal()) * 48 + size_t(refiner->GetNumVerticesTotal()) * 108;
        if (patches) n += size_t(patches->GetNumPatchesTotal()) * (96 + 96 * fvar) + size_t(patches->GetNumLocalPoints()) * 192;
        return n;
    }
};

// The nets kept, the last used first to stay: within a budget, and none where the machine is short of memory.
struct KeptNets {
    std::vector<std::unique_ptr<KeptNet>> nets;
    unsigned long long clock = 0;
    unsigned reused = 0;
    unsigned long long placing = 0, numbers = 0;  // the number of the tessellation under way, where it is asked to be told (KeptNet::places)
    static size_t budget() {
        static const size_t most = [] {
            const char* v = std::getenv("XPU2_SESSION_SUBD_KEEP_MB");
            return size_t(v && *v ? std::max(0l, std::atol(v)) : 1024l) << 20;
        }();
        MEMORYSTATUSEX m{};
        m.dwLength = sizeof m;
        return GlobalMemoryStatusEx(&m) && m.dwMemoryLoad < 80 ? most : 0;
    }
    // This mesh's net: the one kept from before, or a new one to fill.
    KeptNet& of(const OpenSubdivMesh& mesh, const ControlMeshData& control, const FaceVaryingAttributes& varying,
                const scene_rdl2::rdl2::Layer* layer, bool hasTextureSt, bool noTessellation);
    void trim() {
        const size_t most = budget();
        std::sort(nets.begin(), nets.end(), [](const auto& a, const auto& b) { return a->used > b->used; });
        size_t held = 0, stay = 0;
        while (stay < nets.size() && held + nets[stay]->bytes <= most) held += nets[stay++]->bytes;
        nets.resize(stay);
    }
};

// A mesh MoonRay made, tessellated with its net's kept tables. (No data of its own: any OpenSubdivMesh is one.)
struct KeptMesh : OpenSubdivMesh {
    void tessellateKept(KeptNets& nets, const TessellationParams& tessellationParams, TessellationStats& stats);
};

} // namespace internal
} // namespace geom
} // namespace moonray

// MoonRay's pieces (build_geom.py's kept_source): its face-varying attributes and samples as it declares them, its
// refiner's making, and its tessellate as tessellateKept.
#include "moonray_subd_kept.inc"

namespace moonray {
namespace geom {
namespace internal {

inline KeptNet& KeptNets::of(const OpenSubdivMesh& mesh, const ControlMeshData& control, const FaceVaryingAttributes& varying,
                             const scene_rdl2::rdl2::Layer* layer, bool hasTextureSt, bool noTessellation) {
    auto net = std::make_unique<KeptNet>();
    net->scheme = int(control.mScheme);
    net->boundary = int(control.mBoundaryInterpolation);
    net->fvarLinear = int(control.mFVarLinearInterpolation);
    net->textureRate = int(control.mTextureRate);
    net->vertexCount = control.mVertices.size();
    net->hasTextureSt = hasTextureSt;
    net->noTessellation = noTessellation;
    net->faceVertexCount = control.mFaceVertexCount;
    net->indices = control.mIndices;
    net->creaseIndices = control.mCreaseIndices;
    net->creaseSharpness = control.mCreaseSharpness;
    net->cornerIndices = control.mCornerIndices;
    net->cornerSharpness = control.mCornerSharpness;
    net->holeIndices = control.mHoleIndices;
    net->assigned.resize(control.mFaceVertexCount.size());
    for (size_t f = 0; f < net->assigned.size(); ++f) {
        const int id = mesh.getControlFaceAssignmentId(int(f));
        net->assigned[f] = id != -1 && (layer->lookupMaterial(id) != nullptr || layer->lookupVolumeShader(id) != nullptr);
    }
    net->channels.emplace_back();
    net->channels.back().vertexCount = int(hasTextureSt ? control.mTextureVertices.size() : control.mVertices.size());
    net->channels.back().indices = hasTextureSt ? control.mTextureIndices : control.mIndices;
    for (const auto& key : varying.getAllKeys()) {
        const auto& buffer = varying.getAttributeBuffer(key);
        net->channels.emplace_back();
        net->channels.back().channel = buffer.mChannel;
        net->channels.back().vertexCount = buffer.getVertexCount();
        net->channels.back().indices = buffer.mIndices;
    }
    KeptNet* found = nullptr;
    for (auto& n : nets) if (n->sameNet(*net)) found = n.get();
    if (found) ++reused;
    else {
        nets.push_back(std::move(net));
        found = nets.back().get();
    }
    found->used = ++clock;
    return *found;
}

} // namespace internal
} // namespace geom
} // namespace moonray

// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// A mesh that a joint, a morph or any deformer of Modo's gives another pose while it is pulled (INDEXER.md, "A pose followed live"): the
// points of its cage are others, and how the surface comes of them is not. Worked out by the recipe its last tessellation left
// (xpu2_geom.h, X2SubdRecipe), a dragon of a million vertices takes a few milliseconds where MoonRay's tessellation of it takes a second.
//
// Included by cpu_scene.h, after its library's functions and MeshData.
#pragma once

// The geometries of the scene that a deformer bends, as the kit names them (the UserData /modo/xpu2/posed, its string_values). How their
// tessellation comes of their cages is kept, and their shapes are not written to the disk: each pose is another, met once.
struct PosedNames {
    bool has(const std::string& name) {
        std::lock_guard<std::mutex> hold(lock);
        return names.count(name) > 0;
    }
    void are(std::set<std::string> now) {
        std::lock_guard<std::mutex> hold(lock);
        names = std::move(now);
    }
    std::mutex lock;
    std::set<std::string> names;
};
inline PosedNames& posedNames() {
    static PosedNames n;
    return n;
}

namespace displace {  // (mesh_displacement.h)
inline std::vector<V3> smoothNormals(const std::vector<V3>& p, const std::vector<int>& faces, int corners);
}
struct PoseRecipe {
    static constexpr unsigned Points = 20;  // of a patch
    X2SubdRecipe r{};
    X2SubdRecipeFreeFn release = nullptr;
    // What the texture coordinates make of a vertex's directions along its patch: dP/ds and dP/dt of dP/du and dP/dv, four numbers each. And
    // whether the mesh's normals point as those directions turn (1) or against it (-1).
    std::vector<float> ways;
    float side = 1.0f;
    double madeSeconds = 0;
    std::shared_ptr<const MeshData::PolyPose> poly;  // (of a polygon mesh: nothing of the above but how many vertices and points it has)

    PoseRecipe() = default;
    PoseRecipe(const PoseRecipe&) = delete;
    PoseRecipe& operator=(const PoseRecipe&) = delete;
    ~PoseRecipe() {
        if (release) release(&r);
    }

    static unsigned threadsFor(size_t vertices) {
        // (Two left to Modo, which bends the next pose meanwhile.)
        const unsigned all = std::max(1u, std::thread::hardware_concurrency());
        return vertices < 20000 ? 1u : std::max(1u, std::min(24u, all > 4 ? all - 2 : all));
    }
    // vertex(i, place, along u, along v, normal) for each vertex that a face has, by several threads; the cage in world space. The normal, and the
    // directions where those two all but coincide, by the rule of MoonRay's evalLimitSurface.
    template <class F>
    void surface(const std::vector<V3>& cage, const F& vertex) const {
        struct alignas(16) Four {
            float v[4];
        };
        std::vector<Four> points(r.pointCount);
        const unsigned threads = threadsFor(r.vertexCount), mixed = r.pointCount - r.cageCount;
        std::atomic<unsigned> nextPoint{0}, nextVertex{0}, pointsLeft{mixed};
        for (unsigned i = 0; i < r.cageCount; ++i) points[i] = {{cage[i].x, cage[i].y, cage[i].z, 0.0f}};
        const auto work = [&] {
            constexpr unsigned Some = 2048;
            for (unsigned from; (from = nextPoint.fetch_add(Some)) < mixed;) {
                const unsigned to = std::min(mixed, from + Some);
                for (unsigned p = from; p < to; ++p) {
                    __m128 sum = _mm_setzero_ps();
                    for (unsigned k = r.mixFirst[p]; k < r.mixFirst[p + 1]; ++k)
                        sum = _mm_add_ps(sum, _mm_mul_ps(_mm_set1_ps(r.mixWeight[k]), _mm_load_ps(points[r.mixOf[k]].v)));
                    _mm_store_ps(points[r.cageCount + p].v, sum);
                }
                pointsLeft.fetch_sub(to - from, std::memory_order_acq_rel);
            }
            while (pointsLeft.load(std::memory_order_acquire)) _mm_pause();  // (every patch has all its points)
            for (unsigned from; (from = nextVertex.fetch_add(Some)) < r.vertexCount;)
                for (unsigned i = from, to = std::min(r.vertexCount, from + Some); i < to; ++i) {
                    if (r.vertexPatch[i] == ~0u) continue;
                    const unsigned* of = r.patches + size_t(r.vertexPatch[i]) * Points;
                    const float* w = r.rows + size_t(r.vertexRow[i]) * X2_SUBD_ROW;
                    __m128 at = _mm_setzero_ps(), u = at, v = at;
                    for (unsigned k = 0; k < Points; ++k) {
                        const __m128 c = _mm_load_ps(points[of[k]].v);
                        at = _mm_add_ps(at, _mm_mul_ps(c, _mm_set1_ps(w[k])));
                        u = _mm_add_ps(u, _mm_mul_ps(c, _mm_set1_ps(w[Points + k])));
                        v = _mm_add_ps(v, _mm_mul_ps(c, _mm_set1_ps(w[2 * Points + k])));
                    }
                    alignas(16) float a[4], b[4], d[4];
                    _mm_store_ps(a, at), _mm_store_ps(b, u), _mm_store_ps(d, v);
                    V3 along{b[0], b[1], b[2]}, across{d[0], d[1], d[2]}, normal = surface::cross(along, across);
                    const float length = std::sqrt(surface::dot(normal, normal));
                    if (length > 1e-5f * (std::sqrt(surface::dot(along, along)) + std::sqrt(surface::dot(across, across)))) normal = surface::mul(normal, 1.0f / length);
                    else {
                        const auto sum = [&](unsigned which) {
                            __m128 s = _mm_setzero_ps();
                            for (unsigned k = 0; k < Points; ++k) s = _mm_add_ps(s, _mm_mul_ps(_mm_load_ps(points[of[k]].v), _mm_set1_ps(w[which * Points + k])));
                            alignas(16) float f[4];
                            _mm_store_ps(f, s);
                            return V3{f[0], f[1], f[2]};
                        };
                        coinciding(along, across, normal, sum(3), sum(4), sum(5), sum(6), sum(7), w[8 * Points], w[8 * Points + 1]);
                    }
                    vertex(i, V3{a[0], a[1], a[2]}, along, across, normal);
                }
        };
        std::vector<std::thread> pool;
        try {
            for (unsigned t = 1; t < threads; ++t) pool.emplace_back(work);
        } catch (const std::system_error&) {
            // No more threads to be had: those there are, and this one, do the work.
        }
        work();
        for (auto& t : pool) t.join();
    }
    // The normal between two directions that all but coincide, or of which one is nothing (the tip of a claw, where a face's corners lie on one
    // another): as the directions change from there into the face; and in their place those in the face's middle.
    static void coinciding(V3& u, V3& v, V3& normal, const V3& uu, const V3& uv, const V3& vv, const V3& middleU, const V3& middleV, float alongU, float alongV) {
        const auto unit = [](const V3& c, V3& to) {
            const float length = std::sqrt(surface::dot(c, c));
            to = surface::mul(c, 1.0f / length);
            return std::isfinite(to.x) && std::isfinite(to.y) && std::isfinite(to.z);
        };
        const V3 byU = surface::add(surface::cross(uu, v), surface::cross(u, uv)), byV = surface::add(surface::cross(uv, v), surface::cross(u, vv));
        const bool told = unit(surface::add(surface::mul(byU, alongU), surface::mul(byV, alongV)), normal);
        u = middleU, v = middleV;
        if (!told && !unit(surface::cross(u, v), normal)) u = {1, 0, 0}, v = {0, 1, 0}, normal = {0, 0, 1};
    }
    // each(k) for so many, in parts by several threads where there are many.
    template <class F>
    static void inParts(size_t count, const F& each) {
        constexpr size_t Some = 16384;
        std::atomic<size_t> next{0};
        const auto work = [&] {
            for (size_t from; (from = next.fetch_add(Some)) < count;)
                for (size_t k = from, to = std::min(count, from + Some); k < to; ++k) each(k);
        };
        std::vector<std::thread> pool;
        try {
            for (size_t t = 1; t < std::min<size_t>(threadsFor(count), count / Some + 1); ++t) pool.emplace_back(work);
        } catch (const std::system_error&) {
        }
        work();
        for (auto& t : pool) t.join();
    }
    // A polygon mesh's: its points are the cage's, its normals the scene's own for this pose, or those points' smoothed.
    void posePolygons(const std::vector<V3>& cage, MeshData& m) const {
        m.positions = cage;
        if (m.normals.empty()) return;
        if (!poly->faces.empty()) m.normals = displace::smoothNormals(m.positions, poly->faces, poly->corners);
        if (m.cornerNormals && m.cornerNormals->size() == poly->given && (poly->from.empty() ? poly->given == m.normals.size() : poly->from.size() == m.normals.size()))
            inParts(m.normals.size(), [&](size_t k) { m.normals[k] = (*m.cornerNormals)[poly->from.empty() ? k : poly->from[k]]; });
        else if (poly->given) return;
        if (poly->sign < 0) inParts(m.normals.size(), [&](size_t k) { m.normals[k] = surface::mul(m.normals[k], -1.0f); });
    }
    // The mesh with its cage there: its places, normals and derivatives written over those it had.
    void pose(const std::vector<V3>& cage, MeshData& m) const {
        if (poly) return posePolygons(cage, m);
        const bool ways4 = !ways.empty() && m.dpds.size() == r.vertexCount && m.dpdt.size() == r.vertexCount;
        surface(cage, [&](unsigned i, const V3& at, const V3& u, const V3& v, const V3& normal) {
            m.positions[i] = at;
            m.normals[i] = surface::mul(normal, side);
            if (ways4) {
                const float* w = ways.data() + 4 * size_t(i);
                m.dpds[i] = surface::add(surface::mul(u, w[0]), surface::mul(v, w[1]));
                m.dpdt[i] = surface::add(surface::mul(u, w[2]), surface::mul(v, w[3]));
            }
        });
    }
    // The recipe of a mesh's tessellation, proven on the cage it was made of: it must give that very surface, else it is not used (null, why).
    static std::shared_ptr<const PoseRecipe> of(const MeshData& m, std::string& why) {
        const auto began = std::chrono::steady_clock::now();
        const auto& lib = subdLibrary();
        if (!m.recipe || !m.cage) return why = "its tessellation left no recipe", nullptr;
        if (m.poly) {
            auto made = std::make_shared<PoseRecipe>();
            made->poly = m.poly, made->r.vertexCount = unsigned(m.positions.size()), made->r.cageCount = made->r.pointCount = unsigned(m.cage->size());
            if (made->r.vertexCount != made->r.cageCount) return why = "it has other vertices than its polygons", nullptr;
            return why = m.poly->given ? "its points, and a normal for each corner" : "its points", made;
        }
        if (!lib.recipe || !lib.recipeFree) return why = "the geometry library tells none", nullptr;
        auto made = std::make_shared<PoseRecipe>();
        char error[256] = {0};
        if (!lib.recipe(m.recipe, &made->r, error, sizeof error)) return why = error, nullptr;
        made->release = lib.recipeFree;
        const X2SubdRecipe& r = made->r;
        const size_t n = m.positions.size();
        if (r.vertexCount != n || m.normals.size() != n || m.dpds.size() != n || m.dpdt.size() != n || r.cageCount != m.cage->size())
            return why = "it has other vertices than the mesh", nullptr;
        // How far apart two ways of adding up the same sum may come out: a ten-thousandth of the mesh, whose vertices lie many times that apart.
        // (MoonRay adds in the camera's space, where a mesh far off has fewer digits left.)
        V3 low = m.cage->front(), high = low;
        for (const V3& p : *m.cage)
            low = {std::min(low.x, p.x), std::min(low.y, p.y), std::min(low.z, p.z)}, high = {std::max(high.x, p.x), std::max(high.y, p.y), std::max(high.z, p.z)};
        const V3 across = surface::add(high, surface::mul(low, -1.0f));
        const float apart = 1e-4f * std::max({across.x, across.y, across.z});
        made->ways.resize(4 * n);
        std::atomic<size_t> off{0}, with{0}, against{0}, bent{0}, narrow{0};
        made->surface(*m.cage, [&](unsigned i, const V3& at, const V3& u, const V3& v, const V3& normal) {
            const V3 d = surface::add(at, surface::mul(m.positions[i], -1.0f));
            if (!(std::fabs(d.x) <= apart && std::fabs(d.y) <= apart && std::fabs(d.z) <= apart)) off.fetch_add(1, std::memory_order_relaxed);
            // a and b of w = a u + b v, for w in their plane.
            const double uu = surface::dot(u, u), uv = surface::dot(u, v), vv = surface::dot(v, v), det = uu * vv - uv * uv;
            // (A face narrower than two ways of adding up may lie apart has its normal of that rounding: MoonRay's is as good as any.)
            const float c = surface::dot(normal, m.normals[i]);
            const bool thin = det < double(apart) * apart * std::max(uu, vv);
            (c > 0.999f ? with : c < -0.999f ? against : thin ? narrow : bent).fetch_add(1, std::memory_order_relaxed);
            float* w = made->ways.data() + 4 * size_t(i);
            for (int k = 0; k < 2; ++k) {
                const V3& to = k ? m.dpdt[i] : m.dpds[i];
                const double tu = surface::dot(to, u), tv = surface::dot(to, v);
                const bool plain = det > 1e-10 * uu * vv && det > 0;
                w[2 * k] = plain ? float((tu * vv - tv * uv) / det) : k ? 0.0f : 1.0f;
                w[2 * k + 1] = plain ? float((tv * uu - tu * uv) / det) : k ? 1.0f : 0.0f;
            }
        });
        const size_t few = n / 1000 + 4;
        char text[240];
        std::snprintf(text, sizeof text, "%zu of %zu vertices elsewhere, %zu normals with it, %zu against, %zu neither, %zu on faces too narrow to tell", off.load(), n, with.load(),
                      against.load(), bent.load(), narrow.load());
        if (off > few || std::min(with.load(), against.load()) + bent > 5 * few) return why = std::string("it gives another surface: ") + text, nullptr;
        made->side = against > with ? -1.0f : 1.0f;
        made->madeSeconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
        why = text;
        return made;
    }
};

// The recipes made and being made, each on a thread of its own as soon as its mesh is there (soon), so that a joint pulled finds it.
class PoseRecipes {
public:
    using Made = std::pair<std::shared_ptr<const PoseRecipe>, std::string>;
    // told: called once it is there, on the thread that made it; not where there is none.
    void soon(const std::shared_ptr<const MeshData>& mesh, std::function<void()> told = {}) {
        if (!mesh || !mesh->recipe) return;
        std::lock_guard<std::mutex> hold(lock_);
        if (!known_.count(mesh->recipe))
            known_[mesh->recipe] = std::async(std::launch::async, [mesh, told = std::move(told)] {
                Made made = make(mesh);
                if (made.first && told) told();
                return made;
            }).share();
    }
    // The one of this mesh, waited for; null, and why, where there is none.
    std::shared_ptr<const PoseRecipe> of(const std::shared_ptr<const MeshData>& mesh, std::string& why) {
        soon(mesh);
        std::shared_future<Made> one;
        {
            std::lock_guard<std::mutex> hold(lock_);
            const auto found = mesh ? known_.find(mesh->recipe) : known_.end();
            if (found == known_.end()) return why = "its tessellation left no recipe", nullptr;
            one = found->second;
        }
        const Made& made = one.get();
        why = made.second;
        return made.first;
    }
    // Those of these meshes stay; the others are let go of.
    void keep(const std::set<unsigned long long>& of) {
        std::lock_guard<std::mutex> hold(lock_);
        for (auto i = known_.begin(); i != known_.end();)
            i = of.count(i->first) || i->second.wait_for(std::chrono::seconds(0)) != std::future_status::ready ? std::next(i) : known_.erase(i);
    }

private:
    static Made make(const std::shared_ptr<const MeshData>& mesh) {
        std::string why;
        try {
            auto made = PoseRecipe::of(*mesh, why);
            if (made)
                std::printf("MoonRay XPU2: %s can follow a pose: %u points of its cage's %u, %u rows for %u vertices, made in %.0f ms (%s)\n", mesh->name.c_str(),
                            made->r.pointCount, made->r.cageCount, made->r.rowCount, made->r.vertexCount, made->madeSeconds * 1000.0, why.c_str());
            else std::printf("MoonRay XPU2: %s cannot follow a pose: %s\n", mesh->name.c_str(), why.c_str());
            std::fflush(stdout);
            return {made, why};
        } catch (const std::exception& e) {
            return {nullptr, e.what()};
        }
    }
    std::mutex lock_;
    std::map<unsigned long long, std::shared_future<Made>> known_;
};
inline PoseRecipes& poseRecipes() {
    static auto* r = new PoseRecipes;  // (never let go of: a thread may still be at one as the process ends)
    return *r;
}

// The mesh another is a pose of (MeshData::posedFrom), or itself.
inline const MeshData* restOf(const MeshData* m) { return m && m->posedFrom ? m->posedFrom.get() : m; }

// Meshes in poses, two or three of each used in turn: what a pose does not change (some 30 MB of a dragon) is copied once, not at each step.
class PosedMeshes {
public:
    // here: its points worked out here as well as on the graphics card (async_pose.cu); not for a drag's step, which that one alone draws.
    std::shared_ptr<const MeshData> of(const std::shared_ptr<const MeshData>& rest, const std::shared_ptr<const PoseRecipe>& recipe,
                                       std::shared_ptr<const std::vector<V3>> cage, const float worldToObject[12], bool here = true,
                                       std::shared_ptr<const std::vector<V3>> normals = {}) {
        std::shared_ptr<MeshData> m;
        auto& held = held_[rest.get()];
        for (auto& one : held)
            if (one.use_count() == 1) {
                m = one;
                break;
            }
        if (!m) {
            m = std::make_shared<MeshData>(*rest);
            m->posedFrom = rest;
            // (Never taken for the mesh the scene has: the next whole preparation is to make that one.)
            m->signature.clear(), m->shape.clear(), m->displacementKey.clear(), m->placeable = false;
            held.push_back(m);
        }
        m->parts.clear();
        m->cage = std::move(cage), m->cornerNormals = std::move(normals);
        std::copy(worldToObject, worldToObject + 12, m->worldToObject);
        m->posedBy = recipe, m->laidOut = false;
        if (here) layOut(*m);
        ++m->poses;
        return m;
    }
    static void layOut(MeshData& m) {
        if (!m.laidOut && m.posedBy) m.posedBy->pose(*m.cage, m);
        m.laidOut = true;
    }
    // Those of these meshes stay.
    void keep(const std::set<const MeshData*>& rests) {
        for (auto i = held_.begin(); i != held_.end();) i = rests.count(i->first) ? std::next(i) : held_.erase(i);
    }

private:
    std::map<const MeshData*, std::vector<std::shared_ptr<MeshData>>> held_;
};

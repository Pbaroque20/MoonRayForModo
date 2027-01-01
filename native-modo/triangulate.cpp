// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// polygons.py's cutting of polygons into triangles, for the plugin's Python (polygons.triangulate): MoonRay's n-gon ear
// clipping (geom/TriMesh.cc, TriMesh::splitNGons) or the "N-gons triangulated cleanly" override's, a fan where it finds
// no ear or a face is not one to clip, the same arithmetic in doubles, the same tests in the same order. In Python each
// face was a step of its own (a car's 291 meshes with n-gons, 6.7 s of a scene written; MoonLightIPR's packing of a mesh
// of quads, a corner at a time).
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <limits>
#include <thread>
#include <vector>

namespace {

struct V { double x, y, z; };
V sub(const V& a, const V& b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
V cross(const V& a, const V& b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
double dot(const V& a, const V& b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
V unit(const V& a) {
    const double length = std::sqrt(dot(a, a));
    return length ? V{a.x / length, a.y / length, a.z / length} : V{0.0, 0.0, 0.0};
}

// polygons._unit_normal: MoonRay's unitNormal of three points.
V unitNormal(const V& a, const V& b, const V& c) {
    auto det = [](const V& r0, const V& r1, const V& r2) { return dot(r0, cross(r1, r2)); };
    const double x = det({1, a.y, a.z}, {1, b.y, b.z}, {1, c.y, c.z});
    const double y = det({a.x, 1, a.z}, {b.x, 1, b.z}, {c.x, 1, c.z});
    const double z = det({a.x, a.y, 1}, {b.x, b.y, 1}, {c.x, c.y, 1});
    const double m = std::max(1e-6, std::sqrt(x * x + y * y + z * z));
    return {x / m, y / m, z / m};
}

V summed(const std::vector<V>& p) {
    V total{0.0, 0.0, 0.0};
    for (size_t i = 0; i < p.size(); ++i) {
        const V c = cross(p[i], p[(i + 1) % p.size()]);
        total = {total.x + c.x, total.y + c.y, total.z + c.z};
    }
    return total;
}

// polygons._inside: whether p lies in the triangle a, b, c.
bool inside(const V& p, const V& a, const V& b, const V& c) {
    const V v0 = sub(b, a), v1 = sub(c, a), v2 = sub(p, a);
    const double d00 = dot(v0, v0), d01 = dot(v0, v1), d11 = dot(v1, v1), d20 = dot(v2, v0), d21 = dot(v2, v1);
    const double den = d00 * d11 - d01 * d01;
    if (!den) return false;
    const double y = (d11 * d20 - d01 * d21) / den;
    const double w = (d00 * d21 - d01 * d20) / den;
    return 1.0 - y - w >= 0 && y >= 0 && w >= 0;
}

// polygons.ear_clip: the triangles of a flat polygon of more than four corners as its corners' places in it, or false
// where it is fanned instead.
bool earClip(const std::vector<V>& p, bool clean, std::vector<uint32_t>& out) {
    const size_t n = p.size();
    if (n <= 4) return false;
    V normal;
    double near = 0.0;
    if (clean) {
        // polygons._clean_normal.
        const V total = summed(p);
        const double length = std::sqrt(dot(total, total));
        V lo = p[0], hi = p[0];
        for (const V& q : p) {
            lo = {std::min(lo.x, q.x), std::min(lo.y, q.y), std::min(lo.z, q.z)};
            hi = {std::max(hi.x, q.x), std::max(hi.y, q.y), std::max(hi.z, q.z)};
        }
        const double extent = std::sqrt((hi.x - lo.x) * (hi.x - lo.x) + (hi.y - lo.y) * (hi.y - lo.y) + (hi.z - lo.z) * (hi.z - lo.z));
        if (!(std::isfinite(length) && extent > 0 && length / 2 > 1e-10 * extent * extent)) return false;
        normal = {total.x / length, total.y / length, total.z / length};
        for (size_t i = 1; i < n; ++i)
            if (std::fabs(dot(sub(p[i], p[0]), normal)) > 1e-4 * extent) return false;
        const double reach = 1e-7 * extent;
        near = reach * reach;
    } else {
        // polygons._area, _planar and _normal: MoonRay's own tests.
        const V total = summed(p);
        const double area = dot(total, unitNormal(p[0], p[1], p[2])) / 2.0;
        if (std::isnan(area) || area < 1e-6) return false;
        const V across = cross(sub(p[0], p[1]), sub(p[2], p[1]));
        for (size_t i = 3; i < n; ++i)
            if (!(std::fabs(dot(unit(sub(p[0], p[i])), across)) <= 1e-6)) return false;
        normal = unit(area < 0.0 ? V{-total.x, -total.y, -total.z} : total);
    }
    std::vector<uint32_t> local(n);
    for (size_t i = 0; i < n; ++i) local[i] = uint32_t(i);
    const size_t start = out.size();
    while (local.size() > 3) {
        const size_t m = local.size();
        bool cut = false;
        for (size_t step = 0; step < m; ++step) {
            const size_t i = m - 1 - step;
            const uint32_t ia = local[i], ib = local[(i + m - 1) % m], ic = local[(i + 1) % m];
            const V& va = p[ia];
            const V& vb = p[ib];
            const V& vc = p[ic];
            // A corner turned against the face is no ear; nor is one whose triangle holds another corner.
            if (dot(cross(sub(vc, va), sub(vb, va)), normal) < 0.0) continue;
            bool holds = false;
            for (uint32_t l : local) {
                if (l == ia || l == ib || l == ic) continue;
                if (clean) {
                    const V da = sub(p[l], va), db = sub(p[l], vb), dc = sub(p[l], vc);
                    if (std::min(std::min(dot(da, da), dot(db, db)), dot(dc, dc)) <= near) continue;
                }
                if (inside(p[l], vb, va, vc)) { holds = true; break; }
            }
            if (holds) continue;
            out.push_back(ib); out.push_back(ia); out.push_back(ic);
            local.erase(local.begin() + long(i));
            cut = true;
            break;
        }
        if (!cut) { out.resize(start); return false; }
    }
    out.insert(out.end(), local.begin(), local.end());
    return true;
}

}  // namespace

// The faces (counts, and their corners into points: three doubles each) cut into triangles. clean: the override's rules,
// else MoonRay's. keep: triangles and quads are kept whole (as MoonRay is handed a mesh, polygons.cut_mesh), else every
// face is cut into triangles, a quad as (0, 1, 2, 0, 2, 3) (MoonLightIPR). For each new corner, the place of the old corner
// it is among the old corners (places); for each new face its old face (faces_out) and its number of corners (sizes).
// made: the new corners and faces written. Returns 0, or -1 where the room given is short or a corner is out of range.
extern "C" __declspec(dllexport) int MR_triangulate(const double* points, long long pointCount, const uint32_t* corners,
                                                    const int32_t* counts, long long faceCount, int clean, int keep,
                                                    uint32_t* places, int32_t* faces_out, int32_t* sizes,
                                                    long long cornerRoom, long long faceRoom, long long* made) {
    long long at = 0, cornersMade = 0, facesMade = 0;
    std::vector<V> polygon;
    std::vector<uint32_t> cut;
    for (long long f = 0; f < faceCount; ++f) {
        const long long size = counts[f];
        if (size < 0) return -1;
        const bool whole = keep ? size <= 4 : size == 3;
        cut.clear();
        bool clipped = false;
        if (!whole && size > 4) {
            polygon.resize(size_t(size));
            for (long long k = 0; k < size; ++k) {
                const uint32_t v = corners[at + k];
                if ((long long)v >= pointCount) return -1;
                polygon[size_t(k)] = {points[3LL * v], points[3LL * v + 1], points[3LL * v + 2]};
            }
            clipped = earClip(polygon, clean != 0, cut);
        }
        if (whole) {
            if (cornersMade + size > cornerRoom || facesMade + 1 > faceRoom) return -1;
            for (long long k = 0; k < size; ++k) places[cornersMade++] = uint32_t(at + k);
            faces_out[facesMade] = int32_t(f);
            sizes[facesMade++] = int32_t(size);
        } else {
            if (!clipped)
                for (long long k = 1; k + 1 < size; ++k) { cut.push_back(0); cut.push_back(uint32_t(k)); cut.push_back(uint32_t(k + 1)); }
            if (cornersMade + (long long)cut.size() > cornerRoom || facesMade + (long long)cut.size() / 3 > faceRoom) return -1;
            for (size_t k = 0; k < cut.size(); k += 3) {
                for (size_t j = 0; j < 3; ++j) places[cornersMade++] = uint32_t(at + cut[k + j]);
                faces_out[facesMade] = int32_t(f);
                sizes[facesMade++] = 3;
            }
        }
        at += size;
    }
    made[0] = cornersMade;
    made[1] = facesMade;
    return 0;
}

namespace {
// work(hand) for each of so many hands at once, 0 by this thread. They ask Modo for nothing, and work throws nothing.
template <class Work> void atOnce(int hands, const Work& work) {
    std::vector<std::thread> others;
    try {
        for (int hand = 1; hand < hands; ++hand) others.emplace_back([&work, hand] { work(hand); });
    } catch (...) {}
    const int had = int(others.size()) + 1;
    work(0);
    for (int hand = had; hand < hands; ++hand) work(hand);      // (no thread to be had for it)
    for (std::thread& other : others) other.join();
}
bool sound(const float* values, long long count) {
    bool all = true;
    for (long long k = 0; k < count; ++k) all &= std::fabs(values[k]) <= std::numeric_limits<float>::max();
    return all;
}
}  // namespace

// A polygon mesh as MoonLightIPR is handed it (moonlightipr_scene.mesh_payload, which lays it out the same way where this cannot be asked): cut into triangles
// as MR_triangulate cuts them, each number laid where the session reads it, on several threads. In Python each run was gathered, copied and put on behind the
// others by itself: 0.3 s of the AC Cobra's first picture, 2 of a car of ten million triangles (2027-01-01).
// in: the points (three floats each), the corners, each face's number of them; then, or null, a normal for each corner, the points as the shutter closes, the
// points at rest, a normal for each corner whose edges are hard, each face's material; then the sets of texture coordinates, two floats a corner. sizes: how
// many points, corners, faces and sets. room: what it comes to (rows.packed_mesh). 0; else something is not as it should be, which Python says.
extern "C" __declspec(dllexport) int MR_pack_mesh(const void* const* in, const long long* sizes, int clean, unsigned char* out, long long room) {
    try {
        const auto points = static_cast<const float*>(in[0]), normals = static_cast<const float*>(in[3]), hard = static_cast<const float*>(in[6]);
        const auto corners = static_cast<const uint32_t*>(in[1]), materials = static_cast<const uint32_t*>(in[7]);
        const auto counts = static_cast<const int32_t*>(in[2]);
        const float* const ways[2] = {static_cast<const float*>(in[4]), static_cast<const float*>(in[5])};
        const long long pointCount = sizes[0], cornerCount = sizes[1], faceCount = sizes[2], sets = sizes[3], triangles = cornerCount - 2 * faceCount;
        const long long made = normals ? cornerCount : pointCount;      // the vertices it has: with normals of their own, one a corner
        if (faceCount < 1 || triangles < faceCount || made > 0xffffffffLL || triangles > 0xffffffffLL) return 1;
        // Where each run goes, one behind another.
        unsigned char* at = out;
        const auto run = [&](bool there, long long bytes) { unsigned char* const from = at; if (there) at += bytes; return there ? from : nullptr; };
        unsigned char* const head = run(true, 8);
        float* const positions = reinterpret_cast<float*>(run(true, 12 * made));
        float* const shading = reinterpret_cast<float*>(run(normals, 12 * made));
        uint32_t* const indices = reinterpret_cast<uint32_t*>(run(true, 12 * triangles));
        uint32_t* const worn = reinterpret_cast<uint32_t*>(run(materials, 4 * triangles));
        unsigned char* const many = run(sets > 0, 4);
        std::vector<float*> maps;
        for (long long k = 0; k < sets; ++k) maps.push_back(reinterpret_cast<float*>(run(true, 24 * triangles)));
        float* moved[2];
        for (int k = 0; k < 2; ++k) moved[k] = reinterpret_cast<float*>(run(ways[k], 12 * made));
        float* const keys = reinterpret_cast<float*>(run(hard, 36 * triangles));
        if (at - out != room) return 2;
        const uint32_t told[2] = {uint32_t(made), uint32_t(triangles)}, setsTold = uint32_t(sets);
        std::memcpy(head, told, 8);
        if (many) std::memcpy(many, &setsTold, 4);
        // Each hand's faces, and the first corner of them.
        const int hands = cornerCount < 60000 ? 1 : int(std::min(8u, std::max(1u, std::thread::hardware_concurrency())));
        std::vector<long long> first(size_t(hands) + 1), corner(size_t(hands) + 1);
        long long sum = 0;
        for (int hand = 0, next = 0; hand <= hands; ++hand) {
            const long long upTo = faceCount * hand / hands;
            for (; next < upTo; ++next) { if (counts[next] < 3) return 3; sum += counts[next]; }
            first[size_t(hand)] = upTo, corner[size_t(hand)] = sum;
        }
        if (sum != cornerCount) return 3;
        std::atomic<bool> bad{false};
        const auto byHand = [&](long long count, int hand) { return count * hand / hands; };
        atOnce(hands, [&](int hand) {
            bool well = true;
            for (long long c = corner[size_t(hand)]; c < corner[size_t(hand) + 1]; ++c) well &= (long long)corners[c] < pointCount;
            if (!well) { bad = true; return; }
            // The vertices: a point each, or a corner each.
            const long long from = byHand(made, hand), to = byHand(made, hand + 1);
            const auto laid = [&](const float* what, float* where) {
                if (!normals) std::memcpy(where + 3 * from, what + 3 * from, size_t(12 * (to - from)));
                else for (long long c = from; c < to; ++c) {
                    if ((long long)corners[c] >= pointCount) { well = false; return; }
                    std::memcpy(where + 3 * c, what + 3LL * corners[c], 12);
                }
                well &= sound(where + 3 * from, 3 * (to - from));
            };
            laid(points, positions);
            for (int k = 0; k < 2; ++k) if (ways[k]) laid(ways[k], moved[k]);
            if (normals) {
                std::memcpy(shading + 3 * from, normals + 3 * from, size_t(12 * (to - from)));
                well &= sound(shading + 3 * from, 3 * (to - from));
            }
            // The triangles.
            std::vector<V> polygon;
            std::vector<uint32_t> cut;
            long long c = corner[size_t(hand)], t = c - 2 * first[size_t(hand)];
            const long long began = t;
            for (long long f = first[size_t(hand)]; f < first[size_t(hand) + 1]; ++f) {
                const long long size = counts[f];
                cut.clear();
                if (size > 4) {
                    polygon.resize(size_t(size));
                    for (long long k = 0; k < size; ++k) {
                        const float* p = points + 3LL * corners[c + k];
                        polygon[size_t(k)] = {p[0], p[1], p[2]};
                    }
                    if (!earClip(polygon, clean != 0, cut)) cut.clear();
                }
                if (cut.empty()) for (long long k = 1; k + 1 < size; ++k) { cut.push_back(0); cut.push_back(uint32_t(k)); cut.push_back(uint32_t(k + 1)); }
                if ((long long)cut.size() != 3 * (size - 2)) { well = false; break; }
                for (size_t k = 0; k < cut.size(); ++k) {
                    const long long place = c + cut[k], to3 = 3 * t + (long long)k;
                    indices[to3] = normals ? uint32_t(place) : corners[place];
                    for (long long set = 0; set < sets; ++set) std::memcpy(maps[size_t(set)] + 2 * to3, static_cast<const float*>(in[8 + set]) + 2 * place, 8);
                    if (keys) std::memcpy(keys + 3 * to3, hard + 3 * place, 12);
                }
                if (worn) for (long long k = 0; k < size - 2; ++k) worn[t + k] = materials[f];
                c += size, t += size - 2;
            }
            for (long long set = 0; set < sets && well; ++set) well &= sound(maps[size_t(set)] + 6 * began, 6 * (t - began));
            if (keys && well) well &= sound(keys + 9 * began, 9 * (t - began));
            if (!well) bad = true;
        });
        return bad ? 4 : 0;
    } catch (...) {}
    return -1;
}

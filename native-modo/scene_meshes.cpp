// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Many meshes' surfaces read straight from the meshes, as Modo's render cache would hand them over, each mesh by one of the
// machine's threads, or by all of them where it is as much work as many others: a scene's first reading (scene_meshes.py), and
// an edited mesh's. The render cache cuts a scene up on one thread: a car of 213 meshes and ten million triangles took it 50 s,
// besides the 30 it takes to look the scene over, and another 25 went into finding which of the meshes a later edit could read
// directly.
//
// A surface for each material, part and selection set that splits one (Named), its triangles with their corners among the mesh's
// own points, Modo's normal of each corner for its polygon (ILxPoint::Normal) and the value of every UV map there. How Modo cuts a
// polygon:
//  - plain ones by its own rule, worked out here (Cutter);
//  - the few where that rule hangs on a hair (corners in a line, points in one place) as Modo's sampling of the item's surface cuts
//    them (ILxTableauSurface), asked for the boxes that hold one, and matched by the places of its corners;
//  - subdivision surfaces: Modo's own sampling of them, points, normals and UVs, at scale 0, which is the level the render
//    cache takes. The sampler hands plain polygons over with flat normals, so theirs are always the mesh's.
// Polygons that are hidden are left out, as the render cache leaves them out (hidden.h).
// Refused, for the render cache to read: meshes with curves, lines or loose polygons, those with subdivision surfaces where the
// renderer cuts them by their size in the view (Adaptive Subdivision), and any whose sampling does not match.
//
// Read-only. Called on Modo's main thread, which makes the accessors, has Modo ready each mesh (Mesh::prepare), and does the
// sampling itself (Modo samples one surface at a time whatever thread asks), while the others sort out what it has sampled.
#include <lx_item.hpp>
#include <lx_mesh.hpp>
#include <lx_surface.hpp>
#include <lx_tableau.hpp>
#include <lx_value.hpp>
#include <lx_vertex.hpp>
#include <lx_visitor.hpp>
#include <lx_wrap.hpp>
#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <condition_variable>
#include <cstring>
#include <deque>
#include <functional>
#include <limits>
#include <map>
#include <memory>
#include <mutex>
#include <set>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>
#include "crew.h"
#include "smoothing.h"
#include "hidden.h"
#include "run_mark.h"
#include "guard.h"

// A surface of a mesh read. runs, in turn: its points (three floats), its triangles' corners among them (three whole numbers),
// a normal for each corner (three floats), and for each of the mesh's UV maps its value at each corner (two floats).
struct SceneSurface {
    const char* material;
    const char* part;
    const char* pick;               // the selection sets of its first polygon, where any splits it from others
    long long points, triangles;
    int subdivided;                 // how many of its polygons are subdivision surfaces
    float box[6];                   // of its polygons' corners, a subdivided one's cage: the least of each axis, then the most
    float inner[6];                 // of its points, where any of its polygons is subdivided
    const MeshRun* runs;
};
struct SceneMesh {
    const char* refused;            // why it was not read, or null
    int uvCount;
    const char* const* uvNames;     // in the mesh's own order
    int surfaceCount;
    const SceneSurface* surfaces;
    int sampled;                    // how many of its polygons Modo's sampling cut
};
struct SceneMeshes {
    int count;
    const SceneMesh* meshes;
    double seconds[5];              // the accessors made, the meshes readied, read, the sampling, what was left to sort out after it
};

namespace {
double now() { return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count(); }

struct UvMaps : public CLxImpl_AbstractVisitor {
    CLxUser_MeshMap* maps = nullptr;
    std::vector<std::pair<std::string, LXtMeshMapID>> found;   // in the mesh's own order
    LxResult Evaluate() override {
        const char* name = nullptr;
        maps->Name(&name);
        found.emplace_back(name ? name : "", maps->ID());
        return LXe_OK;
    }
};

// Each point's place among the mesh's, by its ID (mesh_reader.cpp says why not ILxPoint::Index).
class Places {
    std::vector<LXtPointID> keys;
    std::vector<std::int32_t> values;
    std::size_t mask;
    static std::size_t spot(LXtPointID id) { return std::size_t((std::uint64_t(reinterpret_cast<std::uintptr_t>(id)) >> 3) * 0x9E3779B97F4A7C15ull >> 20); }

public:
    Places(const LXtPointID* ids, std::size_t count) {
        std::size_t size = 16;
        while (size < count * 2) size *= 2;
        mask = size - 1;
        keys.assign(size, nullptr);
        values.resize(size);
        for (std::size_t i = 0; i < count; ++i) add(ids[i], std::int32_t(i));
    }
    void add(LXtPointID id, std::int32_t place) {
        std::size_t at = spot(id) & mask;
        while (keys[at]) at = (at + 1) & mask;
        keys[at] = id;
        values[at] = place;
    }
    std::int32_t of(LXtPointID id) const {
        for (std::size_t at = spot(id) & mask; keys[at]; at = (at + 1) & mask) if (keys[at] == id) return values[at];
        return -1;
    }
};

// The places of a polygon's corners in turn, as a number (a place's -0 as its 0).
struct Mark {
    std::uint64_t value = 0x84222325CBF29CE4ull;
    void corner(const float* place) {
        for (int k = 0; k < 3; ++k) {
            const float v = place[k] == 0.0f ? 0.0f : place[k];
            std::uint32_t bits;
            std::memcpy(&bits, &v, 4);
            value = (value ^ bits) * 0xFF51AFD7ED558CCDull;
            value ^= value >> 29;
        }
    }
};

template <class T> std::unique_ptr<T[]> room(std::size_t count) { return std::unique_ptr<T[]>(new T[std::max<std::size_t>(count, 1)]); }   // left unset

// The tags that split a mesh's surfaces: those the Shader Tree has a mask for that can apply to the mesh. The render cache gives a
// polygon tagged otherwise as one without a tag (Default, which Modo tags its new polygons with, among them). As told: a line for
// each, M, P or S (a material, a part, a selection set) and the tag. A line V: see viewed; N: smooths.
using Tags = std::array<std::string, 3>;    // a material, a part, selection sets
struct Named {
    std::array<std::set<std::string>, 3> known;
    bool viewed = false;            // the renderer cuts subdivision surfaces by their size in the view
    // What polygons are smoothed by, from the top of the Shader Tree down: a material's Smoothing Angle, less than 0 where it smooths
    // otherwise than smoothing.h does, and the tags it is for (0, 1 or 2 as in known). None: every mesh's normals are asked of Modo.
    struct Smooths {
        int material;
        double angle;
        std::vector<std::pair<int, std::string>> asks;
    };
    std::vector<Smooths> smooths;
    std::array<bool, 3> smoothsBy = {false, false, false};
    explicit Named(const char* lines) {
        while (lines && *lines) {
            const char* end = std::strchr(lines, '\n');
            if (!end) end = lines + std::strlen(lines);
            if (*lines == 'V') viewed = true;
            else if (*lines == 'N') {       // N<its place> <angle>, then a tab, a letter and a tag for each it asks for
                char* at = nullptr;
                Smooths one;
                one.material = int(std::strtol(lines + 1, &at, 10));
                one.angle = std::strtod(at, &at);
                while (at < end && *at == '\t') {
                    const int kind = at[1] == 'M' ? 0 : at[1] == 'P' ? 1 : 2;
                    const char* tag = at + 2;
                    at = const_cast<char*>(std::find(tag, end, '\t'));
                    one.asks.emplace_back(kind, std::string(tag, static_cast<const char*>(at)));
                    smoothsBy[std::size_t(kind)] = true;
                }
                smooths.push_back(std::move(one));
            }
            else if (end > lines + 1) known[*lines == 'M' ? 0 : *lines == 'P' ? 1 : 2].emplace(lines + 1, end);
            lines = *end ? end + 1 : end;
        }
    }
    // The first of smooths that a polygon of these tags goes by; -1 where none is.
    int smoothed(const Tags& tags) const {
        const auto bears = [&](const std::pair<int, std::string>& ask) {
            const std::string& tag = tags[std::size_t(ask.first)];
            return ask.first == 2 ? (";" + tag + ";").find(";" + ask.second + ";") != std::string::npos : tag == ask.second;
        };
        for (std::size_t i = 0; i < smooths.size(); ++i) if (std::all_of(smooths[i].asks.begin(), smooths[i].asks.end(), bears)) return int(i);
        return -1;
    }
    // Of a polygon's selection sets (one;another), those that split a surface, in one order whatever the polygon's.
    std::string chosen(const std::string& tag) const {
        std::set<std::string> held;
        for (std::size_t at = 0; at <= tag.size();) {
            const std::size_t end = std::min(tag.find(';', at), tag.size());
            const std::string one = tag.substr(at, end - at);
            if (known[2].count(one)) held.insert(one);
            at = end + 1;
        }
        std::string made;
        for (const std::string& one : held) made += (made.empty() ? "" : ";") + one;
        return made;
    }
};

// How Modo cuts a polygon of more than three corners into triangles: seen along the axis its first corner faces most, it takes off
// one ear after another, each time the first there is from the first corner on (of four corners left, only the first two are looked
// at): a corner that turns the polygon's own way, and with no other corner inside. Where there is none, three of what is left make a
// triangle and the rest are lost. Found from what the render cache makes of 130,000 polygons, folded, hollow, crossing themselves
// and all; it was the same for each of them, but for those where a choice hangs on a hair, which it leaves to be asked about.
class Cutter {
    std::vector<double> flat;
    std::vector<int> held, other;
    double turn(int a, int b, int c) const {
        const double *p = &flat[std::size_t(a) * 2], *q = &flat[std::size_t(b) * 2], *r = &flat[std::size_t(c) * 2];
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]);
    }
    static constexpr double HAIR = 3e-6;        // of the polygon's own size, squared
    bool along(const std::vector<const float*>& at, int axis, bool facing, std::vector<int>& out) {
        const int n = int(at.size()), a = (axis + 1) % 3, b = (axis + 2) % 3;
        flat.resize(std::size_t(n) * 2);
        double least[2] = {at[0][a], at[0][b]}, most[2] = {at[0][a], at[0][b]};
        for (int k = 0; k < n; ++k) for (int c = 0; c < 2; ++c) {
            const double v = flat[std::size_t(k) * 2 + std::size_t(c)] = at[std::size_t(k)][c ? b : a];
            least[c] = std::min(least[c], v);
            most[c] = std::max(most[c], v);
        }
        const double size = std::max(most[0] - least[0], most[1] - least[1]), near = HAIR * size * size;
        double area = 0.0;
        for (int k = 1; k + 1 < n; ++k) area += turn(0, k, k + 1);
        area /= 2;
        if (!(std::fabs(area) > near)) return false;
        const double way = area > 0 ? 1.0 : -1.0;
        const bool swap = facing != (area > 0);
        const auto triangle = [&](int x, int y, int z) { out.push_back(x); out.push_back(swap ? z : y); out.push_back(swap ? y : z); };
        out.clear();
        held.resize(std::size_t(n));
        for (int k = 0; k < n; ++k) held[std::size_t(k)] = k;
        while (held.size() > 3) {
            const int m = int(held.size());
            bool done = false, slight = false;
            for (int i = 0; i < (m == 4 ? 2 : m) && !done; ++i) {
                const int before = held[std::size_t((i + m - 1) % m)], corner = held[std::size_t(i)], after = held[std::size_t((i + 1) % m)];
                const double turned = turn(before, corner, after) * way;
                if (turned < 0.0 && turned > -1e-6) slight = true;      // Modo takes one of these where there is no other: in tiny polygons
                if (turned < -near) continue;
                if (!(turned > near)) return false;
                bool inside = false;
                for (int each : held) {
                    if (each == before || each == corner || each == after) continue;
                    const double one = turn(before, corner, each) * way, two = turn(corner, after, each) * way, three = turn(after, before, each) * way;
                    if (one < -near || two < -near || three < -near) continue;
                    if (!(one > near && two > near && three > near)) return false;
                    inside = true;
                    break;
                }
                if (inside) continue;
                triangle(corner, after, before);
                held.erase(held.begin() + i);
                done = true;
            }
            if (!done) {
                if (slight) return false;
                break;
            }
        }
        triangle(held[1], held[2], held[0]);
        out.resize(std::size_t(n - 2) * 3, 0);
        return true;
    }

public:
    std::vector<int> cut;       // three corners a triangle; 0 0 0 for each one lost
    // False where it hangs on a hair, or the polygon has so many corners that working it out would take long.
    bool of(const std::vector<const float*>& at) {
        const std::size_t n = at.size();
        if (n > 300) return false;
        double one[3], two[3], face[3], size = 0.0;
        for (int c = 0; c < 3; ++c) {
            one[c] = double(at[1][c]) - at[0][c];
            two[c] = double(at[n - 1][c]) - at[0][c];
            float least = at[0][c], most = at[0][c];
            for (const float* each : at) { least = std::min(least, each[c]); most = std::max(most, each[c]); }
            size = std::max(size, double(most) - least);
        }
        for (int c = 0; c < 3; ++c) face[c] = one[(c + 1) % 3] * two[(c + 2) % 3] - one[(c + 2) % 3] * two[(c + 1) % 3];
        const double most = std::max({std::fabs(face[0]), std::fabs(face[1]), std::fabs(face[2])});
        if (!(most > HAIR * size * size)) return false;
        bool any = false;
        for (int axis = 0; axis < 3; ++axis) {      // more than one only where it faces two nearly alike
            if (std::fabs(face[axis]) < most * (1 - 1e-4)) continue;
            if (!along(at, axis, face[axis] > 0, any ? other : cut) || (any && other != cut)) return false;
            any = true;
        }
        return any;
    }
};

// Which boxes may hold one of the polygons asked about: those with the first corner of one in them. The corners lie in the cells of a
// grid over them all, for Modo asks about its boxes by the hundred thousand: a mesh of 3.6 million polygons had 7,500 of them.
class Wanted {
    int side = 0;                               // cells along each axis; none: every box, as nothing was asked about by itself
    float low[3], by[3], slack[3];
    std::vector<float> points;                  // three numbers each, one cell's after another's
    std::vector<std::uint32_t> first;           // where each cell's begin
    int cell(int c, float v) const { return int(std::min(std::max(0.0f, (v - low[c]) * by[c]), float(side - 1))); }
    std::size_t cell(const float* at) const { return (std::size_t(cell(0, at[0])) * std::size_t(side) + std::size_t(cell(1, at[1]))) * std::size_t(side) + std::size_t(cell(2, at[2])); }

public:
    // asked: those corners, three numbers each.
    void of(const std::vector<float>& asked) {
        const std::size_t count = asked.size() / 3;
        side = count ? std::clamp(int(std::cbrt(double(count)) * 2), 1, 64) : 0;
        if (!count) return;
        for (int c = 0; c < 3; ++c) {
            float high = -std::numeric_limits<float>::max();
            low[c] = -high;
            for (std::size_t i = std::size_t(c); i < asked.size(); i += 3) {        // one that is no number is passed over
                if (asked[i] < low[c]) low[c] = asked[i];
                if (asked[i] > high) high = asked[i];
            }
            by[c] = high > low[c] ? float(side) / (high - low[c]) : 0.0f;
            slack[c] = 1e-5f * std::max(std::fabs(low[c]), std::fabs(high));
        }
        first.assign(std::size_t(side) * std::size_t(side) * std::size_t(side) + 1, 0);
        for (std::size_t i = 0; i < count; ++i) ++first[cell(&asked[i * 3]) + 1];
        for (std::size_t i = 1; i < first.size(); ++i) first[i] += first[i - 1];
        points.resize(asked.size());
        std::vector<std::uint32_t> next(first.begin(), first.end() - 1);
        for (std::size_t i = 0; i < count; ++i) std::memcpy(&points[std::size_t(next[cell(&asked[i * 3])]++) * 3], &asked[i * 3], 12);
    }
    bool holds(const float* box) const {
        if (!side) return true;
        int from[3], to[3];
        for (int c = 0; c < 3; ++c) { from[c] = cell(c, box[c] - slack[c]); to[c] = cell(c, box[c + 3] + slack[c]); }
        for (int x = from[0]; x <= to[0]; ++x) for (int y = from[1]; y <= to[1]; ++y) {
            const std::size_t row = std::size_t(x * side + y) * std::size_t(side);
            for (std::size_t i = first[row + std::size_t(from[2])]; i < first[row + std::size_t(to[2]) + 1]; ++i) {
                const float* at = &points[i * 3];
                bool in = true;
                for (int c = 0; c < 3; ++c) in = in && at[c] >= box[c] - slack[c] && at[c] <= box[c + 3] + slack[c];
                if (in) return true;
            }
        }
        return false;
    }
};

// What Modo's sampler hands over: polygon after polygon, each one's points and then its triangles among them, which it counts
// from the first point of each segment it starts. Of each point its place, its normal and its UV maps' values are kept.
class Soup : public CLxImpl_TriangleSoup, public CLxSingletonPolymorph {
    bool filling = false;
    std::size_t before = 0;         // the points of the segments before

public:
    LXxSINGLETON_METHOD;
    struct Piece { std::size_t point, triangle; std::size_t points = 0, triangles = 0; };
    std::size_t surface = 0;
    unsigned place = 0, normal = 0, size = 6;
    std::vector<unsigned> uvs;      // where each map's value lies in a point as sampled
    Wanted only;                    // where the polygons asked about lie
    int others = 0;
    std::vector<float> values;      // a point: its place, its normal, its UVs
    std::vector<unsigned> corners;
    std::vector<Piece> pieces;
    Soup() { AddInterface(new CLxIfc_TriangleSoup<Soup>); }
    unsigned int soup_TestBox(const LXtTableauBox box) override { return only.holds(box); }
    LxResult soup_Segment(unsigned int, unsigned int type) override {
        filling = false;
        before = values.size() / size;
        if (type == LXiTBLX_SEG_TRIANGLE) return LXe_TRUE;
        ++others;
        return LXe_FALSE;
    }
    LxResult soup_Vertex(const float* vertex, unsigned int* index) override {
        const std::size_t at = values.size() / size;
        if (!filling) { pieces.push_back({at, corners.size() / 3}); filling = true; }
        *index = unsigned(at - before);
        values.resize(values.size() + size);
        float* into = &values[at * size];
        std::memcpy(into, vertex + place, 12);
        std::memcpy(into + 3, vertex + normal, 12);
        for (std::size_t u = 0; u < uvs.size(); ++u) std::memcpy(into + 6 + 2 * u, vertex + uvs[u], 8);
        ++pieces.back().points;
        return LXe_OK;
    }
    LxResult soup_Polygon(unsigned int a, unsigned int b, unsigned int c) override {
        filling = false;
        if (pieces.empty()) return LXe_OK;
        for (const unsigned corner : {a, b, c}) corners.push_back(unsigned(before + corner));
        ++pieces.back().triangles;
        return LXe_OK;
    }
};

// Points that lie at one place, found by that place: open addressing, as Places.
class Met {
    std::vector<std::int32_t> held;
    std::size_t mask = 15, count = 0;
    const std::vector<float>& places;
    static std::size_t spot(const float* at) { Mark one; one.corner(at); return std::size_t(one.value ^ (one.value >> 32)); }
    void grow() {
        std::vector<std::int32_t> old = std::move(held);
        mask = mask * 2 + 1;
        held.assign(mask + 1, -1);
        for (std::int32_t each : old) if (each >= 0) {
            std::size_t at = spot(&places[std::size_t(each) * 3]) & mask;
            while (held[at] >= 0) at = (at + 1) & mask;
            held[at] = each;
        }
    }

public:
    explicit Met(const std::vector<float>& places) : held(16, -1), places(places) {}
    // The point already at that place, or next, which is then the one there.
    std::int32_t of(const float* place, std::int32_t next) {
        if ((count + 1) * 2 > mask) grow();
        std::size_t at = spot(place) & mask;
        for (; held[at] >= 0; at = (at + 1) & mask) {
            const float* there = &places[std::size_t(held[at]) * 3];
            if (there[0] == place[0] && there[1] == place[1] && there[2] == place[2]) return held[at];
        }
        held[at] = next;
        ++count;
        return next;
    }
};

// A polygon Modo's sampling is to cut: where its triangles go, and its corners, among the mesh's (Mesh::corners and on).
struct Asked {
    std::size_t triangle, at;
    int surface, corners;
    std::uint64_t mark;
    bool answered;
};

// The least of each axis, then the most, of the places it is to hold.
struct Box {
    float at[6] = {1e30f, 1e30f, 1e30f, -1e30f, -1e30f, -1e30f};
    void hold(const float* place) {
        for (int c = 0; c < 3; ++c) {
            at[c] = std::min(at[c], place[c]);
            at[c + 3] = std::max(at[c + 3], place[c]);
        }
    }
    void hold(const Box& other) { hold(other.at); hold(other.at + 3); }
};

struct Surface {
    std::string material, part, pick;
    std::size_t triangles = 0;
    int plain = 0, subdivided = 0;      // polygons
    std::unique_ptr<std::int32_t[]> corners;    // the mesh's points until joined; -1 at the first of a triangle left out
    std::unique_ptr<float[]> normals;
    std::vector<std::unique_ptr<float[]>> uvs;
    std::vector<std::uint64_t> marks;           // of its plain polygons, in a mesh that has subdivided ones too
    // Modo's own points of its subdivided polygons, and their triangles.
    std::vector<float> patchPoints, patchNormals;
    std::vector<std::vector<float>> patchUvs;
    std::vector<std::int32_t> patchCorners;
    // As handed over.
    std::unique_ptr<float[]> points;
    std::vector<MeshRun> runs;
    long long pointCount = 0;
    Box box, inner;
};

// What one thread reads a mesh with, made by the thread that asked.
struct Hand {
    CLxUser_Point points;
    CLxUser_Polygon polygons;
    CLxLoc_StringTag tags;
    Cutter cutter;
    explicit Hand(CLxUser_Mesh& mesh) {
        if (!mesh.GetPoints(points) || !mesh.GetPolygons(polygons)) throw std::runtime_error("Mesh accessors unavailable");
        tags.set(polygons);
    }
};

// A run of a mesh's polygons, read by one thread: what they are, where their triangles then go in each surface's, and what they
// give beside those, which is put after the runs' before it (Mesh::read).
struct Piece {
    struct Part {                               // of one surface
        int surface;
        std::size_t triangles = 0;              // how many it has, then where its next one goes
        int plain = 0, subdivided = 0;
        Box box;
        std::vector<std::uint64_t> marks;
    };
    std::vector<Tags> tags;                     // as its polygons have them, in the order met
    std::vector<Part> parts;                    // one for each of these at first, then for each surface
    std::vector<int> part;                      // which of the parts those tags are of
    std::vector<Asked> asked;
    std::vector<std::int32_t> corners;          // of the polygons asked about
    std::vector<float> normals;
    std::vector<std::vector<float>> uvs;
};

class Mesh {
    CLxUser_Mesh mesh;
    CLxUser_MeshMap maps;
    const Named& named;
    std::vector<std::unique_ptr<Hand>> hands;
    std::map<Tags, int> byOwn, byKey;           // the surface of a polygon's own tags, and of those among them that split surfaces
    std::vector<float> places;
    std::vector<Asked> asked;
    std::vector<std::int32_t> corners;      // of the polygons asked about
    std::vector<float> normals;
    std::vector<std::vector<float>> uvs;
    std::vector<std::unique_ptr<Soup>> soups;

public:
    std::vector<std::string> uvNames;
    std::vector<const char*> uvTexts;
    std::vector<Surface> surfaces;
    std::vector<SceneSurface> told;
    int sampled = 0;
    bool own = false;                       // its normals are worked out here, and Modo is asked for none
    std::vector<std::int32_t> goesBy;       // then: the material each polygon is smoothed by, as smoothing.h has them
    std::vector<double> least;

    Mesh(void* object, const Named& named) : named(named) {
        mesh.set(static_cast<ILxUnknownID>(object));
        if (!mesh.test()) throw std::runtime_error("Not a mesh");
        hands.push_back(std::make_unique<Hand>(mesh));
        if (!mesh.GetMaps(maps)) throw std::runtime_error("Mesh accessors unavailable");
    }
    std::size_t work() { return std::size_t(mesh.NPoints()) + std::size_t(mesh.NPolygons()); }
    bool wantsSampling() const {
        if (!asked.empty()) return true;
        for (const Surface& s : surfaces) if (s.subdivided) return true;
        return false;
    }
    void tagsOf(CLxLoc_StringTag& tags, Tags& own) const;
    int surfaceOf(const Tags& own, bool make);
    void decide();
    void prepare(ILxUnknownID item, ILxUnknownID channels);
    void ask();
    void read(crew::Crew* crew = nullptr);
    void sample(ILxUnknownID item, ILxUnknownID channels);
    void sort();
    void finish();
};

// A polygon's own tags, or a sampler's bin's: those of a kind no mask is for left out.
void Mesh::tagsOf(CLxLoc_StringTag& tags, Tags& own) const {
    static const LXtID4 kinds[3] = {LXi_POLYTAG_MATERIAL, LXi_POLYTAG_PART, LXi_POLYTAG_PICK};
    for (std::size_t k = 0; k < 3; ++k) {
        const char* tag = nullptr;
        if (named.known[k].empty() || !tags.test() || LXx_FAIL(tags.Get(kinds[k], &tag)) || !tag) tag = "";
        own[k].assign(tag);
    }
}

// The surface these tags are of; -1 where there is none and none is to be made.
int Mesh::surfaceOf(const Tags& own, bool make) {
    auto found = byOwn.find(own);
    if (found == byOwn.end()) {
        Tags key;
        for (std::size_t k = 0; k < 2; ++k) if (named.known[k].count(own[k])) key[k] = own[k];
        key[2] = named.chosen(own[2]);
        auto held = byKey.find(key);
        if (held == byKey.end()) {
            if (!make) return -1;
            held = byKey.emplace(key, int(surfaces.size())).first;
            surfaces.emplace_back();
            surfaces.back().material = key[0];
            surfaces.back().part = key[1];
            if (!key[2].empty()) surfaces.back().pick = own[2];
        }
        found = byOwn.emplace(own, held->second).first;
    }
    return found->second;
}

// Whether its normals can be worked out here: those of a mesh of plain polygons, all of materials that smooth as smoothing.h does,
// with no vertex normals, hard edges or smoothing groups. Any thread's, before Modo is asked for anything of the mesh.
void Mesh::decide() {
    if (named.smooths.empty()) return;
    for (const LXtID4 kind : {LXi_VMAP_NORMAL, LXi_VMAP_HARDEDGE}) {
        UvMaps list;
        list.maps = &maps;
        maps.FilterByType(kind);
        maps.Enum(&list);
        if (!list.found.empty()) return;
    }
    static const LXtID4 kinds[3] = {LXi_POLYTAG_MATERIAL, LXi_POLYTAG_PART, LXi_POLYTAG_PICK};
    Hand& hand = *hands[0];
    const int count = mesh.NPolygons();
    std::map<Tags, int> met;
    std::map<int, int> places;              // of each material in least
    Tags last, tags;
    int place = -1;
    std::vector<std::int32_t> by(std::size_t(std::max(count, 0)));
    for (int i = 0; i < count; ++i) {
        LXtID4 type = 0;
        const char* tag = nullptr;
        if (LXx_FAIL(hand.polygons.SelectByIndex(unsigned(i))) || LXx_FAIL(hand.polygons.Type(&type)) || type != LXiPTYP_FACE) return;
        if (LXx_OK(hand.tags.Get(LXi_POLYTAG_SMOOTHING_GROUP, &tag)) && tag && *tag) return;
        for (std::size_t k = 0; k < 3; ++k) {
            if (!named.smoothsBy[k]) continue;
            if (LXx_FAIL(hand.tags.Get(kinds[k], &tag)) || !tag) tag = "";
            tags[k].assign(tag);
        }
        if (place < 0 || tags != last) {        // most are as the one before
            const auto added = met.emplace(tags, 0);
            if (added.second) {
                const int which = named.smoothed(tags);
                if (which < 0 || named.smooths[std::size_t(which)].angle < 0) return;
                const auto one = places.emplace(named.smooths[std::size_t(which)].material, int(least.size()));
                if (one.second) least.push_back(std::cos(named.smooths[std::size_t(which)].angle));
                added.first->second = one.first->second;
            }
            place = added.first->second;
            last = tags;
        }
        by[std::size_t(i)] = place;
    }
    goesBy = std::move(by);
    own = true;
}

// On Modo's own thread, before any other reads the mesh: Modo groups its polygons by the materials that split them, and is asked for
// one normal. It smooths a normal within its group alone, and counts the groups once, at the mesh's first normal: asked before
// they were made, two materials of other smoothing were smoothed into each other. It counts them by the one item it holds as the
// present one (MeshBinSetContext), too, which its sampling sets, on whatever thread that runs: a thread of ours asking for a first
// normal meanwhile was given another mesh's groups half made, and Modo crashed. After this no thread asks for that item at all.
void Mesh::prepare(ILxUnknownID item, ILxUnknownID channels) {
    CLxLoc_SurfaceItem source;
    CLxUser_Surface whole;
    unsigned groups = 0;
    source.set(item);
    if (!source.test() || LXx_FAIL(source.GetSurface(channels, 1u, whole)) || !whole.test() || LXx_FAIL(whole.BinCount(&groups)))
        throw std::runtime_error("no surface to read by");
    CLxUser_Polygon& polygons = hands[0]->polygons;
    CLxUser_Point& point = hands[0]->points;
    for (int i = 0, count = mesh.NPolygons(); i < count; ++i) {
        LXtID4 type = 0;
        LXtPointID corner = nullptr;
        LXtVector direction;
        if (LXx_FAIL(polygons.SelectByIndex(unsigned(i))) || LXx_FAIL(polygons.Type(&type)) || type != LXiPTYP_FACE) continue;
        if (LXx_OK(polygons.VertexByIndex(0, &corner)) && LXx_OK(point.Select(corner))) point.Normal(polygons.ID(), direction);
        break;
    }
}

// Every normal read asks for, asked for once by one thread, before several read them. Modo works each out as it is first asked
// for: where twelve threads asked first, 9 corners of 21 million got a wrong one, and all of them together took twice as long as
// one thread. Once it has them, any number may ask.
void Mesh::ask() {
    Hand& hand = *hands[0];
    LXtVector direction;
    for (int i = 0, count = mesh.NPolygons(); i < count; ++i) {
        LXtID4 type = 0;
        unsigned sides = 0;
        if (LXx_FAIL(hand.polygons.SelectByIndex(unsigned(i))) || LXx_FAIL(hand.polygons.Type(&type)) || type != LXiPTYP_FACE) continue;
        hand.polygons.VertexCount(&sides);
        const LXtPolygonID id = hand.polygons.ID();
        for (unsigned k = 0; k < sides; ++k) {
            LXtPointID corner = nullptr;
            if (LXx_OK(hand.polygons.VertexByIndex(k, &corner)) && LXx_OK(hand.points.Select(corner))) hand.points.Normal(id, direction);
        }
    }
}

// By this thread, or by the crew's, each a piece of the points or polygons at a time: the same numbers in the same order.
void Mesh::read(crew::Crew* crew) {
    UvMaps list;
    list.maps = &maps;
    maps.FilterByType(LXi_VMAP_TEXTUREUV);
    maps.Enum(&list);
    for (const auto& map : list.found) uvNames.push_back(map.first);
    const std::size_t uvCount = uvNames.size();
    uvs.resize(uvCount);
    const int pointCount = mesh.NPoints(), polygonCount = mesh.NPolygons();
    if (crew) while (hands.size() < crew->count()) hands.push_back(std::make_unique<Hand>(mesh));
    const auto share = [&](int count, int size, const auto& work) {
        crew::share(crew, unsigned(hands.size()), count, size, [&](unsigned which, int from, int to) { work(*hands[which], from, to); });
    };

    // Which tags each polygon has among its piece's (a subdivided one's as their complement), and how many triangles they give.
    const int size = 1024;
    const std::int32_t leftOut = std::numeric_limits<std::int32_t>::min();
    const Hidden hidden;
    std::vector<Piece> pieces(std::size_t(polygonCount + size - 1) / size);
    auto of = room<std::int32_t>(std::size_t(polygonCount));
    share(polygonCount, size, [&](Hand& hand, int from, int to) {
        Piece& piece = pieces[std::size_t(from) / size];
        std::map<Tags, int> met;
        Tags own;
        int last = -1;
        for (int i = from; i < to; ++i) {
            LXtID4 type = 0;
            unsigned sides = 0;
            if (LXx_FAIL(hand.polygons.SelectByIndex(unsigned(i)))) throw std::runtime_error("Polygon unavailable");
            if (hidden(hand.polygons, hand.tags)) { of[i] = leftOut; continue; }
            hand.polygons.Type(&type);
            hand.polygons.VertexCount(&sides);
            const bool smooth = type == LXiPTYP_SUBD || type == LXiPTYP_PSUB;
            if (!smooth && type != LXiPTYP_FACE) throw std::runtime_error("curves, lines or loose points");
            if (smooth && named.viewed) throw std::runtime_error("subdivision surfaces cut by the view");
            if (sides < 3) throw std::runtime_error("a polygon of fewer than three corners");
            tagsOf(hand.tags, own);
            if (last < 0 || piece.tags[std::size_t(last)] != own) {     // most polygons follow one of the same
                const auto added = met.emplace(own, int(piece.tags.size()));
                if (added.second) { piece.tags.push_back(own); piece.parts.emplace_back(); }
                last = added.first->second;
            }
            Piece::Part& part = piece.parts[std::size_t(last)];
            of[i] = smooth ? ~last : last;
            if (smooth) ++part.subdivided;
            else { ++part.plain; part.triangles += sides - 2; }
        }
    });
    // The surfaces, in the order their first polygons come, and where each piece's triangles go in them.
    for (Piece& piece : pieces) {
        std::vector<Piece::Part> parts;
        for (std::size_t t = 0; t < piece.tags.size(); ++t) {
            const int surface = surfaceOf(piece.tags[t], true);
            const Piece::Part& counted = piece.parts[t];
            std::size_t at = 0;
            while (at < parts.size() && parts[at].surface != surface) ++at;
            if (at == parts.size()) { parts.emplace_back(); parts.back().surface = surface; }
            parts[at].triangles += counted.triangles;
            parts[at].plain += counted.plain;
            parts[at].subdivided += counted.subdivided;
            piece.part.push_back(int(at));
        }
        for (Piece::Part& part : parts) {
            Surface& surface = surfaces[std::size_t(part.surface)];
            surface.plain += part.plain;
            surface.subdivided += part.subdivided;
            std::swap(part.triangles, surface.triangles);       // those before it
            surface.triangles += part.triangles;
        }
        piece.parts = std::move(parts);
        piece.uvs.resize(uvCount);
    }
    for (Surface& surface : surfaces) {
        surface.corners = room<std::int32_t>(surface.triangles * 3);
        surface.normals = room<float>(surface.triangles * 9);
        for (std::size_t u = 0; u < uvCount; ++u) surface.uvs.push_back(room<float>(surface.triangles * 6));
        surface.patchUvs.resize(uvCount);
        if (surface.subdivided) surface.marks.reserve(std::size_t(surface.plain));
    }
    places.resize(std::size_t(pointCount) * 3);
    auto ids = room<LXtPointID>(std::size_t(pointCount));
    share(pointCount, 4096, [&](Hand& hand, int from, int to) {
        for (int i = from; i < to; ++i) {
            LXtFVector at;
            if (LXx_FAIL(hand.points.SelectByIndex(unsigned(i))) || LXx_FAIL(hand.points.Pos(at)) || !(ids[i] = hand.points.ID()))
                throw std::runtime_error("Point unavailable");
            std::memcpy(&places[std::size_t(i) * 3], at, 12);
        }
    });
    const Places placed(ids.get(), std::size_t(pointCount));
    ids.reset();

    smoothing::Normals smooth;
    if (own) {      // hidden polygons turn their neighbours' normals as in Modo
        smooth.least = least;
        smooth.material = std::move(goesBy);
        smooth.begins.assign(std::size_t(polygonCount) + 1, 0);
        smooth.flat.resize(std::size_t(polygonCount) * 3);
        share(polygonCount, size, [&](Hand& hand, int from, int to) {
            for (int i = from; i < to; ++i) {
                unsigned sides = 0;
                LXtVector flat = {0, 0, 0};
                if (LXx_FAIL(hand.polygons.SelectByIndex(unsigned(i)))) throw std::runtime_error("Polygon unavailable");
                hand.polygons.VertexCount(&sides);
                hand.polygons.Normal(flat);
                smooth.begins[std::size_t(i) + 1] = sides;
                std::copy(flat, flat + 3, &smooth.flat[std::size_t(i) * 3]);
            }
        });
        for (int i = 0; i < polygonCount; ++i) smooth.begins[std::size_t(i) + 1] += smooth.begins[std::size_t(i)];
        smooth.corners.resize(std::size_t(smooth.begins.back()));
        share(polygonCount, size, [&](Hand& hand, int from, int to) {
            for (int i = from; i < to; ++i) {
                std::int32_t* into = smooth.corners.data() + smooth.begins[std::size_t(i)];
                const unsigned sides = unsigned(smooth.begins[std::size_t(i) + 1] - smooth.begins[std::size_t(i)]);
                if (LXx_FAIL(hand.polygons.SelectByIndex(unsigned(i)))) throw std::runtime_error("Polygon unavailable");
                for (unsigned k = 0; k < sides; ++k) {
                    LXtPointID corner = nullptr;
                    if (LXx_FAIL(hand.polygons.VertexByIndex(k, &corner)) || (into[k] = placed.of(corner)) < 0) throw std::runtime_error("Polygon corner unavailable");
                }
            }
        });
        smooth.gather(std::size_t(pointCount));
        share(pointCount, 4096, [&](Hand&, int from, int to) { smooth.points(from, to); });
    }

    share(polygonCount, size, [&](Hand& hand, int from, int to) {
        Piece& piece = pieces[std::size_t(from) / size];
        CLxUser_Polygon& polygons = hand.polygons;
        std::vector<std::int32_t> own;
        std::vector<float> normal;
        std::vector<std::vector<float>> value(uvCount);
        std::vector<const float*> place;
        std::vector<char> mapped;
        const std::vector<int> whole = {0, 1, 2};
        for (int i = from; i < to; ++i) {
            const std::int32_t told = of[i];
            if (told == leftOut) continue;
            Piece::Part& part = piece.parts[std::size_t(piece.part[std::size_t(told < 0 ? ~told : told)])];
            Surface& surface = surfaces[std::size_t(part.surface)];
            unsigned sides = 0;
            if (LXx_FAIL(polygons.SelectByIndex(unsigned(i)))) throw std::runtime_error("Polygon unavailable");
            polygons.VertexCount(&sides);
            if (told < 0) {                     // its cage's box alone: Modo's own sampling gives the rest
                for (unsigned k = 0; k < sides; ++k) {
                    LXtPointID corner = nullptr;
                    const std::int32_t one = LXx_OK(polygons.VertexByIndex(k, &corner)) ? placed.of(corner) : -1;
                    if (one < 0) throw std::runtime_error("Polygon corner unavailable");
                    part.box.hold(&places[std::size_t(one) * 3]);
                }
                continue;
            }
            const LXtPolygonID id = polygons.ID();
            own.resize(sides);
            normal.resize(std::size_t(sides) * 3);
            for (auto& held : value) held.assign(std::size_t(sides) * 2, 0.0f);
            // A map without a value at each of its corners is 0 at all of them, as the render cache has it.
            mapped.assign(uvCount, 1);
            for (unsigned k = 0; k < sides; ++k) {
                LXtPointID corner = nullptr;
                LXtVector direction = {0, 0, 0};
                if (LXx_FAIL(polygons.VertexByIndex(k, &corner))) throw std::runtime_error("Polygon corner unavailable");
                if (this->own) smooth.at(i, own[k] = smooth.corners[std::size_t(smooth.begins[std::size_t(i)]) + k], direction);
                else if ((own[k] = placed.of(corner)) < 0 || LXx_FAIL(hand.points.Select(corner)) || LXx_FAIL(hand.points.Normal(id, direction)))
                    throw std::runtime_error("Polygon corner unavailable");
                // A vertex normal map's are as long as it says: made one long, as the render cache makes them.
                const double length = direction[0] * direction[0] + direction[1] * direction[1] + direction[2] * direction[2];
                const double by = length > 0 && std::fabs(length - 1) > 1e-6 ? 1 / std::sqrt(length) : 1;
                for (int c = 0; c < 3; ++c) normal[std::size_t(k) * 3 + c] = float(direction[c] * by);
                for (std::size_t u = 0; u < uvCount; ++u)
                    if (mapped[u] && polygons.MapEvaluate(list.found[u].second, corner, &value[u][std::size_t(k) * 2]) != LXe_OK) mapped[u] = 0;
            }
            for (std::size_t u = 0; u < uvCount; ++u) if (!mapped[u]) std::fill(value[u].begin(), value[u].end(), 0.0f);
            place.resize(sides);
            for (unsigned k = 0; k < sides; ++k) part.box.hold(place[k] = &places[std::size_t(own[k]) * 3]);
            const auto mark = [&]() { Mark made; for (const float* each : place) made.corner(each); return made.value; };
            const std::size_t first = part.triangles;
            part.triangles += sides - 2;
            if (surface.subdivided) part.marks.push_back(mark());
            if (sides == 3 || hand.cutter.of(place)) {
                const std::vector<int>& cut = sides == 3 ? whole : hand.cutter.cut;
                const std::size_t n = std::size_t(sides - 2) * 3;
                std::int32_t* into = &surface.corners[first * 3];
                float* turned = &surface.normals[first * 9];
                for (std::size_t c = 0; c < n; ++c) {
                    into[c] = own[std::size_t(cut[c])];
                    std::memcpy(turned + c * 3, &normal[std::size_t(cut[c]) * 3], 12);
                }
                for (std::size_t u = 0; u < uvCount; ++u) {
                    float* into = &surface.uvs[u][first * 6];
                    for (std::size_t c = 0; c < n; ++c) std::memcpy(into + c * 2, &value[u][std::size_t(cut[c]) * 2], 8);
                }
                for (std::size_t c = 0; c < n; c += 3) if (cut[c] == cut[c + 1]) into[c] = -1;      // lost
                continue;
            }
            piece.asked.push_back({first, piece.corners.size(), part.surface, int(sides), mark(), false});
            piece.corners.insert(piece.corners.end(), own.begin(), own.end());
            piece.normals.insert(piece.normals.end(), normal.begin(), normal.end());
            for (std::size_t u = 0; u < uvCount; ++u) piece.uvs[u].insert(piece.uvs[u].end(), value[u].begin(), value[u].end());
        }
    });
    for (Piece& piece : pieces) {
        for (Asked& polygon : piece.asked) { polygon.at += corners.size(); asked.push_back(polygon); }
        corners.insert(corners.end(), piece.corners.begin(), piece.corners.end());
        normals.insert(normals.end(), piece.normals.begin(), piece.normals.end());
        for (std::size_t u = 0; u < uvCount; ++u) uvs[u].insert(uvs[u].end(), piece.uvs[u].begin(), piece.uvs[u].end());
        for (const Piece::Part& part : piece.parts) {
            Surface& surface = surfaces[std::size_t(part.surface)];
            surface.box.hold(part.box);
            surface.marks.insert(surface.marks.end(), part.marks.begin(), part.marks.end());
        }
        piece = Piece();
    }
    hands.resize(1);
}

// Modo's own sampling of the item's surface, for its subdivided polygons and those asked about.
void Mesh::sample(ILxUnknownID item, ILxUnknownID channels) {
    CLxLoc_SurfaceItem source;
    CLxUser_Surface whole;
    source.set(item);
    if (!source.test() || LXx_FAIL(source.GetSurface(channels, 1u, whole)) || !whole.test()) throw std::runtime_error("no surface to sample");
    unsigned count = 0;
    whole.BinCount(&count);
    CLxUser_VertexFeatureService features;
    std::vector<char> wanted(surfaces.size(), 0);
    for (const Asked& polygon : asked) wanted[std::size_t(polygon.surface)] = 1;
    for (std::size_t s = 0; s < surfaces.size(); ++s) if (surfaces[s].subdivided) wanted[s] = 1;
    for (unsigned b = 0; b < count; ++b) {
        CLxLoc_SurfaceBin bin;
        if (!whole.GetBin(b, bin)) throw std::runtime_error("a surface's bin unavailable");
        CLxLoc_StringTag tags;
        tags.set(bin);
        Tags own;
        tagsOf(tags, own);
        const int which = surfaceOf(own, false);
        if (which < 0) throw std::runtime_error("a surface's bin of another material");
        const std::size_t s = std::size_t(which);
        if (!wanted[s]) continue;
        CLxUser_TableauSurface tableau;
        CLxUser_TableauVertex vertex;
        tableau.set(bin);
        if (!tableau.test() || !features.AllocVertex(vertex)) throw std::runtime_error("a surface that cannot be sampled");
        // What each sampled point holds: asked for as the render cache asks, its four features and then the UV maps (asked for its
        // place and normal alone, a subdivision surface's points came with other numbers where those should lie).
        auto soup = std::make_unique<Soup>();
        soup->surface = s;
        if (!surfaces[s].subdivided) {
            std::vector<float> first;
            for (const Asked& polygon : asked) {
                if (std::size_t(polygon.surface) != s) continue;
                const float* at = &places[std::size_t(corners[polygon.at]) * 3];
                first.insert(first.end(), at, at + 3);
            }
            soup->only.of(first);
        }
        soup->uvs.assign(uvNames.size(), 0);
        unsigned index = 0;
        for (const char* name : {LXsTBLX_FEATURE_POS, LXsTBLX_FEATURE_OBJPOS, LXsTBLX_FEATURE_NORMAL, LXsTBLX_FEATURE_VEL})
            vertex.AddFeature(LXiTBLX_BASEFEATURE, name, &index);
        for (const std::string& name : uvNames) vertex.AddFeature(LXi_VMAP_TEXTUREUV, name.c_str(), &index);
        std::size_t found = 0;
        for (unsigned f = 0; f < vertex.Count(); ++f) {
            LXtID4 type = 0;
            const char* name = nullptr;
            unsigned at = 0;
            if (LXx_FAIL(vertex.ByIndex(f, &type, &name, &at)) || !name) continue;
            if (type == LXiTBLX_BASEFEATURE && !std::strcmp(name, LXsTBLX_FEATURE_POS)) { soup->place = at; ++found; }
            if (type == LXiTBLX_BASEFEATURE && !std::strcmp(name, LXsTBLX_FEATURE_NORMAL)) { soup->normal = at; ++found; }
            for (std::size_t u = 0; u < uvNames.size(); ++u) if (type == LXi_VMAP_TEXTUREUV && uvNames[u] == name) { soup->uvs[u] = at; ++found; }
        }
        if (found != uvNames.size() + 2) throw std::runtime_error("points without places, normals or a UV map");
        if (LXx_FAIL(tableau.SetVertex((ILxUnknownID)vertex))) throw std::runtime_error("points refused");
        soup->size = 6 + 2 * unsigned(uvNames.size());
        ILxUnknownID given = *soup;
        LXtTableauBox box;
        std::memcpy(box, surfaces[s].box.at, sizeof surfaces[s].box.at);        // as read; a subdivided one's is Modo's to say
        if ((surfaces[s].subdivided && LXx_FAIL(tableau.Bound(box))) || LXx_FAIL(tableau.Sample(box, 0.0f, given))) throw std::runtime_error("the sampling failed");
        if (soup->others) throw std::runtime_error("lines or points in its surface");
        soups.push_back(std::move(soup));
    }
}

// What the sampling gave sorted out: the triangles of the polygons asked about, and the subdivided ones' own points.
void Mesh::sort() {
    std::vector<int> patches(surfaces.size(), 0);
    std::vector<std::unordered_multimap<std::uint64_t, std::size_t>> wanted(surfaces.size());
    for (std::size_t i = 0; i < asked.size(); ++i) wanted[std::size_t(asked[i].surface)].emplace(asked[i].mark, i);
    std::vector<std::unordered_map<std::uint64_t, int>> plain(surfaces.size());
    for (std::size_t s = 0; s < surfaces.size(); ++s) for (std::uint64_t mark : surfaces[s].marks) ++plain[s][mark];
    for (auto& taken : soups) {
        const Soup& soup = *taken;
        const std::size_t s = soup.surface, uvCount = uvNames.size();
        Surface& surface = surfaces[s];
        // Its subdivided polygons' points that lie at one place are one point.
        Met met(surface.patchPoints);
        std::vector<std::int32_t> joined;
        const auto one = [&](std::size_t corner, const Soup::Piece& piece) {
            if (corner < piece.point || corner >= piece.point + piece.points) throw std::runtime_error("a triangle of another polygon's points");
            return corner - piece.point;
        };
        for (const Soup::Piece& piece : soup.pieces) {
            const float* values = &soup.values[piece.point * soup.size];
            Mark made;
            if (!wanted[s].empty() || !plain[s].empty()) for (std::size_t k = 0; k < piece.points; ++k) made.corner(values + k * soup.size);
            // One of those asked about: its triangles, with the mesh's own corners.
            const auto found = wanted[s].find(made.value);
            if (found != wanted[s].end() && std::size_t(asked[found->second].corners) == piece.points) {
                Asked& polygon = asked[found->second];
                if (piece.triangles > piece.points - 2) throw std::runtime_error("a polygon of more triangles than it can have");
                for (std::size_t t = 0; t + 2 < piece.points; ++t) {
                    surface.corners[(polygon.triangle + t) * 3] = -1;      // left out, unless there is a triangle here
                    if (t >= piece.triangles) continue;
                    std::size_t local[3];
                    for (int c = 0; c < 3; ++c) local[c] = one(soup.corners[(piece.triangle + t) * 3 + std::size_t(c)], piece);
                    if (local[0] == local[1] || local[1] == local[2] || local[0] == local[2]) continue;
                    for (int c = 0; c < 3; ++c) {
                        const std::size_t from = polygon.at + local[c], to = (polygon.triangle + t) * 3 + std::size_t(c);
                        surface.corners[to] = corners[from];
                        std::memcpy(&surface.normals[to * 3], &normals[from * 3], 12);
                        for (std::size_t u = 0; u < uvCount; ++u) std::memcpy(&surface.uvs[u][to * 2], &uvs[u][from * 2], 8);
                    }
                }
                polygon.answered = true;
                ++sampled;
                wanted[s].erase(found);
                if (surface.subdivided) --plain[s][made.value];
                continue;
            }
            if (!surface.subdivided) continue;
            const auto held = plain[s].find(made.value);
            if (held != plain[s].end() && held->second > 0) { --held->second; continue; }
            ++patches[s];
            ++sampled;
            joined.resize(piece.points);
            for (std::size_t k = 0; k < piece.points; ++k) {
                const float* at = values + k * soup.size;
                const std::int32_t next = std::int32_t(surface.patchPoints.size() / 3);
                joined[k] = met.of(at, next);
                if (joined[k] == next) surface.patchPoints.insert(surface.patchPoints.end(), at, at + 3);
            }
            for (std::size_t c = piece.triangle * 3; c < (piece.triangle + piece.triangles) * 3; ++c) {
                const std::size_t corner = one(soup.corners[c], piece);
                const float* from = values + corner * soup.size;
                surface.patchCorners.push_back(joined[corner]);
                surface.patchNormals.insert(surface.patchNormals.end(), from + 3, from + 6);
                for (std::size_t u = 0; u < uvCount; ++u) surface.patchUvs[u].insert(surface.patchUvs[u].end(), from + 6 + 2 * u, from + 8 + 2 * u);
            }
        }
        taken.reset();
    }
    for (std::size_t s = 0; s < surfaces.size(); ++s) if (patches[s] != surfaces[s].subdivided) throw std::runtime_error("subdivided polygons not told apart");
    for (const Asked& polygon : asked) if (!polygon.answered) throw std::runtime_error("a polygon its surface does not have");
}

void Mesh::finish() {
    for (const std::string& name : uvNames) uvTexts.push_back(name.c_str());
    std::vector<std::int32_t> local(places.size() / 3), of(places.size() / 3, -1);
    for (std::size_t s = 0; s < surfaces.size(); ++s) {
        Surface& surface = surfaces[s];
        const std::size_t patch = surface.patchCorners.size() / 3, uvCount = uvNames.size();
        // Triangles left out, closed up.
        std::size_t kept = 0;
        for (std::size_t t = 0; t < surface.triangles; ++t) {
            if (surface.corners[t * 3] < 0) continue;
            if (kept != t) {
                std::memcpy(&surface.corners[kept * 3], &surface.corners[t * 3], 12);
                std::memcpy(&surface.normals[kept * 9], &surface.normals[t * 9], 36);
                for (auto& held : surface.uvs) std::memcpy(&held[kept * 6], &held[t * 6], 24);
            }
            ++kept;
        }
        // Its own points, in the order they are first met.
        std::vector<float> met;
        met.reserve(std::min(kept * 3, places.size() / 3) * 3 + surface.patchPoints.size());
        for (std::size_t c = 0; c < kept * 3; ++c) {
            const std::size_t at = std::size_t(surface.corners[c]);
            if (of[at] != std::int32_t(s)) {
                of[at] = std::int32_t(s);
                local[at] = std::int32_t(met.size() / 3);
                met.insert(met.end(), &places[at * 3], &places[at * 3] + 3);
            }
            surface.corners[c] = local[at];
        }
        if (patch) {
            const std::int32_t before = std::int32_t(met.size() / 3);
            met.insert(met.end(), surface.patchPoints.begin(), surface.patchPoints.end());
            const auto longer = [&](auto& held, const auto& more, std::size_t each) {
                using T = std::remove_reference_t<decltype(held[0])>;
                auto made = room<T>((kept + patch) * each);
                std::memcpy(made.get(), held.get(), kept * each * sizeof(T));
                std::memcpy(made.get() + kept * each, more.data(), more.size() * sizeof(T));
                held = std::move(made);
            };
            for (std::int32_t& corner : surface.patchCorners) corner += before;
            longer(surface.corners, surface.patchCorners, 3);
            longer(surface.normals, surface.patchNormals, 9);
            for (std::size_t u = 0; u < uvCount; ++u) longer(surface.uvs[u], surface.patchUvs[u], 6);
            surface.patchPoints = {}; surface.patchNormals = {}; surface.patchCorners = {}; surface.patchUvs.clear();
        }
        surface.triangles = kept + patch;
        surface.pointCount = (long long)(met.size() / 3);
        if (surface.subdivided) for (std::size_t p = 0; p < met.size(); p += 3) surface.inner.hold(&met[p]);
        surface.points = room<float>(met.size());
        if (!met.empty()) std::memcpy(surface.points.get(), met.data(), met.size() * 4);
        const auto run = [&](const void* data, std::size_t bytes) {
            MeshRun made{data, (long long)bytes, {0, 0}};
            markOf(data, bytes, made.mark);
            surface.runs.push_back(made);
        };
        run(surface.points.get(), met.size() * 4);
        run(surface.corners.get(), surface.triangles * 12);
        run(surface.normals.get(), surface.triangles * 36);
        for (const auto& held : surface.uvs) run(held.get(), surface.triangles * 24);
    }
    for (const Surface& surface : surfaces) {
        told.push_back({surface.material.c_str(), surface.part.c_str(), surface.pick.c_str(), surface.pointCount, (long long)surface.triangles,
                        surface.subdivided, {}, {}, surface.runs.data()});
        std::memcpy(told.back().box, surface.box.at, sizeof surface.box.at);
        std::memcpy(told.back().inner, surface.inner.at, sizeof surface.inner.at);
    }
    places = {}; asked = {}; corners = {}; normals = {}; uvs = {};
}

struct Reading : public SceneMeshes {
    std::map<std::string, Named> named;         // most meshes are told the same
    std::vector<std::unique_ptr<Mesh>> held;
    std::vector<std::string> why;
    std::vector<SceneMesh> table;
};
}

// meshes and items: the addresses of the count lx.object.Mesh and lx.object.Item Python holds, a mesh and its item; channels: the
// scene's channels at the moment read (lx.object.ChannelRead), what the items' surfaces are asked for with. named: for each mesh the
// tags that split its surfaces (Named), spelled as the polygons' own are (Windows' own code page where not plain).
// threads: how many may read (0: as many as the machine has). Never null; a mesh that could not be read says why. MR_scene_mesh_done
// lets one mesh's numbers go once they are taken over, MR_scene_meshes_free the rest.
extern "C" __declspec(dllexport) const SceneMeshes* MR_scene_meshes(void* const* meshes, void* const* items, int count, void* channels,
                                                                   const char* const* named, int threads) {
    auto made = std::make_unique<Reading>();
    count = std::max(count, 0);
    made->held.resize(std::size_t(count));
    made->why.resize(std::size_t(count));
    double* seconds = made->seconds;
    double began = now();
    const auto step = [&](int which) { const double at = now(); seconds[which] = at - began; began = at; };
    const auto trying = [&](int i, const std::function<void(Mesh&)>& work) {
        const auto at = std::size_t(i);
        if (!made->why[at].empty() || !made->held[at]) return;
        try { work(*made->held[at]); }
        catch (const std::exception& failure) { made->why[at] = failure.what(); }
        catch (...) { made->why[at] = "Unknown mesh error"; }
        if (!made->why[at].empty()) made->held[at].reset();
    };
    // Each of these by Modo's main thread, which Modo may leave altogether over one of them (guard.h): that one is told so, and
    // the rest go on.
    const auto asking = [&](const std::vector<int>& which, const std::function<void(int)>& work) {
        for (std::size_t next = 0; next < which.size(); ++next) {
            if (modo::came_back([&] { for (; next < which.size(); ++next) work(which[next]); })) return;
            const auto at = std::size_t(which[next]);
            made->why[at] = "Modo gave up on it";
            made->held[at].release();       // left in the middle of its own work: not to be touched again
        }
    };
    std::vector<std::pair<std::size_t, int>> sizes;
    for (int i = 0; i < count; ++i) {
        try {
            const std::string lines = named && named[i] ? named[i] : "";
            made->held[std::size_t(i)] = std::make_unique<Mesh>(meshes[i], made->named.try_emplace(lines, lines.c_str()).first->second);
            sizes.emplace_back(made->held[std::size_t(i)]->work(), i);
        } catch (const std::exception& failure) { made->why[std::size_t(i)] = failure.what(); }
          catch (...) { made->why[std::size_t(i)] = "Unknown mesh error"; }
    }
    std::sort(sizes.begin(), sizes.end(), [](const auto& a, const auto& b) { return a.first != b.first ? a.first > b.first : a.second < b.second; });
    // One that is more work than its share of the scene's for a thread would be read by one long after the others are done: such
    // a mesh is read by all of them (HEAVY: fewer points and polygons are read before a crew has shared them out).
    constexpr std::size_t HEAVY = 200000;
    std::size_t total = 0;
    for (const auto& each : sizes) total += each.first;
    std::unique_ptr<crew::Crew> all;
    if (threads != 1 && !sizes.empty() && (sizes.size() > 1 || sizes[0].first >= HEAVY)) all = std::make_unique<crew::Crew>(threads);
    std::vector<int> order;
    std::set<int> heavy;
    for (const auto& each : sizes) {
        order.push_back(each.second);
        if (all && each.first >= HEAVY && each.first * all->count() > total) heavy.insert(each.second);
    }
    crew::each(order, all.get(), [&](int i) { trying(i, [](Mesh& mesh) { mesh.decide(); }); });
    std::vector<int> theirs;        // whose normals are asked of Modo
    for (int i : order) if (made->held[std::size_t(i)] && !made->held[std::size_t(i)]->own) theirs.push_back(i);
    step(0);
    asking(theirs, [&](int i) {
        trying(i, [&](Mesh& mesh) { mesh.prepare(items ? static_cast<ILxUnknownID>(items[i]) : nullptr, static_cast<ILxUnknownID>(channels)); });
    });
    step(1);
    // All of them read before any is sampled: Modo is asked by the threads or by this one, never by both.
    // One that is much of the scene is asked by one thread for its normals, beside the others' reading, and is then read by all.
    crew::each(order, all.get(), [&](int i) { trying(i, [&](Mesh& mesh) { if (!heavy.count(i)) mesh.read(); else if (!mesh.own) mesh.ask(); }); });
    for (int i : heavy) trying(i, [&](Mesh& mesh) { mesh.read(all.get()); });
    step(2);
    // This thread samples one mesh after another, for the others to sort out and finish meanwhile, which asks nothing of Modo.
    std::deque<int> ready;
    std::vector<int> sampling;
    for (int i : order) if (made->held[std::size_t(i)]) (made->held[std::size_t(i)]->wantsSampling() ? static_cast<void>(sampling.push_back(i)) : ready.push_back(i));
    std::mutex lock;
    std::condition_variable more;
    bool over = false;
    const std::function<void(unsigned)> finishing = [&](unsigned who) {
        if (!who) {
            asking(sampling, [&](int i) {
                trying(i, [&](Mesh& mesh) { mesh.sample(items ? static_cast<ILxUnknownID>(items[i]) : nullptr, static_cast<ILxUnknownID>(channels)); });
                { std::lock_guard<std::mutex> held(lock); ready.push_back(i); }
                more.notify_one();
            });
            { std::lock_guard<std::mutex> held(lock); over = true; }
            more.notify_all();
            step(3);
        }
        for (;;) {
            int i;
            {
                std::unique_lock<std::mutex> held(lock);
                more.wait(held, [&] { return over || !ready.empty(); });
                if (ready.empty()) return;
                i = ready.front();
                ready.pop_front();
            }
            trying(i, [](Mesh& mesh) { if (mesh.wantsSampling()) mesh.sort(); mesh.finish(); });
        }
    };
    if (all && order.size() > 1) all->all(all->count(), finishing);
    else finishing(0);
    step(4);
    for (int i = 0; i < count; ++i) {
        const Mesh* mesh = made->held[std::size_t(i)].get();
        if (mesh) made->table.push_back({nullptr, int(mesh->uvTexts.size()), mesh->uvTexts.data(), int(mesh->told.size()), mesh->told.data(), mesh->sampled});
        else made->table.push_back({made->why[std::size_t(i)].c_str(), 0, nullptr, 0, nullptr, 0});
    }
    made->count = count;
    made->meshes = made->table.data();
    return made.release();
}
extern "C" __declspec(dllexport) void MR_scene_mesh_done(const SceneMeshes* read, int mesh) {
    auto* held = const_cast<Reading*>(static_cast<const Reading*>(read));
    if (held && mesh >= 0 && mesh < held->count) { held->table[std::size_t(mesh)] = {"let go", 0, nullptr, 0, nullptr, 0}; held->held[std::size_t(mesh)].reset(); }
}
extern "C" __declspec(dllexport) void MR_scene_meshes_free(const SceneMeshes* read) { delete static_cast<const Reading*>(read); }

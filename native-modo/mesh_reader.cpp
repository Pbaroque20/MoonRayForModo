// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// A whole mesh out of Modo in one call, for scenes too heavy to be read a polygon at a time from Python.
// Python hands over the mesh it already holds; what comes back is its points, its surface polygons with their material
// tags, and for every corner the value of each UV map and of the first vertex normal map: runs of numbers that Python
// takes straight out of memory (MR_mesh_read, MR_mesh_free), or all of them in a file (MR_mesh_file).
// Read-only. Called on Modo's main thread, which waits here. A heavy mesh is read by several threads, each with
// accessors of its own and made known to Modo as its SDK asks (ILxThreadService InitThread and CleanupThread): read by
// the main thread alone, a car of 1.5 million polygons held Modo up for 2.8 s each time a preview was started.
#include <lx_mesh.hpp>
#include <lx_visitor.hpp>
#include <lx_value.hpp>
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <vector>
#include "crew.h"
#include "hidden.h"
#include "run_mark.h"

// A mesh read. counts: points, surface polygons, their corners, UV maps, whether there are normals to use, material
// tags, curves and lines left out, polygons of fewer than three corners left out. runs, in turn: the points, each
// polygon's number of corners, its tag, whether it is subdivided, the corners' points; for each UV map its name, whether
// each polygon has it whole, and the corners' values; the same two for the normals, where there are any; the tags' names;
// and, only where Modo leaves some of the polygons out of a render (hidden.h), which: the first of each row of them, and
// how many.
struct MeshRead {
    std::int32_t counts[8];
    std::int32_t runCount;
    const MeshRun* runs;
};

namespace {
struct MapList : public CLxImpl_AbstractVisitor {
    CLxUser_MeshMap* maps = nullptr;
    std::map<std::string, LXtMeshMapID> found;      // by name, which is the order Python takes them in
    LxResult Evaluate() override {
        const char* name = nullptr;
        if (LXx_OK(maps->Name(&name))) found.emplace(name ? name : "", maps->ID());
        return LXe_OK;
    }
};
std::map<std::string, LXtMeshMapID> mapsOf(CLxUser_Mesh& mesh, LXtID4 type) {
    CLxUser_MeshMap maps;
    MapList list;
    if (!mesh.GetMaps(maps)) return list.found;
    maps.FilterByType(type);
    list.maps = &maps;
    maps.Enum(&list);
    return list.found;
}
bool surface(LXtID4 type) {
    return type != LXxID4('C','U','R','V') && type != LXxID4('B','E','Z','R') && type != LXxID4('B','S','P','L') &&
           type != LXxID4('L','I','N','E') && type != LXxID4('O','P','N','T');
}

struct Reading : public MeshRead {
    std::vector<std::unique_ptr<char[]>> held;
    std::vector<MeshRun> table;
    template <class T> T* run(std::size_t count) {
        held.emplace_back(new char[std::max<std::size_t>(count * sizeof(T), 1)]);   // left unset: every value is written
        table.push_back({held.back().get(), (long long)(count * sizeof(T)), {0, 0}});
        return reinterpret_cast<T*>(held.back().get());
    }
    void text(const std::string& value) { std::memcpy(run<char>(value.size()), value.data(), value.size()); }
};

// What one thread reads a mesh with.
struct Hand {
    CLxUser_Point points;
    CLxUser_Polygon polygons;
    CLxLoc_StringTag tag;
};
using crew::Crew;
// Kept through a reading of the whole scene (MR_mesh_threads): starting and ending them for each of a car's 73 meshes
// took a tenth of a second of it. Modo's main thread alone uses it.
std::unique_ptr<Crew> keptCrew;

// The accessors one mesh is read with, one for each thread that takes part.
class Hands {
    std::unique_ptr<Crew> ownCrew;
    Crew* reading = nullptr;
    std::vector<Hand> own;

public:
    Hands(CLxUser_Mesh& mesh, std::size_t work, int asked) {
        std::size_t wanted = 1;
        if (work >= 3000 && asked != 1) {       // a smaller mesh is read before threads would have started
            if (keptCrew) reading = keptCrew.get();
            else { ownCrew.reset(new Crew(asked)); reading = ownCrew.get(); }
            wanted = std::min<std::size_t>(reading->count(), work / 1500);
        }
        own.resize(wanted);
        for (Hand& hand : own) {
            if (!mesh.GetPoints(hand.points) || !mesh.GetPolygons(hand.polygons)) throw std::runtime_error("Mesh accessors unavailable");
            hand.tag.set(hand.polygons);
        }
    }
    // work(hand, from, to) over [0, count), a piece at a time (crew::share).
    template <class Work> void share(int count, int piece, const Work& work) {
        crew::share(reading, unsigned(own.size()), count, piece, [&](unsigned which, int from, int to) { work(own[which], from, to); });
    }
};

// Each point's place among the mesh's, by its ID. Modo can say it (ILxPoint::Index), but makes a table for the whole
// mesh when first asked: 0.6 s of a car's first reading, on one thread.
class Places {
    std::unique_ptr<LXtPointID[]> keys;
    std::unique_ptr<std::int32_t[]> values;
    std::size_t mask = 0;
    static std::size_t spot(LXtPointID id) { return std::size_t((std::uint64_t(reinterpret_cast<std::uintptr_t>(id)) >> 3) * 0x9E3779B97F4A7C15ull >> 20); }

public:
    Places(const LXtPointID* ids, int count) {
        std::size_t size = 16;
        while (size < std::size_t(count) * 2) size *= 2;
        mask = size - 1;
        keys.reset(new LXtPointID[size]());
        values.reset(new std::int32_t[size]);
        for (int i = 0; i < count; ++i) {
            std::size_t at = spot(ids[i]) & mask;
            while (keys[at]) at = (at + 1) & mask;
            keys[at] = ids[i];
            values[at] = i;
        }
    }
    int of(LXtPointID id) const {
        for (std::size_t at = spot(id) & mask; keys[at]; at = (at + 1) & mask) if (keys[at] == id) return values[at];
        return -1;
    }
};

std::unique_ptr<Reading> readMesh(void* object, int threads) {
    CLxUser_Mesh mesh;
    mesh.set(static_cast<ILxUnknownID>(object));
    if (!mesh.test()) throw std::runtime_error("Not a mesh");
    const int pointCount = mesh.NPoints(), polygonCount = mesh.NPolygons();
    Hands hands(mesh, std::size_t(std::max(pointCount, polygonCount)), threads);
    std::unique_ptr<Reading> out(new Reading());

    float* positions = out->run<float>(std::size_t(pointCount) * 3);
    std::unique_ptr<LXtPointID[]> ids(new LXtPointID[std::size_t(std::max(pointCount, 1))]);
    hands.share(pointCount, 4096, [&](Hand& hand, int from, int to) {
        for (int i = from; i < to; ++i) {
            LXtFVector position;
            if (LXx_FAIL(hand.points.SelectByIndex(i)) || LXx_FAIL(hand.points.Pos(position))) throw std::runtime_error("Point unavailable");
            for (int k = 0; k < 3; ++k) positions[std::size_t(i) * 3 + k] = position[k];
            if (!(ids[i] = hand.points.ID())) throw std::runtime_error("Point unavailable");
        }
    });
    const Places placed(ids.get(), pointCount);

    const auto uvMaps = mapsOf(mesh, LXi_VMAP_TEXTUREUV);
    const auto normalMaps = mapsOf(mesh, LXi_VMAP_NORMAL);
    const bool hasNormal = !normalMaps.empty();
    const LXtMeshMapID normalMap = hasNormal ? normalMaps.begin()->second : nullptr;
    std::vector<LXtMeshMapID> uvs;
    for (const auto& entry : uvMaps) uvs.push_back(entry.second);

    // What each polygon is, a piece of them at a time, so that each piece then knows where its own go.
    enum : std::uint8_t { LeftOut = 0, Polygon = 1, Subdivided = 2 };
    struct Piece {
        std::vector<std::string> names;     // its tags, as they first come
        std::vector<std::int32_t> tags;     // each one's place among the mesh's
        std::size_t faces = 0, corners = 0; // how many it has, then how many come before it
        std::int32_t lines = 0, small = 0;
        std::vector<std::int32_t> hidden;   // the first of each row Modo leaves out, by its place in the piece, and how many
    };
    const int size = 1024;
    std::vector<Piece> pieces(std::size_t(std::max(polygonCount, 0) + size - 1) / size);
    std::unique_ptr<std::uint8_t[]> kind(new std::uint8_t[std::size_t(std::max(polygonCount, 1))]);
    std::unique_ptr<std::int32_t[]> count(new std::int32_t[std::size_t(std::max(polygonCount, 1))]), named(new std::int32_t[std::size_t(std::max(polygonCount, 1))]);
    const Hidden hidden;
    hands.share(polygonCount, size, [&](Hand& hand, int from, int to) {
        Piece& piece = pieces[std::size_t(from) / size];
        std::map<std::string, std::int32_t> places;
        std::int32_t last = -1;
        for (int i = from; i < to; ++i) {
            kind[i] = LeftOut;
            if (LXx_FAIL(hand.polygons.SelectByIndex(i))) throw std::runtime_error("Polygon unavailable");
            LXtID4 type = 0;
            unsigned corners = 0;
            hand.polygons.Type(&type);
            if (!surface(type)) { ++piece.lines; continue; }
            hand.polygons.VertexCount(&corners);
            if (corners < 3) { ++piece.small; continue; }
            const char* name = nullptr;
            if (!hand.tag.test() || LXx_FAIL(hand.tag.Get(LXi_POLYTAG_MATERIAL, &name)) || !name) name = "";
            if (last < 0 || piece.names[std::size_t(last)] != name) {   // most follow one of the same material
                const auto added = places.emplace(name, std::int32_t(piece.names.size()));
                if (added.second) piece.names.emplace_back(name);
                last = added.first->second;
            }
            kind[i] = type == LXiPTYP_SUBD || type == LXiPTYP_PSUB ? Subdivided : Polygon;
            count[i] = std::int32_t(corners);
            named[i] = last;
            if (hidden(hand.polygons, hand.tag)) {
                const std::int32_t face = std::int32_t(piece.faces);
                if (!piece.hidden.empty() && piece.hidden.end()[-2] + piece.hidden.back() == face) ++piece.hidden.back();
                else piece.hidden.insert(piece.hidden.end(), {face, 1});
            }
            ++piece.faces;
            piece.corners += corners;
        }
    });
    std::map<std::string, std::int32_t> places;
    std::vector<std::string> tagNames;
    std::size_t faces = 0, corners = 0;
    std::int32_t lines = 0, small = 0;
    std::vector<std::int32_t> leftOut;
    for (Piece& piece : pieces) {
        for (std::size_t k = 0; k < piece.hidden.size(); k += 2) {
            const std::int32_t face = std::int32_t(faces) + piece.hidden[k], held = piece.hidden[k + 1];
            if (!leftOut.empty() && leftOut.end()[-2] + leftOut.back() == face) leftOut.back() += held;
            else leftOut.insert(leftOut.end(), {face, held});
        }
        for (const std::string& name : piece.names) {
            const auto added = places.emplace(name, std::int32_t(tagNames.size()));
            if (added.second) tagNames.push_back(name);
            piece.tags.push_back(added.first->second);
        }
        std::swap(faces, piece.faces);
        std::swap(corners, piece.corners);
        faces += piece.faces;       // before it and its own
        corners += piece.corners;
        lines += piece.lines;
        small += piece.small;
    }

    std::int32_t* counts = out->run<std::int32_t>(faces);
    std::int32_t* tags = out->run<std::int32_t>(faces);
    std::uint8_t* subdivided = out->run<std::uint8_t>(faces);
    std::int32_t* indices = out->run<std::int32_t>(corners);
    std::vector<std::uint8_t*> uvValid;
    std::vector<float*> uvValues;
    for (const auto& entry : uvMaps) {
        out->text(entry.first);
        uvValid.push_back(out->run<std::uint8_t>(faces));
        uvValues.push_back(out->run<float>(corners * 2));
    }
    std::uint8_t* normalValid = nullptr;
    float* normalValues = nullptr;
    const std::size_t normalRuns = out->table.size();
    if (hasNormal) { normalValid = out->run<std::uint8_t>(faces); normalValues = out->run<float>(corners * 3); }
    std::atomic<bool> normals{false};
    hands.share(polygonCount, size, [&](Hand& hand, int from, int to) {
        const Piece& piece = pieces[std::size_t(from) / size];
        std::size_t face = piece.faces, corner = piece.corners;
        std::vector<LXtPointID> own;
        bool some = false;
        for (int i = from; i < to; ++i) {
            if (kind[i] == LeftOut) continue;
            const unsigned held = unsigned(count[i]);
            if (LXx_FAIL(hand.polygons.SelectByIndex(i))) throw std::runtime_error("Polygon unavailable");
            own.resize(held);
            for (unsigned k = 0; k < held; ++k) {
                if (LXx_FAIL(hand.polygons.VertexByIndex(k, &own[k])) || (indices[corner + k] = placed.of(own[k])) < 0)
                    throw std::runtime_error("Polygon corner unavailable");
            }
            counts[face] = count[i];
            tags[face] = piece.tags[std::size_t(named[i])];
            subdivided[face] = kind[i] == Subdivided;
            for (std::size_t which = 0; which < uvs.size(); ++which) {
                // A corner without a value leaves the map without one for the whole polygon, as the Python reader has it.
                bool valid = true;
                float* values = uvValues[which] + corner * 2;
                for (unsigned k = 0; k < held; ++k, values += 2) {
                    values[0] = values[1] = 0.0f;
                    if (hand.polygons.MapEvaluate(uvs[which], own[k], values) != LXe_OK) valid = false;
                }
                uvValid[which][face] = valid;
            }
            if (hasNormal) {
                // Nor is a normal of no length one, or one that is not a number (mesh_reader.py Mesh says why): its
                // polygon has none.
                bool valid = true;
                float* values = normalValues + corner * 3;
                for (unsigned k = 0; k < held; ++k, values += 3) {
                    values[0] = values[1] = values[2] = 0.0f;
                    if (hand.polygons.MapEvaluate(normalMap, own[k], values) != LXe_OK) valid = false;
                    std::uint32_t bits[3];
                    std::memcpy(bits, values, 12);
                    if (bits[0] | bits[1] | bits[2]) some = true;
                    else valid = false;
                    if (!std::isfinite(values[0]) || !std::isfinite(values[1]) || !std::isfinite(values[2])) valid = false;
                }
                normalValid[face] = valid;
            }
            ++face;
            corner += held;
        }
        if (some) normals = true;
    });
    // A map left all zero is no map.
    if (hasNormal && !normals) { out->table.resize(normalRuns); out->held.resize(normalRuns); }
    for (const std::string& name : tagNames) out->text(name);
    if (!leftOut.empty()) std::copy(leftOut.begin(), leftOut.end(), out->run<std::int32_t>(leftOut.size()));

    hands.share(int(out->table.size()), 1, [&](Hand&, int from, int) {
        MeshRun& run = out->table[std::size_t(from)];
        markOf(run.data, std::size_t(run.bytes), run.mark);
    });
    const std::int32_t head[8] = {pointCount, std::int32_t(faces), std::int32_t(corners), std::int32_t(uvs.size()), std::int32_t(hasNormal && normals),
                                  std::int32_t(tagNames.size()), lines, small};
    std::memcpy(out->counts, head, sizeof(head));
    out->runCount = std::int32_t(out->table.size());
    out->runs = out->table.data();
    return out;
}
}

// object is the address of the lx.object.Mesh Python holds; threads how many may read it (0: as many as the machine
// has). Returns null where the mesh could not be read. MR_mesh_free lets it go.
extern "C" __declspec(dllexport) const MeshRead* MR_mesh_read(void* object, int threads) {
    try {
        if (object) return readMesh(object, threads).release();
    } catch (...) {}
    return nullptr;
}
// How many polygons of a mesh are no surface (a curve, a line, a loose point), and how many have fewer than three corners, without its being read: found, two
// numbers. 0, or -1 where it cannot be told.
extern "C" __declspec(dllexport) int MR_mesh_lines(void* object, int* found, int threads) {
    try {
        CLxUser_Mesh mesh;
        mesh.set(static_cast<ILxUnknownID>(object));
        if (!mesh.test()) return -1;
        const int count = mesh.NPolygons();
        std::atomic<int> lines{0}, small{0};
        Hands hands(mesh, std::size_t(std::max(count, 0)), threads);
        hands.share(count, 1024, [&](Hand& hand, int from, int to) {
            int no = 0, few = 0;
            for (int i = from; i < to; ++i) {
                LXtID4 type = 0;
                unsigned corners = 0;
                if (LXx_FAIL(hand.polygons.SelectByIndex(i))) throw std::runtime_error("Polygon unavailable");
                hand.polygons.Type(&type);
                if (!surface(type)) { ++no; continue; }
                hand.polygons.VertexCount(&corners);
                few += corners < 3;
            }
            lines += no, small += few;
        });
        found[0] = lines, found[1] = small;
        return 0;
    } catch (...) {}
    return -1;
}

extern "C" __declspec(dllexport) void MR_mesh_free(const MeshRead* read) { delete static_cast<const Reading*>(read); }
// Keeps the threads that read meshes from now until called with keep 0: around the reading of a whole scene.
extern "C" __declspec(dllexport) void MR_mesh_threads(int keep) {
    try {
        if (!keep) keptCrew.reset();
        else if (!keptCrew) keptCrew.reset(new Crew(0));
    } catch (...) {}
}

// A mesh's points as Modo's deformers now have them, three numbers each, in its own order, and nothing else of it: what the next step of a
// joint pulled is made of (pose_steps.py). Returns how many it has, and writes them where that is count; -1 where it cannot be read.
extern "C" __declspec(dllexport) long long MR_mesh_points(void* object, float* out, long long count, int threads) {
    try {
        if (!object) return -1;
        CLxUser_Mesh mesh;
        mesh.set(static_cast<ILxUnknownID>(object));
        if (!mesh.test()) return -1;
        const int points = mesh.NPoints();
        if (!out || points != count || points < 1) return points;
        Hands hands(mesh, std::size_t(points), threads);
        hands.share(points, 4096, [&](Hand& hand, int from, int to) {
            for (int i = from; i < to; ++i) {
                LXtFVector position;
                if (LXx_FAIL(hand.points.SelectByIndex(i)) || LXx_FAIL(hand.points.Pos(position))) throw std::runtime_error("Point unavailable");
                for (int k = 0; k < 3; ++k) out[std::size_t(i) * 3 + k] = position[k];
            }
        });
        return points;
    } catch (...) {}
    return -1;
}

// The same in a file, for a kit whose Python is older than this. Returns null, or what went wrong.
extern "C" __declspec(dllexport) const char* MR_mesh_file(void* object, const char* path) {
    static thread_local std::string error;
    try {
        if (!object || !path || !*path) throw std::runtime_error("Missing mesh or output path");
        const auto read = readMesh(object, 0);
        std::ofstream out(std::filesystem::u8path(path), std::ios::binary | std::ios::trunc);
        out.exceptions(std::ios::badbit | std::ios::failbit);
        out.write("MRM1", 4);
        out.write(reinterpret_cast<const char*>(read->counts), sizeof(read->counts));
        const std::int32_t uvs = read->counts[3], names = 5 + 3 * uvs + 2 * read->counts[4], all = names + read->counts[5];
        for (std::int32_t i = 0; i < all; ++i) {    // (what Modo leaves out of a render is no part of the file)
            const MeshRun& run = read->runs[i];
            if ((i >= 5 && i < 5 + 3 * uvs && (i - 5) % 3 == 0) || i >= names) {     // a name: its length first
                const std::int32_t size = std::int32_t(run.bytes);
                out.write(reinterpret_cast<const char*>(&size), sizeof(size));
            }
            if (run.bytes) out.write(static_cast<const char*>(run.data), std::streamsize(run.bytes));
        }
        out.close();
        return nullptr;
    } catch (const std::exception& failure) { error = failure.what(); }
      catch (...) { error = "Unknown mesh reader error"; }
    return error.c_str();
}

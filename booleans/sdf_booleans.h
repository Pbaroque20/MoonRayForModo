// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
//
// Render booleans by signed distance fields (MoonRay Source Override "Render booleans", MOONRAY_MODO_BOOLEANS): Modo's
// Render Boolean items cut the surfaces they overlap at render time. Each cutter is a signed distance field (negative
// inside): a primitive's exact one (sphere, cube, cylinder, cone, in the cutter's own space) or a mesh's baked into a
// grid (booleans/sdf_bake.cpp). A renderer keeps the meshes as they are and asks, of each hit:
//
// - on a mesh a cutter cuts: is the point inside the cutter? Then the hit is not there (the surface is cut away);
// - on a cut face (the cutter's own surface turned inward, one for each mesh it cuts, written by the kit): is the
//   point inside that mesh (its baked field over the cutter's reach) and outside every other cutter of it? Otherwise
//   the hit is not there.
//
// Only the field's sign decides; true distances near a surface keep a grid's zero crossing smooth when interpolated.
// The data are plain arrays (Cutter, Grid, Field), usable in CUDA device code; Scene reads the kit's description and
// owns them on the host.
#pragma once

#if defined(__CUDACC__)
#define SDFB_HD __host__ __device__
#else
#define SDFB_HD
#endif

#if !defined(__CUDACC_RTC__)
#include <math.h>
#endif

#if !defined(__CUDACC__)
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <memory>
#include <sstream>
#include <string>
#include <unordered_map>
#include <vector>
#endif

namespace sdfb {

enum Kind : unsigned { Sphere = 0, Cube = 1, Cylinder = 2, Cone = 3, MeshGrid = 4 };

// A grid of signed distances: n[0] x n[1] x n[2] values, x fastest; toGrid takes a point (the space it is used in) to
// continuous grid coordinates (0 at the first sample, n - 1 at the last), three rows of (x, y, z, offset). Outside it,
// beyond (positive: outside the shape).
struct Grid {
    const float* values = nullptr;
    unsigned n[3] = {0, 0, 0};
    float toGrid[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};
    float beyond = 1e30f;

    SDFB_HD float at(const float p[3]) const {
        if (!values || !n[0] || !n[1] || !n[2]) return beyond;
        float g[3];
        for (int r = 0; r < 3; ++r) g[r] = toGrid[r * 4] * p[0] + toGrid[r * 4 + 1] * p[1] + toGrid[r * 4 + 2] * p[2] + toGrid[r * 4 + 3];
        for (int r = 0; r < 3; ++r)
            if (!(g[r] >= 0.0f && g[r] <= float(n[r] - 1))) return beyond;
        int i[3];
        float f[3];
        for (int r = 0; r < 3; ++r) {
            i[r] = int(g[r]);
            if (i[r] > int(n[r]) - 2) i[r] = int(n[r]) - 2;
            if (i[r] < 0) i[r] = 0;
            f[r] = g[r] - float(i[r]);
        }
        const unsigned sx = 1, sy = n[0], sz = n[0] * n[1];
        const float* v = values + i[0] * sx + i[1] * sy + i[2] * sz;
        const float c00 = v[0] + f[0] * (v[sx] - v[0]);
        const float c10 = v[sy] + f[0] * (v[sy + sx] - v[sy]);
        const float c01 = v[sz] + f[0] * (v[sz + sx] - v[sz]);
        const float c11 = v[sz + sy] + f[0] * (v[sz + sy + sx] - v[sz + sy]);
        const float c0 = c00 + f[1] * (c10 - c00), c1 = c01 + f[1] * (c11 - c01);
        return c0 + f[2] * (c1 - c0);
    }
};

// A cutter: its kind, the space it is measured in (toLocal: three rows of (x, y, z, offset) from the renderer's space),
// its size (a sphere's radius; a cube's half side; a cylinder's or cone's radius and height, along local Y, its base
// at y = 0 for a cone and centred for a cylinder), and a mesh cutter's grid (in the renderer's space).
struct Cutter {
    unsigned kind = Sphere;
    float toLocal[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};
    float radius = 1.0f, height = 1.0f;
    Grid grid;

    SDFB_HD float distance(const float p[3]) const {
        if (kind == MeshGrid) return grid.at(p);
        float q[3];
        for (int r = 0; r < 3; ++r) q[r] = toLocal[r * 4] * p[0] + toLocal[r * 4 + 1] * p[1] + toLocal[r * 4 + 2] * p[2] + toLocal[r * 4 + 3];
        if (kind == Cube) {
            float d[3], outside = 0.0f, inside = -1e30f;
            for (int r = 0; r < 3; ++r) {
                d[r] = fabsf(q[r]) - radius;
                outside += fmaxf(d[r], 0.0f) * fmaxf(d[r], 0.0f);
                inside = fmaxf(inside, d[r]);
            }
            return sqrtf(outside) + fminf(inside, 0.0f);
        }
        if (kind == Cylinder) {
            const float dr = sqrtf(q[0] * q[0] + q[2] * q[2]) - radius, dy = fabsf(q[1]) - 0.5f * height;
            const float ox = fmaxf(dr, 0.0f), oy = fmaxf(dy, 0.0f);
            return sqrtf(ox * ox + oy * oy) + fminf(fmaxf(dr, dy), 0.0f);
        }
        if (kind == Cone) {
            // A cone with its base (radius) at y = 0 and its tip at y = height: the largest of how far below the base,
            // above the tip, and outside the slanted side (measured square to it). Its sign is exact; inside it is
            // the distance to the nearest face.
            const float h = fmaxf(height, 1e-6f), r = fmaxf(radius, 1e-6f);
            const float rho = sqrtf(q[0] * q[0] + q[2] * q[2]);
            const float side = (rho - r * (1.0f - q[1] / h)) * h / sqrtf(h * h + r * r);
            return fmaxf(fmaxf(-q[1], q[1] - h), side);
        }
        return sqrtf(q[0] * q[0] + q[1] * q[1] + q[2] * q[2]) - radius;
    }
    SDFB_HD bool inside(const float p[3]) const { return distance(p) < 0.0f; }
};

// What a renderer holds for one surface: the cutters that cut it (a range of the scene's cutterList), and, for a cut
// face, its mesh's field (inside: negative) and the cutter it is the face of.
struct Role {
    unsigned first = 0, count = 0;  // cutters cutting this surface: cutterList[first .. first + count)
    int cap = -1;                   // a cut face: the cutter it is of (its index in cutters), -1 none
    Grid inside;                    // a cut face: its mesh's field over the cutter's reach
};

// Whether a hit at p on a surface of this role is there.
SDFB_HD inline bool kept(const Role& role, const Cutter* cutters, const unsigned* cutterList, const float p[3]) {
    for (unsigned k = 0; k < role.count; ++k) {
        const unsigned c = cutterList[role.first + k];
        if (role.cap >= 0 && int(c) == role.cap) continue;  // a cut face is on its own cutter's boundary
        if (cutters[c].inside(p)) return false;
    }
    if (role.cap >= 0 && !(role.inside.at(p) < 0.0f)) return false;
    return true;
}

#if !defined(__CUDACC__)
// A grid as booleans/sdf_bake.cpp writes it: "MSDF1", three counts, 12 floats (world to grid), then the values.
struct GridFile {
    std::vector<float> values;
    Grid grid;
    std::string error;
    bool load(const std::string& path) {
        FILE* f = std::fopen(path.c_str(), "rb");
        if (!f) {
            error = "cannot open " + path;
            return false;
        }
        char magic[5];
        uint32_t n[3];
        float rows[12];
        bool ok = std::fread(magic, 1, 5, f) == 5 && std::memcmp(magic, "MSDF1", 5) == 0 && std::fread(n, 4, 3, f) == 3 &&
                  std::fread(rows, 4, 12, f) == 12 && n[0] > 1 && n[1] > 1 && n[2] > 1 && uint64_t(n[0]) * n[1] * n[2] < (1ull << 31);
        if (ok) {
            values.resize(size_t(n[0]) * n[1] * n[2]);
            ok = std::fread(values.data(), 4, values.size(), f) == values.size();
        }
        std::fclose(f);
        if (!ok) {
            error = "not a distance grid: " + path;
            return false;
        }
        for (int i = 0; i < 3; ++i) grid.n[i] = n[i];
        std::memcpy(grid.toGrid, rows, sizeof(rows));
        grid.values = values.data();
        return true;
    }
};

// The kit's description (a text, tab-separated, a line each):
//   cutter <id> <kind> <radius> <height> <12 floats: world to cutter space> [<grid file>]
//   cut <id> <surface name>
//   face <id> <surface name of the cut face> <grid file of the cut mesh's field>
// read into the arrays a renderer uses, in its own space (renderToWorld: 16 floats, rows, row vectors as MoonRay's
// Mat4: a point p in render space is (p, 1) * M in world space).
struct Scene {
    std::vector<Cutter> cutters;
    std::vector<unsigned> cutterList;
    std::unordered_map<std::string, Role> roles;  // by surface name
    std::vector<std::shared_ptr<GridFile>> grids;
    std::string error;

    static void compose(const float worldRows[12], const double renderToWorld[16], float out[12]) {
        // (rows) applied after render to world: out = rows * R2W as 3x4 affine maps of column points.
        // renderToWorld is row-vector form: world = (p, 1) * M, so world_j = sum_i p_i M[i][j] + M[3][j].
        for (int r = 0; r < 3; ++r) {
            for (int c = 0; c < 3; ++c) {
                double s = 0.0;
                for (int k = 0; k < 3; ++k) s += double(worldRows[r * 4 + k]) * renderToWorld[c * 4 + k];
                out[r * 4 + c] = float(s);
            }
            double t = worldRows[r * 4 + 3];
            for (int k = 0; k < 3; ++k) t += double(worldRows[r * 4 + k]) * renderToWorld[12 + k];
            out[r * 4 + 3] = float(t);
        }
    }

    std::shared_ptr<GridFile> grid(const std::string& path, const double renderToWorld[16]) {
        auto g = std::make_shared<GridFile>();
        if (!g->load(path)) {
            error = g->error;
            return nullptr;
        }
        float rows[12];
        compose(g->grid.toGrid, renderToWorld, rows);
        std::memcpy(g->grid.toGrid, rows, sizeof(rows));
        grids.push_back(g);
        return g;
    }

    bool read(const std::string& text, const double renderToWorld[16]) {
        std::unordered_map<std::string, unsigned> ids;
        std::unordered_map<std::string, std::vector<unsigned>> cuts;
        std::vector<std::pair<std::string, std::pair<unsigned, std::string>>> faces;
        std::istringstream lines(text);
        std::string line;
        auto fields = [](const std::string& l) {
            std::vector<std::string> out;
            size_t at = 0;
            while (true) {
                const size_t tab = l.find('\t', at);
                out.push_back(l.substr(at, tab == std::string::npos ? std::string::npos : tab - at));
                if (tab == std::string::npos) break;
                at = tab + 1;
            }
            return out;
        };
        while (std::getline(lines, line)) {
            if (!line.empty() && line.back() == '\r') line.pop_back();
            if (line.empty()) continue;
            const std::vector<std::string> f = fields(line);
            if (f[0] == "cutter" && f.size() >= 17) {
                Cutter c;
                c.kind = unsigned(std::stoul(f[2]));
                c.radius = std::stof(f[3]), c.height = std::stof(f[4]);
                float rows[12];
                for (int i = 0; i < 12; ++i) rows[i] = std::stof(f[5 + i]);
                compose(rows, renderToWorld, c.toLocal);
                if (c.kind == MeshGrid) {
                    if (f.size() < 18) {
                        error = "a mesh cutter with no grid";
                        return false;
                    }
                    auto g = grid(f[17], renderToWorld);
                    if (!g) return false;
                    c.grid = g->grid;
                }
                ids[f[1]] = unsigned(cutters.size());
                cutters.push_back(c);
            } else if (f[0] == "cut" && f.size() >= 3) {
                auto id = ids.find(f[1]);
                if (id != ids.end()) cuts[f[2]].push_back(id->second);
            } else if (f[0] == "face" && f.size() >= 4) {
                auto id = ids.find(f[1]);
                if (id != ids.end()) faces.push_back({f[2], {id->second, f[3]}});
            }
        }
        for (auto& [name, list] : cuts) {
            Role& r = roles[name];
            r.first = unsigned(cutterList.size()), r.count = unsigned(list.size());
            cutterList.insert(cutterList.end(), list.begin(), list.end());
        }
        for (auto& [name, held] : faces) {
            auto g = grid(held.second, renderToWorld);
            if (!g) return false;
            Role& r = roles[name];
            r.cap = int(held.first);
            r.inside = g->grid;
            // A cut face is cut by the other cutters of its mesh too: those whose cut list names a mesh it is the face of
            // are listed by the kit as "cut" lines for the face itself.
        }
        return true;
    }
};
#endif

}  // namespace sdfb

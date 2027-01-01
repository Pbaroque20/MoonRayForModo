#pragma once
// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 Raphael Tobar. MoonLightIPR is not affiliated with DreamWorks Animation; see moonlightipr/NOTICE.md.
// Catmull-Clark subdivision of a control cage, for meshes MoonRay renders as subdivision surfaces.
#include "moonlightipr/surface_recipe.h"

#include <cstdint>
#include <vector>

namespace moonlightipr {

// A polygon mesh: faces of any size, with data per face corner in face order.
struct Cage {
    std::vector<float> positions;                   // 3 per vertex
    std::vector<uint32_t> faceSizes;                // corners per face
    std::vector<uint32_t> corners;                  // vertex index per face corner
    std::vector<uint32_t> faceMaterials;            // per face, or empty
    std::vector<std::vector<float>> uvSets;         // each 2 per face corner
    // Creased edges: two vertex indices and a sharpness per crease. An edge stays sharp for as
    // many levels as its sharpness.
    std::vector<uint32_t> creaseEdges;
    std::vector<float> creaseSharpness;
};

// Triangles ready for the renderer.
struct Triangles {
    std::vector<float> positions;
    std::vector<uint32_t> indices;
    std::vector<uint32_t> materialIds;              // per triangle, or empty
    std::vector<std::vector<float>> uvSets;         // each 6 per triangle
};

// Subdivides levels times and splits the resulting quads. Open edges stay where they are and
// corners of an open mesh stay sharp, as MoonRay's default boundary rule has them. Texture
// coordinates are smoothed as the surface is, a seam an open edge, as MoonRay's default. Throws std::runtime_error on a cage whose
// lists do not agree. recipe: how its points come of the cage's, for the poses this cage is given while something that bends it is pulled.
Triangles subdivide(Cage cage, uint32_t levels, SurfaceRecipe* recipe = nullptr);

// Splits each triangle into four at the middles of its edges, levels times, leaving the surface where it is: for a
// displaced mesh, which needs vertices for its displacement to move. Texture coordinates and materials go with them.
// recipe: is given the rounds that these points come by, after those it has.
Triangles split(Triangles mesh, uint32_t levels, SurfaceRecipe* recipe = nullptr);

// Splits each triangle as finely as it is near: while an edge is longer than angle times its distance from the camera
// (object space), up to levels times, within budget triangles (angle widened until they fit). Crack free: a triangle a
// neighbour's split leaves with one new point on its edges is cut in two through it, with two or three it is split in
// four, so every edge is shared whole. extra (3 floats a vertex, may be empty) follows the positions point for point
// (a moving mesh's place at the shutter's close). recipe: as split's.
Triangles splitByDistance(Triangles mesh, std::vector<float>& extra, const float camera[3], float angle, uint32_t levels, size_t budget, SurfaceRecipe* recipe = nullptr);

}

// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// What the graphics card needs to give a mesh another pose (async_pose.cu): the recipe its tessellation left (xpu2_geom.h, X2SubdRecipe;
// pose_recipe.h), the points of its cage as they now are, and where the surface goes.
#pragma once

namespace xpu2 {
namespace interactive {
struct PoseArgs {
    const float* cage;  // three floats a vertex, world space
    const unsigned *mixFirst, *mixOf;
    const float* mixWeight;
    const unsigned *patches, *vertexPatch, *vertexRow;
    const float *rows, *ways;
    float* points;                             // four floats each: the cage's vertices, then the mixed ones (posePoints makes them)
    float *positions, *normals, *dpds, *dpdt;  // three floats a vertex; the last three may be null
    unsigned cageCount, pointCount, vertexCount;
    float side;
    const float* lifts;  // of a displaced surface, eight numbers a vertex (PoseRecipe::lifts); null of any other
};
// Fur on such a mesh: its strands' points from where each grows on the skin as that now is (strand_roots.h), and the boxes round their spans
// (curve_core.h, spanBounds).
struct StrandArgs {
    const unsigned *strand, *corners;     // which strand a point is of; a strand's three vertices of the skin
    const float *where, *local, *rest;    // how much its root has of the last two; a point's place from there; the points at rest, x, y, z and how thick
    const float* skin;                    // three floats a vertex, world space
    float* points;                        // four floats each
    const unsigned* spans;                // three words each: the first of its points
    float* boxes;                         // six floats each
    unsigned count, spanCount, perSpan;
};
}  // namespace interactive
}  // namespace xpu2

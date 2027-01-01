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
};
}  // namespace interactive
}  // namespace xpu2

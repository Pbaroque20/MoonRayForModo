// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 Raphael Tobar. MoonLightIPR is not affiliated with DreamWorks Animation; see moonlightipr/NOTICE.md.
// MoonLightIPR device programs: a progressive megakernel path tracer.
// One launch adds one sample per pixel to the running means in LaunchParams.
#include <optix.h>
#include "shared.h"
// Modo's procedural textures, the same code MoonRay's ModoProceduralMap runs.
#include "../../../native-port/maps/ModoProcedural/modo_patterns.h"
#include "vec.h"
#include "qmc.h"
#include "velvet_tables.h"
// Rainbows in rain: a rain fog's drops scatter by a table per colour (rainbow/mie_tables.cpp).
#include "../../../rainbow/rain_overlay.h"
#include "../../../booleans/sdf_booleans.h"
#include "../../../rounding/round_core.h"

using namespace moonlightipr;

extern "C" { __constant__ LaunchParams params; }

// What a radiance ray found: the geometry, and the material resolved at that point.
// The features a kernel is made with: all of them, unless ML_FEATURES says otherwise when it is compiled, so that one
// made for a scene without them can leave their code out.
#ifndef ML_FEATURES
#define ML_FEATURES 0xffffffffu
#endif
#define ML_HAS(feature) ((ML_FEATURES & (feature)) != 0u)
// MoonRay's glitter shares FEATURE_IRIDESCENCE's kernels (64, as the preprocessor needs it): what it adds to the hit and
// the surface, and its code, are in them alone, and the other kernels are as they were without it.
#define ML_GLITTER_CODE ((ML_FEATURES & 64u) != 0u)
// ML_LENS=1: a kernel for a camera with a vintage lens (a dwVintageCamera; LaunchParams::lens), whose rays are traced through
// its glass by the source XPU2 traces it with. A few such kernels stand beside the others, whose code has none of this and is
// as it was (tools/compile_moonlightipr_variants.py). Every function of it is inlined: a call that is not costs every render
// 12-20% (tests/test_moonlightipr_first_compile.py).
#ifndef ML_LENS
#define ML_LENS 0
#endif
#if ML_LENS
#define LENS_HD __attribute__((always_inline)) __device__
#include "../../../vintage/lens_trace.h"
#endif

struct Hit {
    float3 p, ng, ns;
    float3 coatNormal;          // the normal the clear coat reflects about, where its maps tilt it less than ns; else 0
    float3 albedo, emission, transmissionColor;
    float roughness, metallic, ior, underRoughness;
    float transmission, transmissionRoughness, transmissionIor, coat, coatRoughness;
    float3 tangent;             // the direction a stretched lobe runs in, when anisotropy is not 0
    float3 subsurfaceRadius;    // mean distance light travels beneath the surface, per channel
    float3 absorption;          // what is left of light after absorptionDistance inside the solid
    float3 back, frontKeep;     // diffuse light passed through to the other side, and what that leaves on this one
    float fuzz, fuzzRoughness, fuzzDims;    // MoonRay's fuzz lobe over the others (DeviceMaterial)
    float3 fuzzColor;
    float3 edge;                // a metal's edge colour (DeviceMaterial::edge, form 'i')
    float anisotropy, subsurface, absorptionDistance, abbe;
    float specular;             // weight of the dielectric's reflection
    float t;
    unsigned flags;
    unsigned instance;
    unsigned openSurface;       // on an open mesh (DeviceMesh::openSurface): refracts as thin geometry from either side
    int light;                  // the mesh light this surface belongs to, or -1
    int valid;
    int curve;                  // the hit is on a curve, which curveTangent runs along
    unsigned hair;              // with MATERIAL_HAIR, the material's entry among the hairs
    unsigned iridescence;       // with MATERIAL_IRIDESCENT, the material's entry among the iridescences
    float catcher;              // with MATERIAL_SHADOW_CATCHER, its strength (DeviceMaterial::catcher)
    int priority;               // overlapping dielectrics: its material's priority (DeviceMaterial::priority), 0 none
    unsigned materialId;        // and which material it is, among params.materials
    float curveCos;            // how squarely the ray met the strand: 1 on its middle, 0 at its edge
    float curveAlong, curveChance;  // how far along its strand the hit is, and the strand's own number
    float3 curveTangent;
    // On a strand drawn as MoonRay's ribbon facing the ray (curves & 4): the middle of the strand there and its radius,
    // in world space, where its shadow rays start (shadowFrom); radius 0 elsewhere.
    float3 strandCentre;
    float strandRadius;
    float3 lift;                // a toon surface's way up to the smooth surface its corner normals describe, or 0
    // How wide the ray is, as a cone: its width where it leaves and how much wider it grows each unit along (set before
    // a camera ray is traced; other rays are 0), and so how wide it is where it lands, in the mesh's own units (set by
    // the hit, for a material with layers): which of an image's smaller copies a texture is read from. 0 reads the
    // whole picture.
    float coneWidth = 0.0f, coneSpread = 0.0f, footprint = 0.0f;
    // On a mesh that changes shape during the shutter: how far the point moves from its opening to its closing, in the
    // mesh's own space (DeviceMesh::motion), for the motion vectors; else 0.
    float3 vertexMotion = {0.0f, 0.0f, 0.0f};
#if ML_GLITTER_CODE
    // MoonRay's glitter where the material has it (MATERIAL_GLITTER): 0 none (a curve), 1 its average lobe alone, 2 the
    // flakes about the point as well, for a camera ray, which has a footprint. Then (GlitterSample) the point and its
    // normal in the glitter's space, the point times the density; the footprint's area there, times the density squared;
    // and in reference space, how the surface is stretched from its rest (compensation along and across it, its shear)
    // and the rest's axes.
    unsigned glitterState = 0;
    float3 glitterP, glitterN;
    float glitterArea;
    bool glitterCompensate;
    float glitterStretch[3];
    float3 glitterAxes[3];
#endif
};

// ---- Images ------------------------------------------------------------------------------------
// An image, by its CUDA texture: on the graphics card, or kept in the computer's memory (out of core), which the card's
// texture unit reads across the bus alike.
ML_INLINE float4 sampleImage(unsigned long long handle, float u, float v, float across = 0.0f) {
    // across: how much of the picture's width and height a texel of the surface spans where the ray lands, which the card
    // turns into the smaller copy read (mip levels); 0 for the whole picture.
    return across > 0.0f ? tex2DGrad<float4>(handle, u, v, make_float2(across, 0.0f), make_float2(0.0f, across)) : tex2D<float4>(handle, u, v);
}

// A light's picture at (x, y) across it as it is read once (x along, y down the picture), laid as MoonRay lays it
// (textureLookupTransformed): MoonRay's (u, v), v up the picture, taken through the light's transform, the border colour
// past its repeats, each repeat mirrored where asked. Untransformed, the picture is read once, as it always was.
ML_INLINE float4 lightPicture(unsigned long long texture, const DevicePicture& picture, float x, float y) {
    if (!(picture.flags & PICTURE_TRANSFORMED)) return sampleImage(texture, x, y);
    const float u = x, v = 1.0f - y;
    float tu = u * picture.m[0] + v * picture.m[2] + picture.m[4];
    float tv = u * picture.m[1] + v * picture.m[3] + picture.m[5];
    if (tu < 0.0f || tu > picture.repsU || tv < 0.0f || tv > picture.repsV)
        return make_float4(picture.border[0], picture.border[1], picture.border[2], 1.0f);
    const float uFloor = floorf(tu), vFloor = floorf(tv);
    tu -= uFloor;
    tv -= vFloor;
    if ((picture.flags & PICTURE_MIRROR_U) && (int(uFloor) & 1)) tu = 1.0f - tu;
    if ((picture.flags & PICTURE_MIRROR_V) && (int(vFloor) & 1)) tv = 1.0f - tv;
    return sampleImage(texture, tu, 1.0f - tv);
}

ML_INLINE Hit* hitPayload() {
    return reinterpret_cast<Hit*>((static_cast<unsigned long long>(optixGetPayload_0()) << 32) | optixGetPayload_1());
}

// seen: the kind of ray this is, which finds only what is visible to its kind.
// With surfaces, the edges of fog are passed through: only what is there to see is found (HIT_SURFACES_ONLY).
const int HIT_SURFACES_ONLY = -2;
// hard: rounded edges' cut-away corners kept (OPTIX_RAY_FLAG_ENFORCE_ANYHIT marks the ray for __anyhit__presence), for
// the rounding mesh's own surface under a fillet a ray from a cut-away corner enters.
ML_INLINE void traceRadiance(float3 origin, float3 direction, Hit& hit, float distance = 1e16f, unsigned seen = SEEN_ALL,
                             bool surfaces = false, bool hard = false) {
    const unsigned long long address = reinterpret_cast<unsigned long long>(&hit);
    unsigned p0 = unsigned(address >> 32), p1 = unsigned(address);
    hit.valid = surfaces ? HIT_SURFACES_ONLY : 0;
    const unsigned flags = hard ? OPTIX_RAY_FLAG_ENFORCE_ANYHIT
                                : (params.presence || params.booleanRoles) ? OPTIX_RAY_FLAG_NONE : OPTIX_RAY_FLAG_DISABLE_ANYHIT;
    optixTrace(params.traversable, origin, direction, 0.0f, distance, 0.0f, OptixVisibilityMask(seen), flags, 0, 1, 0, p0, p1);
    if (hit.valid == HIT_SURFACES_ONLY) hit.valid = 0;
}

// The second payload word gives the any-hit test of a partly absent surface its own random stream.
// It returns what is left of the light: nothing behind a surface, and behind fog what the fog lets through. The any-hit
// test adds up, in the other six payload words, the fog crossed: the distance to each edge it leaves less the distance
// to each it enters, times how much that fog stops, and how much the fogs entered and not left stop.
// How thick a fog is at a point: 1 all through an even one, the grid's value in one that has a grid.
ML_INLINE float fogDensity(const DeviceVolume& fog, float3 p) {
    if (!fog.grid) return 1.0f;
    return tex3D<float>(fog.grid, dot(vec(fog.rows), p) + fog.rows[3], dot(vec(fog.rows + 4), p) + fog.rows[7], dot(vec(fog.rows + 8), p) + fog.rows[11]);
}

// What the fogs that have grids let through along a ray. Each fills the unit cube its rows take the scene into, so
// where the ray is inside one is worked out from the cube, and any number of them may lie along the ray or overlap.
ML_INLINE float3 gridShadow(float3 origin, float3 direction, float distance, Seed& seed, float thin) {
    float3 through = vec(1.0f);
    const DeviceVolume* fogs = reinterpret_cast<const DeviceVolume*>(params.volumes);
    for (unsigned i = 0; i < params.volumeCount; ++i) {
        const DeviceVolume& fog = fogs[i];
        if (!fog.grid || (fog.switches & FOG_NO_SHADOW)) continue;
        float from = 0.0f, to = fminf(distance, 1e12f);
        for (int axis = 0; axis < 3 && to > from; ++axis) {
            const float* row = fog.rows + axis * 4;
            const float o = dot(vec(row), origin) + row[3], d = dot(vec(row), direction);
            if (fabsf(d) < 1e-12f) {
                if (o < 0.0f || o > 1.0f) to = -1.0f;
                continue;
            }
            const float a = -o / d, b = (1.0f - o) / d;
            from = fmaxf(from, fminf(a, b));
            to = fminf(to, fmaxf(a, b));
        }
        if (!(to > from)) continue;
        // Twenty-four steps along the stretch, each begun at a different place from ray to ray.
        const int steps = 24;
        const float step = (to - from) / steps;
        float thick = 0.0f, at = from + step * rnd(seed);
        for (int k = 0; k < steps; ++k, at += step) thick += fogDensity(fog, origin + direction * at);
        thick *= step * thin;
        through *= make_float3(expf(-thick * fog.extinction[0]), expf(-thick * fog.extinction[1]), expf(-thick * fog.extinction[2]));
    }
    return through;
}

// Whether a light reaches what is in a light set (LaunchParams::lightSets): bit 0 is the lighting environment, then
// each distant light, then each other light. Set 0 is every light.
ML_INLINE bool reaches(unsigned set, unsigned bit) {
    if (!set || !params.lightSets) return true;
    const unsigned* words = reinterpret_cast<const unsigned*>(params.lightSets) + size_t(set) * params.lightSetWords;
    return (words[bit >> 5] >> (bit & 31)) & 1u;
}

// thin scales what fog stops: MoonRay lets light that has already scattered in fog through more of it (its volume
// attenuation factor), which stands for the light that would have found its way round.
// from: where the ray starts looking, from origin (a light's min_shadow_distance, scene form 'i'); nothing nearer blocks it.
ML_INLINE float3 shadow(float3 origin, float3 direction, Seed& seed, float distance = 1e16f, float thin = 1.0f, float from = 0.0f) {
    if (from >= distance) return vec(1.0f);
    if (from > 0.0f) {
        origin = origin + direction * from;
        distance -= from;
    }
    // A fog with a grid is not the same all through, so the any-hit test only notes where the ray goes into it and
    // comes out, and which fog it is; what it stops is added up along that stretch below.
    unsigned unoccluded = 0, stream = seed.lcg, d0 = 0, d1 = 0, d2 = 0, e0 = 0, e1 = 0, e2 = 0;
    unsigned entered = __float_as_uint(0.0f), left = __float_as_uint(1e30f), gridded = 0;
    rnd(seed.lcg);
    optixTrace(params.traversable, origin, direction, 0.0f, distance, 0.0f, OptixVisibilityMask(SEEN_SHADOW),
               ((params.presence || params.booleanRoles) ? OPTIX_RAY_FLAG_NONE : OPTIX_RAY_FLAG_DISABLE_ANYHIT)
               | OPTIX_RAY_FLAG_DISABLE_CLOSESTHIT | OPTIX_RAY_FLAG_TERMINATE_ON_FIRST_HIT,
               0, 1, 1, unoccluded, stream, d0, d1, d2, e0, e1, e2, entered, left, gridded);
    if (!unoccluded) return vec(0.0f);
    // Asked of every ray where there is any fog at all: one that starts and ends inside a grid crosses no edge of it.
    const float3 through = params.volumeCount ? gridShadow(origin, direction, distance, seed, thin) : vec(1.0f);
    if (!(d0 | d1 | d2 | e0 | e1 | e2)) return through;
    // A fog entered and never left is one the light itself is in: it is crossed from its edge to the ray's end.
    const float3 inside = make_float3(fmaxf(0.0f, __uint_as_float(e0)), fmaxf(0.0f, __uint_as_float(e1)), fmaxf(0.0f, __uint_as_float(e2)));
    const float3 depth = (make_float3(__uint_as_float(d0), __uint_as_float(d1), __uint_as_float(d2)) + inside * fminf(distance, 1e12f)) * thin;
    return through * make_float3(expf(-fmaxf(0.0f, depth.x)), expf(-fmaxf(0.0f, depth.y)), expf(-fmaxf(0.0f, depth.z)));
}

// Moves a ray origin off the surface, towards the side the ray leaves from.
ML_INLINE float3 offsetOrigin(float3 p, float3 ng, float3 direction) {
    // A few float steps off the surface, by how far from the origin it is: at 1e-4 a ray leaving a water drop through its
    // underside, which lies on a can's label within hundredths of a millimetre, started past the label, inside the can.
    const float scale = 1e-6f * (1.0f + fmaxf(fabsf(p.x), fmaxf(fabsf(p.y), fabsf(p.z))));
    return p + ng * (dot(ng, direction) > 0.0f ? scale : -scale);
}

// A toon's shadow ray toward a light near the terminator starts from the smooth surface, not the flat face, whose
// neighbours would otherwise shadow it: fully when the light is at or behind the face, none once it is 0.1 (in cosine)
// above it. As MoonRay patched for it (tools/port_toon_terminator.py).
ML_INLINE float3 shadowStart(float3 p, float3 lift, float3 ng, float3 ns, float3 direction) {
    if (dot(lift, lift) == 0.0f || dot(ns, direction) <= 0.0f || dot(lift, ns) < 0.0f) return p;
    if (dot(ns, ng) < 0.0f) ng = ng * -1.0f;
    return p + lift * clamp(1.0f - dot(ng, direction) / 0.1f, 0.0f, 1.0f);
}

// ---- Environment light -------------------------------------------------------------------------

ML_INLINE float3 envDirection(float u, float v) {
    const float phi = (u - 0.5f) * 2.0f * ML_PI, theta = v * ML_PI;
    const float sinTheta = sinf(theta);
    return make_float3(sinTheta * sinf(phi), cosf(theta), -sinTheta * cosf(phi));
}

ML_INLINE void envCoordinates(float3 direction, float& u, float& v) {
    u = atan2f(direction.x, -direction.z) / (2.0f * ML_PI) + 0.5f;
    v = acosf(clamp(direction.y, -1.0f, 1.0f)) / ML_PI;
}

ML_INLINE float3 envTexel(const float4* pixels, int x, int y) {
    const int w = int(params.envWidth), h = int(params.envHeight);
    x = ((x % w) + w) % w;
    y = y < 0 ? 0 : (y >= h ? h - 1 : y);
    const float4 c = pixels[y * w + x];
    return make_float3(c.x, c.y, c.z);
}

// Between world space and the space a map is indexed in.
ML_INLINE float3 envLocal(const float* rows, float3 d) {
    return make_float3(dot(d, vec(rows)), dot(d, vec(rows + 3)), dot(d, vec(rows + 6)));
}
ML_INLINE float3 envWorld(const float* rows, float3 d) {
    return vec(rows) * d.x + vec(rows + 3) * d.y + vec(rows + 6) * d.z;
}

ML_INLINE float3 envLookup(const float4* pixels, const float* rotation, float3 direction) {
    float u, v;
    envCoordinates(envLocal(rotation, direction), u, v);
    const float x = u * params.envWidth - 0.5f, y = v * params.envHeight - 0.5f;
    const float fx = floorf(x), fy = floorf(y);
    const int ix = int(fx), iy = int(fy);
    return lerp(lerp(envTexel(pixels, ix, iy), envTexel(pixels, ix + 1, iy), x - fx),
                lerp(envTexel(pixels, ix, iy + 1), envTexel(pixels, ix + 1, iy + 1), x - fx), y - fy);
}

// A lighting map and how it is sampled: what diffuse light sees (envPixels), or, with params.envSplit, what reflections see.
struct EnvMap {
    const float4* pixels;
    const float* rotation;
    const float* marginal;
    const float* conditional;
};
ML_INLINE EnvMap diffuseEnv() {
    return {reinterpret_cast<const float4*>(params.envPixels), params.envRotation, reinterpret_cast<const float*>(params.envMarginal),
            reinterpret_cast<const float*>(params.envConditional)};
}
ML_INLINE EnvMap reflectedEnv() {
    return {reinterpret_cast<const float4*>(params.envReflected), params.envReflectedRotation,
            reinterpret_cast<const float*>(params.envReflectedMarginal), reinterpret_cast<const float*>(params.envReflectedConditional)};
}

ML_INLINE float3 envRadiance(float3 direction, const EnvMap& map) {
    return envLookup(map.pixels, map.rotation, direction);
}
ML_INLINE float3 envRadiance(float3 direction) {
    return envRadiance(direction, diffuseEnv());
}

// Density per unit (u, v) of the texel at (column, row), converted to solid angle.
ML_INLINE float envTexelPdf(const EnvMap& map, unsigned column, unsigned row, float sinTheta) {
    const float* conditional = map.conditional + row * (params.envWidth + 1);
    const float density = (map.marginal[row + 1] - map.marginal[row]) * (conditional[column + 1] - conditional[column])
                        * float(params.envWidth) * float(params.envHeight);
    return sinTheta > 1e-6f ? density / (2.0f * ML_PI * ML_PI * sinTheta) : 0.0f;
}

ML_INLINE float envPdf(float3 direction, const EnvMap& map) {
    float u, v;
    direction = envLocal(map.rotation, direction);
    envCoordinates(direction, u, v);
    const unsigned column = min(unsigned(u * params.envWidth), params.envWidth - 1);
    const unsigned row = min(unsigned(v * params.envHeight), params.envHeight - 1);
    return envTexelPdf(map, column, row, sqrtf(fmaxf(0.0f, 1.0f - direction.y * direction.y)));
}
ML_INLINE float envPdf(float3 direction) {
    return envPdf(direction, diffuseEnv());
}

// Largest i in [0, count) with cdf[i] <= value.
ML_INLINE unsigned findInterval(const float* cdf, unsigned count, float value) {
    unsigned low = 0, high = count;
    while (low + 1 < high) {
        const unsigned middle = (low + high) / 2;
        if (cdf[middle] <= value) low = middle; else high = middle;
    }
    return low;
}

ML_INLINE float3 sampleEnv(float u1, float u2, float& pdf, const EnvMap& map) {
    const float* marginal = map.marginal;
    const unsigned row = findInterval(marginal, params.envHeight, u1);
    const float* conditional = map.conditional + row * (params.envWidth + 1);
    const unsigned column = findInterval(conditional, params.envWidth, u2);
    const float rowSpan = marginal[row + 1] - marginal[row], columnSpan = conditional[column + 1] - conditional[column];
    if (rowSpan <= 0.0f || columnSpan <= 0.0f) { pdf = 0.0f; return make_float3(0.0f, 1.0f, 0.0f); }
    const float u = (column + (u2 - conditional[column]) / columnSpan) / params.envWidth;
    const float v = (row + (u1 - marginal[row]) / rowSpan) / params.envHeight;
    pdf = envTexelPdf(map, column, row, sinf(v * ML_PI));
    return envWorld(map.rotation, envDirection(u, v));
}
ML_INLINE float3 sampleEnv(float u1, float u2, float& pdf) {
    return sampleEnv(u1, u2, pdf, diffuseEnv());
}

// ---- Where a light's picture is bright -----------------------------------------------------------
// A point of the unit square drawn in proportion to the picture's brightness there, and how likely that point was.
ML_INLINE float2 sampleGrid(DevicePtr distribution, float u1, float u2, float& density) {
    const float* grid = reinterpret_cast<const float*>(distribution);
    const unsigned width = unsigned(grid[0]), height = unsigned(grid[1]);
    const float* rows = grid + 2;
    const unsigned row = findInterval(rows, height, u1);
    const float* columns = rows + height + 1 + row * (width + 1);
    const unsigned column = findInterval(columns, width, u2);
    const float rowSpan = rows[row + 1] - rows[row], columnSpan = columns[column + 1] - columns[column];
    density = rowSpan * columnSpan * float(width) * float(height);
    if (!(density > 0.0f)) return make_float2(0.5f, 0.5f);
    return make_float2((column + (u2 - columns[column]) / columnSpan) / width, (row + (u1 - rows[row]) / rowSpan) / height);
}
ML_INLINE float gridDensity(DevicePtr distribution, float x, float y) {
    const float* grid = reinterpret_cast<const float*>(distribution);
    const unsigned width = unsigned(grid[0]), height = unsigned(grid[1]);
    if (x < 0.0f || x > 1.0f || y < 0.0f || y > 1.0f) return 0.0f;
    const unsigned column = min(unsigned(x * width), width - 1), row = min(unsigned(y * height), height - 1);
    const float* rows = grid + 2;
    const float* columns = rows + height + 1 + row * (width + 1);
    return (rows[row + 1] - rows[row]) * (columns[column + 1] - columns[column]) * float(width) * float(height);
}

// ---- Distant lights ----------------------------------------------------------------------------

// Where in its picture a distant light is seen along a direction, by MoonRay's equal-area mapping.
ML_INLINE float2 distantCoordinates(const DeviceDistantLight& light, float3 direction) {
    // In the light's frame, which MoonRay turns half way about x: the light stands along -z there.
    const float x = dot(direction, vec(light.u)), y = -dot(direction, vec(light.v)), z = -dot(direction, vec(light.direction));
    const float scale = -light.uvScale / sqrtf(fmaxf(1.0f - z, 1e-20f));
    // Across the picture as MoonRay reads it (it was mirrored left to right before 0.5.5.1).
    return make_float2(clamp(x * scale + 0.5f, 0.0f, 1.0f), 1.0f - clamp(y * scale + 0.5f, 0.0f, 1.0f));
}
// How likely sampleDistant is to choose a direction inside the disc.
ML_INLINE float distantPdf(const DeviceDistantLight& light, float3 direction) {
    if (!light.distribution) return 1.0f / (2.0f * ML_PI * light.versine);
    const float2 at = distantCoordinates(light, direction);
    // The picture's square covers the disc and its corners; a unit of it is 8 versines of solid angle.
    return gridDensity(light.distribution, at.x, at.y) * 0.125f / light.versine;
}

// A picture across the disc of a distant light, by MoonRay's equal-area mapping of the directions inside it: what it
// multiplies the light by along a direction (1 without a picture).
ML_INLINE float3 distantPicture(const DeviceDistantLight& light, float3 direction) {
    if (!light.texture) return vec(1.0f);
    const float2 at = distantCoordinates(light, direction);
    const float4 texel = lightPicture(light.texture, light.picture, at.x, at.y);
    return make_float3(texel.x, texel.y, texel.z);
}
ML_INLINE float3 distantRadiance(const DeviceDistantLight& light, float3 direction) {
    return vec(light.radiance) * distantPicture(light, direction);
}

// Uniform over the cap. The versine form stays accurate for the small angles a sun uses.
ML_INLINE float3 sampleDistant(const DeviceDistantLight& light, float u1, float u2) {
    if (light.distribution) {
        // Where the picture is bright, turned back into a direction as MoonRay's own inverse mapping does.
        float density;
        const float2 at = sampleGrid(light.distribution, u1, u2, density);
        // distantCoordinates turned back: across as it reads the picture, down as before.
        const float s = at.x - 0.5f, t = 0.5f - at.y, spread = 4.0f * light.versine;
        const float z = -1.0f + spread * (s * s + t * t), scale = -sqrtf(fmaxf(0.0f, spread * (1.0f - z)));
        return normalize(vec(light.u) * (s * scale) - vec(light.v) * (t * scale) - vec(light.direction) * z);
    }
    const float versine = u1 * light.versine, phi = 2.0f * ML_PI * u2;
    const float sinTheta = sqrtf(versine * (2.0f - versine));
    return Frame(vec(light.direction)).toWorld(make_float3(sinTheta * cosf(phi), sinTheta * sinf(phi), 1.0f - versine));
}

// ---- Sphere, rectangle, disc, spot, cylinder, portal and mesh lights ---------------------------
// They light the scene and appear in reflections, but neither block rays nor show to the camera.
// A portal is a rectangle that shows the lighting environment; a mesh light is the surface of
// an object in the scene, so rays find it by hitting that object.

// MoonRay measures a spot's falloff where the line from the lens point through the shaded
// point meets the focal plane, its disc there taller than wide by the light's aspect ratio, by the curve it is set to
// (angle_falloff_type, scene form 'i': none, linear, ease in, ease out, ease in and out, MoonRay's FalloffCurve).
ML_INLINE float spotFalloff(const DeviceLight& light, float3 p, float3 onLens) {
    const float3 n = vec(light.normal), toPoint = p - onLens;
    const float depth = dot(toPoint, n);
    if (depth <= 0.0f) return 0.0f;
    // Only the offset from the axis matters; forming it directly avoids cancelling huge distances.
    const float3 offset = (onLens - vec(light.position)) + (toPoint - n * depth) * (light.focalDistance / depth);
    const float across = dot(offset, vec(light.u)), up = dot(offset, vec(light.v)) / light.rcpAspect;
    const float t = clamp((1.0f - sqrtf(across * across + up * up) * light.rcpFocalRadius) * light.falloffGradient, 0.0f, 1.0f);
    switch ((light.pad >> LIGHT_FALLOFF_SHIFT) & 7u) {
    case 0u: return t > 0.0f ? 1.0f : 0.0f;
    case 1u: return t;
    case 2u: return t * t;
    case 3u: return t * (2.0f - t);
    default: return t * t * (3.0f - 2.0f * t);
    }
}

// Solid angle of a sphere seen from outside, as 1 - cos of its angular radius.
ML_INLINE float sphereVersine(float radiusSquared, float distanceSquared) {
    const float sinSquared = radiusSquared / distanceSquared;
    return sinSquared / (1.0f + sqrtf(fmaxf(0.0f, 1.0f - sinSquared)));
}

// MoonRay's RectLight Spread: how much of a rectangle's light leaves it toward a point, a tent across a pyramid
// tan(Spread x 90 degrees) wide about its normal, nothing outside it (RectLight.cc). light.focalDistance holds the
// tangent for a rect light; 0 for one that shines every way.
ML_INLINE float rectSpread(const DeviceLight& light, float3 toPoint) {
    if (light.type != LIGHT_RECT || !(light.focalDistance > 0.0f)) return 1.0f;
    const float z = dot(toPoint, vec(light.normal)) * light.focalDistance;
    if (z <= 0.0f) return 0.0f;
    const float x = fabsf(dot(toPoint, normalize(vec(light.u)))), y = fabsf(dot(toPoint, normalize(vec(light.v))));
    return fmaxf(1.0f - x / z, 0.0f) * fmaxf(1.0f - y / z, 0.0f);
}

// Picks a direction from p towards the light; false if the light cannot reach p.
ML_INLINE bool sampleLightShape(const DeviceLight& light, float3 p, float u1, float u2,
                                float3& wi, float& distance, float& pdf, float3& radiance) {
    const float3 centre = vec(light.position);
    radiance = vec(light.radiance);
    if (light.type == LIGHT_SPHERE) {
        const float3 toCentre = centre - p;
        const float distanceSquared = dot(toCentre, toCentre), radiusSquared = light.radius * light.radius;
        if (distanceSquared <= radiusSquared) return false;
        const float capVersine = sphereVersine(radiusSquared, distanceSquared);
        const float versine = u1 * capVersine, phi = 2.0f * ML_PI * u2;
        const float sinTheta = sqrtf(versine * (2.0f - versine));
        wi = Frame(toCentre * (1.0f / sqrtf(distanceSquared))).toWorld(
            make_float3(sinTheta * cosf(phi), sinTheta * sinf(phi), 1.0f - versine));
        const float along = dot(toCentre, wi);
        distance = along - sqrtf(fmaxf(0.0f, radiusSquared - (distanceSquared - along * along)));
        pdf = 1.0f / (2.0f * ML_PI * capVersine);
        return true;
    }
    if (light.type == LIGHT_CYLINDER) {
        // Uniform over the side, as MoonRay samples it, or where its picture is bright; the ends do not emit.
        float phi = 2.0f * ML_PI * u1, along = 2.0f * u2 - 1.0f, density = 1.0f;
        if (light.distribution) {
            const float2 at = sampleGrid(light.distribution, u1, u2, density);
            if (!(density > 0.0f)) return false;
            along = 1.0f - 2.0f * at.x;
            phi = -2.0f * ML_PI * (1.0f - at.y);
        }
        const float3 outward = vec(light.u) * cosf(phi) + vec(light.normal) * sinf(phi);
        const float3 onSide = centre + outward * light.radius + vec(light.v) * (along * light.halfHeight);
        wi = onSide - p;
        distance = length(wi);
        if (distance <= 1e-6f) return false;
        wi = wi * (1.0f / distance);
        const float cosine = -dot(wi, outward);
        if (cosine <= 1e-6f) return false;
        pdf = density * distance * distance / (light.area * cosine);
        return true;
    }
    if (light.type == LIGHT_MESH) {
        // A triangle in proportion to its area, then a point on it.
        const float* triangles = reinterpret_cast<const float*>(light.triangles);
        unsigned low = 0, high = light.triangleCount - 1;
        while (low < high) {
            const unsigned middle = (low + high) / 2;
            if (u1 < triangles[middle * 10 + 9]) high = middle; else low = middle + 1;
        }
        const float* triangle = triangles + low * 10;
        const float before = low ? triangle[-1] : 0.0f, span = triangle[9] - before;
        float a = span > 0.0f ? clamp((u1 - before) / span, 0.0f, 1.0f) : 0.5f, b = u2;
        if (a + b > 1.0f) { a = 1.0f - a; b = 1.0f - b; }
        const float3 e1 = vec(triangle + 3), e2 = vec(triangle + 6);
        const float3 n = cross(e1, e2);
        wi = vec(triangle) + e1 * a + e2 * b - p;
        distance = length(wi);
        const float normalLength = length(n);
        if (distance <= 1e-6f || normalLength <= 0.0f) return false;
        wi = wi * (1.0f / distance);
        // It shines from its front alone, the side its corners wind about, as MoonRay's MeshLight and Modo's Mesh Light.
        const float cosine = -dot(wi, n) / normalLength;
        if (cosine <= 1e-6f) return false;
        pdf = distance * distance / (light.area * cosine);
        return true;
    }
    float3 onLight;
    // With a picture, a rectangle and a disc are sampled where it is bright: over the picture's square, which for a
    // disc is the square around it.
    float density = 1.0f, spread = light.area;
    if (light.distribution) {
        const float2 at = sampleGrid(light.distribution, u1, u2, density);
        // The picture's top row at the light's top (+v), as lightTint reads it.
        const float a = 1.0f - 2.0f * at.x, b = 1.0f - 2.0f * at.y;
        if (!(density > 0.0f) || (light.type == LIGHT_DISK && a * a + b * b > 1.0f)) return false;
        const float reach = light.type == LIGHT_DISK ? light.radius : 1.0f;
        onLight = centre + (vec(light.u) * a + vec(light.v) * b) * reach;
        if (light.type == LIGHT_DISK) spread = 4.0f * light.radius * light.radius;
    } else if (light.type == LIGHT_RECT || light.type == LIGHT_PORTAL) {
        onLight = centre + vec(light.u) * (2.0f * u1 - 1.0f) + vec(light.v) * (2.0f * u2 - 1.0f);
    } else {
        // A spot's lens is taller than wide by its aspect ratio (rcpAspect 1 for a disc).
        const float r = light.radius * sqrtf(u1), phi = 2.0f * ML_PI * u2;
        onLight = centre + (vec(light.u) * cosf(phi) + vec(light.v) * (sinf(phi) * light.rcpAspect)) * r;
    }
    wi = onLight - p;
    distance = length(wi);
    wi = wi * (1.0f / distance);
    // A two-sided rect or disc shines from its back as from its front (form 'i').
    float cosine = -dot(wi, vec(light.normal));
    if (light.pad & LIGHT_TWO_SIDED) cosine = fabsf(cosine);
    if (cosine <= 1e-6f) return false;
    pdf = density * distance * distance / (spread * cosine);
    if (light.type == LIGHT_SPOT) radiance = radiance * spotFalloff(light, p, onLight);
    if (light.type == LIGHT_RECT) radiance = radiance * rectSpread(light, p - onLight);
    if (light.type == LIGHT_PORTAL) {
        // The environment seen through the opening, which nothing beyond it may block.
        radiance = radiance * envRadiance(wi);
        distance = 1e16f;
    }
    return true;
}

// For a scattered ray: does it reach the light before maxDistance, and with what sampling density?
ML_INLINE bool hitLightShape(const DeviceLight& light, float3 p, float3 direction, float maxDistance,
                             float& pdf, float3& radiance, float& reached) {
    const float3 centre = vec(light.position);
    radiance = vec(light.radiance);
    if (light.type == LIGHT_SPHERE) {
        const float3 toCentre = centre - p;
        const float distanceSquared = dot(toCentre, toCentre), radiusSquared = light.radius * light.radius;
        const float along = dot(toCentre, direction);
        if (distanceSquared <= radiusSquared || along <= 0.0f) return false;
        const float discriminant = radiusSquared - (distanceSquared - along * along);
        if (discriminant < 0.0f || along - sqrtf(discriminant) >= maxDistance) return false;
        reached = along - sqrtf(discriminant);
        pdf = 1.0f / (2.0f * ML_PI * sphereVersine(radiusSquared, distanceSquared));
        return true;
    }
    if (light.type == LIGHT_MESH) return false;     // found by hitting its object instead
    if (light.type == LIGHT_CYLINDER) {
        // MoonRay's test for a cylinder lit on the outside only.
        const float3 axis = vec(light.v), toCentre = centre - p;
        const float a = dot(toCentre, axis), b = dot(direction, axis);
        if (a * (b < 0.0f ? -1.0f : 1.0f) <= -light.halfHeight) return false;
        const float along = dot(toCentre, direction) - a * b;
        const float outside = dot(toCentre, toCentre) - a * a - light.radius * light.radius;
        if (outside <= 0.0f || along <= 0.0f) return false;
        const float quadratic = 1.0f - b * b, discriminant = along * along - quadratic * outside;
        if (quadratic <= 0.0f || discriminant <= 0.0f) return false;
        const float distance = (along - sqrtf(discriminant)) / quadratic;
        if (distance < 0.0f || distance >= maxDistance) return false;
        const float y = distance * b - a;
        if (fabsf(y) > light.halfHeight) return false;
        const float3 outward = (direction * distance - toCentre - axis * y) * (1.0f / light.radius);
        const float cosine = -dot(direction, outward);
        if (cosine <= 1e-6f) return false;
        reached = distance;
        pdf = distance * distance / (light.area * cosine);
        if (light.distribution) {
            float around = atan2f(-dot(outward, vec(light.normal)), dot(outward, vec(light.u)));
            if (around < 0.0f) around += 2.0f * ML_PI;
            pdf *= gridDensity(light.distribution, 0.5f - 0.5f * y / light.halfHeight, 1.0f - around / (2.0f * ML_PI));
        }
        return true;
    }
    const float3 n = vec(light.normal);
    float cosine = -dot(direction, n), height = dot(p - centre, n);
    if ((light.pad & LIGHT_TWO_SIDED) && height < 0.0f) {
        // From behind a two-sided rect or disc (form 'i'): met as its front is.
        cosine = -cosine;
        height = -height;
    }
    if (cosine <= 1e-6f || height <= 0.0f) return false;
    const float distance = height / cosine;
    // A portal only passes rays that go on to reach the environment.
    if (light.type == LIGHT_PORTAL ? maxDistance < 1e29f : distance >= maxDistance) return false;
    const float3 onLight = p + direction * distance, offset = onLight - centre;
    if (light.type == LIGHT_RECT || light.type == LIGHT_PORTAL) {
        const float3 u = vec(light.u), v = vec(light.v);
        if (fabsf(dot(offset, u)) > dot(u, u) || fabsf(dot(offset, v)) > dot(v, v)) return false;
    } else {
        // A disc, or a spot's lens, taller than wide by its aspect ratio.
        const float across = dot(offset, vec(light.u)), up = dot(offset, vec(light.v)) / light.rcpAspect;
        if (across * across + up * up > light.radius * light.radius) return false;
    }
    reached = distance;
    pdf = distance * distance / (light.area * cosine);
    if (light.distribution) {
        // As sampleLightShape chooses it: where the picture is bright, over the picture's square.
        const float3 u = vec(light.u), v = vec(light.v);
        const float across = light.type == LIGHT_DISK ? light.radius : dot(u, u), up = light.type == LIGHT_DISK ? light.radius : dot(v, v);
        const float spread = light.type == LIGHT_DISK ? 4.0f * light.radius * light.radius : light.area;
        pdf = gridDensity(light.distribution, 0.5f - 0.5f * dot(offset, u) / across, 0.5f - 0.5f * dot(offset, v) / up)
            * distance * distance / (spread * cosine);
    }
    if (light.type == LIGHT_SPOT) radiance = radiance * spotFalloff(light, p, onLight);
    if (light.type == LIGHT_RECT) radiance = radiance * rectSpread(light, p - onLight);
    if (light.type == LIGHT_PORTAL) radiance = radiance * envRadiance(direction);
    return true;
}

// MoonRay's bell for a blur: the camera's own quadratic B-spline, as a number from -1.5 to 1.5 for one from 0 to 1.
ML_INLINE float bellWarp(float r) {
    if (r < 1.0f / 6.0f) return powf(6.0f * r, 1.0f / 3.0f) - 1.5f;
    if (r >= 5.0f / 6.0f) return 1.5f - powf(6.0f * (1.0f - r), 1.0f / 3.0f);
    float u = (6.0f * r - 3.0f) / 4.0f;
    for (int j = 0; j < 4; ++j) u = (8.0f * u * u * u - 12.0f * r + 6.0f) / (12.0f * u * u - 9.0f);
    return u;
}

// What one light filter makes of the light reaching p, as a factor: index is its place among the light's filters,
// for what is random about a blur.
ML_INLINE float3 filterFactor(const DeviceFilter& filter, unsigned i, const DeviceLight& light, float3 p, float3 wi, float distance) {
    if (filter.type == FILTER_INTENSITY) return vec(filter.b);
    if (filter.type == FILTER_DECAY) {
        // Fades in from near start to near end, and out from far start to far end.
        float value = 1.0f;
        if (((filter.flags & FILTER_NEAR) && distance < filter.a[0]) || ((filter.flags & FILTER_FAR) && distance > filter.a[3])) value = 0.0f;
        else if ((filter.flags & FILTER_NEAR) && distance < filter.a[1]) value = (distance - filter.a[0]) / (filter.a[1] - filter.a[0]);
        else if ((filter.flags & FILTER_FAR) && distance > filter.a[2]) value = (filter.a[3] - distance) / (filter.a[3] - filter.a[2]);
        return vec(value);
    }
    if (filter.type == FILTER_ROD || filter.type == FILTER_BARN || filter.type == FILTER_COOKIE || filter.type == FILTER_VDB) {
        float3 local = make_float3(dot(vec(filter.rows), p) + filter.rows[3], dot(vec(filter.rows + 4), p) + filter.rows[7],
                                   dot(vec(filter.rows + 8), p) + filter.rows[11]);
        // What is random about a blur: its own for each point, each sample and each filter.
        unsigned blur = tea(__float_as_uint(p.x) ^ (__float_as_uint(p.y) * 0x9e3779b9u) ^ (__float_as_uint(p.z) * 0x85ebca6bu), params.sample * 16u + i);
        if (filter.type == FILTER_ROD) {
            // A box with rounded corners: inside it the light takes the rod's colour, and fades back over its edge.
            const float3 q = make_float3(fabsf(local.x) - filter.a[0], fabsf(local.y) - filter.a[1], fabsf(local.z) - filter.a[2]);
            const float r = length(make_float3(fmaxf(q.x, 0.0f), fmaxf(q.y, 0.0f), fmaxf(q.z, 0.0f))) + fminf(fmaxf(q.x, fmaxf(q.y, q.z)), 0.0f) - filter.a[3];
            float scale = r <= 0.0f ? 0.0f : r < filter.b[0] ? r / filter.b[0] : 1.0f;
            // The rod's own way of fading over its edge, where it has one.
            if (filter.ramp && r > 0.0f && r < filter.b[0]) scale = tex2D<float4>(filter.ramp, (scale * 256.0f + 0.5f) / 257.0f, 0.5f).x;
            if (filter.flags & FILTER_INVERT) scale = 1.0f - scale;
            scale = 1.0f + (scale - 1.0f) * filter.b[1];
            const float3 colour = vec(filter.b + 2);
            return (colour + (vec(1.0f) - colour) * scale);
        }
        if (filter.type == FILTER_VDB) {
            // A grid of densities: where it is full the light passes as it is; where it is empty it takes the tint.
            if (filter.b[3] > 0.0f) {
                // Blurred: looked up a little way off, by the bell or anywhere in a ball.
                float3 off;
                if (filter.flags & FILTER_ROUND) {
                    const float z = 1.0f - 2.0f * rnd(blur), around = 2.0f * ML_PI * rnd(blur), flat = sqrtf(fmaxf(0.0f, 1.0f - z * z));
                    off = make_float3(flat * cosf(around), flat * sinf(around), z) * powf(rnd(blur), 1.0f / 3.0f);
                } else {
                    off = make_float3(bellWarp(rnd(blur)), bellWarp(rnd(blur)), bellWarp(rnd(blur)));
                }
                local = local + make_float3(off.x * filter.b[4], off.y * filter.b[5], off.z * filter.b[6]) * filter.b[3];
            }
            float density = tex3D<float>(filter.texture, local.x, local.y, local.z);
            if (filter.flags & FILTER_INVERT) density = 1.0f - density;
            if (filter.ramp) density = tex2D<float4>(filter.ramp, (clamp((density - filter.a[0]) / (filter.a[1] - filter.a[0]), 0.0f, 1.0f) * 256.0f + 0.5f) / 257.0f, 0.5f).x;
            density = fmaxf(density, 0.0f);
            const float3 colour = vec(filter.b);
            return (colour + (vec(1.0f) - colour) * density);
        }
        if (filter.type == FILTER_COOKIE) {
            // A picture thrown from a projector: local is the point's place across it, up it, and what divides both.
            const float outside = (filter.flags & FILTER_WHITE) ? 1.0f : 0.0f;
            if (!(local.z > 0.0f)) {
                return vec(outside);
            }
            float s = local.x / local.z, t = local.y / local.z;
            if (filter.b[7] > 0.0f || filter.b[8] > 0.0f || filter.b[9] > 0.0f) {
                // Blurred by how far the point is from the projector: one blur near, one at the middle, one far.
                const float far = length(p - vec(filter.b + 1));
                float wide = filter.b[9];
                if (far <= filter.b[4]) wide = filter.b[7];
                else if (far <= filter.b[5]) wide = filter.b[5] > filter.b[4] ? filter.b[7] + (filter.b[8] - filter.b[7]) * (far - filter.b[4]) / (filter.b[5] - filter.b[4]) : filter.b[8];
                else if (far <= filter.b[6]) wide = filter.b[6] > filter.b[5] ? filter.b[8] + (filter.b[9] - filter.b[8]) * (far - filter.b[5]) / (filter.b[6] - filter.b[5]) : filter.b[9];
                if (filter.flags & FILTER_ROUND) {
                    const float out = sqrtf(rnd(blur)), around = 2.0f * ML_PI * rnd(blur);
                    s += out * cosf(around) * wide;
                    t += out * sinf(around) * wide;
                } else {
                    s += bellWarp(rnd(blur)) * wide;
                    t += bellWarp(rnd(blur)) * wide;
                }
            }
            if ((s < 0.0f || s > 1.0f || t < 0.0f || t > 1.0f) && !(filter.flags & FILTER_EDGELESS)) {
                return vec(outside);
            }
            // MoonRay reads a cookie's picture from its top row down, as it does one laid round a sphere.
            const float4 texel = sampleImage(filter.texture, s, t);
            float3 value = vec(1.0f - filter.b[0]) + make_float3(texel.x, texel.y, texel.z) * filter.b[0];
            if (filter.flags & FILTER_INVERT) value = vec(1.0f) - value;
            return value;
        }
        // Barn doors: an opening in front of a projector, seen from the point; the light is what comes through.
        if (!(local.z > 0.0f)) {
            return vec(0.0f);
        }
        float3 at = local;
        if (filter.flags & FILTER_PHYSICAL) {
            // Where the ray to the light crosses the plane the doors stand in.
            const float3 way = make_float3(dot(vec(filter.rows), wi), dot(vec(filter.rows + 4), wi), dot(vec(filter.rows + 8), wi));
            if (fabsf(way.z) > 1e-9f) at = at + way * ((filter.b[5] - at.z) / way.z);
        }
        const float over = (filter.flags & FILTER_ORTHO) ? 1.0f : 1.0f / at.z;
        const float x = at.x * over, y = -at.y * over;
        const float dx = x - clamp(x, filter.a[0], filter.a[2]), dy = y - clamp(y, filter.a[1], filter.a[3]);
        const float sx = dx * filter.b[dx < 0.0f ? 1 : 3], sy = dy * filter.b[dy < 0.0f ? 2 : 4];
        const float r = sqrtf(dx * dx + dy * dy), scaled = sqrtf(sx * sx + sy * sy);
        const float r0 = filter.b[0], r1 = scaled > 0.0f ? r / scaled : 0.0f;
        float scale = 0.0f;
        if (r <= r0) scale = 1.0f;
        else if (r < r1) {
            // The edge falls off as a blurred step does: the bell curve's running total, stretched to reach 0 and 1.
            const float low = 0.5f * (1.0f + erff(-1.0f / sqrtf(0.2f)));
            const float value = 0.5f * (1.0f + erff((1.0f - 2.0f * (r - r0) / (r1 - r0)) / sqrtf(0.2f)));
            scale = value * (1.0f + 2.0f * low) - low;
        }
        if (filter.flags & FILTER_INVERT) scale = 1.0f - scale;
        return (vec(1.0f) + (vec(filter.b + 6) * scale - vec(1.0f)) * filter.b[9]);
    }
    // A colour by distance: from the light or the filter, or along the way either faces.
    float along = distance;
    if (filter.flags & FILTER_PLACED) {
        const float3 local = make_float3(dot(vec(filter.rows), p) + filter.rows[3], dot(vec(filter.rows + 4), p) + filter.rows[7],
                                         dot(vec(filter.rows + 8), p) + filter.rows[11]);
        along = (filter.flags & FILTER_DIRECTIONAL) ? -local.z : length(local);
    } else if (filter.flags & FILTER_DIRECTIONAL) {
        along = dot(p - vec(light.position), vec(light.normal));
    }
    if (filter.flags & FILTER_DIRECTIONAL) along = (filter.flags & FILTER_MIRROR) ? fabsf(along) : fmaxf(along, 0.0f);
    const float t = clamp((along - filter.a[0]) / (filter.a[1] - filter.a[0]), 0.0f, 1.0f);
    const float4 texel = tex2D<float4>(filter.texture, (t * 256.0f + 0.5f) / 257.0f, 0.5f);
    return vec(1.0f - filter.a[3]) + make_float3(texel.x, texel.y, texel.z) * (filter.a[2] * filter.a[3]);
}

// What a light's picture and its filters make of the light travelling from it to p: the point
// on the light is distance along wi.
ML_INLINE float3 lightTint(const DeviceLight& light, float3 p, float3 wi, float distance) {
    float3 tint = vec(1.0f);
    if (light.texture) {
        // Where MoonRay looks its picture up for a point on each kind of light, from that light's own sources.
        const float3 onLight = p + wi * distance, offset = onLight - vec(light.position), u = vec(light.u), v = vec(light.v);
        float s, t;
        if (light.type == LIGHT_SPHERE) {
            // Latitude and longitude about the light's own y axis. MoonRay reads a picture laid round a sphere from
            // its top row down, where one laid flat is read from its bottom row up; hence the turned latitude.
            const float3 n = offset * (1.0f / light.radius);
            const float y = clamp(-dot(n, v), -1.0f, 1.0f);
            s = fabsf(y) >= 1.0f ? 0.0f : atan2f(dot(n, vec(light.normal)), -dot(n, u)) / (2.0f * ML_PI) + 0.5f;
            t = acosf(y) / ML_PI;
        } else if (light.type == LIGHT_CYLINDER) {
            // Along the axis, then around it from the light's own x.
            float around = atan2f(-dot(offset, vec(light.normal)), dot(offset, u));
            if (around < 0.0f) around += 2.0f * ML_PI;
            s = 0.5f + 0.5f * dot(offset, v) / light.halfHeight;
            t = around / (2.0f * ML_PI);
        } else if (light.type == LIGHT_SPOT) {
            // Across the focal plane, where the line from the lens point through p meets it.
            const float3 n = vec(light.normal), toPoint = p - onLight;
            const float depth = fmaxf(dot(toPoint, n), 1e-12f);
            const float3 focal = offset + (toPoint - n * depth) * (light.focalDistance / depth);
            s = 0.5f - 0.5f * dot(focal, u) * light.rcpFocalRadius;
            t = 0.5f + 0.5f * dot(focal, v) * light.rcpFocalRadius;
        } else {
            // A rectangle or a disc: across its width and its height, which for a disc are its diameter; the picture's
            // top row at the light's top (+v), as MoonRay shows it (it was read upside down before 0.5.5.1).
            const float across = light.type == LIGHT_DISK ? light.radius : dot(u, u), up = light.type == LIGHT_DISK ? light.radius : dot(v, v);
            s = 0.5f + 0.5f * dot(offset, u) / across;
            t = 0.5f + 0.5f * dot(offset, v) / up;
        }
        const float4 texel = lightPicture(light.texture, light.picture, 1.0f - s, 1.0f - t);
        tint = make_float3(texel.x, texel.y, texel.z);
    }
    // MoonRay's Combine light filter (FILTER_GROUP): the filters after it, as many as it holds, each worked out and
    // joined by its mode (multiplied, the least, the most, added or the first less the rest), and that applied. One
    // call of filterFactor for a filter alone or in a group, which is inlined: two were twice its code in every place a
    // light is tinted, which OptiX took the longer to compile.
    const DeviceFilter* filters = reinterpret_cast<const DeviceFilter*>(params.lightFilters) + light.filterStart;
    bool grouped = false, first = false;
    unsigned mode = 0, groupEnd = 0;
    float3 joined = vec(0.0f);
    for (unsigned i = 0; i < light.filterCount; ++i) {
        const DeviceFilter& filter = filters[i];
        if (!grouped && filter.type == FILTER_GROUP) {
            mode = filter.flags & 7u;
            groupEnd = i + min(filter.flags >> 8, light.filterCount - i - 1);
            joined = vec(mode == FILTER_JOIN_MULTIPLY ? 1.0f : 0.0f);
            if (groupEnd == i) tint = tint * make_float3(fmaxf(joined.x, 0.0f), fmaxf(joined.y, 0.0f), fmaxf(joined.z, 0.0f));
            else grouped = first = true;
            continue;
        }
        const float3 value = filterFactor(filter, i, light, p, wi, distance);
        if (!grouped) {
            tint = tint * value;
            continue;
        }
        if (first && mode != FILTER_JOIN_MULTIPLY) joined = value;
        else if (mode == FILTER_JOIN_MULTIPLY) joined = joined * value;
        else if (mode == FILTER_JOIN_MIN) joined = make_float3(fminf(joined.x, value.x), fminf(joined.y, value.y), fminf(joined.z, value.z));
        else if (mode == FILTER_JOIN_MAX) joined = make_float3(fmaxf(joined.x, value.x), fmaxf(joined.y, value.y), fmaxf(joined.z, value.z));
        else if (mode == FILTER_JOIN_ADD) joined = joined + value;
        else joined = joined - value;
        first = false;
        if (i == groupEnd) {
            tint = tint * make_float3(fmaxf(joined.x, 0.0f), fmaxf(joined.y, 0.0f), fmaxf(joined.z, 0.0f));
            grouped = false;
        }
    }
    return tint;
}

ML_INLINE bool sampleLight(const DeviceLight& light, float3 p, float u1, float u2,
                           float3& wi, float& distance, float& pdf, float3& radiance) {
    if (!sampleLightShape(light, p, u1, u2, wi, distance, pdf, radiance)) return false;
    if (light.texture || light.filterCount) radiance = radiance * lightTint(light, p, wi, distance);
    return true;
}

ML_INLINE bool hitLight(const DeviceLight& light, float3 p, float3 direction, float maxDistance,
                        float& pdf, float3& radiance) {
    float reached = 0.0f;
    if (!hitLightShape(light, p, direction, maxDistance, pdf, radiance, reached)) return false;
    if (light.texture || light.filterCount) radiance = radiance * lightTint(light, p, direction, reached);
    return true;
}

// With many lights, each bounce samples one of them, chosen in proportion to its power.
ML_INLINE unsigned pickLight(const DeviceLight* lights, unsigned count, float u) {
    unsigned low = 0, high = count - 1;
    while (low < high) {
        const unsigned middle = (low + high) / 2;
        if (u < lights[middle].cumulative) high = middle; else low = middle + 1;
    }
    return low;
}

// ---- Uber-shader -------------------------------------------------------------------------------
// A clearcoat over a GGX specular lobe over Lambert diffuse, with the part of the light that
// enters the surface optionally refracted through it instead. The lobes and how they combine
// follow MoonRay's UsdPreviewSurface and, for material stacks, DwaBaseMaterial.

#if ML_GLITTER_CODE
// A material's glitter record: a slot of the iridescences' table, the high half of its number (DeviceGlitter).
ML_INLINE const DeviceGlitter& glitterOf(unsigned iridescence) {
    return *reinterpret_cast<const DeviceGlitter*>(reinterpret_cast<const DeviceIridescence*>(params.iridescences) + (iridescence >> 16));
}
// MoonRay's glitter lobes at one point (Glitter.ispc createLobes), in the shading frame: up to four flakes, each a GGX
// lobe about its own normal (GlitterGGXCookTorrance); a GGX lobe about the surface's normal of an average colour; and the
// rest of the flakes found as one stochastic flakes lobe (StochasticFlakes), its flakes' numbers in ids. Each is weighted
// as MoonRay weighs it; what they leave of the light (keep) goes on to the lobes beneath them. Samples are shared out by
// each lobe's energy (cumulative in pick: the flakes, the average, the stochastic flakes).
struct GlitterLobes {
    unsigned flakes;
    float3 flakeNormal[4], flakeColor[4];
    float flakeAlpha[4], flakeWeight[4];
    float3 averageColor;
    float averageAlpha, averageWeight;
    unsigned micro, macroCount;     // the stochastic flakes' count, and how many found flakes came before them
    float microWeight, cosGamma, randomness, totalO;
    float3 baseColors[4], variation;
    const float* tables;
    float turn[2];                  // the flakes' frame (the normal's own) to the shading frame: cos and sin about the normal
    float pick[6];
    float energy, keep, roughness;
    bool physical;
    unsigned short ids[GLITTER_MAX_FLAKES];
};
#endif

struct Surface {
    float3 albedo;
    float3 transmissionColor;
    float metallic;
    float ior;
    float specular;         // weight of the dielectric's reflection; the coat's is its own
    float alpha;
    float underBlend;       // how far the diffuse attenuation moves to its normal-incidence value
    float transmission;
    float transmissionAlpha;
    float transmissionIor;
    float coat;
    float coatAlpha;
    bool coatDims;          // the coat takes its reflection out of what is beneath it
    bool coatBends;         // and what is beneath it is seen through it, bent (coatBends())
    bool thin;
    bool beckmann;          // the specular lobe's distribution; the coat is always GGX
    bool conductor;         // a metal's reflection follows DwaBaseMaterial's curve
    float3 edge;            // and turns to this colour at its edge (metallic_edge_color, form 'i')
    bool matte;             // light coming out from beneath the surface: diffuse only
    float roughness;
    float alphaX, alphaY;   // the Beckmann lobe's width along and across the surface tangent
    float diffuseScale;     // 0 while the diffuse light is being gathered beneath the surface instead
    float3 back, frontKeep; // diffuse light passed through to the other side, and what that leaves on this one
    bool passes;            // some does
    // MoonRay's fuzz: how much, its colour, its roughness, the normalization of its lobe and what it takes from beneath.
    float fuzz, fuzzRoughness, fuzzNormalization, fuzzDims;
    float3 fuzzColor;
    float3 diffuseNormal;   // the normal diffuse light falls on, in the shading frame
    float3 coatNormal;      // the normal the clear coat reflects about, in the shading frame
    // MoonRay's toon material: its ramps, and which of the diffuse light and the highlight they band.
    const DeviceToon* toon;
    bool toonDiffuse, toonSpecular;
    float3 toonAlong;       // the way a strand runs (a surface's u direction), in the shading frame: a hair toon's highlight
    bool smoothToon;        // a toon lit by its smooth normals, not its faces' (params.toonTerminator)
    float3 strandCentre;    // a ribbon strand's middle and radius (Hit), where its shadow rays start; radius 0 elsewhere
    float strandRadius;
    // A hit turned by a rounded edge (rnde::bend; rounded): its turned geometric normal on the ray's side (roundN), which
    // sides the rays leaving it and the lights it sees as the hard face's normal does elsewhere, and where the rays
    // leaving on that side start: out along it, clear of the hard corner (roundFrom; leaveFrom, shadowFrom).
    float3 roundFrom, roundN;
    bool rounded;
    // A rounded edge in its highlights only (rnde::GridHighlightsOnly): the diffuse is lit, and its samples drawn, about
    // its own normal (diffuseNormal) over the whole of the face's side, as XPU2's and MoonRay's diffuse lobe has its own
    // frame. About the turned frame's z, a light past the turn (a low sun beyond the edge) was left out: a dark line along
    // the edge, wider at a corner. See ownDiffuse().
    bool ownDiffuse;
    // MoonRay's iridescence over the specular or the coat's reflection (iridescenceTint), or none.
    const DeviceIridescence* iridescence;
    // specularThrough: the direction evaluated is a sample of the highlight under a bending coat that the coat turned
    // back on its way out, passed through; specularUnder is that sample as it was drawn beneath the coat.
    bool specularThrough;
    float3 specularUnder;
#if ML_GLITTER_CODE
    // MoonRay's glitter under the coat and over the rest (GlitterLobes), or none. glitterThrough: the direction evaluated is
    // a glitter sample the coat turned back on its way out, passed through, glitterUnder as it was drawn beneath the coat.
    const GlitterLobes* glitter;
    bool glitterThrough;
    float3 glitterUnder;
#endif
};

// Overlapping dielectrics: MoonRay's material priority (PathIntegratorUtil updateMaterialPriorities, as XPU2's
// dielectric_core.h has it). A path carries the priority media it is inside: up to four materials, each with how many
// times it has entered it. A hit of lower priority (a larger number) than the medium it is in, or one of a material it
// is already inside, is false: no surface, the ray going straight on. Inside a priority medium a surface bends light
// by its index relative to that medium's.
struct MediaEntry {
    unsigned id, count;
    int priority;
    float ior;
};
struct MediaList {
    MediaEntry e[4];
};
struct MediaStep {
    MediaList next;
    float mediumIor;
    bool falseHit;
};
ML_INLINE int mediaHighest(const MediaList& l) {
    int found = -1;
    for (int i = 0; i < 4; ++i)
        if (l.e[i].count && (found < 0 || l.e[i].priority < l.e[found].priority)) found = i;
    return found;
}
ML_INLINE unsigned mediaCount(const MediaList& l, unsigned id) {
    for (int i = 0; i < 4; ++i)
        if (l.e[i].count && l.e[i].id == id) return l.e[i].count;
    return 0u;
}
ML_INLINE MediaStep mediaStep(const MediaList& now, unsigned id, int priority, float ior, bool entering) {
    MediaStep s;
    s.next = now;
    s.falseHit = false;
    const int top = mediaHighest(now);
    s.mediumIor = top >= 0 ? now.e[top].ior : 1.0f;
    if (priority <= 0) return s;
    unsigned count;
    if (entering) {
        count = mediaCount(s.next, id);
        bool added = false;
        for (int i = 0; i < 4 && !added; ++i)
            if (s.next.e[i].count && s.next.e[i].id == id) ++s.next.e[i].count, added = true;
        for (int i = 0; i < 4 && !added; ++i)
            if (!s.next.e[i].count) s.next.e[i] = MediaEntry{id, 1u, priority, ior}, added = true;
    } else {
        for (int i = 0; i < 4; ++i)
            if (s.next.e[i].count && s.next.e[i].id == id) {
                --s.next.e[i].count;
                break;
            }
        count = mediaCount(s.next, id);
        const int after = mediaHighest(s.next);
        s.mediumIor = after >= 0 ? s.next.e[after].ior : 1.0f;
    }
    if (top >= 0 && (priority > now.e[top].priority || count > 0u)) s.falseHit = true;
    return s;
}

ML_INLINE Surface surfaceFrom(const Hit& hit) {
    Surface s;
    s.albedo = hit.albedo;
    s.transmissionColor = hit.transmissionColor;
    s.metallic = hit.metallic;
    s.ior = fmaxf(hit.ior, 1.0001f);
    s.specular = hit.specular;
    s.alpha = fmaxf(hit.roughness * hit.roughness, 0.002f);
    const float smooth = 1.0f - hit.underRoughness * hit.underRoughness;
    s.underBlend = clamp(1.0f - smooth * smooth * smooth, 0.0f, 1.0f);
    s.transmission = hit.transmission;
    s.transmissionAlpha = fmaxf(hit.transmissionRoughness * hit.transmissionRoughness, 0.0f);
    s.transmissionIor = fmaxf(hit.transmissionIor, 1.0001f);
    s.coat = hit.coat;
    s.coatAlpha = fmaxf(hit.coatRoughness * hit.coatRoughness, 0.002f);
    s.coatNormal = make_float3(0.0f, 0.0f, 1.0f);
    s.coatDims = (hit.flags & MATERIAL_COAT_DIMS) != 0;
    s.coatBends = s.coatDims && !(hit.flags & MATERIAL_COAT_STRAIGHT);
    s.specularThrough = false;
    s.thin = (hit.flags & MATERIAL_THIN) != 0;
    s.beckmann = (hit.flags & MATERIAL_BECKMANN) != 0;
    s.conductor = (hit.flags & MATERIAL_CONDUCTOR) != 0;
    s.edge = hit.edge;
    s.matte = (hit.flags & MATERIAL_MATTE) != 0;
    s.roughness = sqrtf(s.alpha);
    s.alphaX = s.alphaY = s.alpha;
    if (hit.anisotropy != 0.0f) {
        // DwaBaseMaterial narrows the lobe along the tangent for a positive value, across it for
        // a negative one.
        const float along = hit.anisotropy > 0.0f ? hit.roughness * (1.0f - hit.anisotropy) : hit.roughness;
        const float across = hit.anisotropy < 0.0f ? hit.roughness * (1.0f + hit.anisotropy) : hit.roughness;
        s.alphaX = fmaxf(along * along, 0.001f);
        s.alphaY = fmaxf(across * across, 0.001f);
        s.roughness = sqrtf(sqrtf(s.alphaX * s.alphaY));
    }
    s.diffuseScale = 1.0f;
    s.back = hit.back;
    s.frontKeep = hit.frontKeep;
    s.passes = maxComponent(hit.back) > 0.0f;
    s.fuzz = ML_HAS(FEATURE_FUZZ) ? hit.fuzz : 0.0f;
    s.fuzzColor = hit.fuzzColor;
    s.fuzzRoughness = hit.fuzzRoughness;
    s.fuzzDims = hit.fuzzDims;
    // As MoonRay's FabricVelvetBsdfLobe picks its row of the table.
    s.fuzzNormalization = 1.0f / VELVET_NORMALIZATION[min(max(int(floorf(hit.fuzzRoughness * VELVET_NORMALIZATION_STEPS - 1.0f)), 0),
                                                          int(VELVET_NORMALIZATION_STEPS) - 1)];
    // On a strand as on a surface: MoonRay's own strand is a ribbon facing the ray, which a toon look shades as a surface.
    const bool toon = ML_HAS(FEATURE_TOON) && (hit.flags & (MATERIAL_TOON_DIFFUSE | MATERIAL_TOON_SPECULAR)) && !(hit.flags & (MATERIAL_HAIR | MATERIAL_VOLUME));
    s.toon = toon ? reinterpret_cast<const DeviceToon*>(params.toons) + hit.hair : nullptr;
    s.toonDiffuse = toon && (hit.flags & MATERIAL_TOON_DIFFUSE);
    s.smoothToon = s.toonDiffuse && params.toonTerminator;
    s.strandCentre = hit.strandCentre;
    s.roundFrom = s.roundN = make_float3(0.0f, 0.0f, 0.0f);
    s.rounded = false;
    s.ownDiffuse = false;
    s.strandRadius = hit.curve ? hit.strandRadius : 0.0f;
    s.toonSpecular = toon && (hit.flags & MATERIAL_TOON_SPECULAR);
    s.toonAlong = make_float3(1.0f, 0.0f, 0.0f);
    s.iridescence = ML_HAS(FEATURE_IRIDESCENCE) && (hit.flags & MATERIAL_IRIDESCENT) && !(hit.flags & (MATERIAL_HAIR | MATERIAL_VOLUME))
#if ML_GLITTER_CODE
                    ? reinterpret_cast<const DeviceIridescence*>(params.iridescences) + (hit.iridescence & 0xffffu) : nullptr;
    s.glitter = nullptr;    // set where the path tracer gathers the point's glitter lobes
    s.glitterThrough = false;
#else
                    ? reinterpret_cast<const DeviceIridescence*>(params.iridescences) + hit.iridescence : nullptr;
#endif
    return s;
}
// Where along a toon ramp a value falls: past its end, the end.
ML_INLINE unsigned toonStep(float x) {
    return x <= 0.0f ? 0u : min(unsigned(x * float(TOON_STEPS)), TOON_STEPS - 1);
}

// Unpolarized Fresnel reflectance crossing from a medium of index etaI into one of etaT; 1 when
// the light cannot cross.
ML_INLINE float fresnel(float cosine, float etaI, float etaT) {
    cosine = clamp(cosine, 0.0f, 1.0f);
    const float sinSquaredT = (etaI / etaT) * (etaI / etaT) * (1.0f - cosine * cosine);
    if (sinSquaredT >= 1.0f) return 1.0f;
    const float cosT = sqrtf(1.0f - sinSquaredT);
    const float parallel = (etaT * cosine - etaI * cosT) / (etaT * cosine + etaI * cosT);
    const float perpendicular = (etaI * cosine - etaT * cosT) / (etaI * cosine + etaT * cosT);
    return 0.5f * (parallel * parallel + perpendicular * perpendicular);
}
ML_INLINE float dielectricFresnel(float cosine, float ior) { return fresnel(cosine, 1.0f, ior); }
ML_INLINE float3 schlick(float3 f0, float cosine) {
    const float m = clamp(1.0f - cosine, 0.0f, 1.0f);
    return f0 + (vec(1.0f) - f0) * (m * m * m * m * m);
}
// How much a metal reflects at an angle, as MoonRay works it out for DwaBaseMaterial: the colour seen straight on
// and the edge colour (metallic_edge_color, white by default) are turned into a complex index of refraction (Gulbrandsen,
// "Artist Friendly Metallic Fresnel"), which then reflects as a real conductor does. It lightens toward the edge sooner
// than Schlick's curve. The edge was white whatever it was set to before scene form 'i'.
ML_INLINE float conductorChannel(float reflectance, float cosine, float edgeColour = 1.0f) {
    const float r = clamp(reflectance, 0.0f, 0.999f), edge = clamp(edgeColour, 0.0f, 0.999f);
    const float root = sqrtf(r);
    const float n = edge * (1.0f - r) / (1.0f + r) + (1.0f - edge) * (1.0f + root) / (1.0f - root);
    const float k2 = fmaxf(0.0f, r * (n + 1.0f) * (n + 1.0f) - (n - 1.0f) * (n - 1.0f)) / (1.0f - r);
    const float c = clamp(cosine, 0.0f, 1.0f), cos2 = c * c, sin2 = 1.0f - cos2, n2 = n * n;
    const float t0 = n2 - k2 - sin2;
    const float both = sqrtf(t0 * t0 + 4.0f * n2 * k2);
    const float t1 = both + cos2;
    const float t2 = 2.0f * sqrtf(fmaxf(0.0f, 0.5f * (both + t0))) * c;
    const float across = (t1 - t2) / fmaxf(t1 + t2, 1e-12f);
    const float t3 = cos2 * both + sin2 * sin2, t4 = t2 * sin2;
    return 0.5f * (across + across * (t3 - t4) / fmaxf(t3 + t4, 1e-12f));
}
ML_INLINE float3 conductorFresnel(float3 reflectance, float cosine, float3 edge = make_float3(1.0f, 1.0f, 1.0f)) {
    return make_float3(conductorChannel(reflectance.x, cosine, edge.x), conductorChannel(reflectance.y, cosine, edge.y),
                       conductorChannel(reflectance.z, cosine, edge.z));
}
// MoonRay's iridescence for a reflection whose half vector makes this cosine with the view (IridescenceBsdfLobe's
// tintWithIridescence): its index, |1 - cos|^exponent * thickness wrapped into 0 to 1, reads the colour from the table;
// the colour is blended from white by its strength, times a blend from its strength at 90 degrees to that at 0.
ML_INLINE float3 iridescenceTint(const DeviceIridescence& d, float cosine) {
    const float index = fmodf(powf(fabsf(1.0f - cosine), d.exponent) * d.thickness, 1.0f);
    const float x = clamp(index, 0.0f, 1.0f) * float(IRIDESCENCE_STEPS - 1);
    const unsigned i = min(unsigned(x), IRIDESCENCE_STEPS - 2);
    const float f = x - float(i);
    const float* c = d.colors + i * 3;
    const float3 colour = make_float3(c[0] + (c[3] - c[0]) * f, c[1] + (c[4] - c[1]) * f, c[2] + (c[5] - c[2]) * f);
    const float at = clamp(d.at90 + (d.at0 - d.at90) * cosine, 0.0f, 1.0f);
    return lerp(vec(1.0f), colour, at * d.strength);
}
// A conductor of the base colour weighted by metallic, over a dielectric.
ML_INLINE float3 specularFresnel(const Surface& s, float cosine) {
    if (s.metallic <= 0.0f) return vec(s.specular * dielectricFresnel(cosine, s.ior));
    return lerp(vec(s.specular * dielectricFresnel(cosine, s.ior)), s.conductor ? conductorFresnel(s.albedo, cosine, s.edge) : schlick(s.albedo, cosine), s.metallic);
}
// What reaches the lobes under the coat, and comes out of it again. MoonRay's clearcoat bends light (its
// clearcoat_bending, on unless switched off), and what is under such a coat is dimmed twice: by what the coat reflects
// of the light going in, in proportion to how much coat there is, and by what it turns back of the light coming out,
// which is the whole of a dielectric's reflection as soon as there is any coat at all (UnderClearcoatBsdfLobe).
// A clear coat's index of refraction: DwaBaseMaterial's clearcoat_refractive_index, which the plugin leaves at its
// default. Not the specular's, which a stack sets for the most any of its rows reflects and may be far higher.
#define COAT_IOR 1.5f

ML_INLINE float underCoat(const Surface& s, float3 wo) {
    if (!s.coatDims) return 1.0f;
    const float reflected = dielectricFresnel(wo.z, COAT_IOR);
    // A coat that does not bend (clearcoat_bending off) is MoonRay's UnderBsdfLobe: dimmed going in only, with no light
    // turned back on the way out. Dimmed twice, a coated red paint with bending off was 1.4% darker than MoonRay's.
    return (1.0f - s.coat * reflected) * (s.coatBends && s.coat > 0.0f ? 1.0f - reflected : 1.0f);
}
// MoonRay's clearcoat bending (DwaBaseMaterial's clearcoat_bending, on unless switched off; UnderClearcoatBsdfLobe): what
// is under a coat is seen through it, the view and the light bent toward the coat's normal on their way in, so that seen
// at a grazing angle the highlight beneath is that of a steeper one. bendAbout bends a direction away from the surface
// across an interface of relative index eta (1 / COAT_IOR into the coat, COAT_IOR out of it); one that cannot cross (it
// is behind the interface, or beyond the critical angle) is left as it is, and ok says so.
ML_INLINE bool coatBends(const Surface& s) { return s.coatBends && s.coat > 0.0f; }
ML_INLINE float3 bendAbout(float3 w, float3 n, float eta, bool& ok) {
    const float c = dot(n, w);
    const float k = 1.0f - eta * eta * (1.0f - c * c);
    ok = c > 0.0f && k >= 0.0f;
    return ok ? w * eta + n * (sqrtf(k) - eta * c) : w;
}
// A direction as the layers under the coat see it.
ML_INLINE float3 throughCoat(const Surface& s, float3 w) {
    if (!coatBends(s)) return w;
    bool ok;
    return bendAbout(w, s.coatNormal, 1.0f / COAT_IOR, ok);
}
// The light the coat turns back goes down to what is under it again, and some of that comes out at the next try, and
// so on: MoonRay adds the series up, by the share of light the lobe beneath sends back.
ML_INLINE float3 coatBounces(const Surface& s, float3 wo, float3 albedo) {
    // Only a coat that bends adds the series up (UnderClearcoatBsdfLobe; UnderBsdfLobe has none).
    if (!s.coatDims || !coatBends(s)) return vec(1.0f);
    const float reflected = dielectricFresnel(wo.z, COAT_IOR);
    return make_float3(1.0f / fmaxf(1.0f - reflected * albedo.x, 0.01f), 1.0f / fmaxf(1.0f - reflected * albedo.y, 0.01f),
                       1.0f / fmaxf(1.0f - reflected * albedo.z, 0.01f));
}
// How much MoonRay's fuzz reflects seen from an angle (VelvetAlbedo::at), read from its table as MoonRay reads it: the
// two rows about the roughness blended by the roughness itself, and the angle's column truncated.
ML_INLINE float velvetAlbedo(float cosine, float roughness) {
    roughness = clamp(roughness, 0.0f, 1.0f);
    const int below = int(floorf(roughness * VELVET_ALBEDO_ROUGHNESS_STEPS - 1.0f)), above = int(ceilf(roughness * VELVET_ALBEDO_ROUGHNESS_STEPS - 1.0f));
    const int column = int(clamp(cosine, 0.0f, 1.0f) * VELVET_ALBEDO_COS_STEPS - 1.0f);
    const int last = int(VELVET_ALBEDO_COS_STEPS * VELVET_ALBEDO_ROUGHNESS_STEPS) - 1;
    const float a = VELVET_ALBEDO[min(max(below * int(VELVET_ALBEDO_COS_STEPS) + column, 0), last)];
    const float b = VELVET_ALBEDO[min(max(above * int(VELVET_ALBEDO_COS_STEPS) + column, 0), last)];
    const float blend = roughness - floorf(roughness);
    return a * (1.0f - blend) + b * blend;
}
// What the fuzz, the topmost lobe, leaves of the light for the lobes beneath it (MoonRay's OneMinusVelvetFresnel).
ML_INLINE float underFuzz(const Surface& s, float3 wo) {
    return s.fuzz > 0.0f ? 1.0f - velvetAlbedo(wo.z, s.fuzzRoughness) * s.fuzzDims : 1.0f;
}
// bsdf * cosine of the fuzz (MoonRay's FabricVelvetBsdfLobe): sin(N, H) to the power of one over its roughness,
// normalized, and softened by one more cosine of the light toward the shadow's edge, as MoonRay does.
ML_INLINE float3 fuzzLobe(const Surface& s, float3 wo, float3 wi) {
    if (s.fuzz <= 0.0f || wi.z <= 1e-6f || wo.z <= 1e-6f) return vec(0.0f);
    const float3 h = normalize(wo + wi);
    const float c = clamp(h.z, -0.99f, 0.99f);
    const float velvet = s.fuzzNormalization * powf(sqrtf(1.0f - c * c), 1.0f / s.fuzzRoughness) * wi.z;
    return s.fuzzColor * (s.fuzz * velvet * wi.z);
}
// What the dielectric lets through to whatever is beneath it. MoonRay evaluates this on the
// view direction and blends towards normal incidence as the lobe above gets rougher.
ML_INLINE float entering(const Surface& s, float3 wo) {
    const float grazing = 1.0f - s.specular * dielectricFresnel(throughCoat(s, wo).z, s.ior), facing = 1.0f - s.specular * dielectricFresnel(1.0f, s.ior);
    return (1.0f - s.metallic) * (grazing + (facing - grazing) * s.underBlend) * underCoat(s, wo) * underFuzz(s, wo)
#if ML_GLITTER_CODE
           // What MoonRay's glitter, over the lobes beneath it, leaves of the light.
           * (s.glitter ? s.glitter->keep : 1.0f)
#endif
        ;
}
// What a hair toon's highlight lets through to the layers under it: one less its glass-like reflection, blended towards
// its value straight on as the highlight's roughness grows, as MoonRay's OneMinusRoughFresnel has it.
ML_INLINE float toonPass(const DeviceToon& toon, float cosine) {
    if (!toon.plain) return 1.0f;
    const float grazing = 1.0f - dielectricFresnel(cosine, 1.5f), facing = 1.0f - dielectricFresnel(1.0f, 1.5f);
    return grazing + (facing - grazing) * toon.underBlend;
}
ML_INLINE float3 diffuseColor(const Surface& s, float3 wo) {
    const float3 colour = s.albedo * s.frontKeep;
    return colour * coatBounces(s, wo, colour) * (entering(s, wo) * (1.0f - s.transmission) * s.diffuseScale);
}
// Diffuse light that comes out of the far side of something thin, as DwaBaseMaterial's diffuse transmission.
ML_INLINE float3 backColor(const Surface& s, float3 wo) {
    return s.back * (entering(s, wo) * (1.0f - s.transmission));
}
// The share of the light that is refracted through the surface rather than scattered at it.
ML_INLINE float transmitted(const Surface& s, float3 wo) {
    // A coat dims what passes into the glass once, by the view's own Fresnel (MoonRay's UnderClearcoatTransmissionBsdfLobe:
    // computeScaleAndFresnel of the view alone), where a lobe that reflects back out is dimmed going in and coming out
    // (underCoat, in entering). Dimmed twice, a coated glass ball was 3.8% darker than MoonRay's.
    const float twice = entering(s, wo) * s.transmission;
    // A coat that does not bend dims it once in entering already (underCoat).
    if (!s.coatDims || !coatBends(s)) return twice;
    return twice / fmaxf(1.0f - dielectricFresnel(wo.z, COAT_IOR), 1e-4f);
}
ML_INLINE float ggxD(float alpha, float nh) {
    const float a2 = alpha * alpha, d = nh * nh * (a2 - 1.0f) + 1.0f;
    return a2 / (ML_PI * d * d);
}
ML_INLINE float smithG1(float alpha, float nv) {
    const float a2 = alpha * alpha;
    return 2.0f * nv / (nv + sqrtf(a2 + (1.0f - a2) * nv * nv));
}
// The Beckmann distribution and its shadowing, as MoonRay's Cook-Torrance lobe evaluates them
// (Walter et al. 2007, with the rational approximation of the shadowing term).
// Both take a width along each axis of the shading frame, which differ for a stretched lobe.
ML_INLINE float beckmannD(float alphaX, float alphaY, float3 h) {
    const float c2 = h.z * h.z;
    if (c2 <= 0.0f) return 0.0f;
    const float slope = (h.x * h.x / (alphaX * alphaX) + h.y * h.y / (alphaY * alphaY)) / c2;
    return expf(-slope) / (ML_PI * alphaX * alphaY * c2 * c2);
}
ML_INLINE float beckmannG1(float alphaX, float alphaY, float3 v) {
    const float a = v.z / sqrtf(fmaxf(1e-12f, v.x * v.x * alphaX * alphaX + v.y * v.y * alphaY * alphaY));
    return a < 1.6f ? (3.535f * a + 2.181f * a * a) / (1.0f + 2.276f * a + 2.577f * a * a) : 1.0f;
}

// Light that bounces between facets before leaving is missing from a single-scattering lobe.
// MoonRay adds it back as a broad lobe (Kelemen 2001, as in Kulla and Conty 2017), using the
// lobe's tabulated albedo.
ML_INLINE float lobeAlbedo(const Surface& s, float cosine) {
    const float* table = reinterpret_cast<const float*>(params.albedo2) + (s.beckmann ? ALBEDO_TABLE : 0);
    const float x = clamp(s.roughness, 0.0f, 1.0f) * (ALBEDO_STEPS - 1), y = clamp(cosine, 0.0f, 1.0f) * (ALBEDO_STEPS - 1);
    const unsigned x0 = min(unsigned(x), ALBEDO_STEPS - 2), y0 = min(unsigned(y), ALBEDO_STEPS - 2);
    const float fx = x - x0, fy = y - y0;
    const float* row0 = table + x0 * ALBEDO_STEPS;
    const float* row1 = row0 + ALBEDO_STEPS;
    return (row0[y0] * (1.0f - fy) + row0[y0 + 1] * fy) * (1.0f - fx) + (row1[y0] * (1.0f - fy) + row1[y0 + 1] * fy) * fx;
}
ML_INLINE float lobeAverageAlbedo(const Surface& s) {
    const float* table = reinterpret_cast<const float*>(params.albedo2) + (s.beckmann ? ALBEDO_TABLE : 0) + ALBEDO_STEPS * ALBEDO_STEPS;
    const float x = clamp(s.roughness, 0.0f, 1.0f) * (ALBEDO_STEPS - 1);
    const unsigned x0 = min(unsigned(x), ALBEDO_STEPS - 2);
    return table[x0] + (table[x0 + 1] - table[x0]) * (x - x0);
}
// bsdf * cosine of that extra lobe.
ML_INLINE float3 multipleScattering(const Surface& s, float3 wo, float3 wi) {
    // MoonRay only adds it where it also samples it, which is above a roughness of one half.
    if (s.roughness <= 0.5f) return vec(0.0f);
    const float average = lobeAverageAlbedo(s);
    if (average >= 0.9999f) return vec(0.0f);
    // The mean Fresnel reflectance over all angles, for the dielectric and for the metal.
    const float r = (s.ior - 1.0f) / (s.ior + 1.0f);
    const float3 f0 = lerp(vec(s.specular * r * r), s.albedo, s.metallic);
    const float3 mean = f0 + (vec(1.0f) - f0) * (1.0f / 21.0f);
    const float3 tint = make_float3(mean.x * mean.x * average / (1.0f - mean.x * (1.0f - average)),
                                    mean.y * mean.y * average / (1.0f - mean.y * (1.0f - average)),
                                    mean.z * mean.z * average / (1.0f - mean.z * (1.0f - average)));
    return tint * ((1.0f - lobeAlbedo(s, wo.z)) * (1.0f - lobeAlbedo(s, wi.z)) / (ML_PI * (1.0f - average)) * wi.z);
}
// MoonRay gives that lobe a share of the specular samples once the surface is rough.
ML_INLINE float broadShare(const Surface& s) { return fminf(fmaxf(0.0f, s.roughness - 0.5f), 0.5f); }

#if ML_GLITTER_CODE
ML_INLINE float3 sampleFacet(float alpha, float3 wo, float u1, float u2);
ML_INLINE float3 reflectAbout(float3 wo, float3 h);
// ---- MoonRay's glitter -------------------------------------------------------------------------
// DwaBaseMaterial's metallic flakes as MoonRay shades them: the flakes found about the point by its Worley noise
// (lib/common/noise Worley.ispc NOISE_worleySearchPoints over the glitter's tables), the lobes made of them
// (moonshine lib/material/glitter Glitter.ispc createLobes) and those lobes (BsdfGlitterGGXCookTorrance,
// BsdfStochasticFlakes). Written to follow OpenMoonRay (Apache License 2.0), DreamWorks Animation LLC.
ML_INLINE int glitterPerm(const float* t, int i) { return __float_as_int(t[GLITTER_PERM + (i & int(GLITTER_TABLE_SIZE - 1))]); }
ML_INLINE bool glitterZero(float x) { return fabsf(x) <= 1e-6f; }
ML_INLINE bool glitterBlack(float3 c) { return glitterZero(c.x) && glitterZero(c.y) && glitterZero(c.z); }
// MoonRay's rgbToHsv and hsvToRgb (scene_rdl2 ColorSpace).
ML_INLINE float3 glitterHsv(float3 c) {
    const int top = c.z > fmaxf(c.x, c.y) ? 2 : c.y > c.x ? 1 : 0;
    const float least = fminf(c.x, fminf(c.y, c.z)), most = fmaxf(c.x, fmaxf(c.y, c.z)), chroma = most - least;
    float h = 0.0f, s = 0.0f;
    if (!glitterZero(most)) {
        if (!glitterZero(chroma)) {
            h = top == 0 ? (c.y - c.z) / chroma : top == 1 ? 2.0f + (c.z - c.x) / chroma : 4.0f + (c.x - c.y) / chroma;
            h = fmodf(h * 60.0f, 360.0f);
            if (h < 0.0f) h += 360.0f;
            h /= 360.0f;
        }
        s = chroma / most;
    }
    return make_float3(h, s, most);
}
ML_INLINE float3 glitterRgb(float3 hsv) {
    float h = hsv.x;
    const float s = hsv.y, v = hsv.z;
    if (glitterZero(s)) return vec(v);
    h = fmodf(h, 1.0f);
    if (h < 0.0f) h += 1.0f;
    h *= 360.0f;
    if (fabsf(h - 360.0f) <= fmaxf(fabsf(h), 1.0f) * 1e-6f) h = 0.0f;
    h /= 60.0f;
    const int sector = int(h);
    const float f = h - float(sector), p = v * (1.0f - s), q = v * (1.0f - s * f), t = v * (1.0f - s * (1.0f - f));
    switch (sector) {
    case 0: return make_float3(v, t, p);
    case 1: return make_float3(q, v, p);
    case 2: return make_float3(p, v, t);
    case 3: return make_float3(p, q, v);
    case 4: return make_float3(t, p, v);
    case 5: return make_float3(v, p, q);
    default: return vec(p);
    }
}
// A flake's colour (computeFlakeColor): the style's colour varied in HSV by three entries of the random table from its id.
ML_INLINE float3 glitterFlakeColor(const float* t, int id, float3 base, float3 variation) {
    if (glitterBlack(variation)) return base;
    const int wrap = int(GLITTER_RANDOM_SIZE) - 1;
    const float* r = t + GLITTER_RANDOM;
    const float rx = r[(id + 0) % wrap] - 0.5f, ry = r[(id + 1) % wrap] * 2.0f - 1.0f, rz = r[(id + 2) % wrap] * 2.0f - 1.0f;
    const float3 hsv = glitterHsv(base);
    const float h = hsv.x + variation.x * rx;
    return glitterRgb(make_float3(h - floorf(h), clamp(hsv.y + variation.y * ry, 0.0f, 1.0f), clamp(hsv.z + variation.z * rz, 0.0f, 1.0f)));
}
// A flake's normal in the shading frame: the table's (in the frame of the shading normal) turned about the normal.
ML_INLINE float3 glitterNormal(const float* t, const float turn[2], int id) {
    const float x = t[GLITTER_NORMALS_X + id], y = t[GLITTER_NORMALS_Y + id];
    return make_float3(turn[0] * x - turn[1] * y, turn[1] * x + turn[0] * y, t[GLITTER_NORMALS_Z + id]);
}
// A conductor of this colour, its edge the same colour (complexIorFromColor), at a cosine (ConductorFresnel).
ML_INLINE float glitterConductor(float colour, float cosine) {
    const float r = clamp(colour, 0.0f, 0.999f), root = sqrtf(r);
    const float n = fmaxf(0.0f, r * (1.0f - r) / (1.0f + r) + (1.0f - r) * (1.0f + root) / (1.0f - root));
    const float k2 = fmaxf(0.0f, r * (n + 1.0f) * (n + 1.0f) - (n - 1.0f) * (n - 1.0f)) / (1.0f - r);
    const float h2 = cosine * cosine, factor = n * n + k2, both = factor * h2, nh = n * cosine;
    return 0.5f * ((both - 2.0f * nh + 1.0f) / (both + 2.0f * nh + 1.0f) + (factor - 2.0f * nh + h2) / (factor + 2.0f * nh + h2));
}
ML_INLINE float3 glitterFresnel(float3 colour, float cosine) {
    return make_float3(glitterConductor(colour.x, cosine), glitterConductor(colour.y, cosine), glitterConductor(colour.z, cosine));
}

// The flakes whose spheres reach the camera's footprint about the point (NOISE_worleySearchPoints): cell by cell outward,
// each cell's Poisson count of points, each point's style by the random table, its overlap of the footprint's disk
// (NOISE_Worley_computeSphereDiskOverlap) over the stretch of the surface from its rest (calculateDeformationFactors).
// Their ids sorted, in ids; the four least (the macro flakes) with their overlaps and styles.
struct GlitterFound {
    unsigned count, macroCount;
    int macroId[4];
    float macroWeight[4];
    unsigned macroStyle[4];
};
ML_INLINE float glitterOverlap(const Hit& hit, float3 feature, float radius, float footprint, float area) {
    const float3 diff = hit.glitterP - feature;
    const float toPlane = dot(diff, hit.glitterN);
    const float squared = radius * radius - toPlane * toPlane;
    if (squared < 1e-6f) return 0.0f;
    float projected = sqrtf(squared);
    float3 disk = hit.glitterP - (feature + hit.glitterN * toPlane);
    if (hit.glitterCompensate) {
        const float s = hit.glitterStretch[0], t = hit.glitterStretch[1];
        projected *= fminf(1.0f, fminf(s, t));
        disk.x = disk.x - hit.glitterStretch[2] * disk.y;
        disk = hit.glitterAxes[0] * (dot(disk, hit.glitterAxes[0]) * s) + hit.glitterAxes[1] * (dot(disk, hit.glitterAxes[1]) * t)
             + hit.glitterAxes[2] * dot(disk, hit.glitterAxes[2]);
    }
    float overlap = projected + footprint - length(disk);
    overlap = fminf(fmaxf(overlap, 0.0f), 2.0f * fminf(projected, footprint));
    const float unit = dot(hit.glitterN, hit.glitterN);
    if (!(unit > 0.998001f && unit < 1.002001f)) return 0.0f;
    const float covered = overlap * overlap * ML_PI;
    return covered > area ? 1.0f : covered / area;
}
ML_INLINE void glitterSearch(const DeviceGlitter& d, const float* t, const Hit& hit, unsigned short* ids, GlitterFound& found) {
    found.count = found.macroCount = 0;
    // computeStyleCDF, and findNearestFlakes' radii
    float cdf[2] = {d.frequency[0], d.frequency[0] + d.frequency[1]};
    const float styles = d.frequency[0] + d.frequency[1];
    if (styles > 1.0f) { cdf[0] /= styles; cdf[1] /= styles; }
    const float radii[2] = {d.size[0] * 0.5f * d.density, d.size[1] * 0.5f * d.density};
    const float area = hit.glitterArea, footprint = sqrtf(area * (1.0f / ML_PI));
    const float3 pos = hit.glitterP;
    const float radius = fmaxf(radii[0], radii[1]) + footprint * 0.25f;
    const int cx = int(floorf(pos.x)), cy = int(floorf(pos.y)), cz = int(floorf(pos.z));
    // The point's own cell alone where the search reaches no other, else it and the shells of cells about it.
    const bool alone = int(floorf(pos.x - radius)) == int(floorf(pos.x + radius)) && int(floorf(pos.y - radius)) == int(floorf(pos.y + radius))
                    && int(floorf(pos.z - radius)) == int(floorf(pos.z + radius));
    const int shells = alone ? 0 : int(floorf(radius)) + 1;
    const float reach = 0.86603f + radius;
    unsigned level = 0;
    #pragma unroll 1
    for (int k = 0; k <= shells; ++k) {
        const int side = 2 * k + 1, cells = side * side * side;
        #pragma unroll 1
        for (int c = 0; c < cells; ++c) {
            const int ix = cx - k + c / (side * side), iy = cy - k + (c / side) % side, iz = cz - k + c % side;
            if (k > 0) {
                if (ix > cx - k && ix < cx + k && iy > cy - k && iy < cy + k && iz > cz - k && iz < cz + k) continue;  // visited
                const float3 corner = pos - make_float3(float(ix) + 0.5f, float(iy) + 0.5f, float(iz) + 0.5f);
                if (!(dot(corner, corner) < reach * reach)) continue;
            }
            if (found.count == GLITTER_MAX_FLAKES) break;
            int hash = glitterPerm(t, ix + glitterPerm(t, iy + glitterPerm(t, iz)));
            hash = (hash + d.seed) % int(GLITTER_TABLE_SIZE);
            // getPointCount: the cell's Poisson count, from a feature point's coordinate.
            int low = 1, high = 9, count = 1;
            const float chance = t[GLITTER_POINTS_X + glitterPerm(t, hash + 5)];
            while (low <= high) {
                count = (low + high) / 2;
                if (chance < t[GLITTER_PROB_LOW + count]) high = count - 1;
                else if (chance >= t[GLITTER_PROB_HIGH + count]) low = count + 1;
                else break;
            }
            #pragma unroll 1
            for (int i = 0; i < count; ++i) {
                const float3 feature = make_float3(float(ix) + 0.5f + (t[GLITTER_POINTS_X + hash] - 0.5f) * d.jitter,
                                                   float(iy) + 0.5f + (t[GLITTER_POINTS_Y + hash] - 0.5f) * d.jitter,
                                                   float(iz) + 0.5f + (t[GLITTER_POINTS_Z + hash] - 0.5f) * d.jitter);
                // NOISE_Worley_setFlakeStyleAndSize
                const float r1 = t[GLITTER_RANDOM + ((7 * hash) & (int(GLITTER_RANDOM_SIZE) - 1))];
                const unsigned style = r1 <= cdf[0] ? 0u : 1u;
                const float size = r1 <= cdf[0] ? radii[0] : r1 <= cdf[1] ? radii[1] : 0.0f;
                const float overlap = glitterOverlap(hit, feature, size, footprint, area);
                if (overlap > 1e-6f) {
                    if (level == GLITTER_MAX_FLAKES) break;
                    ++level;
                    if (overlap > 0.00001f && found.count < GLITTER_MAX_FLAKES) {
                        ids[found.count++] = (unsigned short)hash;
                        if (found.macroCount < 4 || hash < found.macroId[3]) {
                            unsigned m = found.macroCount < 4 ? found.macroCount++ : 3u;
                            for (; m > 0 && found.macroId[m - 1] > hash; --m) {
                                found.macroId[m] = found.macroId[m - 1];
                                found.macroWeight[m] = found.macroWeight[m - 1];
                                found.macroStyle[m] = found.macroStyle[m - 1];
                            }
                            found.macroId[m] = hash;
                            found.macroWeight[m] = overlap;
                            found.macroStyle[m] = style;
                        }
                    }
                }
                hash = (hash + 1) & int(GLITTER_TABLE_SIZE - 1);
            }
        }
        if (k > 0) level = 0;
        if (found.count == GLITTER_MAX_FLAKES) break;
    }
    // finalizeFlakes: by id (a heap sort, in place).
    const int n = int(found.count);
    #pragma unroll 1
    for (int pass = 0; pass < 2 * n; ++pass) {
        // The heap built (passes 0 to n - 1, roots from n / 2 - 1 down), then taken apart (end from n - 1 down).
        const bool building = pass < n;
        int root, end;
        if (building) {
            root = n / 2 - 1 - pass;
            end = n;
            if (root < 0) continue;
        } else {
            end = n - 1 - (pass - n);
            if (end <= 0) break;
            const unsigned short x = ids[0];
            ids[0] = ids[end];
            ids[end] = x;
            root = 0;
        }
        while (2 * root + 1 < end) {
            int child = 2 * root + 1;
            if (child + 1 < end && ids[child] < ids[child + 1]) ++child;
            if (!(ids[root] < ids[child])) break;
            const unsigned short x = ids[root];
            ids[root] = ids[child];
            ids[child] = x;
            root = child;
        }
    }
}

// The glitter lobes at a point (createLobes), wo the view as the lobes see it (under a coat that bends, bent). hifi: the
// camera's own ray, which has a footprint (MoonRay's primary and mirror paths; a mirror's is not followed here). Elsewhere
// the flakes are their average lobe alone, as MoonRay draws them with glitter_approximate_for_secondary_rays, which a
// bounce without a footprint takes whatever it is set to.
ML_INLINE void glitterLobes(GlitterLobes& g, const DeviceGlitter& d, const Hit& hit, bool hifi, float turnC, float turnS, float3 wo) {
    g.flakes = g.micro = g.macroCount = 0;
    g.averageWeight = g.microWeight = g.energy = g.totalO = 0.0f;
    g.keep = 1.0f;
    g.physical = true;
    g.tables = reinterpret_cast<const float*>(d.tables);
    g.turn[0] = turnC;
    g.turn[1] = turnS;
    g.variation = vec(d.variation);
    g.roughness = d.randomness;
    g.averageAlpha = fmaxf(0.001f, d.randomness * d.randomness);
    float3 microColour = vec(0.0f);
    const float mask = d.mask, coverage = d.coverage;
    if (!(mask > 0.0f) || !hit.glitterState) return;
    const float blend = hit.glitterState == 2
        ? clamp(float(int(3.0f * hit.glitterArea + 1.0f) - d.blendStart) / float(d.blendEnd - d.blendStart), 0.0f, 1.0f) : 1.0f;
    if (!hifi || hit.glitterState != 2 || fabsf(1.0f - blend) <= 1e-6f) {
        g.averageColor = vec(d.average);
        g.averageWeight = coverage * mask;
    } else {
        g.physical = !d.additive;
        GlitterFound found;
        glitterSearch(d, g.tables, hit, g.ids, found);
        if (!found.count) return;
        const unsigned macroCount = found.macroCount, microCount = found.count - macroCount;
        float roughness[4], macroVis = 0.0f;
        for (unsigned i = 0; i < macroCount; ++i) {
            const unsigned style = found.macroStyle[i];
            g.baseColors[i] = make_float3(d.color[3 * style], d.color[3 * style + 1], d.color[3 * style + 2]);
            roughness[i] = d.roughness[style];
            macroVis += found.macroWeight[i];
        }
        g.macroCount = macroCount;
        float3 macroAverage = vec(0.0f);
        bool single = false;
        // createMacroFlakes: the one flake that covers the whole footprint, else each found flake by its share.
        if (macroVis > 0.1f) {
            unsigned first = 0;
            while (first != macroCount && !(found.macroWeight[first] >= 1.0f - 1e-6f)) ++first;
            const unsigned chosen = macroCount == 1 ? 0u : first;
            const float3 current = chosen < macroCount ? glitterFlakeColor(g.tables, found.macroId[chosen], g.baseColors[chosen], g.variation) : vec(0.0f);
            const unsigned from = glitterBlack(current) ? 0u : chosen, to = glitterBlack(current) ? macroCount : chosen + 1;
            single = !glitterBlack(current);
            const float inverse = 1.0f / macroVis;
            for (unsigned i = from; i < to; ++i) {
                const float3 colour = single ? current : glitterFlakeColor(g.tables, found.macroId[i], g.baseColors[i], g.variation);
                float scale = found.macroWeight[i];
                if (!single) {
                    scale *= found.count > macroCount ? coverage : 1.0f;
                    if (macroVis >= 1.0f - 1e-6f) scale *= inverse;
                }
                if (glitterBlack(colour)) continue;
                if (!single) macroAverage += colour;
                if (!(scale * mask > 0.0f)) continue;
                g.flakeNormal[g.flakes] = glitterNormal(g.tables, g.turn, found.macroId[i]);
                g.flakeColor[g.flakes] = colour;
                g.flakeAlpha[g.flakes] = fmaxf(0.001f, roughness[i] * roughness[i]);
                g.flakeWeight[g.flakes] = scale * mask;
                ++g.flakes;
            }
        }
        if (!single && !(macroVis >= 1.0f - 1e-6f) && !(macroVis < 1.0f && microCount == 0)) {
            const float microFlakeVis = clamp((1.0f - blend) * (1.0f - macroVis), 0.0f, 1.0f);
            const float microFacetVis = clamp(blend * (1.0f - macroVis), 0.0f, 1.0f);
            if (macroVis >= 0.9f) {
                if (microCount > 0) {
                    macroAverage = macroAverage * (1.0f / float(macroCount));
                    if (macroVis < 0.99f && !glitterBlack(macroAverage)) {
                        g.averageColor = macroAverage;
                        g.averageWeight = (1.0f - macroVis) * coverage * mask;
                    }
                }
            } else {
                // createMicroFlake: the rest of the flakes as MoonRay's stochastic flakes lobe, and as much of their average
                // colour's GGX lobe as the footprint holds features past the blend's start.
                if (microFlakeVis > 0.0f) {
                    #pragma unroll 1
                    for (unsigned i = 0; i < microCount; ++i)
                        microColour += glitterFlakeColor(g.tables, g.ids[macroCount + i], g.baseColors[i % macroCount], g.variation);
                    g.micro = microCount;
                    g.microWeight = microFlakeVis * coverage * mask;
                    g.randomness = fmaxf(0.001f, d.randomness * d.randomness);
                    g.cosGamma = fminf(0.999f, 1.0f - d.roughness[0] * d.roughness[0]);
                    // The view's weights over them, which every evaluation and sample divides by.
                    float total = 0.0f;
                    #pragma unroll 1
                    for (unsigned i = 0; i < microCount; ++i) total += fmaxf(0.0f, dot(glitterNormal(g.tables, g.turn, g.ids[macroCount + i]), wo));
                    g.totalO = total;
                }
                microColour = microColour * (1.0f / float(microCount));
                if (microFacetVis > 0.0f && !glitterBlack(microColour)) {
                    g.averageColor = microColour;
                    g.averageWeight = microFacetVis * coverage * mask;
                }
            }
        }
        g.roughness = macroCount ? roughness[0] : d.randomness;
    }
    // How the samples are shared: each lobe by its weight and the brightness of its colour.
    float shares[6] = {0.0f, 0.0f, 0.0f, 0.0f, g.averageWeight * luminance(g.averageColor), g.totalO > 0.0f ? g.microWeight * fmaxf(luminance(microColour), 0.01f) : 0.0f};
    float weights = g.averageWeight + g.microWeight;
    for (unsigned i = 0; i < g.flakes; ++i) {
        shares[i] = g.flakeWeight[i] * fmaxf(luminance(g.flakeColor[i]), 0.01f);
        weights += g.flakeWeight[i];
    }
    float total = 0.0f;
    for (int i = 0; i < 6; ++i) { total += shares[i]; g.pick[i] = total; }
    g.energy = total;
    for (int i = 0; i < 6; ++i) g.pick[i] = total > 0.0f ? g.pick[i] / total : 1.0f;
    // The lobes beneath: what MoonRay's builder leaves them (its weights accumulated over the glitter's adjacent lobes).
    g.keep = g.physical ? fmaxf(0.0f, 1.0f - weights) : 1.0f;
}
// bsdf * cosine of a GGX lobe of glitter about a normal (GlitterGGXCookTorrance, or Cook-Torrance about the surface's
// normal for the average): a conductor of its colour, with the cosines to its own normal, the surface's where the flake
// faces away from either direction. pdf: as glitterSampleGgx draws it.
ML_INLINE float3 glitterGgx(float3 n, float3 colour, float alpha, float3 wo, float3 wi, float& pdf) {
    pdf = 0.0f;
    const bool facing = dot(n, wo) > 0.0f;
    float3 z = n;
    float co = dot(n, wo), ci = dot(n, wi);
    if (co <= 0.0f || ci <= 0.0f) {
        z = make_float3(0.0f, 0.0f, 1.0f);
        co = wo.z;
        ci = wi.z;
    }
    if (co <= 0.0f || ci <= 0.0f) return vec(0.0f);
    float3 m = wo + wi;
    const float lengthM = length(m);
    if (!(lengthM > 0.001f)) return vec(0.0f);
    m = m * (1.0f / lengthM);
    const float cosMI = dot(m, wi), cosM = dot(m, z);
    if (cosMI <= 0.0f || cosM <= 0.0f) return vec(0.0f);
    const float3 drawn = facing ? n : make_float3(0.0f, 0.0f, 1.0f);
    const float drawnO = dot(drawn, wo), drawnM = dot(drawn, m);
    if (drawnO > 0.0f && drawnM > 0.0f) pdf = smithG1(alpha, drawnO) * ggxD(alpha, drawnM) / (4.0f * drawnO);
    return glitterFresnel(colour, cosMI) * (smithG1(alpha, co) * smithG1(alpha, ci) * ggxD(alpha, cosM) / (4.0f * co));
}
// StochasticFlakesBsdfLobe_computeGeometryTerm
ML_INLINE float glitterGeometry(float cosNO, float cosNI, float randomness) {
    const float ao = 1.0f / (randomness * sqrtf((1.0f - cosNO * cosNO) / (cosNO * cosNO)));
    const float ai = 1.0f / (randomness * sqrtf((1.0f - cosNI * cosNI) / (cosNI * cosNI)));
    const float g1o = ao < 1.6f ? (3.535f * ao + 2.181f * ao * ao) / (1.0f + 2.276f * ao + 2.577f * ao * ao) : 1.0f;
    const float g1i = ai < 1.6f ? (3.535f * ai + 2.181f * ai * ai) / (1.0f + 2.276f * ai + 2.577f * ai * ai) : 1.0f;
    return g1o * g1i;
}
// bsdf * cosine of the stochastic flakes (StochasticFlakesBsdfLobe_computeBrdf): the flakes that mirror one direction into
// a cone about the other, both ways round, as a discrete distribution over the cone, their weighted colour a conductor.
ML_INLINE float3 glitterFlakeSet(const GlitterLobes& g, float3 wo, float3 wi, float& pdf) {
    pdf = 0.0f;
    if (!g.micro || !(g.totalO > 0.0f)) return vec(0.0f);
    float kO = 0.0f, kI = 0.0f, totalI = 0.0f;
    float3 cO = vec(0.0f), cI = vec(0.0f);
    #pragma unroll 1
    for (unsigned i = 0; i < g.micro; ++i) {
        const int id = g.ids[g.macroCount + i];
        const float3 n = glitterNormal(g.tables, g.turn, id);
        const float dO = dot(n, wo), dI = dot(n, wi);
        const bool towardI = dot(wi, n * (2.0f * dO) - wo) >= g.cosGamma, towardO = dot(wo, n * (2.0f * dI) - wi) >= g.cosGamma;
        totalI += fmaxf(0.0f, dI);
        if (towardI || towardO) {
            const float3 colour = glitterFlakeColor(g.tables, id, g.baseColors[i % g.macroCount], g.variation);
            if (towardI) { kO += fmaxf(0.0f, dO); cO += colour * fmaxf(0.0f, dO); }
            if (towardO) { kI += fmaxf(0.0f, dI); cI += colour * fmaxf(0.0f, dI); }
        }
    }
    if (!(totalI > 0.0f)) return vec(0.0f);
    float3 m = wo + wi;
    const float lengthM = length(m);
    if (!(lengthM > 0.001f)) return vec(0.0f);
    m = m * (1.0f / lengthM);
    if (!glitterZero(kO)) cO = cO * (1.0f / kO);
    if (!glitterZero(kI)) cI = cI * (1.0f / kI);
    const float count = float(g.micro);
    const float cosNI = fminf(wi.z, 1.0f - 1e-6f), cosNO = fminf(wo.z, 1.0f - 1e-6f), cosMI = dot(m, wi);
    if (cosNI <= 1e-6f || cosNO <= 1e-6f || cosMI <= 1e-6f) return vec(0.0f);
    const float cone = 2.0f * ML_PI * (1.0f - g.cosGamma);
    pdf = kO / (cone * g.totalO);
    const float3 colour = (cO + cI) * 0.5f;
    const float3 clamped = make_float3(fminf(colour.x, 0.999f), fminf(colour.y, 0.999f), fminf(colour.z, 0.999f));
    return glitterFresnel(clamped, cosMI) * (0.5f * (kO / count + kI / count) / cone * glitterGeometry(cosNO, cosNI, g.randomness) / cosNO);
}
// bsdf * cosine of all the glitter lobes, their weights in, and the density with which glitterSample draws wi.
ML_INLINE float3 glitterEval(const GlitterLobes& g, float3 wo, float3 wi, float& pdf) {
    float3 value = vec(0.0f);
    pdf = 0.0f;
    float lobePdf;
    // The flakes' GGX lobes and the average's (slot 4) in one loop, not unrolled: one copy of the lobe where evalBsdf is
    // inlined, which OptiX takes the longer to compile for each.
    #pragma unroll 1
    for (unsigned i = 0; i < 5; ++i) {
        const bool average = i == 4;
        if (average ? !(g.averageWeight > 0.0f) : i >= g.flakes) continue;
        value += glitterGgx(average ? make_float3(0.0f, 0.0f, 1.0f) : g.flakeNormal[i], average ? g.averageColor : g.flakeColor[i],
                            average ? g.averageAlpha : g.flakeAlpha[i], wo, wi, lobePdf) * (average ? g.averageWeight : g.flakeWeight[i]);
        pdf += (g.pick[i] - (i ? g.pick[i - 1] : 0.0f)) * lobePdf;
    }
    if (g.micro) {
        value += glitterFlakeSet(g, wo, wi, lobePdf) * g.microWeight;
        pdf += (g.pick[5] - g.pick[4]) * lobePdf;
    }
    return value;
}
// A direction drawn from the glitter lobes, one chosen by its share: a GGX lobe's visible normals about its own normal (the
// surface's where the flake faces away from the view), or a stochastic flake, chosen by how squarely it faces the view, and
// a direction in the cone about its mirror direction (StochasticFlakesBsdfLobe_sample).
ML_INLINE float3 glitterSample(const GlitterLobes& g, float3 wo, float u1, float u2, float choice) {
    unsigned lobe = 0;
    while (lobe < 5 && choice >= g.pick[lobe]) ++lobe;
    if (lobe == 5) {
        float cdf = 0.0f, previous = 0.0f;
        float3 reflection = make_float3(0.0f, 0.0f, 1.0f);
        const float inverse = 1.0f / g.totalO;
        #pragma unroll 1
        for (unsigned i = 0; i < g.micro; ++i) {
            const float3 n = glitterNormal(g.tables, g.turn, g.ids[g.macroCount + i]);
            const float d = dot(n, wo);
            previous = cdf;
            cdf += fmaxf(0.0f, d) * inverse;
            reflection = n * (2.0f * d) - wo;
            if (u1 < cdf) break;
        }
        const float remapped = cdf > previous ? clamp((u1 - previous) / (cdf - previous), 0.0f, 1.0f) : 0.5f;
        // sampleLocalSphericalCapUniform about the mirror direction
        const float cosTheta = fminf(1.0f - remapped * (1.0f - g.cosGamma), 1.0f), sinTheta = sqrtf(fmaxf(0.0f, 1.0f - cosTheta * cosTheta));
        const float phi = 2.0f * ML_PI * u2;
        return Frame(normalize(reflection)).toWorld(make_float3(sinTheta * cosf(phi), sinTheta * sinf(phi), cosTheta));
    }
    const bool average = lobe == 4;
    const float3 n = average ? make_float3(0.0f, 0.0f, 1.0f) : g.flakeNormal[lobe];
    const Frame drawn(dot(n, wo) > 0.0f ? n : make_float3(0.0f, 0.0f, 1.0f));
    const float3 h = sampleFacet(average ? g.averageAlpha : g.flakeAlpha[lobe], drawn.toLocal(wo), u1, u2);
    return reflectAbout(wo, drawn.toWorld(h));
}
#endif

// How the reflective lobes share the samples: specular against diffuse, and the coat's part
// of the specular samples.
struct Lobes {
    float specular;
    float coat;
    float back;     // the share of the diffuse samples that go through to the far side
    float sheen;    // the share of the others that lean towards the side the view comes from, for the fuzz
#if ML_GLITTER_CODE
    float glitter;  // the share of the specular samples (those not the coat's) that MoonRay's glitter takes
#endif
};
ML_INLINE Lobes lobeWeights(const Surface& s, float3 wo) {
    const float fuzz = underFuzz(s, wo);
    const float coat = s.coat * dielectricFresnel(wo.z, COAT_IOR) * fuzz;
    float specular = luminance(specularFresnel(s, throughCoat(s, wo).z)) * underCoat(s, wo) * fuzz;
#if ML_GLITTER_CODE
    // MoonRay's glitter is sampled with the specular, over it: the share of those samples it takes (Lobes::glitter).
    float glitter = 0.0f;
    if (s.glitter) {
        glitter = s.glitter->energy * (s.glitter->physical ? underCoat(s, wo) : 1.0f) * fuzz;
        specular = specular * s.glitter->keep + glitter;
    }
#endif
    const float sheen = s.fuzz > 0.0f ? luminance(s.fuzzColor) * s.fuzz * velvetAlbedo(wo.z, s.fuzzRoughness) : 0.0f;
    const float front = luminance(diffuseColor(s, wo)) + sheen;
    const float behind = s.passes ? luminance(backColor(s, wo)) : 0.0f;
    const float diffuse = front + behind;
    Lobes lobes;
    lobes.back = behind > 0.0f ? behind / diffuse : 0.0f;
    lobes.sheen = front > 0.0f ? sheen / front : 0.0f;
    lobes.coat = coat + specular > 0.0f ? coat / (coat + specular) : 0.0f;
    lobes.specular = s.matte ? 0.0f : diffuse <= 0.0f ? 1.0f : clamp((coat + specular) / (coat + specular + diffuse), 0.1f, 0.9f);
    if (s.toonSpecular) {
        // A toon highlight is found from the lights alone, as MoonRay finds it: no sample is spent looking for it.
        lobes.coat = coat > 0.0f ? 1.0f : 0.0f;
        lobes.specular = s.matte || coat <= 0.0f ? 0.0f : diffuse <= 0.0f ? 1.0f : clamp(coat / (coat + diffuse), 0.1f, 0.9f);
    }
#if ML_GLITTER_CODE
    lobes.glitter = specular > 0.0f ? glitter / specular : 0.0f;
#endif
    return lobes;
}

// bsdf * cosine of the diffuse and of the mirror-like lobes for local directions (z is the
// shading normal), and the density with which each group's own sampling would have chosen wi.
struct BsdfEval {
    float3 diffuse, specular;
    float diffusePdf, specularPdf;
    // A toon highlight, which only the lights' own samples find. MoonRay still gives it a density, as if a sample
    // could have found it, and weighs the lights' samples by that: a broad light then gives it little, a small
    // one nearly all.
    float3 toon;
    float toonPdf;
#if ML_GLITTER_CODE
    float3 flakes;  // the part of specular that MoonRay's glitter reflects (Keep Metallic Flakes sets its light apart)
#endif
};
ML_INLINE float powerHeuristic(float a, float b);
ML_INLINE float hairLongitudinal(float variance, float sinI, float cosI, float sinO, float cosO);
// What a light's sample is worth at a surface, over the density it was drawn with: the lobes that a sample of the
// surface could have found as well, and a toon highlight.
ML_INLINE float3 litBy(const BsdfEval& e, float surfacePdf, float lightPdf) {
    float3 found = (e.diffuse + e.specular) * (powerHeuristic(lightPdf, surfacePdf) / lightPdf);
    if (e.toonPdf > 0.0f) found += e.toon * (powerHeuristic(lightPdf, e.toonPdf) / lightPdf);
    // A highlight no sample of the surface could have found (a hair toon's where its fibre reflects nothing): the light's.
    else found += e.toon * (1.0f / lightPdf);
    return found;
}
// The diffuse share of a light's sample (litBy): each colour's diffuse part over the whole.
#if ML_GLITTER_CODE
// The glitter's share of a light's sample (litBy), each colour's: what Keep Metallic Flakes sets apart.
ML_INLINE float3 flakePartOf(const BsdfEval& e, float surfacePdf, float lightPdf, float3 found) {
    const float3 f = e.flakes * (powerHeuristic(lightPdf, surfacePdf) / lightPdf);
    return make_float3(found.x > 0.0f ? f.x / found.x : 0.0f, found.y > 0.0f ? f.y / found.y : 0.0f, found.z > 0.0f ? f.z / found.z : 0.0f);
}
#endif
ML_INLINE float3 diffusePartOf(const BsdfEval& e, float surfacePdf, float lightPdf, float3 found) {
    const float3 d = e.diffuse * (powerHeuristic(lightPdf, surfacePdf) / lightPdf);
    return make_float3(found.x > 0.0f ? d.x / found.x : 0.0f, found.y > 0.0f ? d.y / found.y : 0.0f, found.z > 0.0f ? d.z / found.z : 0.0f);
}
// How far the fuzz's samples lean (sampleSheen): not at all seen face on, where the fuzz is even all round, and
// more the more the view is from the side.
ML_INLINE float sheenLean(float3 wo) { return 0.9f * sqrtf(fmaxf(0.0f, 1.0f - wo.z * wo.z)); }
ML_INLINE float sheenPdf(float3 wo, float3 wi) {
    const float across = sqrtf((wo.x * wo.x + wo.y * wo.y) * (wi.x * wi.x + wi.y * wi.y));
    const float cosine = across > 1e-12f ? (wo.x * wi.x + wo.y * wi.y) / across : 0.0f;
    return wi.z / ML_PI * (1.0f + sheenLean(wo) * cosine);
}
// Surface::ownDiffuse, where the diffuse is the plain one (not passing light through, not a toon's).
ML_INLINE bool ownDiffuse(const Surface& s) { return s.ownDiffuse && !s.passes && !s.toonDiffuse; }
ML_INLINE BsdfEval evalBsdf(const Surface& s, const Lobes& lobes, float3 wo, float3 wi) {
    BsdfEval e;
    e.diffuse = e.specular = e.toon = vec(0.0f);
#if ML_GLITTER_CODE
    e.flakes = vec(0.0f);
#endif
    e.diffusePdf = e.specularPdf = e.toonPdf = 0.0f;
    if (wo.z <= 0.0f) return e;
    if (wi.z <= 0.0f) {
        if (ownDiffuse(s)) {
            // Past the turned normal's side, on the face's: the diffuse alone (the highlights' samples there are not used).
            const float c = dot(s.diffuseNormal, wi);
            if (c > 0.0f) {
                e.diffuse = diffuseColor(s, wo) * (c / ML_PI);
                e.diffusePdf = (1.0f - lobes.sheen) * c / ML_PI;
            }
            return e;
        }
        // From behind, only the diffuse light that passes through.
        if (s.passes) {
            e.diffuse = backColor(s, wo) * (-wi.z / ML_PI);
            e.diffusePdf = lobes.back * -wi.z / ML_PI;
        }
        return e;
    }
    const float3 h = normalize(wo + wi);
    const float cosine = dot(wo, h);
    float passed = 1.0f;    // what the highlights let through to what is under them
    // Under a coat that bends, the highlight is worked out between the view and the light bent into the coat (uo, ui),
    // and its spread widened on the way back out by MoonRay's factor: the light's cosine outside over inside, over the
    // coat's index squared (squeeze). Its samples are drawn the same way (sampling the glossy lobe in the path).
    float3 uo = wo, ui = wi;
    float squeeze = 1.0f;
    bool under = true;
    if (coatBends(s)) {
        bool seenO, seenI;
        uo = bendAbout(wo, s.coatNormal, 1.0f / COAT_IOR, seenO);
        ui = bendAbout(wi, s.coatNormal, 1.0f / COAT_IOR, seenI);
        under = seenO && seenI;
        squeeze = dot(s.coatNormal, wi) / fmaxf(dot(s.coatNormal, ui), 0.01f) / (COAT_IOR * COAT_IOR);
    }
    under = under && uo.z > 0.0f && ui.z > 0.0f;
    const float3 uh = normalize(uo + ui);
    const float underCosine = dot(uo, uh);
    // MoonRay's iridescence: the specular lobe's or the coat's reflection multiplied by its colour at its own half vector,
    // the specular's as seen under the coat.
    float3 shine = vec(1.0f), coatShine = vec(1.0f);
    if (ML_HAS(FEATURE_IRIDESCENCE) && s.iridescence) {
        if (s.iridescence->coat) coatShine = iridescenceTint(*s.iridescence, cosine);
        else shine = iridescenceTint(*s.iridescence, underCosine);
    }
    if (s.toonSpecular) {
        // MoonRay's toon highlights (BsdfToon.cc): one, or a hair toon's up to three, each found from the lights alone,
        // each under the ones before it.
        for (unsigned k = 0; k <= s.toon->more; ++k) {
            const DeviceToon& toon = s.toon[k];
            const float3 tint = make_float3(toon.tint[0], toon.tint[1], toon.tint[2]) * passed;
            passed *= toonPass(toon, wo.z);
            if (toon.model == TOON_HAIR) {
                // MoonRay's Toon_Hair: a hair fibre's first reflection (R) worked out as MoonRay's hair does it, with no
                // tilt and no Fresnel (MoonRay gives its Fresnel to the highlight around it, not to this reflection), and
                // the ramp read at how bright that is.
                const float3 along = s.toonAlong;
                const float sinO = clamp(dot(wo, along), -1.0f, 1.0f), sinI = clamp(dot(wi, along), -1.0f, 1.0f);
                if (fabsf(sinI) >= 1.0f - 1e-6f) continue;
                const float cosO = sqrtf(fmaxf(0.0f, 1.0f - sinO * sinO)), cosI = sqrtf(fmaxf(0.0f, 1.0f - sinI * sinI));
                const float3 flatO = wo - along * sinO, flatI = wi - along * sinI;
                const float lengths = length(flatO) * length(flatI);
                const float cosPhi = lengths > 1e-12f ? clamp(dot(flatO, flatI) / lengths, -1.0f, 1.0f) : 1.0f;
                const float around = fmaxf(0.0f, 0.25f * sqrtf(fmaxf(0.0f, 0.5f * (1.0f + cosPhi))));
                const float m = hairLongitudinal(toon.variance, sinI, cosI, sinO, cosO);
                const float bright = luminance(tint) * m * around;
                const float ramp = toon.specular[toonStep(bright)];
                e.toon += tint * (ramp * toon.intensity / ML_PI);
                e.toonPdf += m * around;
                continue;
            }
            // A surface's: a ramp over how far the reflected light is from the eye, by an approximation of the angle
            // that MoonRay uses, times the surface's reflection seen from the eye.
            const float toward = clamp(wo.z * wi.z - wo.x * wi.x - wo.y * wi.y, 0.0f, 1.0f);
            const float theta = powf(1.0f - toward, 0.56f);
            if (theta > 0.0f) {
                const float x = theta / toon.specularScale;
                const float ramp = x > 1.0f ? toon.specularBeyond : toon.specular[toonStep(x)];
                const float3 seen = toon.plain ? lerp(vec(1.0f), vec(dielectricFresnel(wo.z, 1.5f) * toon.level), toon.blend)
                                               : lerp(vec(s.specular), specularFresnel(s, wo.z) * toon.level, toon.blend);
                e.toon += tint * seen * (ramp * toon.intensity * underCoat(s, wo) / ML_PI);
                e.toonPdf += ramp / (2.0f * ML_PI);
            }
        }
    } else
    if (!under) {
        // Seen through the coat, the view or the light does not reach what is under it: no highlight.
    } else if (s.beckmann) {
        // Sampled from the distribution of facets itself, so its density follows the half vector.
        const float d = beckmannD(s.alphaX, s.alphaY, uh);
        e.specular = specularFresnel(s, underCosine) * shine * (underCoat(s, wo) * squeeze * d * beckmannG1(s.alphaX, s.alphaY, uo)
                                                        * beckmannG1(s.alphaX, s.alphaY, ui) / (4.0f * uo.z));
        e.specularPdf = (1.0f - lobes.coat) * squeeze * d * uh.z / (4.0f * fmaxf(underCosine, 1e-6f));
    } else {
        const float d = ggxD(s.alpha, uh.z), g1o = smithG1(s.alpha, uo.z), g1i = smithG1(s.alpha, ui.z);
        e.specular = specularFresnel(s, underCosine) * shine * (underCoat(s, wo) * squeeze * d * g1o * g1i / (4.0f * uo.z));
        e.specularPdf = (1.0f - lobes.coat) * squeeze * g1o * d / (4.0f * uo.z);
    }
    if (!s.toonSpecular) {
        const float broad = broadShare(s);
        if (s.specularThrough && !s.beckmann) {
            // A sample the coat turned back is passed through as MoonRay's UnderClearcoatBsdfLobe::sample passes it (its
            // total internal reflection, mPassThroughTIRWhenSampling, on in DwaBaseMaterial): the highlight's value where
            // it was drawn, beneath the coat, and its density there, both by the coat's change of variables (the cosines
            // being one, its index squared, over), so that it carries the highlight's own weight. Evaluated as if it had
            // come in from outside, bent into the coat once more, it carried more than that: a coated red paint 3%
            // brighter than MoonRay's (1.031) where the same paint without its highlight matched.
            const float3 under_ = s.specularUnder;
            const float3 hu = normalize(uo + under_);
            const float through = 1.0f / (COAT_IOR * COAT_IOR);
            const float d = ggxD(s.alpha, hu.z), g1o = smithG1(s.alpha, uo.z), g1i = smithG1(s.alpha, under_.z);
            e.specular = (specularFresnel(s, dot(uo, hu)) * (d * g1o * g1i / (4.0f * uo.z)) + multipleScattering(s, uo, under_))
                       * shine * (underCoat(s, wo) * through);
            e.specularPdf = (1.0f - lobes.coat) * (1.0f - broad) * through * g1o * d / (4.0f * uo.z);
            e.diffuse = e.toon = vec(0.0f);
            e.diffusePdf = e.toonPdf = 0.0f;
#if ML_GLITTER_CODE
            if (s.glitter) { e.specular = e.specular * s.glitter->keep; e.specularPdf *= 1.0f - lobes.glitter; }
#endif
            return e;
        }
        if (under) e.specular += multipleScattering(s, uo, ui) * shine * (underCoat(s, wo) * squeeze);
        e.specularPdf = e.specularPdf * (1.0f - broad) + (1.0f - lobes.coat) * broad * wi.z / ML_PI;
    }
#if ML_GLITTER_CODE
    if (s.glitter) {
        // MoonRay's glitter: its lobes under the coat, seen through it as the specular is (uo, ui), over the specular,
        // which keeps what they leave, as the diffuse does (entering).
        const GlitterLobes& g = *s.glitter;
        e.specular = e.specular * g.keep;
        e.specularPdf = e.specularPdf * (1.0f - lobes.glitter);
        if (under || s.glitterThrough) {
            // A sample the coat turned back is passed through as MoonRay's UnderClearcoatBsdfLobe::sample passes it (its
            // total internal reflection, mPassThroughTIRWhenSampling): the glitter's value where it was drawn, beneath the
            // coat, alone, and its density there by the coat's change of variables (its index squared, over). Flakes a
            // grazing view sees tilted away went black without it, where MoonRay's catch the light. One call for both,
            // so that the glitter is one copy of code here.
            float glitterPdf;
            e.flakes = glitterEval(g, uo, s.glitterThrough ? s.glitterUnder : ui, glitterPdf)
                     * ((g.physical ? underCoat(s, wo) : 1.0f) * (s.glitterThrough ? underFuzz(s, wo) : squeeze));
            if (s.glitterThrough) {
                e.specular = e.flakes;
                e.diffuse = e.toon = vec(0.0f);
                e.specularPdf = (1.0f - lobes.coat) * lobes.glitter * glitterPdf / (COAT_IOR * COAT_IOR);
                e.diffusePdf = e.toonPdf = 0.0f;
                return e;
            }
            e.specular += e.flakes;
            e.specularPdf += (1.0f - lobes.coat) * lobes.glitter * squeeze * glitterPdf;
        }
    }
#endif
    if (s.coat > 0.0f) {
        // About the coat's own normal, which its maps may tilt less than the surface's.
        const float3 cn = s.coatNormal;
        const float co = dot(cn, wo), ci = dot(cn, wi), ch = dot(cn, h);
        if (co > 0.0f && ci > 0.0f && ch > 0.0f) {
            const float cd = ggxD(s.coatAlpha, ch), cg1o = smithG1(s.coatAlpha, co), cg1i = smithG1(s.coatAlpha, ci);
            e.specular += coatShine * (s.coat * dielectricFresnel(cosine, COAT_IOR) * cd * cg1o * cg1i / (4.0f * co));
            e.specularPdf += lobes.coat * cg1o * cd / (4.0f * co);
        }
    }
    // Diffuse light falls on the surface's own smoothed normal; only reflections use the bent one.
    if (s.toonDiffuse) {
        // MoonRay's toon diffuse: the surface's colour times the ramp's, by how far the light is from straight on,
        // and no falling off with the angle besides. A half of what a white surface would send back at most.
        const float x = (1.0f - dot(s.diffuseNormal, wi)) / s.toon->diffuseScale;
        const unsigned step = toonStep(x);
        const float3 ramp = x > 1.0f ? vec(s.toon->diffuseBeyond)
                                     : make_float3(s.toon->diffuse[step * 3], s.toon->diffuse[step * 3 + 1], s.toon->diffuse[step * 3 + 2]);
        const float3 banded = ramp * s.albedo;
        const float3 colour = make_float3(clamp(banded.x, 0.0f, 1.0f), clamp(banded.y, 0.0f, 1.0f), clamp(banded.z, 0.0f, 1.0f)) * s.frontKeep;
        e.diffuse = colour * coatBounces(s, wo, colour) * (entering(s, wo) * (1.0f - s.transmission) * s.diffuseScale / (2.0f * ML_PI));
    } else
    e.diffuse = diffuseColor(s, wo) * (fmaxf(0.0f, dot(s.diffuseNormal, wi)) / ML_PI);
    e.diffuse = e.diffuse * passed;
    if (s.fuzz > 0.0f) {
        // The fuzz is over everything: the highlights and the coat lose what it reflects (the diffuse already has, in
        // entering), and it is found by the diffuse lobe's samples, which are drawn by the cosine as its own are.
        const float kept = underFuzz(s, wo);
        e.specular = e.specular * kept;
        e.toon = e.toon * kept;
#if ML_GLITTER_CODE
        e.flakes = e.flakes * kept;
#endif
        e.diffuse += fuzzLobe(s, wo, wi);
    }
    e.diffusePdf = (1.0f - lobes.back) * ((1.0f - lobes.sheen) * (ownDiffuse(s) ? fmaxf(dot(s.diffuseNormal, wi), 0.0f) : wi.z) / ML_PI
                                          + lobes.sheen * sheenPdf(wo, wi));
    return e;
}

ML_INLINE float3 sampleDiffuse(float u1, float u2) {
    const float r = sqrtf(u1), phi = 2.0f * ML_PI * u2;
    return make_float3(r * cosf(phi), r * sinf(phi), sqrtf(fmaxf(0.0f, 1.0f - u1)));
}
// The fuzz's own samples: by the cosine as the diffuse's, but round the normal they lean towards the side the view
// comes from, where MoonRay's fuzz is brightest, by (1 + lean cos(azimuth from the view's)) / 2 pi.
ML_INLINE float3 sampleSheen(float3 wo, float u1, float u2) {
    const float lean = sheenLean(wo), target = 2.0f * ML_PI * u2 - ML_PI;
    // The azimuth's distribution, d + lean sin d, turned round by Newton's method from the even guess.
    float d = target;
    for (int i = 0; i < 8; ++i) d = clamp(d - (d + lean * sinf(d) - target) / (1.0f + lean * cosf(d)), -ML_PI, ML_PI);
    const float azimuth = atan2f(wo.y, wo.x) + d, r = sqrtf(u1);
    return make_float3(r * cosf(azimuth), r * sinf(azimuth), sqrtf(fmaxf(0.0f, 1.0f - u1)));
}

// A microfacet normal seen from wo: visible normal sampling (Heitz 2018).
ML_INLINE float3 sampleFacet(float alpha, float3 wo, float u1, float u2) {
    const float3 vh = normalize(make_float3(alpha * wo.x, alpha * wo.y, wo.z));
    const float lengthSquared = vh.x * vh.x + vh.y * vh.y;
    const float3 t1 = lengthSquared > 0.0f ? make_float3(-vh.y, vh.x, 0.0f) * (1.0f / sqrtf(lengthSquared))
                                           : make_float3(1.0f, 0.0f, 0.0f);
    const float3 t2 = cross(vh, t1);
    const float r = sqrtf(u1), phi = 2.0f * ML_PI * u2, blend = 0.5f * (1.0f + vh.z);
    const float a = r * cosf(phi);
    const float b = (1.0f - blend) * sqrtf(fmaxf(0.0f, 1.0f - a * a)) + blend * r * sinf(phi);
    const float3 nh = t1 * a + t2 * b + vh * sqrtf(fmaxf(0.0f, 1.0f - a * a - b * b));
    return normalize(make_float3(alpha * nh.x, alpha * nh.y, fmaxf(0.0f, nh.z)));
}
// A facet drawn from the Beckmann distribution: a slope of unit width, stretched along each axis.
ML_INLINE float3 sampleBeckmann(float alphaX, float alphaY, float u1, float u2) {
    const float slope = sqrtf(-logf(fmaxf(1e-12f, 1.0f - u1))), phi = 2.0f * ML_PI * u2;
    return normalize(make_float3(alphaX * slope * cosf(phi), alphaY * slope * sinf(phi), 1.0f));
}

// MoonRay's dispersion: each refraction picks red, green or blue, bends by that colour's index
// and carries only that colour. The Abbe number spreads the indices around the green one.
ML_INLINE float spectralIor(float ior, float abbe, float u, float3& tint) {
    tint = vec(1.0f);
    if (abbe <= 0.0f) return ior;
    const float blue = (ior - 1.0f) / (2.0f * abbe) + ior, red = 2.0f * ior - blue;
    if (u < 0.35f) { tint = make_float3(1.0f / 0.35f, 0.0f, 0.0f); return fmaxf(red, 1.0001f); }
    if (u < 0.7f) { tint = make_float3(0.0f, 1.0f / 0.35f, 0.0f); return ior; }
    tint = make_float3(0.0f, 0.0f, 1.0f / 0.3f);
    return fmaxf(blue, 1.0001f);
}
ML_INLINE float3 reflectAbout(float3 wo, float3 h) { return h * (2.0f * dot(wo, h)) - wo; }
// A facet for rough refraction, as MoonRay's TransmissionCookTorranceBsdfLobe draws it whatever the material's specular
// model: Beckmann's distribution of its width (GGX's sharper peak left a checker plain through rough glass that MoonRay
// blurs away, interactions soak 2026-12-03). One that faces away from wo, rare at these widths, passes straight on.
ML_INLINE float3 sampleThroughFacet(float alpha, float3 wo, float u1, float u2) {
    const float3 h = sampleBeckmann(alpha, alpha, u1, u2);
    return dot(wo, h) > 0.0f ? h : make_float3(0.0f, 0.0f, 1.0f);
}

// Bends wo through a facet from index etaI into etaT; false when the light is reflected back.
ML_INLINE bool refractThrough(float3 wo, float3 h, float etaI, float etaT, float3& wi) {
    const float eta = etaI / etaT, cosine = dot(wo, h);
    const float cosSquaredT = 1.0f - eta * eta * (1.0f - cosine * cosine);
    if (cosSquaredT <= 0.0f) return false;
    wi = h * (eta * cosine - sqrtf(cosSquaredT)) - wo * eta;
    return true;
}

ML_INLINE float powerHeuristic(float a, float b) {
    return a * a / (a * a + b * b);
}

// MoonRay scales down any single light sample brighter than its clamping value once the path
// has scattered off something rough, which is what keeps caustics from sparkling.
ML_INLINE float3 clampSample(float3 contribution, bool scattered) {
    const float brightest = maxComponent(contribution);
    return scattered && params.sampleClamp > 0.0f && brightest > params.sampleClamp
        ? contribution * (params.sampleClamp / brightest) : contribution;
}

// ---- Programs ----------------------------------------------------------------------------------

// Where a shadow ray starts. A toon lit by its smooth normals starts from the smooth surface, and is moved off it along
// its smooth normal, towards the light: moved off its face towards the side the ray leaves from, as other surfaces are,
// it would start below the face wherever the light is behind the face and the lift is less than that, near a row of
// corners, and the faces beside it would shadow it in a thin line.
ML_INLINE float3 shadowFrom(const Surface& surface, float3 p, float3 lift, float3 ng, float3 ns, float3 direction) {
    // A ribbon strand, MoonRay's default: its point is on its middle line, as MoonRay's flat ribbon has it, and the ray
    // starts 1.5 radii along, as MoonRay's next ray from a curve does (LineSegments: the epsilon hint 1.5 x the curve's
    // radius), past the strand itself and whatever touches it. From the tube's near side the shadow ray crossed the
    // whole tube when the light was behind it, and met the fibres beside it: fur shadowed itself, 0.61 of MoonRay in
    // direct light (geometry sweep, fur 0.15; the fur keeps 15% of its unshadowed light in MoonRay).
    if (surface.strandRadius > 0.0f) return surface.strandCentre + direction * (surface.strandRadius * 1.5f);
    // A rounded edge's turned side: clear of the hard corner, whose face turned from a light past the edge it would else
    // shadow (a dark band along every edge).
    if (surface.rounded && dot(direction, surface.roundN) > 0.0f) return offsetOrigin(surface.roundFrom, surface.roundN, direction);
    if (!surface.smoothToon) return offsetOrigin(p, ng, direction);
    return offsetOrigin(shadowStart(p, lift, ng, ns, direction), ns, direction);
}

// Where a ray leaving a surface starts: off it towards the side it leaves (offsetOrigin), or, on a rounded edge's turned
// side, clear of the hard corner (Surface::roundFrom).
ML_INLINE float3 leaveFrom(const Surface& s, float3 p, float3 ng, float3 direction) {
    if (s.rounded && dot(direction, s.roundN) > 0.0f) return offsetOrigin(s.roundFrom, s.roundN, direction);
    return offsetOrigin(p, ng, direction);
}

// The diffuse lobes alone (only 1) or the glossy ones (only 2), for a light pass; 0 all.
ML_INLINE BsdfEval onlyLobes(BsdfEval e, unsigned only) {
    if (only == 1) { e.specular = make_float3(0.0f, 0.0f, 0.0f); e.toon = make_float3(0.0f, 0.0f, 0.0f); }
#if ML_GLITTER_CODE
    if (only == 1) e.flakes = make_float3(0.0f, 0.0f, 0.0f);
#endif
    else if (only == 2) e.diffuse = make_float3(0.0f, 0.0f, 0.0f);
    return e;
}

// A light's kinds of rays it is hidden from (HIDDEN_FROM_*), and the lobes its samples may light as onlyLobes takes them
// (0 all, 1 diffuse, 2 glossy), within those a light pass asks for (only): 3 where none may.
// A ray termination light (LIGHT_TERMINATOR, scene form 'i') is hidden from every ray: MoonRay's lights' samples and
// scattered rays leave it out; it lights only where a transmission path ends (terminatorLight).
ML_INLINE unsigned hiddenOf(const DeviceLight& light) {
    return (light.pad & LIGHT_TERMINATOR) ? 63u : (light.pad >> LIGHT_HIDDEN_SHIFT) & 63u;
}
ML_INLINE unsigned hiddenOf(const DeviceDistantLight& light) { return (light.hidden & LIGHT_TERMINATOR) ? 63u : light.hidden & 63u; }
// A light's hidden bits as a light sample from behind the surface takes them (scene form 'i'): its diffuse share is
// diffuse transmission (visible_diffuse_transmission), its glossy share a rough refraction (visible_glossy_transmission).
ML_INLINE unsigned behindOf(unsigned hidden, bool behind) {
    if (!behind) return hidden;
    return (hidden & ~(HIDDEN_FROM_DIFFUSE | HIDDEN_FROM_REFLECTED)) | ((hidden & HIDDEN_FROM_DIFFUSE_THROUGH) ? HIDDEN_FROM_DIFFUSE : 0u)
           | ((hidden & HIDDEN_FROM_THROUGH) ? HIDDEN_FROM_REFLECTED : 0u);
}
ML_INLINE unsigned visibleLobes(unsigned only, unsigned hidden) {
    const bool diffuse = !(hidden & HIDDEN_FROM_DIFFUSE), glossy = !(hidden & HIDDEN_FROM_REFLECTED);
    if (!diffuse && !glossy) return 3u;
    const unsigned allowed = diffuse && glossy ? 0u : diffuse ? 1u : 2u;
    if (!only || !allowed || allowed == only) return only ? only : allowed;
    return 3u;
}
// How much of a light a ray finds by its kind: a mirror's or a refraction's all or none, a rough surface's the shares of
// its diffuse and glossy lobes (glossyShare) that may see it.
// A light's hidden bits as a ray off a mirror lobe meets it: its Visible Mirror Reflection where the glossy share is read
// (seenBy), for a mirror's bounce is not sharp in that sense (MIS weighs it as a sampled lobe). Before, the glossy switch
// stood for it and Visible Mirror Reflection did nothing (soak lights, dw_mirror_lobe, 2026-12-01).
// A light's hidden bits as a refraction through a rough surface meets it (scene form 'i'): its glossy transmission
// switch, where a smooth refraction's is its mirror transmission switch (seenBy).
ML_INLINE unsigned offThrough(unsigned hidden, bool rough) {
    if (!rough) return hidden;
    return (hidden & ~HIDDEN_FROM_MIRROR_THROUGH) | ((hidden & HIDDEN_FROM_THROUGH) ? HIDDEN_FROM_MIRROR_THROUGH : 0u);
}
ML_INLINE unsigned offMirror(unsigned hidden, bool viaMirror) {
    if (!viaMirror) return hidden;
    return (hidden & ~HIDDEN_FROM_REFLECTED) | ((hidden & HIDDEN_FROM_MIRROR) ? HIDDEN_FROM_REFLECTED : 0u);
}
ML_INLINE float3 seenBy(unsigned hidden, bool sharp, unsigned seen, float3 glossyShare) {
    if (!hidden) return make_float3(1.0f, 1.0f, 1.0f);
    if (sharp) {
        // A sharp reflection is a mirror's (visible_mirror_reflection), apart from a glossy one.
        // A smooth refraction's is visible_mirror_transmission (scene form 'i'; before it, the glossy one stood for both).
        const unsigned kind = seen == SEEN_REFLECTED ? HIDDEN_FROM_MIRROR : seen == SEEN_THROUGH ? HIDDEN_FROM_MIRROR_THROUGH : HIDDEN_FROM_DIFFUSE;
        const float open = (hidden & kind) ? 0.0f : 1.0f;
        return make_float3(open, open, open);
    }
    const float diffuse = (hidden & HIDDEN_FROM_DIFFUSE) ? 0.0f : 1.0f, glossy = (hidden & HIDDEN_FROM_REFLECTED) ? 0.0f : 1.0f;
    return (make_float3(1.0f, 1.0f, 1.0f) - glossyShare) * diffuse + glossyShare * glossy;
}

// Next event estimation at one surface point: the environment, the distant lights, then the
// local lights. weight is the path's weight on arriving at the surface. tally, for a shadow catcher: what its light
// samples bring unshadowed and unclamped ([0]), and what of that their shadow rays let through ([1]).
ML_INLINE float3 directLight(const Surface& surface, const Lobes& lobes, float3 wo, const Frame& frame,
                             float3 p, float3 ng, float3 weight, bool lit, Seed& seed, float3 lift = make_float3(0.0f, 0.0f, 0.0f),
                             unsigned set = 0, unsigned only = 0, float3* diffuseShare = nullptr, float2* shaded = nullptr,
                             float3* tally = nullptr
#if ML_GLITTER_CODE
                             , float3* flakeShare = nullptr
#endif
                             ) {
    const DeviceDistantLight* distantLights = reinterpret_cast<const DeviceDistantLight*>(params.distantLights);
    // The side a light must be on: a rounded edge's turned side (Surface::roundN), else the face's.
    const float3 facing = surface.rounded ? surface.roundN : ng;
    const DeviceLight* lights = reinterpret_cast<const DeviceLight*>(params.lights);
    float3 radiance = vec(0.0f);
    // One loop over every sample of a light, in the order of the numbers drawn: the environment (with a portal in the
    // scene it is sampled through it, as one of the lights; with the environments split by the rays that see them,
    // params.envSplit, the diffuse lobes lit by what diffuse light sees and the glossy ones by what reflections see, each
    // sampled by its own map), then each distant light, then the lights picked (all, or one). The BSDF, the shadow ray and
    // what is added up are written once for all three: written for each, they were three copies of the most costly code
    // in the kernel, inlined where directLight is, which OptiX took the longer to compile.
    const unsigned envParts = !params.envPortal && reaches(set, 0) ? (params.envSplit ? 2u : 1u) : 0u;
    const unsigned distantEnd = envParts + params.distantLightCount;
    unsigned firstLight = 0, lampCount = 0;
    for (unsigned k = 0;; ++k) {
        if (k == distantEnd) {
            firstLight = params.lightPick ? pickLight(lights, params.lightCount, rnd(seed)) : 0;
            lampCount = params.lightPick ? 1u : params.lightCount;
        }
        if (k >= distantEnd && k - distantEnd >= lampCount) break;
        float3 toLight, emitted;
        float lightPdf, reach = 1e16f, near = 0.0f;
        unsigned lobesHere;
        // A light no ray off the surface can meet (a Modo Mesh Light's shape, which is no surface: hitLightShape leaves
        // mesh lights to their objects, and it has none) is found by this sample alone, which then counts whole.
        bool lightOnly = false;
        if (k < envParts) {
            lobesHere = params.envSplit ? k + 1 : only;
            if (params.envSplit && only && only != lobesHere) continue;
            toLight = sampleEnv(rnd(seed), rnd(seed), lightPdf, k ? reflectedEnv() : diffuseEnv());
            if (!(lightPdf > 0.0f && (surface.passes || surface.smoothToon || dot(facing, toLight) > 0.0f))) continue;
        } else if (k < distantEnd) {
            const unsigned i = k - envParts;
            if (!reaches(set, 1 + i)) continue;
            const DeviceDistantLight& light = distantLights[i];
            if (visibleLobes(only, hiddenOf(light)) == 3u && visibleLobes(only, behindOf(hiddenOf(light), true)) == 3u) continue;
            toLight = sampleDistant(light, rnd(seed), rnd(seed));
            if (!surface.passes && !surface.smoothToon && dot(facing, toLight) <= 0.0f) continue;
            lobesHere = visibleLobes(only, behindOf(hiddenOf(light), dot(facing, toLight) < 0.0f));
            if (lobesHere == 3u) continue;
            lightPdf = distantPdf(light, toLight);
            // Its shadow distances (form 'i').
            near = light.shadowNear;
            if (light.shadowFar > 0.0f) reach = fminf(reach, light.shadowFar);
        } else {
            const unsigned i = firstLight + (k - distantEnd);
            if (!reaches(set, 1 + params.distantLightCount + i)) continue;
            const unsigned hidden = hiddenOf(lights[i]);
            if (visibleLobes(only, hidden) == 3u && visibleLobes(only, behindOf(hidden, true)) == 3u) continue;
            float distance;
            if (!sampleLight(lights[i], p, rnd(seed), rnd(seed), toLight, distance, lightPdf, emitted)) continue;
            if (!surface.passes && !surface.smoothToon && dot(facing, toLight) <= 0.0f) continue;
            lobesHere = visibleLobes(only, behindOf(hidden, dot(facing, toLight) < 0.0f));
            if (lobesHere == 3u) continue;
            if (params.lightPick) lightPdf *= lights[i].pick;
            reach = distance * 0.999f;
            near = lights[i].shadowNear;
            if (lights[i].shadowFar > 0.0f) reach = fminf(reach, lights[i].shadowFar);
            lightOnly = lights[i].type == LIGHT_MESH && (lights[i].pad & LIGHT_ALONE);
        }
        const BsdfEval e = onlyLobes(evalBsdf(surface, lobes, wo, frame.toLocal(toLight)), lobesHere);
        // The surface's own sample's density, which shares the light with this one; none for a light it cannot meet.
        const float pdf = lightOnly ? 0.0f : lobes.specular * e.specularPdf + (1.0f - lobes.specular) * e.diffusePdf;
        const float3 found = litBy(e, pdf, lightPdf);
        if (maxComponent(found) > 0.0f) {
            const float3 source = k < envParts ? envRadiance(toLight, k ? reflectedEnv() : diffuseEnv())
                                : k < distantEnd ? distantRadiance(distantLights[k - envParts], toLight) : emitted;
            const float3 open = weight * found * source;
            const float3 passed = shadow(shadowFrom(surface, p, lift, ng, frame.n, toLight), toLight, seed, reach, 1.0f, near);
            const float3 c = clampSample(open * passed, lit);
            if (tally) { tally[0] += open; tally[1] += open * passed; }
            radiance += c;
            if (shaded) { shaded->x += luminance(c); shaded->y += luminance(clampSample(open, lit)); }
            if (diffuseShare) *diffuseShare += c * diffusePartOf(e, pdf, lightPdf, found);
#if ML_GLITTER_CODE
            if (flakeShare) *flakeShare += c * flakePartOf(e, pdf, lightPdf, found);
#endif
        }
    }
    return radiance;
}

// ---- Light through a rough way out of a solid ----------------------------------------------------
// The density with which a path inside a solid, leaving it through a rough face (sampleThroughFacet, then refracted
// unless Fresnel throws it back), goes out along wi: wo and wi local to the face's frame (wo inside, z toward it; wi out),
// from index ior into 1. 0 where no facet bends wo into wi.
ML_INLINE float throughPdf(float alpha, float ior, float3 wo, float3 wi) {
    if (!(wo.z > 0.0f) || !(wi.z < 0.0f)) return 0.0f;
    float3 h = make_float3(-(ior * wo.x + wi.x), -(ior * wo.y + wi.y), -(ior * wo.z + wi.z));
    const float length = sqrtf(dot(h, h));
    if (!(length > 0.0f)) return 0.0f;
    h = h * (1.0f / length);
    if (h.z < 0.0f) h = -h;
    const float cosO = dot(wo, h), cosI = dot(wi, h);
    if (!(cosO > 0.0f) || !(cosI < 0.0f)) return 0.0f;
    const float denominator = ior * cosO + cosI;
    if (fabsf(denominator) < 1e-6f) return 0.0f;
    const float passed = 1.0f - fresnel(cosO, ior, 1.0f);
    return passed * beckmannD(alpha, alpha, h) * h.z * fabsf(cosI) / (denominator * denominator);
}
// The lights found from a rough way out of a solid, as MoonRay samples them at every surface a path meets, the inside of
// glass too (its TransmissionCookTorrance lobe): at Total 2 a rough slab over a checker was lit by its Rect light in
// MoonRay and not here, the path having no bounce left to meet it (interactions sweep, 2026-12-03, MoonRay 0.186 against
// 0.106 with the Rect light alone). Each light's sample is weighed against the path's own way out (throughPdf, which
// counts its hits on a light the same way, by the power heuristic), so the two together count a light once.
ML_INLINE float3 lightThrough(float alpha, float ior, float3 wo, const Frame& frame, float3 p, float3 ng, float3 weight,
                              bool lit, Seed& seed, unsigned set, bool shared) {
    const DeviceDistantLight* distantLights = reinterpret_cast<const DeviceDistantLight*>(params.distantLights);
    const DeviceLight* lights = reinterpret_cast<const DeviceLight*>(params.lights);
    float3 radiance = vec(0.0f);
    const unsigned envParts = !params.envPortal && reaches(set, 0) ? 1u : 0u;
    const unsigned distantEnd = envParts + params.distantLightCount;
    unsigned firstLight = 0, lampCount = 0;
    for (unsigned k = 0;; ++k) {
        if (k == distantEnd) {
            firstLight = params.lightPick ? pickLight(lights, params.lightCount, rnd(seed)) : 0;
            lampCount = params.lightPick ? 1u : params.lightCount;
        }
        if (k >= distantEnd && k - distantEnd >= lampCount) break;
        float3 toLight, source;
        float lightPdf, reach = 1e16f, near = 0.0f;
        if (k < envParts) {
            const EnvMap map = params.envSplit ? reflectedEnv() : diffuseEnv();
            toLight = sampleEnv(rnd(seed), rnd(seed), lightPdf, map);
            if (!(lightPdf > 0.0f)) continue;
            source = envRadiance(toLight, map);
        } else if (k < distantEnd) {
            const unsigned i = k - envParts;
            if (!reaches(set, 1 + i)) continue;
            const DeviceDistantLight& light = distantLights[i];
            // A rough refraction's (visible_glossy_transmission, form 'i'; before it, any lobe's).
            if (hiddenOf(light) & HIDDEN_FROM_THROUGH) continue;
            toLight = sampleDistant(light, rnd(seed), rnd(seed));
            lightPdf = distantPdf(light, toLight);
            source = distantRadiance(light, toLight);
            near = light.shadowNear;
            if (light.shadowFar > 0.0f) reach = fminf(reach, light.shadowFar);
        } else {
            const unsigned i = firstLight + (k - distantEnd);
            if (!reaches(set, 1 + params.distantLightCount + i)) continue;
            if (hiddenOf(lights[i]) & HIDDEN_FROM_THROUGH) continue;
            float distance;
            if (!sampleLight(lights[i], p, rnd(seed), rnd(seed), toLight, distance, lightPdf, source)) continue;
            if (params.lightPick) lightPdf *= lights[i].pick;
            reach = distance * 0.999f;
            near = lights[i].shadowNear;
            if (lights[i].shadowFar > 0.0f) reach = fminf(reach, lights[i].shadowFar);
        }
        if (!(lightPdf > 0.0f) || dot(ng, toLight) >= 0.0f) continue;   // out through the face, away from the inside
        const float pdf = throughPdf(alpha, ior, wo, frame.toLocal(toLight));
        if (!(pdf > 0.0f)) continue;
        // As the path's own way out carries the tint alone (its density in place of the lobe's value times cosine). Where
        // the path goes no further (no bounce left: shared false), the light's sample counts whole, there being no way
        // out to share it with: weighed as shared, a broad light seen through a fairly sharp way out lost nearly all of
        // it (the slab's Rect light, 0.0004 of 0.08).
        const float3 open = weight * source * (pdf * (shared ? powerHeuristic(lightPdf, pdf) : 1.0f) / lightPdf);
        if (maxComponent(open) <= 0.0f) continue;
        radiance += clampSample(open * shadow(offsetOrigin(p, ng, toLight), toLight, seed, reach, 1.0f, near), lit);
    }
    return radiance;
}

// ---- Shadow catchers ---------------------------------------------------------------------------
// The kit's shadow catcher seen by the camera, as MoonRay's (tools/port_shadow_catcher.py): how much of what its light
// samples would bring it gets past whatever stands between, per channel (each sample's share r_i / sum r_j, summed over
// the samples not shadowed), and by luminance in part (where a channel brings nothing, that channel's share too). Lit by
// nothing, it is not shadowed: 1, so that a catcher in the open is its emission exactly.
ML_INLINE float3 catcherShare(const Hit& hit, float3 direction, Seed& seed, unsigned set, float& part) {
    Surface surface = surfaceFrom(hit);
    const float3 toViewer = -direction;
    const float3 ng = dot(hit.ng, toViewer) < 0.0f ? -hit.ng : hit.ng;
    const float3 ns = dot(hit.ns, ng) < 0.0f ? -hit.ns : hit.ns;
    const Frame frame(ns);
    const float3 wo = frame.toLocal(toViewer);
    surface.diffuseNormal = make_float3(0.0f, 0.0f, 1.0f);
    surface.coatNormal = make_float3(0.0f, 0.0f, 1.0f);
    const Lobes lobes = lobeWeights(surface, wo);
    float3 tally[2] = {make_float3(0.0f, 0.0f, 0.0f), make_float3(0.0f, 0.0f, 0.0f)};
    directLight(surface, lobes, wo, frame, hit.p, ng, make_float3(1.0f, 1.0f, 1.0f), false, seed, hit.lift, set, 0u, nullptr, nullptr, tally);
    const float whole = luminance(tally[0]);
    part = whole > 0.0f ? clamp(luminance(tally[1]) / whole, 0.0f, 1.0f) : 1.0f;
    return make_float3(tally[0].x > 0.0f ? clamp(tally[1].x / tally[0].x, 0.0f, 1.0f) : part,
                       tally[0].y > 0.0f ? clamp(tally[1].y / tally[0].y, 0.0f, 1.0f) : part,
                       tally[0].z > 0.0f ? clamp(tally[1].z / tally[0].z, 0.0f, 1.0f) : part);
}

// The ray termination lights (LIGHT_TERMINATOR, scene form 'i') a ray from p along direction meets, nothing blocking
// them: what MoonRay fills a transmission path with where its bounces have run out (PathIntegrator: a ray termination
// light is not occluded, and only a non-hair transmission lobe that may not go on uses it). set is the surface's light set.
ML_INLINE float3 terminatorLight(float3 p, float3 direction, unsigned set) {
    const DeviceDistantLight* distantLights = reinterpret_cast<const DeviceDistantLight*>(params.distantLights);
    const DeviceLight* lights = reinterpret_cast<const DeviceLight*>(params.lights);
    float3 found = vec(0.0f);
    for (unsigned i = 0; (params.terminators & 1u) && i < params.distantLightCount; ++i) {
        const DeviceDistantLight& light = distantLights[i];
        if (!(light.hidden & LIGHT_TERMINATOR) || !reaches(set, 1 + i)) continue;
        if (dot(direction, vec(light.direction)) >= 1.0f - light.versine) found += distantRadiance(light, direction);
    }
    for (unsigned i = 0; (params.terminators & 2u) && i < params.lightCount; ++i) {
        if (!(lights[i].pad & LIGHT_TERMINATOR) || lights[i].type == LIGHT_MESH || !reaches(set, 1 + params.distantLightCount + i)) continue;
        float pdf, reached = 0.0f;
        float3 emitted;
        if (!hitLightShape(lights[i], p, direction, 1e30f, pdf, emitted, reached)) continue;
        if (lights[i].texture || lights[i].filterCount) emitted = emitted * lightTint(lights[i], p, direction, reached);
        found += emitted;
    }
    return found;
}

// What the camera would see past a matte shadow catcher at p, as MoonRay's (tools/port_shadow_catcher.py,
// modoCatcherBackground): what a camera ray that hits nothing sees along direction, the background (the environment
// the camera sees and the discs of the distant lights it is told to show), or a light the camera sees beyond the
// catcher (light: that light's radiance, the background then 0). Geometry past it is not traced.
ML_INLINE float3 catcherBackground(float3 p, float3 direction, float3& light) {
    const DeviceDistantLight* distantLights = reinterpret_cast<const DeviceDistantLight*>(params.distantLights);
    const DeviceLight* lights = reinterpret_cast<const DeviceLight*>(params.lights);
    light = vec(0.0f);
    float nearest = 1e30f;
    bool seenLight = false;
    for (unsigned i = 0; i < params.lightCount; ++i) {
        if (!(lights[i].pad & LIGHT_SEEN) || lights[i].type == LIGHT_MESH) continue;
        float pdf, reached = 0.0f;
        float3 emitted;
        if (!hitLightShape(lights[i], p, direction, nearest, pdf, emitted, reached)) continue;
        if (lights[i].texture || lights[i].filterCount) emitted = emitted * lightTint(lights[i], p, direction, reached);
        nearest = reached;
        light = emitted;
        seenLight = true;
    }
    if (seenLight) return vec(0.0f);
    float3 sky = envLookup(reinterpret_cast<const float4*>(params.envBackground), params.envBackgroundRotation, direction);
    for (unsigned i = 0; i < params.distantLightCount; ++i) {
        const DeviceDistantLight& distant = distantLights[i];
        if (distant.visible > 0.0f && dot(direction, vec(distant.direction)) >= 1.0f - distant.seenVersine)
            sky += vec(distant.seen) * distantPicture(distant, direction);
    }
    return sky;
}

// What a ray past the camera (a reflection, a refraction, a bounce) would see past a matte shadow catcher at p, as
// MoonRay's (tools/port_shadow_catcher.py, modoCatcherBackground): what that ray finds of the lights when it hits
// nothing, as the radiance program's miss has it for a ray of its kind (seen, sharp, glossyShare) from a surface of
// light set fromSet, but with nothing taken off for the light samples that could not have found it either: they are
// in the catcher's shadow there. Geometry past the catcher is not traced.
ML_INLINE float3 catcherPastBackground(float3 p, float3 direction, unsigned seen, bool sharp, float3 glossyShare,
                                       unsigned fromSet) {
    const DeviceDistantLight* distantLights = reinterpret_cast<const DeviceDistantLight*>(params.distantLights);
    const DeviceLight* lights = reinterpret_cast<const DeviceLight*>(params.lights);
    float3 found = vec(0.0f);
    for (unsigned i = 0; i < params.lightCount; ++i) {
        if (!reaches(fromSet, 1 + params.distantLightCount + i) || lights[i].type == LIGHT_MESH) continue;
        float pdf;
        float3 emitted;
        if (hitLight(lights[i], p, direction, 1e30f, pdf, emitted))
            found += emitted * seenBy(hiddenOf(lights[i]), sharp, seen, glossyShare);
    }
    if (reaches(fromSet, 0) && !params.envPortal) {
        float3 sky = envRadiance(direction);
        if (params.envSplit) {
            if (sharp && seen == SEEN_REFLECTED)
                sky = envLookup(reinterpret_cast<const float4*>(params.envReflected), params.envReflectedRotation, direction);
            else if (sharp && seen == SEEN_THROUGH)
                sky = envLookup(reinterpret_cast<const float4*>(params.envThrough), params.envThroughRotation, direction);
            else if (!sharp)
                sky = (vec(1.0f) - glossyShare) * sky + glossyShare * envRadiance(direction, reflectedEnv());
        }
        found += sky;
    }
    for (unsigned i = 0; i < params.distantLightCount; ++i) {
        if (!reaches(fromSet, 1 + i)) continue;
        const DeviceDistantLight& light = distantLights[i];
        const float3 open = seenBy(hiddenOf(light), sharp, seen, glossyShare);
        if (maxComponent(open) <= 0.0f) continue;
        if (sharp && light.visible > 0.0f) {
            if (dot(direction, vec(light.direction)) >= 1.0f - light.seenVersine)
                found += vec(light.seen) * distantPicture(light, direction) * open;
            continue;
        }
        if (dot(direction, vec(light.direction)) >= 1.0f - light.versine) found += distantRadiance(light, direction) * open;
    }
    return found;
}

// ---- Hair --------------------------------------------------------------------------------------
// A fibre's four ways of scattering light, as MoonRay's HairMaterial has them: its formulas are those of d'Eon et
// al. 2011 and Chiang et al. 2016, taken here from MoonRay's HairUtil, HairState and BsdfHairLobes.

ML_INLINE float besselI0(float x) {
    float sum = 0.0f, x2i = 1.0f, factorial = 1.0f, fours = 1.0f;
    for (int i = 0; i < 10; ++i) {
        if (i > 1) factorial *= float(i);
        sum += x2i / fours / factorial / factorial;
        x2i *= x * x;
        fours *= 4.0f;
    }
    return sum;
}
ML_INLINE float logBesselI0(float x) {
    if (x > 12.0f) {
        const float inverse = 1.0f / x;
        return x + 0.5f * (-logf(2.0f * ML_PI) + logf(inverse + 0.125f * inverse));
    }
    return logf(besselI0(x));
}
// How light spreads along the fibre.
ML_INLINE float hairLongitudinal(float variance, float sinI, float cosI, float sinO, float cosO) {
    if (variance < 1e-6f) return 0.0f;
    const float inverse = 1.0f / variance, b = sinI * sinO * inverse, x = cosI * cosO * inverse;
    if (variance <= 0.1f) return expf(logBesselI0(x) - b - inverse + 0.6931f + logf(0.5f * inverse));
    return 0.5f * inverse * expf(-b) * besselI0(x) / sinhf(inverse);
}
ML_INLINE float logisticCdf(float x, float s) { return 1.0f / (1.0f + expf(-x / s)); }
// A logistic curve cut off at half a turn either side, which is how light passing through spreads around the fibre.
ML_INLINE float trimmedLogistic(float x, float s) {
    const float r = expf(-fabsf(x) / s);
    return r / (s * (1.0f + r) * (1.0f + r)) / (logisticCdf(ML_PI, s) - logisticCdf(-ML_PI, s));
}
ML_INLINE float sampleTrimmedLogistic(float u, float s) {
    const float low = logisticCdf(-ML_PI, s), value = u * (logisticCdf(ML_PI, s) - low) + low;
    return value > 0.0f ? clamp(-s * logf(1.0f / value - 1.0f), -ML_PI, ML_PI) : -ML_PI;
}

// The fibre at a hit, seen from wo: its frame, how far off its middle the ray struck, what a pass through it
// absorbs, and how the four lobes share the samples.
struct Fibre {
    float3 along, facing, across;
    float sinO, cosO, thetaO, cosGamma;
    float3 through, absorbs;
    float turned;               // how far round the fibre the viewer is from the long axis of its cross-section
    float share[4];
    // How far each lobe spreads along the fibre, TT around it and a glint around it, and the roughness along the fibre
    // of each lobe: the hair's own, or raised by MoonRay's roughness clamp (fibreFrom).
    float variance[4], azimuthal, glintWidth, rough[4];
    const DeviceHair* hair;
};

ML_INLINE float fibreFresnel(const Fibre& fibre, float cosine) {
    const DeviceHair& hair = *fibre.hair;
    if (hair.fresnel != 2) return fresnel(hair.fresnel ? cosine * fibre.cosGamma : cosine, 1.0f, hair.eta);
    // Layered cuticles (Yan et al. 2015, as MoonRay's LayeredDielectricFresnel): each layer a slab with air on both
    // sides, with the indices Marschner gives the two polarizations for the angle along the fibre.
    const float root = sqrtf(fmaxf(hair.eta * hair.eta - (1.0f - cosine * cosine), 1e-12f));
    const float etaPerp = root / fmaxf(cosine, 1e-6f), etaParallel = hair.eta * hair.eta * cosine / root;
    const float cosI = clamp(fibre.cosGamma, 0.0f, 1.0f), sinSquaredT = (1.0f - cosI * cosI) / (hair.eta * hair.eta);
    if (sinSquaredT >= 1.0f) return 1.0f;
    const float cosT = sqrtf(1.0f - sinSquaredT);
    float s = (cosI - etaPerp * cosT) / (cosI + etaPerp * cosT), p = (etaParallel * cosI - cosT) / (etaParallel * cosI + cosT);
    s = fminf(s * s, 0.9999f);
    p = fminf(p * p, 0.9999f);
    const float one = 0.5f * (s + (1.0f - s) * (1.0f - s) * s / (1.0f - s * s)) + 0.5f * (p + (1.0f - p) * (1.0f - p) * p / (1.0f - p * p));
    return clamp(hair.layers * one / (1.0f + (hair.layers - 1.0f) * one), 0.0f, 1.0f);
}
// What one pass through the fibre leaves, for light that struck it h off its middle and bends by eta inside.
ML_INLINE float3 fibrePass(const Fibre& fibre, float h, float eta, float etaP) {
    const float sinGammaT = h / etaP, cosGammaT = fibre.cosO > 1e-6f ? sqrtf(fmaxf(0.0f, 1.0f - sinGammaT * sinGammaT)) : 0.0f;
    const float sinT = fibre.sinO / eta, cosT = sqrtf(fmaxf(0.0f, 1.0f - sinT * sinT));
    if (cosT <= 1e-6f) return vec(1.0f);
    const float path = 2.0f * cosGammaT / cosT;
    return make_float3(expf(-fibre.absorbs.x * path), expf(-fibre.absorbs.y * path), expf(-fibre.absorbs.z * path));
}
ML_INLINE float turnOf(float angle) { return angle - 2.0f * ML_PI * floorf((angle + ML_PI) / (2.0f * ML_PI)); }
// What is left of the light on each of the four ways out, before its spread: Fresnel and absorption.
ML_INLINE void fibreAttenuation(const Fibre& fibre, float f, float3* out) {
    const DeviceHair& hair = *fibre.hair;
    const float3 t = fibre.through;
    const float pass = (1.0f - f) * (1.0f - f);
    out[0] = (hair.lobes & HAIR_R) ? vec(hair.tint) * f : vec(0.0f);
    out[1] = (hair.lobes & HAIR_TT) ? vec(hair.tint + 3) * t * pass : vec(0.0f);
    out[2] = (hair.lobes & HAIR_TRT) ? vec(hair.tint + 6) * t * t * (pass * f) : vec(0.0f);
    const float3 rest = make_float3(clamp(1.0f - f * t.x, 1e-6f, 1.0f), clamp(1.0f - f * t.y, 1e-6f, 1.0f), clamp(1.0f - f * t.z, 1e-6f, 1.0f));
    out[3] = (hair.lobes & HAIR_TRRT) ? make_float3(t.x * t.x * t.x / rest.x, t.y * t.y * t.y / rest.y, t.z * t.z * t.z / rest.z) * (pass * f * f) : vec(0.0f);
}

ML_INLINE Fibre fibreFrom(const Hit& hit, const DeviceHair& hair, float3 wo, float leastRough = 0.0f) {
    Fibre fibre;
    fibre.hair = &hair;
    // MoonRay's roughness clamp, as its hair lobes take it (BsdfBuilder clampHairRoughness): each roughness at least the
    // path's least; the spreads worked out from them as toDeviceHair does. What the fibre absorbs keeps the hair's own.
    for (int i = 0; i < 4; ++i) {
        fibre.rough[i] = hair.roughness[i];
        fibre.variance[i] = hair.variance[i];
    }
    fibre.azimuthal = hair.azimuthal;
    fibre.glintWidth = hair.glintWidth;
    if (leastRough > 0.0f) {
        for (int i = 0; i < 4; ++i) {
            if (hair.roughness[i] >= leastRough) continue;
            const float r = fminf(leastRough, 0.999f);
            const float root = 0.726f * r + 0.812f * r * r + 3.7f * powf(r, 20.0f);
            fibre.rough[i] = r;
            fibre.variance[i] = root * root;
        }
        if (hair.azimuthalRoughness < leastRough) {
            const float a = fminf(leastRough, 0.999999f);
            fibre.azimuthal = fmaxf(0.626657069f * (0.265f * a + 1.194f * a * a + 5.372f * powf(a, 22.0f)), 0.05f);
        }
        if (hair.glintRoughness < leastRough) fibre.glintWidth = fmaxf(0.125f * leastRough * leastRough, 1e-3f);
    }
    fibre.along = hit.curveTangent;
    fibre.sinO = clamp(dot(wo, fibre.along), -1.0f, 1.0f);
    fibre.cosO = sqrtf(fmaxf(0.0f, 1.0f - fibre.sinO * fibre.sinO));
    fibre.thetaO = asinf(fibre.sinO);
    // The fibre's normal is turned to face the viewer, as MoonRay turns it.
    const float3 facing = wo - fibre.along * fibre.sinO;
    fibre.facing = dot(facing, facing) > 1e-12f ? normalize(facing) : Frame(fibre.along).t;
    fibre.across = cross(fibre.facing, fibre.along);
    // How far off the fibre's middle the ray struck.
    fibre.cosGamma = clamp(hit.curveCos, 0.0f, 1.0f);
    const float h = sqrtf(fmaxf(0.0f, 1.0f - fibre.cosGamma * fibre.cosGamma));
    // The fibre's colour as what it absorbs (Chiang et al. 2016), and what one pass through it leaves.
    const float3 colour = hit.albedo;
    const float3 logs = make_float3(logf(clamp(colour.x, 1e-6f, 1.0f)), logf(clamp(colour.y, 1e-6f, 1.0f)), logf(clamp(colour.z, 1e-6f, 1.0f))) * (1.0f / hair.absorption);
    fibre.absorbs = logs * logs;
    fibre.through = fibrePass(fibre, h, hair.eta, sqrtf(fmaxf(0.0f, hair.eta * hair.eta - fibre.sinO * fibre.sinO)) / fmaxf(fibre.cosO, 1e-6f));
    // An elliptical fibre turns as it grows, by its own number of turns, and glints where its long axis faces.
    fibre.turned = 0.0f;
    if (hair.lobes & HAIR_GLINT) {
        const Frame fixed(fibre.along);
        const float turn = 2.0f * ML_PI * (hair.twists[0] + (hair.twists[1] - hair.twists[0]) * hit.curveChance) * hit.curveAlong;
        const float3 axis = fixed.t * cosf(turn) + fixed.b * sinf(turn);
        fibre.turned = atan2f(dot(fibre.facing, cross(axis, fibre.along)), dot(fibre.facing, axis));
    }
    float3 left[4];
    fibreAttenuation(fibre, fibreFresnel(fibre, fibre.cosO), left);
    float total = 0.0f;
    for (int i = 0; i < 4; ++i) total += fibre.share[i] = luminance(left[i]);
    for (int i = 0; i < 4; ++i) fibre.share[i] = total > 0.0f ? fibre.share[i] / total : ((hair.lobes >> i) & 1) ? 1.0f : 0.0f;
    if (!(total > 0.0f)) {
        float shown = 0.0f;
        for (int i = 0; i < 4; ++i) shown += fibre.share[i];
        for (int i = 0; i < 4; ++i) fibre.share[i] = shown > 0.0f ? fibre.share[i] / shown : 0.0f;
    }
    return fibre;
}

// bsdf * cosine towards wi, and the density with which fibreSample would have chosen it.
ML_INLINE float3 fibreEval(const Fibre& fibre, float3 wi, float& pdf) {
    const DeviceHair& hair = *fibre.hair;
    pdf = 0.0f;
    const float sinI = dot(wi, fibre.along);
    if (fabsf(sinI) >= 1.0f - 1e-6f) return vec(0.0f);
    const float cosI = sqrtf(fmaxf(0.0f, 1.0f - sinI * sinI));
    const float3 flat = wi - fibre.along * sinI;
    const float phi = acosf(clamp(dot(flat, fibre.facing) / fmaxf(length(flat), 1e-12f), -1.0f, 1.0f));
    const float f = fibreFresnel(fibre, cosf(0.5f * fabsf(fibre.thetaO - asinf(sinI))));
    float3 left[4];
    fibreAttenuation(fibre, f, left);
    if (hair.saturation != 1.0f && (hair.lobes & HAIR_TT) && phi > 0.8f * ML_PI) {
        // MoonRay's control over the colour of light passing straight through: within a narrow band about straight
        // on, what the fibre lets through is moved towards or away from grey.
        float band = clamp((phi / ML_PI - 0.8f) / 0.2f, 0.0f, 1.0f);
        band = band * band * (3.0f - 2.0f * band);
        const float amount = 1.0f + (hair.saturation - 1.0f) * band, grey = luminance(fibre.through);
        const float3 kept = vec(grey) + (fibre.through - vec(grey)) * amount;
        left[1] = vec(hair.tint + 3) * make_float3(clamp(kept.x, 0.0f, 1.0f), clamp(kept.y, 0.0f, 1.0f), clamp(kept.z, 0.0f, 1.0f)) * ((1.0f - f) * (1.0f - f));
    }
    // The glints of an elliptical fibre (Marschner et al. 2003, as MoonRay has them): two streaks either side of
    // straight back, which take their share from the reflection inside the fibre.
    float3 glint = vec(0.0f);
    float plain = 1.0f;
    if ((hair.lobes & HAIR_GLINT) && (hair.lobes & HAIR_TRT)) {
        const float cosD = cosf(0.5f * fabsf(fibre.thetaO - asinf(sinI))), sinD = sqrtf(fmaxf(0.0f, 1.0f - cosD * cosD));
        const float e2 = hair.glintEccentricity * hair.glintEccentricity;
        const float narrow = 2.0f * (hair.eta - 1.0f) * e2 - hair.eta + 2.0f, wide = 2.0f * (hair.eta - 1.0f) / e2 - hair.eta + 2.0f;
        // Half way round between the viewer and the light, from the long axis of the cross-section.
        const float between = fibre.turned + 0.5f * (dot(flat, fibre.across) < 0.0f ? -phi : phi);
        const float etaStar = 0.5f * ((narrow + wide) + cosf(2.0f * between) * (narrow - wide));
        const float etaP = sqrtf(fmaxf(0.0f, etaStar * etaStar - sinD * sinD)) / fmaxf(cosD, 1e-6f);
        const float caustic = sqrtf(fmaxf(0.0f, (4.0f - etaP * etaP) / 3.0f));
        const float where = etaP < 2.0f ? turnOf(4.0f * asinf(clamp(caustic / etaP, -1.0f, 1.0f)) - 2.0f * asinf(clamp(caustic, -1.0f, 1.0f)) + 2.0f * ML_PI) : 0.0f;
        const float peak = trimmedLogistic(0.0f, fibre.glintWidth);
        const float one = trimmedLogistic(turnOf(phi - where), fibre.glintWidth), other = trimmedLogistic(turnOf(phi + where), fibre.glintWidth);
        plain = 1.0f - (one + other) / peak;
        float3 passed = fibrePass(fibre, sqrtf(fmaxf(0.0f, 1.0f - fibre.cosGamma * fibre.cosGamma)), fmaxf(etaStar, 1.0001f), fmaxf(etaP, 1e-6f));
        const float brightest = maxComponent(passed);
        passed = vec(brightest) + (passed - vec(brightest)) * hair.glintSaturation;
        glint = vec(hair.tint + 6) * passed * passed * ((1.0f - f) * (1.0f - f) * f * (one * one + other * other) / peak);
    }
    // Around the fibre: reflections spread as a quarter of the cosine of half the angle, light passing through as a
    // logistic curve about straight on, and what is left evenly.
    const float spread[4] = {fmaxf(0.0f, 0.25f * cosf(0.5f * phi)), trimmedLogistic(ML_PI - phi, fibre.azimuthal),
                             fmaxf(0.0f, 0.25f * cosf(0.5f * phi)), 1.0f / (2.0f * ML_PI)};
    float3 value = vec(0.0f);
    for (int i = 0; i < 4; ++i) {
        if (!((hair.lobes >> i) & 1)) continue;
        const float sinShifted = sinI * hair.cosShift[i] + cosI * hair.sinShift[i];
        const float cosShifted = fabsf(cosI * hair.cosShift[i] - sinI * hair.sinShift[i]);
        const float m = hairLongitudinal(fibre.variance[i], sinShifted, cosShifted, fibre.sinO, fibre.cosO);
        value += (i == 2 ? left[i] * (plain * spread[i]) + glint : left[i] * spread[i]) * m;
        pdf += fibre.share[i] * m * spread[i];
    }
    return value;
}

// A direction drawn from one of the four lobes; false if none can be.
ML_INLINE bool fibreSample(const Fibre& fibre, Seed& seed, float3& wi, int* chosen = nullptr) {
    const DeviceHair& hair = *fibre.hair;
    const float pick = rnd(seed);
    int lobe = 0;
    float running = fibre.share[0];
    while (lobe < 3 && pick >= running) running += fibre.share[++lobe];
    if (fibre.share[lobe] <= 0.0f) return false;
    if (chosen) *chosen = lobe;
    // Along the fibre (the derivation of pbrt, steadier where the lobe is narrow), then tilted back by the scales.
    const float u = fmaxf(rnd(seed), 1e-5f), variance = fibre.variance[lobe];
    const float cosine = 1.0f + variance * logf(u + (1.0f - u) * expf(-2.0f / variance));
    const float sine = sqrtf(fmaxf(0.0f, 1.0f - cosine * cosine));
    float sinI = -cosine * fibre.sinO + sine * cosf(2.0f * ML_PI * rnd(seed)) * fibre.cosO;
    float cosI = sqrtf(fmaxf(0.0f, 1.0f - sinI * sinI));
    const float sinShifted = clamp(sinI * hair.cosShift[lobe] - cosI * hair.sinShift[lobe], -1.0f, 1.0f);
    cosI = fabsf(cosI * hair.cosShift[lobe] + sinI * hair.sinShift[lobe]);
    sinI = sinShifted;
    // Around it.
    const float v = rnd(seed);
    const float phi = lobe == 1 ? sampleTrimmedLogistic(v, fibre.azimuthal) + ML_PI
                    : lobe == 3 ? ML_PI * (2.0f * v - 1.0f) : 2.0f * asinf(clamp(2.0f * v - 1.0f, -1.0f, 1.0f));
    wi = normalize(fibre.along * sinI + (fibre.facing * cosf(phi) + fibre.across * sinf(phi)) * cosI);
    return true;
}

// Next event estimation on a fibre, which light reaches from every side.
ML_INLINE float3 fibreLight(const Fibre& fibre, float3 p, float3 ng, float3 weight, bool lit, Seed& seed, unsigned set = 0) {
    const DeviceDistantLight* distantLights = reinterpret_cast<const DeviceDistantLight*>(params.distantLights);
    const DeviceLight* lights = reinterpret_cast<const DeviceLight*>(params.lights);
    float3 radiance = vec(0.0f);
    float pdf;
    if (!params.envPortal && reaches(set, 0)) {
        float lightPdf;
        const float3 toLight = sampleEnv(rnd(seed), rnd(seed), lightPdf);
        if (lightPdf > 0.0f) {
            const float3 f = fibreEval(fibre, toLight, pdf);
            if (maxComponent(f) > 0.0f)
                radiance += clampSample(weight * f * envRadiance(toLight) * shadow(offsetOrigin(p, ng, toLight), toLight, seed)
                                        * (powerHeuristic(lightPdf, pdf) / lightPdf), lit);
        }
    }
    for (unsigned i = 0; i < params.distantLightCount; ++i) {
        if (!reaches(set, 1 + i) || (hiddenOf(distantLights[i]) & HIDDEN_FROM_DIFFUSE)) continue;  // a fibre's rays are diffuse ones
        const DeviceDistantLight& light = distantLights[i];
        const float3 toSun = sampleDistant(light, rnd(seed), rnd(seed));
        const float3 f = fibreEval(fibre, toSun, pdf);
        if (maxComponent(f) > 0.0f)
            radiance += clampSample(weight * f * distantRadiance(light, toSun) * shadow(offsetOrigin(p, ng, toSun), toSun, seed)
                                    * (powerHeuristic(distantPdf(light, toSun), pdf) / distantPdf(light, toSun)), lit);
    }
    const unsigned firstLight = params.lightPick ? pickLight(lights, params.lightCount, rnd(seed)) : 0;
    const unsigned lastLight = params.lightPick ? firstLight + 1 : params.lightCount;
    for (unsigned i = firstLight; i < lastLight; ++i) {
        if (!reaches(set, 1 + params.distantLightCount + i) || (hiddenOf(lights[i]) & HIDDEN_FROM_DIFFUSE)) continue;
        float3 toLamp, emitted;
        float distance, lampPdf;
        if (!sampleLight(lights[i], p, rnd(seed), rnd(seed), toLamp, distance, lampPdf, emitted)) continue;
        if (params.lightPick) lampPdf *= lights[i].pick;
        const float3 f = fibreEval(fibre, toLamp, pdf);
        // A light the fibre's own sample cannot meet (a Modo Mesh Light's shape) counts whole (directLight).
        const float shared = lights[i].type == LIGHT_MESH && (lights[i].pad & LIGHT_ALONE) ? 0.0f : pdf;
        if (maxComponent(f) > 0.0f)
            radiance += clampSample(weight * f * emitted * shadow(offsetOrigin(p, ng, toLamp), toLamp, seed, distance * 0.999f)
                                    * (powerHeuristic(lampPdf, shared) / lampPdf), lit);
    }
    return radiance;
}

ML_INLINE float average(float3 c) { return (c.x + c.y + c.z) * (1.0f / 3.0f); }

// ---- Fog ---------------------------------------------------------------------------------------
// How much of the light arriving along one direction a fog sends on along another (Henyey and Greenstein).
ML_INLINE float phase(float cosine, float g) {
    const float denominator = 1.0f + g * g - 2.0f * g * cosine;
    return (1.0f - g * g) / (4.0f * ML_PI * denominator * sqrtf(fmaxf(denominator, 1e-12f)));
}
// How a fog sends light on: by g (Henyey and Greenstein), or, rain, by its drops' table, each colour its own way
// (Rainbows in rain: rainbow/rainbow_phase.h, as MoonRay's RainVolume).
struct FogPhase {
    float g;
    const rainbow::View* rain;
};
// Light arriving from toLight and leaving along wo (toward the viewer): by direction, for oriented ice crystals.
ML_INLINE float3 phaseColor(const FogPhase& ph, float3 wo, float3 toLight) {
    if (!ph.rain) return vec(phase(-dot(wo, toLight), ph.g));
    const float travel[3] = {-toLight.x, -toLight.y, -toLight.z}, leave[3] = {wo.x, wo.y, wo.z};
    float rgb[3];
    ph.rain->evalDirections(travel, leave, rgb);
    return make_float3(rgb[0], rgb[1], rgb[2]);
}
ML_INLINE const rainbow::View* fogRain(const DeviceVolume& fog) {
    return fog.rainbow && fog.rainbow <= params.rainbowCount ? reinterpret_cast<const rainbow::View*>(params.rainbows) + (fog.rainbow - 1) : nullptr;
}
// An iridescent cloud's table at p (rainbow/cloud_depth.h): its droplets' size by its depth there, from the edge's
// (rainbow) to the core's (rainbow + rainSizes - 1); any other rain's one table.
ML_INLINE const rainbow::View* fogRainAt(const DeviceVolume& fog, float3 p) {
    const rainbow::View* first = fogRain(fog);
    if (!first || fog.rainSizes < 2 || !fog.depth || fog.rainbow - 1 + fog.rainSizes > params.rainbowCount) return first;
    const float d = tex3D<float>(fog.depth, dot(vec(fog.depthRows), p) + fog.depthRows[3], dot(vec(fog.depthRows + 4), p) + fog.depthRows[7],
                                 dot(vec(fog.depthRows + 8), p) + fog.depthRows[11]);
    const float share = fminf(1.0f, fmaxf(0.0f, d / fog.coreDepth));
    return first + int(share * float(fog.rainSizes - 1) + 0.5f);
}
// The rain a grid fog scatters by at p: the rain fog that stops the most light there (its table at p, fogRainAt), or
// none (MoonRay's integrator takes the one scattering most, tools/port_rainbow.py).
ML_INLINE const rainbow::View* gridRain(float3 p) {
    const DeviceVolume* fogs = reinterpret_cast<const DeviceVolume*>(params.volumes);
    const rainbow::View* best = nullptr;
    float most = 0.0f;
    for (unsigned i = 0; i < params.volumeCount; ++i) {
        const DeviceVolume& fog = fogs[i];
        if (!fog.grid || !fog.rainbow) continue;
        const float there = (fog.extinction[0] + fog.extinction[1] + fog.extinction[2]) * fogDensity(fog, p);
        if (there > most) most = there, best = fogRainAt(fog, p);
    }
    return best;
}
// A way for light to go on from a point in fog, drawn as the fog sends it: mostly straight on where g is near 1.
ML_INLINE float3 samplePhase(float3 forward, float g, float u1, float u2) {
    float cosine;
    if (fabsf(g) < 1e-3f) cosine = 1.0f - 2.0f * u1;
    else {
        const float part = (1.0f - g * g) / (1.0f - g + 2.0f * g * u1);
        cosine = (1.0f + g * g - part * part) / (2.0f * g);
    }
    const float sine = sqrtf(fmaxf(0.0f, 1.0f - cosine * cosine)), phi = 2.0f * ML_PI * u2;
    return normalize(Frame(forward).toWorld(make_float3(sine * cosf(phi), sine * sinf(phi), cosine)));
}
// The light every lamp sends to a point in fog and on along wo, the way back to the viewer.
// sky: how much of the fog here the environment lights (FOG_NO_ENVIRONMENT), 0 to 1.
ML_INLINE float3 fogLight(float3 p, float3 wo, FogPhase g, float3 weight, bool lit, Seed& seed, float thin = 1.0f, float sky = 1.0f) {
    const DeviceDistantLight* distantLights = reinterpret_cast<const DeviceDistantLight*>(params.distantLights);
    const DeviceLight* lights = reinterpret_cast<const DeviceLight*>(params.lights);
    float3 radiance = vec(0.0f);
    if (!params.envPortal && sky > 0.0f) {
        float lightPdf;
        const float3 toLight = sampleEnv(rnd(seed), rnd(seed), lightPdf);
        if (lightPdf > 0.0f)
            radiance += clampSample(weight * sky * envRadiance(toLight) * shadow(p, toLight, seed, 1e16f, thin) * phaseColor(g, wo, toLight) * (1.0f / lightPdf), lit);
    }
    for (unsigned i = 0; i < params.distantLightCount; ++i) {
        const DeviceDistantLight& light = distantLights[i];
        const float3 toSun = sampleDistant(light, rnd(seed), rnd(seed));
        radiance += clampSample(weight * distantRadiance(light, toSun) * shadow(p, toSun, seed, 1e16f, thin) * phaseColor(g, wo, toSun) * (1.0f / distantPdf(light, toSun)), lit);
    }
    const unsigned firstLight = params.lightPick ? pickLight(lights, params.lightCount, rnd(seed)) : 0;
    const unsigned lastLight = params.lightPick ? firstLight + 1 : params.lightCount;
    for (unsigned i = firstLight; i < lastLight; ++i) {
        float3 toLamp, emitted;
        float distance, lampPdf;
        if (!sampleLight(lights[i], p, rnd(seed), rnd(seed), toLamp, distance, lampPdf, emitted)) continue;
        if (params.lightPick) lampPdf *= lights[i].pick;
        radiance += clampSample(weight * emitted * shadow(p, toLamp, seed, distance * 0.999f, thin) * phaseColor(g, wo, toLamp) * (1.0f / lampPdf), lit);
    }
    return radiance;
}

// Burley's normalized diffusion, MoonRay's default subsurface model: how wide the profile of a
// channel is for its albedo and mean free path, and the profile's shape at a distance.
ML_INLINE float profileWidth(float albedo, float radius) {
    const float offset = albedo - 0.33f, squared = offset * offset;
    return fmaxf(radius, 0.001f) / (3.5f + 100.0f * squared * squared);
}
ML_INLINE float profileShape(float r, float width) {
    return (expf(-r / width) + expf(-r / (3.0f * width))) / width;
}

// Whether two neighbouring rays of a draft found things that an outline runs between: one of them nothing, two
// different objects, a corner, or one part of an object in front of another.
ML_INLINE bool draftEdge(const Hit& a, const Hit& b) {
    if (a.valid != b.valid) return true;
    if (!a.valid) return false;
    if (a.instance != b.instance) return true;
    if (a.curve || b.curve) return false;
    if (fabsf(dot(a.ng, b.ng)) < 0.82f) return true;
    return fabsf(dot(b.p - a.p, a.ng)) > 0.03f * fminf(a.t, b.t);
}

// A lobe this smooth is a mirror (MoonRay makes a MirrorReflection lobe where roughness is zero: isZero, sEpsilon).
constexpr float MIRROR_ROUGHNESS = 1e-6f;

// The way a camera ray goes for a place on the picture, from -1 to 1 across and up, by the camera's own lens;
// outside is set where the lens sees nothing.
ML_INLINE float3 cameraDirection(float sx, float sy, bool& outside) {
    float3 direction = normalize(vec(params.cameraU) * (sx + params.cameraShift[0])
                                 + vec(params.cameraV) * (sy + params.cameraShift[1]) + vec(params.cameraW));
    outside = false;
    if (params.cameraProjection == 3) return normalize(vec(params.cameraW));
    if (params.cameraProjection != 0) {
        // MoonRay's fisheye and spherical cameras, by its own formulas. Their directions are in
        // the camera's frame: right, up, and back along the view.
        const float3 right = normalize(vec(params.cameraU)), up = normalize(vec(params.cameraV)), forward = normalize(vec(params.cameraW));
        const float* lens = params.cameraProjectionValues;
        if (params.cameraProjection == 1) {
            const float w = float(params.width), h = float(params.height);
            const float x = 0.5f * sx * w, y = 0.5f * sy * h;
            const unsigned format = unsigned(lens[1]);
            const float diameter = format == 0 ? fminf(w, h) : format == 1 ? fmaxf(w, h) : sqrtf(w * w + h * h);
            const float distance = sqrtf(x * x + y * y);
            const float r = distance * 2.0f / (diameter * fmaxf(lens[2], 1e-6f));
            float sine, cosine;
            const unsigned mapping = unsigned(lens[0]);
            if (mapping == 0) {             // stereographic
                const float q = 1.0f / (1.0f + r * r);
                sine = 2.0f * r * q; cosine = (1.0f - r * r) * q;
            } else if (mapping == 1) {      // equidistant
                sine = sinf(0.5f * ML_PI * r); cosine = cosf(0.5f * ML_PI * r);
            } else if (mapping == 2) {      // equisolid angle
                sine = r * sqrtf(fmaxf(0.0f, 2.0f - r * r)); cosine = 1.0f - r * r;
            } else {                        // orthographic
                outside = r * r > 1.0f;
                sine = r; cosine = sqrtf(fmaxf(0.0f, 1.0f - r * r));
            }
            const float across = distance > 0.0f ? x / distance : 1.0f, along = distance > 0.0f ? y / distance : 0.0f;
            direction = normalize(right * (sine * across) + up * (sine * along) + forward * cosine);
            outside = outside || atan2f(sine, cosine) > lens[3];
        } else {
            const float latitude = lens[0] * (0.5f * sy + 0.5f) + lens[1], longitude = lens[2] * (0.5f * sx + 0.5f) + lens[3];
            direction = normalize(right * (cosf(latitude) * sinf(longitude)) + up * sinf(latitude)
                                  + forward * (cosf(latitude) * cosf(longitude)));
        }
    }
    return direction;
}

// Where a camera ray starts for a place on the picture: the eye, or for an orthographic camera the place on its window.
// An orthographic camera's window is shorter by its pixel aspect ratio (cameraProjectionValues[1], 0 read as 1), as
// MoonRay's OrthographicCamera divides its window's height by it.
ML_INLINE float3 cameraStart(float sx, float sy) {
    const float3 eye = vec(params.cameraOrigin);
    if (params.cameraProjection != 3) return eye;
    const float half = 0.5f * params.cameraProjectionValues[0];
    const float aspect = params.cameraProjectionValues[1] > 0.0f ? params.cameraProjectionValues[1] : 1.0f;
    return eye + normalize(vec(params.cameraU)) * (sx * half)
         + normalize(vec(params.cameraV)) * (sy * half * float(params.height) / (float(params.width) * aspect));
}

// A DomeMaster3D camera's stereo eye (DomeMaster3DCamera::createRayImpl): the eye sits params.domeOffset across from the
// middle, turned with the ray's longitude about the up axis, and the ray goes from it to where the middle's ray reaches at
// the convergence distance. Only for a spherical camera that has an eye; sx and sy are the place on the picture.
// The offset is scaled by the interocular distance map's red where the pixel falls (params.separation, scene form 'i'),
// read as MoonRay reads it, by the pixel's place over the picture's size (rows from the picture's foot, the map's top
// row first). A SphericalCamera's Inside Out with an offset radius (form 'i'): the ray starts that far out along its way
// and is turned back (SphericalCamera::createRayImpl).
ML_INLINE void domeEye(float sx, float sy, float3& origin, float3& direction) {
    if (params.cameraProjection != 2) return;
    if (params.domeOffset != 0.0f) {
        float offset = params.domeOffset;
        if (params.separation && params.separationSize) {
            const float* table = reinterpret_cast<const float*>(params.separation);
            const float n = float(params.separationSize);
            const float x = clamp((0.5f * sx + 0.5f) * n - 0.5f, 0.0f, n - 1.0f), y = clamp((0.5f * sy + 0.5f) * n - 0.5f, 0.0f, n - 1.0f);
            const unsigned x0 = unsigned(x), y0 = unsigned(y), x1 = min(x0 + 1u, params.separationSize - 1u), y1 = min(y0 + 1u, params.separationSize - 1u);
            const float fx = x - float(x0), fy = y - float(y0), w = float(params.separationSize);
            const float top = table[unsigned(y0 * w) + x0] * (1.0f - fx) + table[unsigned(y0 * w) + x1] * fx;
            const float low = table[unsigned(y1 * w) + x0] * (1.0f - fx) + table[unsigned(y1 * w) + x1] * fx;
            offset *= top * (1.0f - fy) + low * fy;
        }
        const float longitude = params.cameraProjectionValues[2] * (0.5f * sx + 0.5f) + params.cameraProjectionValues[3];
        const float3 right = normalize(vec(params.cameraU)), forward = normalize(vec(params.cameraW));
        // In the camera's own space (x right, z back), the eye is (offset cos phi, 0, offset sin phi).
        const float3 eye = right * (offset * cosf(longitude)) - forward * (offset * sinf(longitude));
        const float reach = params.domeParallax > 0.0f ? params.domeParallax : 1.0f;
        direction = normalize(direction * reach - eye);
        origin = origin + eye;
    }
    if (params.cameraInsideOut) {
        origin = origin + direction * params.cameraOffsetRadius;
        direction = -direction;
    }
}

// A MoonRay camera item's clipping planes (params.cameraNear, cameraFar): the camera ray moved up to the near plane, and
// how far it may then go, by MoonRay's own rules for each kind of camera. Nothing is changed where neither is set.
ML_INLINE void cameraClip(float3& origin, float3 direction, float& reach) {
    if (!(params.cameraNear > 0.0f) && !(params.cameraFar > 0.0f)) return;
    const float farthest = params.cameraFar > 0.0f ? params.cameraFar : 1e16f;
    float from = params.cameraNear > 0.0f ? params.cameraNear : 0.0f, to = farthest;
    if (params.cameraProjection == 0) {
        // Planes square to the view (PerspectiveCamera getClipPlaneT): a ray off the middle reaches them later.
        const float along = dot(direction, normalize(vec(params.cameraW)));
        if (!(along > 1e-6f)) return;
        from /= along;
        to = params.cameraFar > 0.0f ? farthest / along : 1e16f;
#if ML_LENS
        if (params.lens) {
            // They are measured from the camera's place, a vintage lens's film, and its ray starts at the glass before it.
            const float ahead = dot(origin - vec(params.cameraOrigin), normalize(vec(params.cameraW))) / along;
            from = fmaxf(from - ahead, 0.0f);
            if (params.cameraFar > 0.0f) to = fmaxf(to - ahead, from);
        }
#endif
    } else if (params.cameraProjection == 3) {
        // The rays start on the near plane and run (far - near) (OrthographicCamera createSimpleRay).
        to = params.cameraFar > 0.0f ? farthest : 1e16f;
    }
    origin = origin + direction * from;
    reach = fmaxf(to - from, 0.0f);
}

// Depth of field (a perspective camera with a lens): the ray leaves a point on the lens, drawn from seed, and still
// passes through where the pinhole ray meets the plane in focus. For the beauty's camera rays and the AOVs' alike
// (__raygen__aovs), with the same numbers drawn, so the alpha, depth and the rest are as blurred as the picture.
ML_INLINE void lensRay(float3& origin, float3& direction, Seed& seed) {
    if (!(params.lensRadius > 0.0f && params.cameraProjection == 0)) return;
    float lensX, lensY;
    const float u = rnd(seed), v = rnd(seed);
    if (params.bokehSize) {
        // A bokeh image: a row by the sums down it, a place in that row by the sums across it, then a point within
        // that cell; the image fills the square the lens fits in, its top up, turned as the blades are.
        const unsigned n = params.bokehSize;
        const float* sums = reinterpret_cast<const float*>(params.bokeh);
        unsigned low = 0, high = n;
        while (high - low > 1) { const unsigned mid = (low + high) / 2; if (sums[mid] <= v) low = mid; else high = mid; }
        const float rowSpan = fmaxf(sums[low + 1] - sums[low], 1e-12f);
        const float* across = sums + (n + 1) + size_t(low) * (n + 1);
        unsigned left = 0, right = n;
        while (right - left > 1) { const unsigned mid = (left + right) / 2; if (across[mid] <= u) left = mid; else right = mid; }
        const float cellSpan = fmaxf(across[left + 1] - across[left], 1e-12f);
        const float x = (float(left) + clamp((u - across[left]) / cellSpan, 0.0f, 1.0f)) / float(n);
        const float y = (float(low) + clamp((v - sums[low]) / rowSpan, 0.0f, 1.0f)) / float(n);
        const float sx = 2.0f * x - 1.0f, sy = 1.0f - 2.0f * y;
        const float c = cosf(params.lensAngle), s = sinf(params.lensAngle);
        lensX = sx * c - sy * s;
        lensY = sx * s + sy * c;
    } else if (params.lensBlades) {
        // A polygon, as MoonRay's: one of its triangles, then a point spread evenly over it.
        const float scaled = u * params.lensBlades;
        const unsigned blade = min(unsigned(scaled), params.lensBlades - 1);
        const float along = scaled - blade, out = sqrtf(v), step = 2.0f * ML_PI / params.lensBlades;
        const float a0 = params.lensAngle + step * blade, a1 = a0 + step;
        lensX = out * (cosf(a0) + (cosf(a1) - cosf(a0)) * along);
        lensY = out * (sinf(a0) + (sinf(a1) - sinf(a0)) * along);
    } else {
        const float r = sqrtf(u), phi = 2.0f * ML_PI * v;
        lensX = r * cosf(phi);
        lensY = r * sinf(phi);
    }
    const float3 forward = normalize(vec(params.cameraW));
    float3 focus;
    if (params.focusTilt[0] == 0.0f && params.focusTilt[1] == 0.0f) {
        focus = origin + direction * (params.focusDistance / dot(direction, forward));
    } else {
        // A tilted lens (a tilt-shift camera, MoonRay's TiltShiftCamera): the plane of focus still crosses the view at
        // the focus distance, but leans; a ray that meets it behind the camera, or never, is in focus far off.
        const float3 normal = normalize(forward + normalize(vec(params.cameraU)) * params.focusTilt[0]
                                        + normalize(vec(params.cameraV)) * params.focusTilt[1]);
        float t = params.focusDistance * dot(normal, forward) / dot(direction, normal);
        const float farOff = 1.0e6f * fmaxf(params.focusDistance, 1.0f);
        if (!(t > 0.0f) || t > farOff) t = farOff;
        focus = origin + direction * t;
    }
    origin = origin + (normalize(vec(params.cameraU)) * lensX + normalize(vec(params.cameraV)) * lensY) * params.lensRadius;
    direction = normalize(focus - origin);
}

#if ML_LENS
// The numbers a ray takes on its way through haze and dust in a vintage lens, or a filter before it (lens_trace.h): from the
// path's own seed, after the place on the lens.
struct LensDraws {
    Seed& seed;
    __forceinline__ __device__ void operator()(unsigned, float* u) const {
        for (int i = 0; i < 4; ++i) u[i] = rnd(seed);
    }
};

// lensRay for a vintage lens, traced glass by glass (vintage/lens_trace.h): the ray from the place on the film that a pinhole
// would show at sx, sy, through a point of the pupil as that place sees it and out before the lens, in place of the pinhole's.
// Returned: the light it carries, by channel (one alone where the lens disperses and the sample traces one band), 0 where
// the glass, a ring or the hood stops it. Where no part of the pupil is seen at all the ray stays the pinhole's, for what
// the pixel shows the denoiser and the AOVs. The same numbers drawn for both, as for lensRay.
ML_INLINE float3 glassRay(float sx, float sy, unsigned pixel, float3& origin, float3& direction, Seed& seed) {
    const lenstrace::Lens& lens = *reinterpret_cast<const lenstrace::Lens*>(params.bokeh);
    const float u = rnd(seed), v = rnd(seed);
    const float r = sqrtf(u), phi = 2.0f * ML_PI * v;
    // The picture's half width and half height a unit away from the eye: times the focal length, the film's, upside down.
    const float across = length(vec(params.cameraU)), up = length(vec(params.cameraV));
    lenstrace::Traced traced;
    lenstrace::trace(lens, -lens.focal * across * (sx + params.cameraShift[0]), -lens.focal * up * (sy + params.cameraShift[1]),
                     r * cosf(phi), r * sinf(phi), lenstrace::bandOf(lens, pixel, params.sample), LensDraws{seed}, traced);
    if (!traced.seen) return vec(0.0f);
    const float3 x = vec(params.cameraU) * (1.0f / across), y = vec(params.cameraV) * (1.0f / up), z = -normalize(vec(params.cameraW));
    origin = vec(params.cameraOrigin) + (x * traced.p.x + y * traced.p.y + z * traced.p.z) * (1.0f / lens.unit);
    direction = normalize(x * traced.d.x + y * traced.d.y + z * traced.d.z);
    return vec(traced.rgb);
}
#endif


// ---- AOVs ----------------------------------------------------------------------------------------
// The geometry AOVs (AovSlot), gathered beside the beauty while params.aovs is set, at the first hit.
ML_INLINE float4* aovSlot(unsigned pixel, unsigned slot) {
    return reinterpret_cast<float4*>(params.aovs) + size_t(pixel) * AOV_SLOTS + slot;
}

// Glass in alpha (params.glassAlpha, tools/port_glass_alpha.py): how much of this sample's camera path went through glass
// alone and out of the scene, left by the beauty's program in the fourth number of the pixel's alpha slot (which nothing
// reads) for __raygen__aovs, launched after it, to take off the alpha: 1 + that amount, negative once the pixel has seen
// glass in any sample (so that where the beauty takes no more samples, its alpha is held as the beauty is).
ML_INLINE void seenThroughGlass(unsigned pixel, float amount) {
    if (!params.aovs || !params.glassAlpha) return;
    float4* slot = aovSlot(pixel, AOV_ALPHA);
    const bool marked = params.sample > 0 && slot->w < 0.0f;
    slot->w = (marked ? -1.0f : 1.0f) * (1.0f + amount);
}
// Keeps that mark through the AOV program's writes of the slot (aovBegin and aovAdd set its fourth number to 1).
ML_INLINE void markGlass(unsigned pixel, bool marked) {
    if (marked) aovSlot(pixel, AOV_ALPHA)->w = -1.0f;
}

// A sample begins: each mean made room for it (sample 0 begins them).
ML_INLINE void aovBegin(unsigned pixel) {
    const float keep = float(params.sample) / float(params.sample + 1);
    for (unsigned k = 0; k < AOV_SLOTS; ++k) {
        float4* p = aovSlot(pixel, k);
        *p = params.sample == 0 ? make_float4(0.0f, 0.0f, 0.0f, 1.0f) : make_float4(p->x * keep, p->y * keep, p->z * keep, 1.0f);
    }
}

// value, as one sample's share of the running mean.
ML_INLINE void aovAdd(unsigned pixel, unsigned slot, float3 value) {
    float4* p = aovSlot(pixel, slot);
    const float w = 1.0f / float(params.sample + 1);
    *p = make_float4(p->x + value.x * w, p->y + value.y * w, p->z + value.z * w, 1.0f);
}

// The light passes (AovPass 1 to 4), gathered beside the beauty while params.passes is set, from the beauty's own
// paths: each part of a path's light goes to the pass the camera's first surface sends it on by, so that the four add
// up to the beauty sample by sample (fog's light before the first surface apart). Switching between them is then only
// another picture read. PASS_SPLIT: the rest of the path went on from the first surface by its diffuse and its glossy
// lobes together, in the shares passShare says (diffuse; glossy the rest).
const unsigned PASS_SPLIT = 5;
ML_INLINE float4* passSlot(unsigned pixel, unsigned pass) {
    return reinterpret_cast<float4*>(params.passes) + size_t(pixel) * PASS_SLOTS + (pass - 1);
}
ML_INLINE void passBegin(unsigned pixel) {
    const float keep = float(params.sample) / float(params.sample + 1);
    for (unsigned k = 1; k <= PASS_SLOTS; ++k) {
        float4* p = passSlot(pixel, k);
        *p = params.sample == 0 ? make_float4(0.0f, 0.0f, 0.0f, 1.0f) : make_float4(p->x * keep, p->y * keep, p->z * keep, 1.0f);
    }
}
ML_INLINE void passAdd(unsigned pixel, unsigned pass, float3 value) {
    if (!pass || (value.x == 0.0f && value.y == 0.0f && value.z == 0.0f)) return;
    float4* p = passSlot(pixel, pass);
    const float w = 1.0f / float(params.sample + 1);
    *p = make_float4(p->x + value.x * w, p->y + value.y * w, p->z + value.z * w, 1.0f);
}
// The light gathered since mark goes to pass; the mark moves up to it.
ML_INLINE void passTo(unsigned pixel, unsigned pass, float3 radiance, float3& mark, float3 diffuseShare) {
    const float3 gathered = radiance - mark;
    mark = radiance;
    if (pass == PASS_SPLIT) {
        passAdd(pixel, PASS_DIFFUSE, gathered * diffuseShare);
        passAdd(pixel, PASS_GLOSSY, gathered * (vec(1.0f) - diffuseShare));
    } else passAdd(pixel, pass, gathered);
}
// At the camera's first surface (camera in scope), while passes are gathered: what the path gathers from here on goes
// to pass p.
#define PASS_NOW(p) do { if (params.passes && camera) { passTo(pixel, passNow, radiance, passMark, passShare); passNow = (p); } } while (0)

extern "C" __global__ void __raygen__moonlightipr() {
    const uint3 index = optixGetLaunchIndex();
    const unsigned pixel = index.y * params.width + index.x;
    const bool beyond = index.x < params.region[0] || index.x >= params.region[2] || index.y < params.region[1] || index.y >= params.region[3];
    seenThroughGlass(pixel, 0.0f);
    if (params.draft == 2 || (params.draft == 1 && beyond)) {
        // Draft: three rays, to here and to the pixels beside and above, and a line where what they find parts.
        // Nothing is lit or shaded, so it costs next to nothing however heavy the scene, and what is behind the
        // nearest surface is not drawn.
        Seed seed = startSeed(index.x, index.y, pixel, params.sample, params.noiseSeed);
        const float sx = 2.0f * (index.x + rnd(seed)) / params.width - 1.0f;
        const float sy = 2.0f * (index.y + rnd(seed)) / params.height - 1.0f;
        const float3 from = cameraStart(sx, sy);
        Hit here, beside, above;
        // Through the camera's own lens, so that the lines lie where a fisheye or spherical camera's picture does.
        bool unseen = false, unseenBeside = false, unseenAbove = false;
        const float3 through = cameraDirection(sx, sy, unseen);
        traceRadiance(from, through, here, 1e16f, SEEN_CAMERA);
        // A line is as wide on the picture whatever its size: about a thousandth of its width, a pixel at least.
        const float apart = 2.0f * fmaxf(1.0f, float(params.width) / 1100.0f);
        traceRadiance(cameraStart(sx + apart / params.width, sy), cameraDirection(sx + apart / params.width, sy, unseenBeside), beside, 1e16f, SEEN_CAMERA);
        traceRadiance(cameraStart(sx, sy + apart / params.height), cameraDirection(sx, sy + apart / params.height, unseenAbove), above, 1e16f, SEEN_CAMERA);
        // Where the lens sees nothing there is no line; nor between two places it does not both see.
        const float line = !unseen && ((!unseenBeside && draftEdge(here, beside)) || (!unseenAbove && draftEdge(here, above))) ? 1.0f : 0.0f;
        const float weight = 1.0f / float(params.sample + 1);
        float4* beauty = reinterpret_cast<float4*>(params.beauty) + pixel;
        const float kept = runningMean(beauty->x, line, weight);
        *beauty = make_float4(kept, kept, kept, 1.0f);
        // The denoiser is shown the lines as they are, so that it leaves them alone.
        reinterpret_cast<float4*>(params.albedo)[pixel] = make_float4(kept, kept, kept, 1.0f);
        reinterpret_cast<float4*>(params.normal)[pixel] = make_float4(0.0f, 0.0f, 0.0f, 0.0f);
        return;
    }
    // A part of the picture already clean takes no more samples: it is left as it is (see Renderer::converge).
    if (params.done && reinterpret_cast<const unsigned char*>(params.done)[(index.y / CLEAN_TILE) * params.doneColumns + index.x / CLEAN_TILE])
        return;
    if (beyond) {
        // Outside the region being rendered there is no picture: black, as MoonRay leaves it.
        reinterpret_cast<float4*>(params.beauty)[pixel] = make_float4(0.0f, 0.0f, 0.0f, 0.0f);
        if (params.half) reinterpret_cast<float4*>(params.half)[pixel] = make_float4(0.0f, 0.0f, 0.0f, 0.0f);
        reinterpret_cast<float4*>(params.albedo)[pixel] = make_float4(0.0f, 0.0f, 0.0f, 1.0f);
        reinterpret_cast<float4*>(params.normal)[pixel] = make_float4(0.0f, 0.0f, 0.0f, 0.0f);
        return;
    }
    Seed seed = startSeed(index.x, index.y, pixel, params.sample, params.noiseSeed);

    const float sx = 2.0f * (index.x + rnd(seed)) / params.width - 1.0f;
    const float sy = 2.0f * (index.y + rnd(seed)) / params.height - 1.0f;
    float3 origin = cameraStart(sx, sy);
    bool outside = false;
    float3 direction = cameraDirection(sx, sy, outside);
    domeEye(sx, sy, origin, direction);
    if (outside) {
        // Beyond the lens's field of view there is no picture.
        const float weight = 1.0f / float(params.sample + 1);
        float4* buffers[3] = {reinterpret_cast<float4*>(params.beauty) + pixel, reinterpret_cast<float4*>(params.albedo) + pixel,
                              reinterpret_cast<float4*>(params.normal) + pixel};
        for (int i = 0; i < 3; ++i) {
            const float3 kept = runningMean(make_float3(buffers[i]->x, buffers[i]->y, buffers[i]->z), vec(0.0f), weight);
            *buffers[i] = make_float4(kept.x, kept.y, kept.z, i < 2 ? 1.0f : 0.0f);
        }
        if (params.half) reinterpret_cast<float4*>(params.half)[pixel] = make_float4(0.0f, 0.0f, 0.0f, 1.0f);
        return;
    }
#if ML_LENS
    float3 lensLight = vec(1.0f);
    if (params.lens) lensLight = glassRay(sx, sy, pixel, origin, direction, seed);
    else lensRay(origin, direction, seed);
#else
    lensRay(origin, direction, seed);
#endif
    // A MoonRay camera's clipping planes: how far the first ray may go (cameraClip); later rays are not clipped.
    float firstReach = 1e16f;
    cameraClip(origin, direction, firstReach);

    const DeviceDistantLight* distantLights = reinterpret_cast<const DeviceDistantLight*>(params.distantLights);
    const DeviceLight* lights = reinterpret_cast<const DeviceLight*>(params.lights);
    float3 radiance = vec(0.0f);
    // Which light pass the path's light now goes to (PASS_NOW), 0 none yet; the light already given out; and, for
    // PASS_SPLIT, the diffuse share.
    unsigned passNow = 0;
    float3 passMark = vec(0.0f), passShare = vec(0.0f);
    if (params.passes) passBegin(pixel);
    float3 guideAlbedo = vec(0.0f), guideNormal = vec(0.0f);
    // And how deep that surface lies before the camera (0: none), and the instance it is of, counted from one: where it was in the picture before (pictureFlow).
    float guideFar = 0.0f, guideOf = 0.0f;
    // The path's weight up to the last surface, then that surface's two weights for the ray
    // leaving it: all lobes for light found along the ray, and only the lobes that may bounce on.
    float3 throughput = vec(1.0f), lightWeight = vec(1.0f), bounceWeight = vec(1.0f);
#if ML_LENS
    // The path begins with the light the lens lets through, as MoonRay's does. A sample it lets none through with gathers
    // nothing, and goes only as far as what the camera sees first, to say so to the denoiser (lensMost, below).
    throughput = lensLight;
    const float lensMost = maxComponent(lensLight);
#endif
    // The share of lightWeight that the last rough bounce's glossy lobes make, which see the environment as reflections
    // do (params.envSplit); the rest is diffuse.
    float3 glossyShare = vec(0.0f);
    float bsdfPdf = 0.0f;
    unsigned diffuseDepth = 0, glossyDepth = 0, roughDepth = 0;
    // The least roughness of what the path meets from here on (params.roughnessClamp, MoonRay's computeMinRoughness), and
    // the roughness of the lobe the path last left by.
    float leastRough = 0.0f, lobeRough = 1.0f;
    bool bounces = true;
    bool sharp = true;          // the ray left a mirror-like event, which light sampling cannot find
    unsigned mirrorDepth = 0;   // smooth glass crossings so far (params.mirrorOutsideTotal)
    // A smooth crossing past the bounce limits, followed only to find light: MoonRay still draws its lobes' samples for
    // direct lighting where it may not bounce on, and lights them by what their shadow rays meet (PathIntegrator, "we
    // still want to draw samples according to all lobes"). The step ends at whatever surface it meets; the sky or a
    // light it reaches lights it (the render settings soak at Total or Mirror bounces 0: a glass tile showed the sky in
    // MoonRay and XPU2, dark here).
    bool lightOnly = false;
    bool clampFound = false;    // whether light found along the ray is subject to the sample clamp
    // Light that scatters beneath a surface: the next ray only looks for where it comes out,
    // within reach of where it went in, and that point is then shaded as plain diffuse.
    bool probing = false;
    float reach = 1e16f;
    unsigned entryInstance = 0;
    // Whether the probe is the last step of a random walk, which meets the surface from inside the solid.
    bool walked = false;
    // How many times this path has scattered beneath a surface.
    unsigned subsurfaces = 0;
    // The kind of ray being followed, which finds only what is visible to its kind.
    unsigned seen = SEEN_CAMERA;
    bool viaMirror = false;   // the last bounce was a mirror lobe (offMirror)
    bool roughThrough = false;  // the last refraction was through a rough surface (offThrough)
    // The fog the ray is in, as its entry among the volumes, and how many edges of fog the path has crossed.
    // A camera inside a fog's box starts there (params.cameraMedium), as it never crosses that box's edge going in.
    int medium = params.cameraMedium && params.cameraMedium <= params.volumeCount ? int(params.cameraMedium) - 1 : -1;
    unsigned crossings = 0;
    // Overlapping dielectrics (mediaStep): the priority media the path is inside; and, from the surface last left, the
    // list past it and its face toward where the ray came from, taken up if the ray went on through it.
    MediaList media = {};
    MediaList pastSurface = {};
    float3 pastFace = make_float3(0.0f, 0.0f, 0.0f);
    bool pastPending = false;
    // Glass in alpha (params.glassAlpha): whether the path has gone only through glossy or mirror transmission (and past
    // cut-outs) so far, and how much of it has left the scene that way (seenThroughGlass).
    bool seeThrough = params.glassAlpha != 0;
    float glassSeen = 0.0f;

    // The light set of the surface the ray last left, which the lights it comes upon are held to.
    unsigned fromSet = 0;
#if ML_GLITTER_CODE
    // The glitter lobes of the surface the path is at (Surface::glitter), the camera's flakes among them.
    GlitterLobes glitterHere;
    // Keep Metallic Flakes (DeviceGlitter::flakes): the pixel's sum of the light the glitter at the camera's first surface
    // reflects (MoonRay's C<R.'glitter'>.*[<L.>O]): its lights' samples' share, and the share of the rest of the path
    // (from flakeMark on) that the glitter's part of the bounce carries.
    float4* flakeSum = nullptr;
    float3 flakeLight = vec(0.0f), flakeShare = vec(0.0f), flakeMark = vec(0.0f);
#endif
    for (unsigned depth = 0;; ++depth) {
        bounceSeed(seed, depth);
        Hit hit;
        if (depth == 0) {
            // The camera ray as a cone a pixel wide, for the texture sizes read where it lands (Hit::footprint): a
            // pixel's angle (for MoonRay's fisheye and spherical cameras, about the same), or, for the orthographic
            // camera, its width. Rays after it read whole pictures, as a path's later bounces blur them anyway.
            // Made narrower as the samples a pixel grow, by MoonRay's rule (PathIntegrator::initPrimaryRay: its ray
            // differentials times 1 / min(sqrt(samples a pixel), 2)): the samples spread over the pixel do the rest of its
            // filtering, so a sample reads half a pixel's width of texture from its fourth on. A whole pixel's width for
            // every sample read each image one smaller copy blurrier than MoonRay does: final renders, with their hundreds
            // of samples, looked to have their textures at a lower resolution (a report).
            const float narrower = 1.0f / fminf(sqrtf(float(params.sample + 1)), 2.0f);
            if (params.cameraProjection == 3) hit.coneWidth = narrower * params.cameraProjectionValues[0] / float(params.width);
            else if (params.cameraProjection == 0)
                hit.coneSpread = narrower * 2.0f * length(vec(params.cameraV)) / (float(params.height) * length(vec(params.cameraW)));
            else hit.coneSpread = narrower * ML_PI / float(params.height);
        }
        traceRadiance(origin, direction, hit, firstReach < 1e16f ? fminf(reach, firstReach) : reach, seen);
        firstReach = 1e16f;
        // Rain curtains drawn as overlays (Infinite Depth, Hide Drops: rainbow/rain_overlay.h; MoonRay's in
        // computeRadianceVolume): the bow each adds along this ray before what it meets, light found along the ray.
        if (ML_HAS(FEATURE_FOG) && params.rainOverlayCount && params.rainbows && !probing && !(params.aovPass && params.aovPass != PASS_EMISSION)) {
            const rainbow::Overlay* overlays = reinterpret_cast<const rainbow::Overlay*>(params.rainOverlays);
            const rainbow::View* views = reinterpret_cast<const rainbow::View*>(params.rainbows);
            const float o3[3] = {origin.x, origin.y, origin.z}, d3[3] = {direction.x, direction.y, direction.z};
            float bow[3] = {0.0f, 0.0f, 0.0f};
            bool any = false;
            // Whether the ray meets nothing (an infinite curtain, part of the sky, lights no other ray). A fog's edge is
            // no surface: the ray goes on through it (below), so past one the rest of its line is asked, surfaces only.
            // The curtain's own box is such an edge, the curtain's light added along the stretch inside it.
            int sky = hit.valid ? -1 : 1;
            for (unsigned k = 0; k < params.rainOverlayCount; ++k)
                if (overlays[k].view < params.rainbowCount) {
                    if (overlays[k].curtain.infinite && sky < 0) {
                        sky = 0;
                        if (hit.flags & MATERIAL_VOLUME) {
                            Hit beyond;
                            traceRadiance(origin, direction, beyond, 1e16f, seen, true);
                            sky = beyond.valid ? 0 : 1;
                        }
                    }
                    any = rainbow::overlay(overlays[k].curtain, views[overlays[k].view], o3, d3, hit.valid ? hit.t : 1e30f, sky > 0, bow) || any;
                }
            if (any) radiance += throughput * lightWeight * make_float3(bow[0], bow[1], bow[2]);
        }
        // A light pass takes nothing of fog before the first surface.
        const bool fogCounts = !(params.aovPass && depth == 0);
        if (ML_HAS(FEATURE_FOG) && params.volumeCount && !probing) {
            // Fogs as thick as their grids say. Each fills the unit cube its rows take the scene into, so the stretch of
            // the ray inside each is worked out from the cube, and they may overlap. Steps are drawn as if the fog were
            // everywhere as thick as all of them at their thickest together, each of which is a real stop only as often
            // as the fog there is that thick (Woodcock tracking). A fog is taken to stop every colour alike, by the
            // mean of what it stops.
            const DeviceVolume* fogs = reinterpret_cast<const DeviceVolume*>(params.volumes);
            const float limit = hit.valid ? hit.t : 1e30f;
            float from = 1e30f, to = 0.0f, most = 0.0f;
            for (unsigned i = 0; i < params.volumeCount; ++i) {
                const DeviceVolume& fog = fogs[i];
                if (!fog.grid) continue;
                float a = 0.0f, b = limit;
                for (int axis = 0; axis < 3 && b > a; ++axis) {
                    const float* row = fog.rows + axis * 4;
                    const float o = dot(vec(row), origin) + row[3], d = dot(vec(row), direction);
                    if (fabsf(d) < 1e-12f) {
                        if (o < 0.0f || o > 1.0f) b = -1.0f;
                        continue;
                    }
                    const float near = -o / d, far = (1.0f - o) / d;
                    a = fmaxf(a, fminf(near, far));
                    b = fminf(b, fmaxf(near, far));
                }
                if (!(b > a)) continue;
                from = fminf(from, a);
                to = fmaxf(to, b);
                most += (fog.extinction[0] + fog.extinction[1] + fog.extinction[2]) * (1.0f / 3.0f) * fog.peak;
            }
            if (most > 0.0f && to > from) {
                bool stopped = false;
                float at = from, anisotropy = 0.0f, stops = 0.0f, sky = 0.0f;
                float3 albedo = vec(0.0f);
                for (int k = 0; k < 1024; ++k) {
                    seedPhase(seed, QMC_FOG_STEP, k, 4);
                    at += -logf(fmaxf(1e-12f, 1.0f - rnd(seed))) / most;
                    if (at >= to) break;
                    const float3 p = origin + direction * at;
                    float thick = 0.0f;
                    float3 given = vec(0.0f);
                    albedo = vec(0.0f);
                    anisotropy = 0.0f;
                    sky = 0.0f;
                    for (unsigned i = 0; i < params.volumeCount; ++i) {
                        const DeviceVolume& fog = fogs[i];
                        if (!fog.grid) continue;
                        const float here = (fog.extinction[0] + fog.extinction[1] + fog.extinction[2]) * (1.0f / 3.0f) * fogDensity(fog, p);
                        thick += here;
                        albedo += vec(fog.albedo) * here;
                        anisotropy += fog.anisotropy * here;
                        if (!(fog.switches & FOG_NO_ENVIRONMENT)) sky += here;
                        if (fog.glow) {
                            const float4 lit = tex3D<float4>(fog.glow, dot(vec(fog.glowRows), p) + fog.glowRows[3], dot(vec(fog.glowRows + 4), p) + fog.glowRows[7],
                                                             dot(vec(fog.glowRows + 8), p) + fog.glowRows[11]);
                            given += vec(fog.emission) * make_float3(lit.x, lit.y, lit.z);
                        }
                    }
                    // The fog's own light, gathered at every step drawn, real stop or not, which is what makes the
                    // steps add up to all the light given off along the way.
                    if (given.x + given.y + given.z > 0.0f) if (fogCounts) radiance += clampSample(throughput * lightWeight * given * (1.0f / most), clampFound);
                    if (rnd(seed) * most < thick) {
                        stopped = true;
                        stops = thick;
                        albedo = albedo * (1.0f / thick);
                        anisotropy /= thick;
                        sky /= thick;
                        break;
                    }
                }
                if (stopped) {
                    seedPhase(seed, QMC_FOG_SCATTER, 0, 12);
                    // What the lamps send here goes on towards the viewer.
                    float3 here = origin + direction * at;
                    // And, for as many times as the scene allows, so does what other fog sends here, as MoonRay works it
                    // out (after Wrenninge): from here the light is followed a step at a time through the fog, each step
                    // as long as the fog where it starts makes likely, and ended where a step lands outside the fog.
                    // Each time the light has scattered before, it counts for less, fog stops less of it on its way
                    // from the lamps, and it is thrown more evenly. Here itself is order 0, in the same loop, so that
                    // fogLight is inlined once (as twice, it was the most of a fog kernel's compile).
                    float3 carried = throughput * bounceWeight * albedo, way = direction;
                    float less = 1.0f, sent = 1.0f, even = anisotropy;
                    bool clamped = roughDepth >= params.sampleClampDepth;
                    for (unsigned order = 0;; ++order) {
                        if (order > 0) {
                            if (!(bounces && order < params.maxVolumeDepth)) break;
                            seedPhase(seed, QMC_FOG_SCATTER, int(order), 12);
                            here = here + way * (-logf(fmaxf(1e-12f, 1.0f - rnd(seed))) / stops);
                            float thick = 0.0f, turned = 0.0f;
                            float3 kept = vec(0.0f);
                            for (unsigned i = 0; i < params.volumeCount; ++i) {
                                const DeviceVolume& fog = fogs[i];
                                if (!fog.grid) continue;
                                const float there = (fog.extinction[0] + fog.extinction[1] + fog.extinction[2]) * (1.0f / 3.0f) * fogDensity(fog, here);
                                thick += there;
                                kept += vec(fog.albedo) * there;
                                turned += fog.anisotropy * there;
                            }
                            if (!(thick > 0.0f)) break;
                            carried = carried * kept * (1.0f / thick);
                            // The scene's volume factors (MoonRay's defaults 0.65, 0.65 and 0.5), raised to the bounce's number.
                            less = powf(params.volumeAttenuation, float(order));
                            sent = powf(params.volumeContribution, float(order));
                            even = turned / thick * powf(params.volumePhaseAttenuation, float(order));
                            clamped = true;
                            stops = thick;
                        }
                        // An iridescent cloud's or other rain's droplets here (gridRain): their table, each colour its own way.
                        const rainbow::View* rain = gridRain(here);
                        if (bounces)
                            if (fogCounts) radiance += fogLight(here, -way, FogPhase{even, rain}, carried * sent, clamped, seed, less, sky);
                        if (rain) {
                            const float d[3] = {way.x, way.y, way.z};
                            float out[3], rgb[3];
                            rain->sample(d, fminf(rnd(seed), 0.99999994f), rnd(seed), out);
                            const float3 next = normalize(make_float3(out[0], out[1], out[2]));
                            const float cosine = dot(way, next), pdf = rain->pdf(cosine);
                            // The light comes back along the path: arriving along -next, leaving along -way.
                            const float travel[3] = {-next.x, -next.y, -next.z}, leave[3] = {-way.x, -way.y, -way.z};
                            rain->evalDirections(travel, leave, rgb);
                            carried = pdf > 0.0f ? carried * make_float3(rgb[0], rgb[1], rgb[2]) * (1.0f / pdf) : vec(0.0f);
                            way = next;
                        } else
                            way = samplePhase(way, even, rnd(seed), rnd(seed));
                    }
                    break;
                }
            }
        }
        if (medium >= 0 && !probing) {
            // In fog: how far the light gets before the fog stops it, drawn for one colour chosen evenly.
            const DeviceVolume& fog = reinterpret_cast<const DeviceVolume*>(params.volumes)[medium];
            {
            const float3 stops = vec(fog.extinction);
            seedPhase(seed, QMC_MEDIUM, 0, 4);
            const float limit = hit.valid ? hit.t : 1e30f, choice = rnd(seed);
            const float chosen = choice < 1.0f / 3.0f ? stops.x : choice < 2.0f / 3.0f ? stops.y : stops.z;
            const float reached = chosen > 0.0f ? -logf(fmaxf(1e-12f, 1.0f - rnd(seed))) / chosen : 1e30f;
            const float far = fminf(reached, limit);
            const float3 left = make_float3(expf(-stops.x * far), expf(-stops.y * far), expf(-stops.z * far));
            if (reached < limit) {
                seedPhase(seed, QMC_FOG_SCATTER, 0, 12);
                // Stopped: here the fog gives off its own light and sends the lamps' on towards the viewer. As in
                // MoonRay by default, light scatters in fog once, so the path ends here.
                const float density = average(stops * left);
                if (!(density > 0.0f)) break;
                if (fogCounts) radiance += clampSample(throughput * lightWeight * vec(fog.emission) * left * (1.0f / density), clampFound);
                const float3 on = throughput * bounceWeight * stops * vec(fog.albedo) * left * (1.0f / density);
                float3 here = origin + direction * reached;
                // And what other fog sends here, as MoonRay works it out: the light is followed a step at a time, each
                // as long as the fog makes likely, and ended where a step leaves the fog or meets something in it.
                // Each time the light has scattered before, it counts for less, fog stops less of it on its way from
                // the lamps, and it is thrown more evenly. Here itself is order 0, in the same loop (fogLight once).
                const float thickness = average(stops);
                float3 carried = on, way = direction;
                float less = 1.0f, sent = 1.0f, even = fog.anisotropy;
                const float sky = (fog.switches & FOG_NO_ENVIRONMENT) ? 0.0f : 1.0f;
                bool clamped = roughDepth >= params.sampleClampDepth;
                for (unsigned order = 0;; ++order) {
                    if (order > 0) {
                        if (!(bounces && thickness > 0.0f && order < params.maxVolumeDepth)) break;
                        seedPhase(seed, QMC_FOG_SCATTER, int(order), 12);
                        const float step = -logf(fmaxf(1e-12f, 1.0f - rnd(seed))) / thickness;
                        Hit met;
                        traceRadiance(here, way, met, step, SEEN_DIFFUSE);
                        if (met.valid) break;
                        here = here + way * step;
                        carried = carried * stops * vec(fog.albedo) * (1.0f / thickness);
                        less = powf(params.volumeAttenuation, float(order));
                        sent = powf(params.volumeContribution, float(order));
                        even = fog.anisotropy * powf(params.volumePhaseAttenuation, float(order));
                        clamped = true;
                    }
                    const rainbow::View* rain = fogRain(fog);
                    if (bounces)
                        if (fogCounts) radiance += fogLight(here, -way, FogPhase{even, rain}, carried * sent, clamped, seed, less, sky);
                    if (rain) {
                        // Rain's drops: a way drawn from their table; each colour weighed by its phase over the draw's.
                        const float d[3] = {way.x, way.y, way.z};
                        float out[3], rgb[3];
                        rain->sample(d, fminf(rnd(seed), 0.99999994f), rnd(seed), out);
                        const float3 next = normalize(make_float3(out[0], out[1], out[2]));
                        const float cosine = dot(way, next), pdf = rain->pdf(cosine);
                        const float travel[3] = {-next.x, -next.y, -next.z}, leave[3] = {-way.x, -way.y, -way.z};
                        rain->evalDirections(travel, leave, rgb);
                        carried = pdf > 0.0f ? carried * make_float3(rgb[0], rgb[1], rgb[2]) * (1.0f / pdf) : vec(0.0f);
                        way = next;
                    } else
                        way = samplePhase(way, even, rnd(seed), rnd(seed));
                }
                break;
            }
            // Not stopped before the next surface: what the other colours make of having got this far.
            const float chance = average(left);
            if (!(chance > 0.0f)) break;
            lightWeight *= left * (1.0f / chance);
            bounceWeight *= left * (1.0f / chance);
            }
        }
        const bool emerged = probing;
        if (emerged) {
            // The probe looked straight down the normal of where the light went in. Failing to find
            // the same object, the light comes out level with that point.
            const bool found = hit.valid && hit.instance == entryInstance;
            // A probe looks down onto the surface, and the side it sees is the outside. A walk comes up under the
            // surface, and the outside is the side it is heading for.
            const float3 away = walked ? direction : -direction;
            const float3 ng = found ? (dot(hit.ng, away) < 0.0f ? -hit.ng : hit.ng) : away;
            const float3 ns = found ? (dot(hit.ns, ng) < 0.0f ? -hit.ns : hit.ns) : away;
            hit.p = found ? hit.p : origin + direction * ((walked ? 0.99f : 0.5f) * reach);
            walked = false;
            hit.ng = ng;
            hit.ns = ns;
            hit.albedo = vec(1.0f);     // its colour is already in the path's weight
            hit.emission = hit.tangent = hit.subsurfaceRadius = vec(0.0f);
            hit.transmissionColor = hit.absorption = hit.frontKeep = vec(1.0f);
            hit.back = vec(0.0f);
            hit.roughness = 0.5f;
            hit.ior = 1.0001f;      // nothing is reflected on the way out
            hit.specular = 1.0f;
            hit.metallic = hit.underRoughness = hit.transmission = hit.transmissionRoughness = hit.coat = hit.coatRoughness = 0.0f;
            hit.transmissionIor = 1.5f;
            hit.anisotropy = hit.subsurface = hit.absorptionDistance = hit.abbe = 0.0f;
            hit.flags = MATERIAL_MATTE;
            hit.light = -1;
            hit.valid = 1;
            hit.curve = 0;
            direction = -ns;        // seen from straight above, as far as the diffuse lobe cares
            probing = false;
            reach = 1e16f;
        }
        const bool camera = depth == 0 && !emerged;
        // How far light is found along a scattered ray. Light that a scattered ray comes upon is light sampled a
        // second way, and what stands between is a shadow: so it is what casts shadows that stops it, which may
        // not be what the ray itself goes on to meet. MoonRay draws the same line.
        bool lightBlocked = hit.valid != 0;
        float lightReach = hit.valid ? hit.t : 1e30f;
        if (params.mixedVisibility && !camera && !emerged && !sharp) {
            Hit blocker;
            traceRadiance(origin, direction, blocker, 1e16f, SEEN_SHADOW);
            if ((blocker.valid != 0) != (hit.valid != 0) || (blocker.valid && blocker.instance != hit.instance)) {
                lightBlocked = blocker.valid != 0;
                lightReach = blocker.valid ? blocker.t : 1e30f;
            }
        }
        if (camera) {
            // A light whose Visible in Camera is on is seen where it stands, its picture on it, as MoonRay shows it:
            // in front of what is behind it, which it hides. The nearest one before the surface hit is what is seen.
            float nearest = lightReach;
            float3 shining = vec(0.0f);
            bool seenLight = false;
            for (unsigned i = 0; i < params.lightCount; ++i) {
                if (!(lights[i].pad & LIGHT_SEEN) || lights[i].type == LIGHT_MESH) continue;
                float pdf, reached = 0.0f;
                float3 emitted;
                if (!hitLightShape(lights[i], origin, direction, nearest, pdf, emitted, reached)) continue;
                if (lights[i].texture || lights[i].filterCount) emitted = emitted * lightTint(lights[i], origin, direction, reached);
                nearest = reached;
                shining = emitted;
                seenLight = true;
            }
            if (seenLight) {
                // Past every surface (nothing behind it), the light seen is background, as the sky is: the alpha leaves
                // it out (__raygen__aovs meets no surface), so a picture saved with alpha takes it out with the sky, and
                // a soft edge before it keeps none of it. Left in Emission, the coffee maker's edges blurred by depth of
                // field before its rect lights saved with a light rim (the user, 2026-12-21), as in MoonRay before its
                // Environment background took every light seen there (options.AOVS, C<Ts>*<L.>). Before a surface,
                // which it hides, it is the light's own (Emission), opaque in alpha as that surface is.
                const unsigned seenPass = hit.valid ? PASS_EMISSION : PASS_BACKGROUND;
                PASS_NOW(seenPass);
                if (!params.aovPass || params.aovPass == seenPass) radiance += throughput * shining;
                guideAlbedo = make_float3(fminf(shining.x, 1.0f), fminf(shining.y, 1.0f), fminf(shining.z, 1.0f));
                guideNormal = -direction;
                break;
            }
        }
        for (unsigned i = 0; !camera && !emerged && i < params.lightCount; ++i) {
            if (!reaches(fromSet, 1 + params.distantLightCount + i)) continue;
            float pdf;
            float3 emitted;
            if (hitLight(lights[i], origin, direction, lightReach, pdf, emitted))
                radiance += clampSample(throughput * lightWeight * emitted * seenBy(offMirror(offThrough(hiddenOf(lights[i]), roughThrough), viaMirror), sharp, seen, glossyShare)
                                        * (sharp ? 1.0f : powerHeuristic(bsdfPdf, params.lightPick ? pdf * lights[i].pick : pdf)), clampFound);
        }
        if (!lightBlocked) {
            PASS_NOW(PASS_BACKGROUND);
            // Camera rays see the background, which may differ from what lights the scene;
            // later bounces share the lighting environment with light sampling.
            float3 sky = camera ? envLookup(reinterpret_cast<const float4*>(params.envBackground), params.envBackgroundRotation, direction)
                       : params.envPortal ? vec(0.0f) : envRadiance(direction);
            float weighed = sharp ? 1.0f : powerHeuristic(bsdfPdf, envPdf(direction));
            if (params.envSplit && !camera && !params.envPortal) {
                // Each kind of ray sees the environments visible to it: a mirror's reflection what reflections see, a
                // refraction what refractions see; light off a rough surface is its diffuse lobes' and its glossy lobes'
                // shares, each weighed against the map its light samples were drawn from.
                if (sharp && seen == SEEN_REFLECTED)
                    sky = envLookup(reinterpret_cast<const float4*>(params.envReflected), params.envReflectedRotation, direction);
                else if (sharp && seen == SEEN_THROUGH)
                    sky = envLookup(reinterpret_cast<const float4*>(params.envThrough), params.envThroughRotation, direction);
                else if (!sharp) {
                    const EnvMap glossyMap = reflectedEnv();
                    sky = (vec(1.0f) - glossyShare) * sky * weighed
                        + glossyShare * envRadiance(direction, glossyMap) * powerHeuristic(bsdfPdf, envPdf(direction, glossyMap));
                    weighed = 1.0f;
                }
            }
            // Glass in alpha: the sky seen through glass alone is see-through, and goes to the Environment background pass
            // (MoonRay's C(<TS>|<TG>|<Ts>)*<L.'modo_environment'>) rather than the pass of the glass.
            const bool throughGlass = seeThrough && depth > 0;
            if (throughGlass) {
                const float3 carried = throughput * lightWeight;
                glassSeen += (carried.x + carried.y + carried.z) * (1.0f / 3.0f);
                if (params.passes) passTo(pixel, passNow, radiance, passMark, passShare);
            }
            if ((camera || reaches(fromSet, 0)) && (!camera || !params.aovPass || params.aovPass == PASS_BACKGROUND))
                radiance += clampSample(throughput * lightWeight * sky * weighed, clampFound);
            if (throughGlass && params.passes) passTo(pixel, PASS_BACKGROUND, radiance, passMark, passShare);
            if (camera) guideAlbedo = make_float3(fminf(sky.x, 1.0f), fminf(sky.y, 1.0f), fminf(sky.z, 1.0f));
            // Distant lights are found by scattered rays; the camera sees only the discs that ask to be seen, as a sun does.
            for (unsigned i = 0; i < params.distantLightCount; ++i) {
                if (!camera && !reaches(fromSet, 1 + i)) continue;
                const DeviceDistantLight& light = distantLights[i];
                // A ray of a kind the light is hidden from finds nothing of it (the camera's own switch is visible).
                const float3 open = camera ? vec(1.0f) : seenBy(offMirror(offThrough(hiddenOf(light), roughThrough), viaMirror), sharp, seen, glossyShare);
                if (maxComponent(open) <= 0.0f) continue;
                if (camera || (sharp && light.visible > 0.0f)) {
                    // The camera, and a mirror, see the disc they are told to: for a sun in a physical sky, not the one that
                    // lights the scene.
                    if (light.visible > 0.0f && dot(direction, vec(light.direction)) >= 1.0f - light.seenVersine
                        && (!camera || !params.aovPass || params.aovPass == PASS_BACKGROUND))
                        // With its picture across it, as MoonRay shows a textured disc (it was plain before 0.5.5.1).
                        radiance += clampSample(throughput * lightWeight * vec(light.seen) * distantPicture(light, direction) * open, clampFound);
                    continue;
                }
                if (dot(direction, vec(light.direction)) >= 1.0f - light.versine)
                    radiance += clampSample(throughput * lightWeight * distantRadiance(light, direction) * open
                                            * ((sharp || camera) ? 1.0f : powerHeuristic(bsdfPdf, distantPdf(light, direction))), clampFound);
            }
        }
        if (!hit.valid) break;
        // Modo's Double Sided off (MATERIAL_SINGLE_SIDED; tools/port_sidedness.py): the camera does not see a face's back.
        // The ray goes on past it, as past a fog's edge; shadows and every other ray still meet it.
        if (camera && (hit.flags & MATERIAL_SINGLE_SIDED) && dot(hit.ng, direction) > 0.0f) {
            if (++crossings > 64) break;
            origin = offsetOrigin(hit.p, hit.ng, direction);
            --depth;
            continue;
        }
        seedPhase(seed, QMC_LIGHTS, 0, 12);
        if (ML_HAS(FEATURE_FOG) && (hit.flags & MATERIAL_VOLUME) && !emerged) {
            // A surface in the plane of the fog's edge, as the floor under a box of fog standing on it, is met as far
            // off as the edge, and which of the two the trace returns is chance; going on past the edge would miss the
            // surface, in stripes. So a surface there, or a hair beyond, is the hit, met before the edge is crossed,
            // as when the trace returns it first.
            Hit surface;
            const float slack = 2e-4f * (1.0f + fmaxf(fabsf(hit.p.x), fmaxf(fabsf(hit.p.y), fabsf(hit.p.z))));
            traceRadiance(origin, direction, surface, hit.t + slack, seen, true);
            if (surface.valid) {
                hit = surface;
            } else {
                // The edge of a fog: nothing is there to see. The ray goes on, into the fog through a face that looks
                // outwards and out of it through one that looks inwards.
                if (++crossings > 64) break;
                medium = dot(hit.ng, direction) < 0.0f ? int(hit.hair) : -1;
                origin = offsetOrigin(hit.p, hit.ng, direction);
                --depth;    // crossing an edge is not a bounce
                continue;
            }
        }
        // Overlapping dielectrics: the surface left went into the list if the ray went through it; a false hit is no
        // surface, the ray going straight on (as a fog's edge is passed, not a bounce); inside a priority medium the
        // surface's indices are relative to that medium's (relativeIor, after surfaceFrom).
        float relativeIor = 1.0f;
        if (params.dielectrics) {
            if (pastPending && dot(direction, pastFace) < 0.0f) media = pastSurface;
            pastPending = false;
            if (!hit.curve && !(hit.flags & (MATERIAL_HAIR | MATERIAL_VOLUME))) {
                const bool entering = dot(hit.ng, direction) < 0.0f;
                const MediaStep stepped = mediaStep(media, hit.materialId, hit.priority, fmaxf(hit.transmissionIor, 1.0001f), entering);
                if (stepped.falseHit) {
                    media = stepped.next;
                    if (++crossings > 64) break;
                    origin = offsetOrigin(hit.p, hit.ng, direction);
                    --depth;
                    continue;
                }
                if (stepped.mediumIor != 1.0f) relativeIor = 1.0f / stepped.mediumIor;
                if (hit.priority > 0) {
                    pastSurface = stepped.next;
                    pastFace = entering ? hit.ng : -hit.ng;
                    pastPending = true;
                }
            }
        }
        // A mesh light is the surface just hit; it emits from its front face.
        const bool lightFront = hit.light >= 0 && dot(direction, hit.ng) < 0.0f;
        if (camera && !emerged && hit.light >= 0 && (lights[hit.light].pad & LIGHT_ALONE) && !(lightFront && (lights[hit.light].pad & LIGHT_SEEN))) {
            // A light that is no surface (a Modo Mesh Light's shape), met from behind: nothing is there, as in Modo.
            origin = offsetOrigin(hit.p, hit.ng, direction);
            --depth;
            continue;
        }
        if (camera && !emerged && lightFront && (lights[hit.light].pad & LIGHT_SEEN)) {
            // Seen by the camera, it is the light itself that is seen, as MoonRay shows a light it is told to show.
            const float3 shining = vec(lights[hit.light].radiance);
            PASS_NOW(PASS_EMISSION);
            if (!params.aovPass || params.aovPass == PASS_EMISSION) radiance += throughput * shining;
            guideAlbedo = make_float3(fminf(shining.x, 1.0f), fminf(shining.y, 1.0f), fminf(shining.z, 1.0f));
            guideNormal = -direction;
            break;
        }
        if (!camera && !emerged && lightFront && reaches(fromSet, 1 + params.distantLightCount + unsigned(hit.light))) {
            const DeviceLight& light = lights[hit.light];
            const float cosine = -dot(direction, hit.ng);
            if (cosine > 1e-6f) {
                const float pdf = hit.t * hit.t / (light.area * cosine);
                radiance += clampSample(throughput * lightWeight * vec(light.radiance) * seenBy(offMirror(offThrough(hiddenOf(light), roughThrough), viaMirror), sharp, seen, glossyShare)
                                        * (sharp ? 1.0f : powerHeuristic(bsdfPdf, params.lightPick ? pdf * light.pick : pdf)), clampFound);
            }
        }

        if (lightOnly) break;   // the step to find light met a surface: its light is shadowed
        const unsigned cameFrom = fromSet;     // the light set of the surface the ray left (a matte catcher's, below)
        fromSet = reinterpret_cast<const DeviceInstance*>(params.instances)[hit.instance].lightSet;
        if ((hit.flags & MATERIAL_SHADOW_CATCHER) && !emerged) {
            // The kit's shadow catcher, as MoonRay's (tools/port_shadow_catcher.py): past the camera, what it wears (its
            // emission) unlit, and the path ends. Seen by the camera, (1 - strength) of its emission outright and the rest
            // as much as its light samples are not shadowed (catcherShare); nothing bounces off it. A matte is not seen
            // itself: in place of its emission, what the camera would see past it (catcherBackground), darkened alike,
            // in the Environment background pass; its shadows are in the alpha (__raygen__aovs).
            PASS_NOW(PASS_EMISSION);
            const bool matte = (hit.flags & MATERIAL_CATCHER_MATTE) != 0;
            // Which of the cases below this is. catcherShare (a whole direct-light pass) and catcherBackground are called
            // once, at one place, for whichever it is: inlined into each case, they doubled the kernel and its compile
            // (a first preview waited minutes on OptiX, 2026-11-24).
            const bool throughGlass = !camera && matte && seeThrough && depth > 0;  // a matte seen through glass alone
            const bool pastCamera = !camera && matte && !throughGlass;              // a matte in a reflection, a bounce
            if (!camera && !matte) {
                radiance += clampSample(throughput * lightWeight * hit.emission, clampFound);
                break;
            }
            const bool asked = !params.aovPass || params.aovPass == PASS_BACKGROUND;
            float3 seenLight = vec(0.0f);
            float3 behind = vec(0.0f);
            if (pastCamera) behind = catcherPastBackground(hit.p, direction, seen, sharp, glossyShare, cameFrom);
            else if (matte) behind = catcherBackground(hit.p, direction, seenLight);
            bool wanted;
            if (throughGlass) wanted = true;
            else if (pastCamera) wanted = maxComponent(behind) > 0.0f;
            else if (!matte) wanted = !params.aovPass || params.aovPass == PASS_EMISSION;
            else wanted = maxComponent(behind + seenLight) > 0.0f && (asked || params.aovPass == PASS_EMISSION);
            float part = 1.0f;
            float3 share = vec(1.0f);
            if (wanted) share = catcherShare(hit, direction, seed, fromSet, part);
            const float3 kept = vec(1.0f - hit.catcher) + share * hit.catcher;
            if (throughGlass) {
                // As MoonRay's (tools/port_glass_alpha.py): as from the camera, what lies past it darkened by its shadows,
                // times what the glass lets through, in the Environment background pass as the sky through glass is;
                // see-through in alpha as that sky is, but for its shadows.
                const float3 carried = throughput * lightWeight;
                glassSeen += (carried.x + carried.y + carried.z) * (1.0f / 3.0f) * (1.0f - hit.catcher * (1.0f - part));
                if (params.passes) passTo(pixel, passNow, radiance, passMark, passShare);
                radiance += clampSample(carried * (behind + seenLight) * kept, clampFound);
                if (params.passes) passTo(pixel, PASS_BACKGROUND, radiance, passMark, passShare);
                break;
            }
            if (pastCamera) {
                // As MoonRay's: what that ray would find of the lights past it, darkened by its shadows; the alpha is left
                // as it is.
                if (wanted) radiance += clampSample(throughput * lightWeight * behind * kept, clampFound);
                break;
            }
            if (!matte && wanted) radiance += throughput * lightWeight * hit.emission * kept;
            if (matte) {
                if (wanted) {
                    // A light seen past it is the light's (Emission), as a camera ray that hits nothing sees it.
                    if (maxComponent(seenLight) > 0.0f && (!params.aovPass || params.aovPass == PASS_EMISSION))
                        radiance += throughput * lightWeight * seenLight * kept;
                    PASS_NOW(PASS_BACKGROUND);
                    if (asked) radiance += throughput * lightWeight * behind * kept;
                }
                behind += seenLight;
            }
            const float3 shown = matte ? behind : hit.emission;
            guideAlbedo = make_float3(fminf(shown.x, 1.0f), fminf(shown.y, 1.0f), fminf(shown.z, 1.0f));
            const float3 facing = dot(hit.ns, direction) > 0.0f ? -hit.ns : hit.ns;
            guideFar = dot(hit.p - vec(params.cameraOrigin), vec(params.cameraW));
            guideNormal = make_float3(dot(facing, normalize(vec(params.cameraU))), dot(facing, normalize(vec(params.cameraV))),
                                      -dot(facing, normalize(vec(params.cameraW))));
            break;
        }
        if (leastRough > 0.0f && (hit.flags & MATERIAL_ROUGHNESS_CLAMPED)) {
            // MoonRay's roughness clamp, as DwaBase applies it: its specular, outer specular and transmission lobes made
            // at least as rough as the path has already scattered (fireflies from indirect caustics). MoonRay's
            // UsdPreviewSurface, which most plain materials go to it as, is left as it is.
            hit.roughness = fmaxf(hit.roughness, leastRough);
            hit.coatRoughness = fmaxf(hit.coatRoughness, leastRough);
            hit.transmissionRoughness = fmaxf(hit.transmissionRoughness, leastRough);
        }
        Surface surface = surfaceFrom(hit);
        if (relativeIor != 1.0f) {
            // Inside a priority medium: the surface's index relative to the medium's, which the code below, written for
            // air outside, then bends and reflects by (into the material: medium to it; out: it to the medium).
            surface.ior = fmaxf(hit.ior, 1.0001f) * relativeIor;
            surface.transmissionIor = fmaxf(hit.transmissionIor, 1.0001f) * relativeIor;
        }
        if ((hit.flags & MATERIAL_NO_CAUSTICS) && diffuseDepth > 0) {
            // MoonRay's DwaBaseMaterial leaves its specular, outer specular, metallic and transmission parts out
            // altogether on what it calls a caustic path, one that has already left a diffuse lobe; what is beneath
            // them is then not dimmed by them either. Seen by bounced light such a surface is plain diffuse.
            surface.specular = 0.0f;
            surface.coat = 0.0f;
            surface.metallic = 0.0f;
            surface.transmission = 0.0f;
        }
        if (!emerged) {
            PASS_NOW(PASS_EMISSION);
            if (!camera || !params.aovPass || params.aovPass == PASS_EMISSION)
                radiance += clampSample(throughput * lightWeight * hit.emission, clampFound);
            if (camera && params.aovPass >= PASS_EMISSION) break;
            if (!bounces) break;
            throughput *= bounceWeight;
#if ML_LENS
            if (maxComponent(throughput) <= 0.0f && (lensMost > 0.0f || !camera)) break;
#else
            if (maxComponent(throughput) <= 0.0f) break;
#endif
        }

        // Russian roulette, once the path has had a chance to gather the main bounces.
        if (depth >= 3 && !emerged) {
#if ML_LENS
            // By what the surfaces have left of the light, not by how little of it the lens let in (Physical exposure at f/16
            // lets in a sixty-fourth, and nearly every path would end here).
            const float survive = clamp(maxComponent(throughput) / lensMost, 0.05f, 0.95f);
#else
            const float survive = clamp(maxComponent(throughput), 0.05f, 0.95f);
#endif
            if (rnd(seed) >= survive) break;
            throughput *= vec(1.0f / survive);
        }

        if (ML_HAS(FEATURE_HAIR) && hit.curve && (hit.flags & MATERIAL_HAIR)) {
            // A hair fibre scatters light all round itself, so nothing here asks which side the light is on.
            const Fibre fibre = fibreFrom(hit, reinterpret_cast<const DeviceHair*>(params.hairs)[hit.hair], -direction, leastRough);
            seeThrough = false;
            if (camera) {
                guideAlbedo = hit.albedo;
                guideFar = dot(hit.p - vec(params.cameraOrigin), vec(params.cameraW)), guideOf = float(hit.instance + 1);
                guideNormal = make_float3(dot(hit.ns, normalize(vec(params.cameraU))), dot(hit.ns, normalize(vec(params.cameraV))),
                                          -dot(hit.ns, normalize(vec(params.cameraW))));
#if ML_LENS
                if (!(lensMost > 0.0f)) break;
#endif
                // A fibre's light is all glossy, as MoonRay's hair lobes are.
                if (params.aovPass == PASS_DIFFUSE) break;
                PASS_NOW(PASS_GLOSSY);
            }
            radiance += fibreLight(fibre, hit.p, hit.ng, throughput, roughDepth >= params.sampleClampDepth, seed, fromSet);
            float3 wi;
            seedPhase(seed, QMC_BSDF, 0, 8);
            int lobe = 0;
            if (depth >= params.maxDepth || !fibreSample(fibre, seed, wi, &lobe)) break;
            // The path is now as rough as the lobe it left by, for the roughness clamp.
            if (params.roughnessClamp > 0.0f) leastRough = clamp(fibre.rough[lobe] * params.roughnessClamp, leastRough, 1.0f);
            const float3 f = fibreEval(fibre, wi, bsdfPdf);
            if (bsdfPdf <= 0.0f || maxComponent(f) <= 0.0f) break;
            direction = wi;
            seen = SEEN_DIFFUSE;
            viaMirror = false;
            lightWeight = bounceWeight = f * (1.0f / bsdfPdf);
            glossyShare = vec(0.0f);    // a fibre's light is the lighting environment's, as its light samples are
            bounces = true;
            sharp = false;
            clampFound = roughDepth >= params.sampleClampDepth;
            ++roughDepth;
            origin = offsetOrigin(hit.p, hit.ng, direction);
            continue;
        }

        // Modo's rounded edges, as shading (rounding/round_core.h bend; the user's choice, 2026-12-12): near a sharp edge of
        // a rounding mesh its shading normal turns as across the edge's fillet (a corner's ball), the turn added to the
        // shading normal it has (its smoothing, its bump), the hit itself where it is: its textures its own, n-gons only
        // their edges. Rays leaving it on the turned side start clear of the hard corner (Surface::roundFrom, below).
        bool rounded = false;
        float roundLift = 0.0f;
        float3 roundTurn = make_float3(0.0f, 0.0f, 0.0f);
        // Highlights Only (rnde::GridHighlightsOnly): the turn for the reflections; the diffuse keeps the face's normal.
        bool roundHighlights = false;
        float3 unturned = make_float3(0.0f, 0.0f, 0.0f);
        if (params.roundGrids && !hit.curve && hit.instance < params.roundInstanceCount) {
            const int grid = reinterpret_cast<const int*>(params.roundInstanceGrid)[hit.instance];
            if (grid >= 0) {
                // The turn for the side the ray arrived on (and how far out the rays leaving on it start): once a hit, in
                // the one copy of rnde::bend in the program (not inlined; the user, 2026-12-12: the GPU's compile time).
                const float3 side = dot(hit.ng, direction) > 0.0f ? -hit.ng : hit.ng;
                const float p[3] = {hit.p.x, hit.p.y, hit.p.z}, g[3] = {side.x, side.y, side.z};
                float turn[3], lift = 0.0f;
                if (rnde::bend(reinterpret_cast<const rnde::Grid*>(params.roundGrids)[grid], reinterpret_cast<const rnde::Edge*>(params.roundEdges),
                                     reinterpret_cast<const rnde::Corner*>(params.roundCorners), reinterpret_cast<const unsigned*>(params.roundCells),
                                     reinterpret_cast<const unsigned*>(params.roundList), p, g, turn, lift)) {
                    // The shading normal on that side, turned.
                    const float3 smoothSide = dot(hit.ns, side) < 0.0f ? -hit.ns : hit.ns;
                    const float3 bent = smoothSide + make_float3(turn[0], turn[1], turn[2]);
                    if (length(bent) > 0.0f) {
                        hit.ns = normalize(bent);
                        rounded = true;
                        roundHighlights = (reinterpret_cast<const rnde::Grid*>(params.roundGrids)[grid].flags & rnde::GridHighlightsOnly) != 0;
                        unturned = smoothSide;
                        roundLift = lift;
                        roundTurn = make_float3(turn[0], turn[1], turn[2]);
                    }
                }
#ifdef ML_DEBUG_ROUND
                // Debugging only (compiled in by hand): the camera sees a rounding mesh's shading normal as a colour.
                if (camera) {
                    radiance = hit.ns * 0.5f + make_float3(0.5f, 0.5f, 0.5f);
                    break;
                }
#endif
            }
        }
        // Shade the side the ray arrived on, and keep the shading normal on that side.
        const float3 toViewer = -direction;
        const bool inside = dot(hit.ng, toViewer) < 0.0f;
        const float3 ng = inside ? -hit.ng : hit.ng;
        float3 ns = dot(hit.ns, ng) < 0.0f ? -hit.ns : hit.ns;
        // The normal the diffuse is lit by: the shading normal, or, Highlights Only, the face's own (before the turn).
        const float3 smoothed = roundHighlights ? unturned : ns;
        // A rounded edge's turned geometric normal (the face's turned as its shading normal was, kept facing the viewer):
        // in place of the face's below, it lets the turned side reflect and see lights past the edge, as a fillet does.
        // Highlights Only: the face's own geometric normal and ray starts, the turn in the reflections' normal alone.
        float3 sideNg = ng;
        if (rounded && !roundHighlights) {
            float n3[3] = {ng.x, ng.y, ng.z};
            const float t3[3] = {roundTurn.x, roundTurn.y, roundTurn.z}, w3[3] = {toViewer.x, toViewer.y, toViewer.z};
            rnde::turned(n3, t3, w3);
            sideNg = make_float3(n3[0], n3[1], n3[2]);
        }
        {
            // A smoothed normal can face so far from the surface that the mirror direction of
            // the view dips below it. MoonRay bends such a normal back just far enough for its
            // reflections (the local shading normal adaption of the Iray light transport
            // paper); switching to the face normal instead drew a hard curve across smoothed faces.
            const float3 mirrored = ns * (2.0f * dot(ns, toViewer)) - toViewer;
            const float above = dot(mirrored, sideNg);
            const float margin = 0.001f;
            if (above < margin) ns = normalize(toViewer + normalize(mirrored + sideNg * (margin - above)));
        }
        surface.ownDiffuse = rounded && roundHighlights;
        // A rounded edge's turned side (rnde::bend above): its normal, and where rays leaving on it start.
        if (rounded && !roundHighlights) {
            surface.rounded = true;
            surface.roundN = sideNg;
            surface.roundFrom = hit.p + sideNg * roundLift;
        }
        Frame frame(ns);
        if (hit.anisotropy != 0.0f) {
            // A stretched lobe needs its axes: the tangent, then across it.
            const float3 across = hit.tangent - ns * dot(hit.tangent, ns);
            if (dot(across, across) > 1e-8f) frame = Frame(ns, hit.tangent);
        }
        const float3 wo = frame.toLocal(toViewer);
        surface.diffuseNormal = frame.toLocal(smoothed);
        surface.coatNormal = dot(hit.coatNormal, hit.coatNormal) > 0.5f ? frame.toLocal(hit.coatNormal) : make_float3(0.0f, 0.0f, 1.0f);
        if (surface.toonSpecular) {
            // The way the strand runs, or the surface's tangent, for a hair toon's highlight.
            const float3 along = hit.curve ? hit.curveTangent : hit.tangent - ns * dot(hit.tangent, ns);
            surface.toonAlong = dot(along, along) > 1e-12f ? frame.toLocal(normalize(along)) : make_float3(1.0f, 0.0f, 0.0f);
        }
#if ML_GLITTER_CODE
        if ((hit.flags & MATERIAL_GLITTER) && hit.glitterState && !surface.toonSpecular && !surface.matte) {
            // MoonRay's glitter: its lobes here, in the shading frame (the flakes' frame is the shading normal's own, turned
            // to a stretched lobe's tangent), as the lobes under the coat see the view.
            const Frame own(ns);
            glitterLobes(glitterHere, glitterOf(hit.iridescence), hit, hit.glitterState == 2, dot(own.t, frame.t), dot(own.t, frame.b),
                         throughCoat(surface, wo));
            if (glitterHere.energy > 0.0f || glitterHere.keep < 1.0f) surface.glitter = &glitterHere;
            const DeviceGlitter& held = glitterOf(hit.iridescence);
            if (camera && surface.glitter && held.flakes) flakeSum = reinterpret_cast<float4*>(held.flakes) + pixel;
        }
#endif

        if (camera) {
            guideAlbedo = lerp(surface.albedo, vec(1.0f), surface.transmission * (1.0f - surface.metallic));
            guideFar = dot(hit.p - vec(params.cameraOrigin), vec(params.cameraW)), guideOf = float(hit.instance + 1);
            guideNormal = make_float3(dot(ns, normalize(vec(params.cameraU))), dot(ns, normalize(vec(params.cameraV))),
                                      -dot(ns, normalize(vec(params.cameraW))));
#if ML_LENS
            if (!(lensMost > 0.0f)) break;
#endif
        }
        const bool mayBounce = depth < params.maxDepth;
        // A smooth or thin glass crossing past Total bounces, up to Mirror / Refraction (params.mirrorOutsideTotal).
        // Not at Total bounces 0: MoonRay (and XPU2, async_integrator.h) follow no lobe at all then, the glass dark.
        const bool mirrorPast = params.mirrorOutsideTotal && params.maxDepth > 0 && mirrorDepth < params.maxMirrorDepth;
        // MoonRay's mirror lobes (a smooth reflection, a smooth or thin glass crossing) are counted apart from the glossy
        // ones, against Mirror / Refraction bounces (max_mirror_depth), and within Total bounces (PathIntegrator: a lobe
        // may be followed while the ray's depth is under max_depth and its own kind's count under its own limit).
        const bool mirrorBounces = (mayBounce && mirrorDepth < params.maxMirrorDepth) || mirrorPast;

        // An open mesh (a plane, a wing) closes no solid: from behind it refracts as thin geometry does, from its front
        // (DeviceMesh::openSurface; MoonRay's Source Override, tools/port_open_mesh_refraction.py).
        if (inside && surface.transmission > 0.0f && !surface.thin && !hit.openSurface) {
            // The solid absorbs along the stretch just crossed: its transmission colour is what
            // is left after absorptionDistance.
            if (hit.absorptionDistance > 0.0f) {
                const float depths = hit.t / hit.absorptionDistance;
                throughput *= make_float3(powf(clamp(hit.absorption.x, 1e-6f, 1.0f), depths),
                                          powf(clamp(hit.absorption.y, 1e-6f, 1.0f), depths),
                                          powf(clamp(hit.absorption.z, 1e-6f, 1.0f), depths));
            }
            // Leaving a solid the light entered: a plain interface, mirrored back or bent out. Through a rough one, the
            // lights beyond it are sampled first, as MoonRay samples them at every surface, with or without a bounce left
            // (lightThrough); the way out found below is then weighed against those samples.
            const bool roughOut = surface.transmissionAlpha > 0.0f && !(camera && params.aovPass == PASS_DIFFUSE);
            // Out through a rough face, or back off it, is a glossy bounce as on the way in: Glossy bounces as well as Total.
            // Counted against Total alone, light went on through a glass dragon's folds where MoonRay's had stopped and
            // filled them milky (the tester's dragon, 2026-12-07; XPU2's were dark, as MoonRay's).
            const bool roughLeaves = mayBounce && glossyDepth < params.maxGlossyDepth;
            if (roughOut) {
                PASS_NOW(PASS_GLOSSY);
                radiance += lightThrough(surface.transmissionAlpha, surface.transmissionIor, wo, frame, hit.p, ng,
                                         throughput * surface.transmissionColor, roughDepth >= params.sampleClampDepth, seed, fromSet,
                                         roughLeaves);
            }
            if (!(surface.transmissionAlpha <= 0.0f ? mirrorBounces : roughLeaves) || (camera && params.aovPass == PASS_DIFFUSE)) break;
            if (surface.transmissionAlpha <= 0.0f) ++mirrorDepth;
            if (params.roughnessClamp > 0.0f) leastRough = clamp(hit.transmissionRoughness * params.roughnessClamp, leastRough, 1.0f);
            PASS_NOW(PASS_GLOSSY);
            float3 tint;
            const float ior = spectralIor(surface.transmissionIor, hit.abbe, rnd(seed), tint);
            const float3 h = surface.transmissionAlpha > 0.0f ? sampleThroughFacet(surface.transmissionAlpha, wo, rnd(seed), rnd(seed))
                                                              : make_float3(0.0f, 0.0f, 1.0f);
            float3 wi;
            const bool mirrored = rnd(seed) < fresnel(dot(wo, h), surface.transmissionIor, 1.0f);
            if (mirrored) tint = vec(1.0f);
            const bool kept = mirrored || !refractThrough(wo, h, ior, 1.0f, wi);   // thrown back inside
            if (kept) wi = reflectAbout(wo, h);
            if (kept) seeThrough = false;   // a reflection, inside or not, is opaque (glass in alpha)
            // MoonRay's iridescence wraps the dielectric's reflection on the way out as on the way in.
            if (ML_HAS(FEATURE_IRIDESCENCE) && kept && surface.iridescence && !surface.iridescence->coat)
                tint = tint * iridescenceTint(*surface.iridescence, clamp(dot(wo, h), 0.0f, 1.0f));
            direction = frame.toWorld(wi);
            seen = kept ? SEEN_REFLECTED : SEEN_THROUGH;
            viaMirror = false;
            // MoonRay's material tints the light at every crossing of the surface, in as out: its transmission colour
            // is the colour of the lobe itself. Light thrown back inside is not tinted.
            lightWeight = bounceWeight = kept ? tint : tint * surface.transmissionColor;
            // Bent out through a rough face: a sampled lobe, whose light the samples above share (lightThrough).
            sharp = !(roughOut && !kept);
            if (!sharp) {
                bsdfPdf = throughPdf(surface.transmissionAlpha, surface.transmissionIor, wo, wi);
                glossyShare = vec(1.0f);
                if (!(bsdfPdf > 0.0f)) sharp = true;   // no facet would have bent it so: as before, whole
            }
            clampFound = roughDepth >= params.sampleClampDepth;
            if (surface.transmissionAlpha > 0.0f) { ++roughDepth; ++glossyDepth; }
            origin = leaveFrom(surface, hit.p, ng, direction);
            continue;
        }

        // Which lobes may send the path on. MoonRay counts diffuse and glossy bounces apart.
        const bool diffuseBounces = mayBounce && diffuseDepth < params.maxDiffuseDepth;
        const bool roughBounces = mayBounce && glossyDepth < params.maxGlossyDepth;
        // A smooth reflection (roughness 0, as MoonRay makes a MirrorReflection lobe of it) is a mirror bounce.
        const bool smoothShine = hit.roughness < MIRROR_ROUGHNESS && (surface.coat <= 0.0f || hit.coatRoughness < MIRROR_ROUGHNESS);
        const bool glossyBounces = smoothShine ? mirrorBounces : roughBounces;
        Lobes lobes = lobeWeights(surface, wo);
        // Light that scatters beneath the surface is gathered where it comes out again, so at
        // this point only the mirror-like lobes are lit. The share that scatters is chosen by
        // chance, as is whether this path follows it.
        // A random walk starts from whichever side was met, as MoonRay's does: light sent through the surface by diffuse
        // transmission walks from the inside of the far wall.
        const bool scatters = ML_HAS(FEATURE_SUBSURFACE) && (!inside || (hit.flags & MATERIAL_RANDOM_WALK)) && subsurfaces < params.maxSubsurface
                              && hit.subsurface > 0.0f && maxComponent(hit.subsurfaceRadius) > 0.0f
                              && lobes.specular < 1.0f && !(camera && params.aovPass == PASS_GLOSSY) && rnd(seed) < hit.subsurface;
        const float beneath = scatters ? 1.0f - lobes.specular : 0.0f;
        if (scatters) {
            surface.diffuseScale = 0.0f;
            lobes = lobeWeights(surface, wo);
        } else if (diffuseBounces != glossyBounces && !surface.matte) {
            // Sample only what may bounce on; with nothing left, the ray still looks for lights.
            lobes.specular = glossyBounces ? 1.0f : 0.0f;
        }
        const bool lit = roughDepth >= params.sampleClampDepth;   // this surface was reached by scattering off something rough
        // At the camera's first surface, while passes are gathered, the lights' samples are glossy but for their diffuse share.
        float3 litDiffuse = vec(0.0f);
        float2 litShaded = make_float2(0.0f, 0.0f);     // the lights' samples as they reach it, and as they would unblocked
        const bool splitLit = params.passes && camera;
        PASS_NOW(PASS_GLOSSY);
        radiance += directLight(surface, lobes, wo, frame, hit.p, ng, throughput, lit, seed, hit.lift, fromSet,
                                camera ? params.aovPass : 0u, splitLit ? &litDiffuse : nullptr, splitLit ? &litShaded : nullptr
#if ML_GLITTER_CODE
                                , nullptr, flakeSum && camera ? &flakeLight : nullptr
#endif
                                );
        if (splitLit) {
            passAdd(pixel, PASS_DIFFUSE, litDiffuse);
            passMark += litDiffuse;
            // The shadow matte: the share of the direct light that was blocked.
            if (litShaded.y > 0.0f) passAdd(pixel, PASS_SHADOW, vec(clamp(1.0f - litShaded.x / litShaded.y, 0.0f, 1.0f)));
        }

        // The light that enters a transmissive surface goes through it rather than scattering.
        seedPhase(seed, QMC_BSDF, 0, 8);
        const bool smoothThrough = surface.thin || surface.transmissionAlpha <= 0.0f;
        // Past the limits a smooth crossing is still followed one step, to find light alone (lightOnly).
        const bool lookOnly = smoothThrough && !surface.thin && !mirrorBounces && !(camera && params.aovPass == PASS_DIFFUSE);
        // How much enters, and which way it bends, by the surface's own smoothed normal, as MoonRay's transmission lobe
        // has it: MoonRay bends the normal (above) for its reflection lobes alone. Crossed by the bent one, a glass edge
        // let almost nothing in and glinted white at its silhouette (a tester's dragon, 2026-12-07; XPU2 had no rim).
        // The bent normal is kept where the smoothed one faces away from the viewer, or under a coat.
        const bool ownWay = !surface.thin && surface.coat <= 0.0f && dot(smoothed, toViewer) > 1e-3f && dot(smoothed, ns) < 0.99999f;
        const Frame crossing = ownWay ? Frame(smoothed) : frame;
        const float3 woCross = ownWay ? crossing.toLocal(toViewer) : wo;
        // Through rough glass is a glossy bounce, as MoonRay's transmission lobe is: it takes Glossy bounces as well as Total.
        // Taken against Total alone, light went on through a glass dragon's folds, where MoonRay's had stopped two
        // crossings in, and filled them milky (the tester's dragon, 2026-12-07; XPU2's were dark, as MoonRay's).
        const float through = ((smoothThrough ? mirrorBounces : roughBounces) || lookOnly) ? transmitted(surface, woCross) : 0.0f;
        if (params.terminators && !(through > 0.0f) && surface.transmission > 0.0f && !(camera && params.aovPass == PASS_DIFFUSE)) {
            // Its bounces run out here: the ray termination lights its way through would meet, unblocked, take the
            // place of what lies beyond (MoonRay's ray_termination, scene form 'i'). The way is the smooth one through
            // the surface's own normal; a thin sheet's straight on.
            const float share = transmitted(surface, woCross);
            float3 wiEnd = -woCross;
            bool goes = share > 0.0f;
            if (goes && !surface.thin) goes = refractThrough(woCross, make_float3(0.0f, 0.0f, 1.0f), 1.0f, surface.transmissionIor, wiEnd);
            if (goes) {
                const float3 out = (surface.thin ? frame : crossing).toWorld(wiEnd);
                radiance += clampSample(throughput * surface.transmissionColor * share * terminatorLight(leaveFrom(surface, hit.p, ng, out), out, fromSet),
                                        roughDepth >= params.sampleClampDepth);
            }
        }
        const float u1 = rnd(seed), u2 = rnd(seed);
        if (rnd(seed) < through) {
            if (lookOnly) lightOnly = true;
            if (camera && params.aovPass == PASS_DIFFUSE) break;
            if (smoothThrough) ++mirrorDepth;
            if (params.roughnessClamp > 0.0f)
                leastRough = clamp((surface.thin ? 0.0f : hit.transmissionRoughness) * params.roughnessClamp, leastRough, 1.0f);
            PASS_NOW(PASS_GLOSSY);
            float3 wi = -wo;    // thin sheets and missing facets pass the light straight on
            float3 tint = vec(1.0f);
            if (!surface.thin) {
                const float ior = spectralIor(surface.transmissionIor, hit.abbe, rnd(seed), tint);
                // Under a coat that bends (MoonRay's UnderClearcoatTransmissionBsdfLobe), the way into the glass is worked
                // out from the view as the coat has bent it, as if from air: a coated glass bends light the more going in.
                // It was refracted from the view itself, and a coated glass ball was 25% brighter than MoonRay's.
                const float3 woIn = coatBends(surface) ? throughCoat(surface, woCross) : woCross;
                const float3 h = surface.transmissionAlpha > 0.0f ? sampleThroughFacet(surface.transmissionAlpha, woIn, u1, u2)
                                                                  : make_float3(0.0f, 0.0f, 1.0f);
                if (!refractThrough(woIn, h, 1.0f, ior, wi)) {
                    wi = reflectAbout(woIn, h);
                    seeThrough = false;
                }
            }
            direction = (surface.thin ? frame : crossing).toWorld(wi);
            seen = SEEN_THROUGH;
            roughThrough = !surface.thin && surface.transmissionAlpha > 0.0f;
            viaMirror = false;
            // Chosen in proportion to its share of the light, so only the tint remains.
            lightWeight = bounceWeight = surface.transmissionColor * tint;
            sharp = true;
            clampFound = roughDepth >= params.sampleClampDepth;
            if (!smoothThrough) { ++roughDepth; ++glossyDepth; }
            bounces = true;
            origin = leaveFrom(surface, hit.p, ng, direction);
            continue;
        }
        // From here the path leaves by a reflection, diffuse light or light beneath the surface: no longer see-through.
        seeThrough = false;

        if (scatters && (hit.flags & MATERIAL_RANDOM_WALK) && rnd(seed) < beneath) {
            if (params.roughnessClamp > 0.0f) leastRough = clamp(params.roughnessClamp, leastRough, 1.0f);
            PASS_NOW(PASS_DIFFUSE);
            ++subsurfaces;
            // MoonRay's random walk: the light is followed through the solid, from where it goes in to where it
            // comes out. How far it goes between scatterings, and how much of it each scattering keeps, come
            // from the surface's colour and its scattering radius by MoonRay's own fit (VolumeSubsurface.cc,
            // after Chiang and others, Practical and Controllable Subsurface Scattering).
            // The colour it scatters by is what diffuse transmission leaves of the surface's (MoonRay's reflectionAlbedo).
            const float3 scatterColour = surface.albedo * surface.frontKeep;
            const float3 a = make_float3(fmaxf(scatterColour.x, 0.001f), fmaxf(scatterColour.y, 0.001f), fmaxf(scatterColour.z, 0.001f));
            const float3 d = make_float3(fmaxf(hit.subsurfaceRadius.x * 0.3333f, 0.001f), fmaxf(hit.subsurfaceRadius.y * 0.3333f, 0.001f),
                                         fmaxf(hit.subsurfaceRadius.z * 0.3333f, 0.001f));
            const float3 kept = make_float3(1.0f - expf(-3.25172f * a.x * a.x * a.x + 1.2166f * a.x * a.x - 4.75914f * a.x),
                                            1.0f - expf(-3.25172f * a.y * a.y * a.y + 1.2166f * a.y * a.y - 4.75914f * a.y),
                                            1.0f - expf(-3.25172f * a.z * a.z * a.z + 1.2166f * a.z * a.z - 4.75914f * a.z));
            const float3 sigmaT = make_float3(1.0f / (d.x * (1.9f - a.x + 3.5f * (a.x - 0.8f) * (a.x - 0.8f))),
                                              1.0f / (d.y * (1.9f - a.y + 3.5f * (a.y - 0.8f) * (a.y - 0.8f))),
                                              1.0f / (d.z * (1.9f - a.z + 3.5f * (a.z - 0.8f) * (a.z - 0.8f))));
            const float3 sigmaS = sigmaT * kept;
            // What MoonRay steers the walk by: the greatest eigenvalue of how light spreads in such a medium.
            const float3 rest = vec(1.0f) - kept;
            const float3 kappa = make_float3(sqrtf(3.0f * rest.x) * (1.0f - rest.x * (0.4f + rest.x * (12.0f / 175.0f + rest.x * (2.0f / 125.0f + rest.x * 166.0f / 67375.0f)))),
                                             sqrtf(3.0f * rest.y) * (1.0f - rest.y * (0.4f + rest.y * (12.0f / 175.0f + rest.y * (2.0f / 125.0f + rest.y * 166.0f / 67375.0f)))),
                                             sqrtf(3.0f * rest.z) * (1.0f - rest.z * (0.4f + rest.z * (12.0f / 175.0f + rest.z * (2.0f / 125.0f + rest.z * 166.0f / 67375.0f)))));
            const float3 v0 = make_float3(1.0f / fmaxf(kappa.x, 1e-6f), 1.0f / fmaxf(kappa.y, 1e-6f), 1.0f / fmaxf(kappa.z, 1e-6f));
            const float3 norm = make_float3(1.0f / logf((v0.x + 1.0f) / (v0.x - 1.0f)), 1.0f / logf((v0.y + 1.0f) / (v0.y - 1.0f)),
                                            1.0f / logf((v0.z + 1.0f) / (v0.z - 1.0f)));
            // Straight through with no scattering at all, which a thin part lets happen: plain absorption.
            const float3 straight = make_float3(-logf(fmaxf(a.x - 1e-6f, 1e-6f)) / d.x, -logf(fmaxf(a.y - 1e-6f, 1e-6f)) / d.y,
                                                -logf(fmaxf(a.z - 1e-6f, 1e-6f)) / d.z);
            // What goes in is what the surface did not reflect; its colour comes from the walk.
            const float3 entered = vec(entering(surface, wo) * (1.0f - surface.transmission) / ((1.0f - through) * beneath));
            float3 weight = entered, from = hit.p, along = -ns;
            float far = 0.0f;
            bool out = false, lost = false;
            // A try that leaves without scattering after the first step is not counted, as MoonRay does not count
            // it: it is taken again, as often as MoonRay has tries to spare, which is its subsurface samples (four,
            // as the scene has them unless told) where the camera or a mirror sees the surface, and one after that.
            // Where none of them counts, at a thin edge, nothing comes of it there, as in MoonRay.
            const int tries = roughDepth == 0 ? 4 : 1;
            for (int attempt = 0; attempt < tries && !out && !lost; ++attempt) {
                weight = entered;
                seedPhase(seed, QMC_WALK_START, attempt, 4);
                const float3 local = sampleDiffuse(rnd(seed), rnd(seed));
                along = -(frame.t * local.x + frame.b * local.y + ns * local.z);
                from = offsetOrigin(hit.p, ng, along);
                Hit wall;
                {
                    const float sum = weight.x + weight.y + weight.z, pick = rnd(seed) * sum;
                    const float rate = pick < weight.x ? straight.x : pick < weight.x + weight.y ? straight.y : straight.z;
                    const float step = -logf(fmaxf(1e-7f, 1.0f - rnd(seed))) / rate;
                    traceRadiance(from, along, wall, step, SEEN_ALL);
                    if (wall.valid && wall.instance == hit.instance) {
                        const float3 tr = make_float3(expf(-straight.x * wall.t), expf(-straight.y * wall.t), expf(-straight.z * wall.t));
                        const float chance = (weight.x * tr.x + weight.y * tr.y + weight.z * tr.z) / sum;
                        weight = weight * tr * (1.0f / fmaxf(chance, 1e-20f));
                        far = wall.t;
                        out = true;
                        break;
                    }
                }
                // From here on the walk is MoonRay's own, step for step (PathIntegratorSubsurface.cc): after two
                // scatterings nine steps in ten are steered back toward the surface (Dwivedi sampling), and each
                // step is weighed by the one density MoonRay gives it. That weighing is part of how MoonRay's
                // random walk looks; a walk weighed by the book comes out brighter than MoonRay's.
                bool scattered = false, steered = false;
                seedPlain(seed);    // the steps draw from the old stream, as fog's do
                for (int event = 0; event < 256; ++event) {
                    const float sum = weight.x + weight.y + weight.z;
                    if (!(sum > 0.0f)) { lost = true; break; }
                    const float plain = event > 1 ? 0.1f : 1.0f;
                    const float3 share = weight * (1.0f / sum);
                    const float pick = rnd(seed);
                    const int channel = pick < share.x ? 0 : pick < share.x + share.y ? 1 : 2;
                    float cosine = dot(along, ns);
                    const float3 sigmaP = make_float3(sigmaT.x * (1.0f - cosine / v0.x), sigmaT.y * (1.0f - cosine / v0.y), sigmaT.z * (1.0f - cosine / v0.z));
                    const float3 rates = steered ? sigmaP : sigmaT;
                    const float rate = channel == 0 ? rates.x : channel == 1 ? rates.y : rates.z;
                    const float step = -logf(fmaxf(1e-7f, 1.0f - rnd(seed))) / fmaxf(rate, 1e-20f);
                    traceRadiance(from, along, wall, step, SEEN_ALL);
                    if (wall.valid && wall.instance == hit.instance) {
                        if (!scattered) break;     // not counted: taken again
                        const float3 tr = make_float3(expf(-sigmaT.x * wall.t), expf(-sigmaT.y * wall.t), expf(-sigmaT.z * wall.t));
                        const float3 trp = make_float3(expf(-sigmaP.x * wall.t), expf(-sigmaP.y * wall.t), expf(-sigmaP.z * wall.t));
                        const float chance = share.x * (plain * tr.x + (1.0f - plain) * trp.x) + share.y * (plain * tr.y + (1.0f - plain) * trp.y)
                                           + share.z * (plain * tr.z + (1.0f - plain) * trp.z);
                        weight = weight * tr * (1.0f / fmaxf(chance, 1e-20f));
                        far = wall.t;
                        out = true;
                        break;
                    }
                    // A scattering: on from there.
                    scattered = true;
                    from = from + along * step;
                    const float3 tr = make_float3(expf(-sigmaT.x * step), expf(-sigmaT.y * step), expf(-sigmaT.z * step));
                    const float3 dense = sigmaT * tr;
                    const float3 denseP = make_float3(sigmaP.x * expf(-sigmaP.x * step), sigmaP.y * expf(-sigmaP.y * step), sigmaP.z * expf(-sigmaP.z * step));
                    weight = weight * tr * sigmaS * (0.25f / ML_PI);
                    const float u = rnd(seed), turn = 2.0f * ML_PI * rnd(seed);
                    const bool back = rnd(seed) < 0.9f;
                    float3 local;
                    if (u < plain) {
                        // Any way at all.
                        steered = false;
                        const float z = 1.0f - 2.0f * (u / plain), ring = sqrtf(fmaxf(0.0f, 1.0f - z * z));
                        local = make_float3(ring * cosf(turn), ring * sinf(turn), z);
                        along = frame.t * local.x + frame.b * local.y + ns * local.z;
                        cosine = back ? local.z : -local.z;
                    } else {
                        // Steered: mostly back toward the surface the light came in by.
                        steered = true;
                        const float r = (u - plain) / (1.0f - plain);
                        const float v = channel == 0 ? v0.x : channel == 1 ? v0.y : v0.z;
                        cosine = v - (v + 1.0f) * powf((v - 1.0f) / (v + 1.0f), r);
                        const float ring = sqrtf(fmaxf(0.0f, 1.0f - cosine * cosine));
                        local = make_float3(ring * cosf(turn), ring * sinf(turn), cosine);
                        along = normalize(frame.t * local.x + frame.b * local.y + ns * local.z);
                        if (!back) along = -along;
                    }
                    const float3 steer = make_float3(norm.x / (v0.x - cosine), norm.y / (v0.y - cosine), norm.z / (v0.z - cosine)) * (0.5f / ML_PI);
                    const float density = share.x * (plain * (0.25f / ML_PI) * dense.x + (1.0f - plain) * steer.x * denseP.x)
                                        + share.y * (plain * (0.25f / ML_PI) * dense.y + (1.0f - plain) * steer.y * denseP.y)
                                        + share.z * (plain * (0.25f / ML_PI) * dense.z + (1.0f - plain) * steer.z * denseP.z);
                    weight = weight * (1.0f / fmaxf(density, 1e-20f));
                    if (event == 255) lost = true;     // never came out: counted, as nothing
                }
                if (scattered && !out) lost = true;
            }
            if (!out || !finite(weight)) break;
            throughput *= weight;
            // The last step again, as the probe that finds where the light comes out.
            entryInstance = hit.instance;
            origin = from;
            direction = along;
            seen = SEEN_ALL;
            viaMirror = false;
            reach = far * 1.01f + 1e-5f;
            probing = true;
            walked = true;
            --depth;    // coming out again is not a bounce
            continue;
        }

        if (scatters && rnd(seed) < beneath) {
            if (params.roughnessClamp > 0.0f) leastRough = clamp(params.roughnessClamp, leastRough, 1.0f);
            PASS_NOW(PASS_DIFFUSE);
            ++subsurfaces;
            // MoonRay's diffusion, as its integrator works it out (PathIntegratorSubsurface.cc). Where the light
            // comes out is looked for from several points drawn from the profile, each projected onto the surface
            // along the normal (three times in four) or along one of the two directions across it, so that a
            // surface that turns away, an edge or a thin part is found as well as a flat one; each find is
            // weighed by how likely every one of those ways was to make it. What those finds add up to is set
            // against what a flat, endless surface would give, and made up to it: a small or thin shape loses
            // none of its light for being small. And light is looked for through the solid, on a far side that
            // faces away, as it comes through an ear or a leaf.
            // Its colour is what diffuse transmission leaves of the surface's (MoonRay's reflectionAlbedo).
            const float3 scatterColour = surface.albedo * surface.frontKeep;
            const float3 albedo = make_float3(fmaxf(scatterColour.x, 0.001f), fmaxf(scatterColour.y, 0.001f),
                                              fmaxf(scatterColour.z, 0.001f));
            const float3 width = make_float3(profileWidth(albedo.x, hit.subsurfaceRadius.x), profileWidth(albedo.y, hit.subsurfaceRadius.y),
                                             profileWidth(albedo.z, hit.subsurfaceRadius.z));
            const float total = albedo.x + albedo.y + albedo.z;
            const float3 share = albedo * (1.0f / total);
            // No further than where all but a two-hundredth of the widest channel's light has come out.
            const float furthest = 15.03f * fmaxf(width.x, fmaxf(width.y, width.z)), nearest = 0.1f * furthest;
            const int tries = roughDepth == 0 ? 4 : 2;
            float3 found[8], from[8], way[8];
            float span[8], heavy[8];
            bool through_[8];
            int count = 0;
            float3 measured = vec(0.0f);
            for (int i = 0; i < tries; ++i) {
                seedPhase(seed, QMC_DIFFUSION, i, 8);
                // A colour channel by its albedo, and a distance from that channel's profile.
                const float pick = rnd(seed) * total;
                const float chosen = pick < albedo.x ? width.x : pick < albedo.x + albedo.y ? width.y : width.z;
                const float r = (rnd(seed) < 0.25f ? chosen : 3.0f * chosen) * -logf(fmaxf(1e-6f, 1.0f - rnd(seed)));
                const float phi = 2.0f * ML_PI * rnd(seed), lx = r * cosf(phi), ly = r * sinf(phi);
                const float axis = rnd(seed);
                float3 down, offset;
                if (axis < 0.75f) { down = -ns; offset = frame.t * lx + frame.b * ly; }
                else if (axis < 0.8125f) { down = -frame.t; offset = frame.b * lx + ns * ly; }
                else if (axis < 0.875f) { down = frame.t; offset = frame.b * lx + ns * ly; }
                else if (axis < 0.9375f) { down = -frame.b; offset = ns * lx + frame.t * ly; }
                else { down = frame.b; offset = ns * lx + frame.t * ly; }
                const float search = fmaxf(fminf(r, furthest), nearest);
                const float3 above = hit.p + offset - down * search;
                Hit under;
                traceRadiance(above, down, under, 2.0f * search, SEEN_ALL);
                if (!under.valid || under.instance != hit.instance) continue;
                // Only a face turned toward where the look came from counts.
                if (-dot(under.ns, down) < 1e-5f) continue;
                const float3 apart = hit.p - under.p;
                const float gone = length(apart);
                if (gone > furthest) continue;
                const float ax = dot(apart, frame.t), ay = dot(apart, frame.b), an = dot(apart, ns);
                const float rn = fmaxf(sqrtf(ax * ax + ay * ay), 0.001f), rx = fmaxf(sqrtf(ay * ay + an * an), 0.001f), ry = fmaxf(sqrtf(an * an + ax * ax), 0.001f);
                // A profile's density over the surface at a distance: its shape there, over eight pi times the distance.
                const float dn = (share.x * profileShape(rn, width.x) + share.y * profileShape(rn, width.y) + share.z * profileShape(rn, width.z)) / (8.0f * ML_PI * rn);
                const float dx = (share.x * profileShape(rx, width.x) + share.y * profileShape(rx, width.y) + share.z * profileShape(rx, width.z)) / (8.0f * ML_PI * rx);
                const float dy = (share.x * profileShape(ry, width.x) + share.y * profileShape(ry, width.y) + share.z * profileShape(ry, width.z)) / (8.0f * ML_PI * ry);
                const float every = 0.75f * dn * fabsf(dot(ns, under.ns)) + 0.125f * dx * fabsf(dot(frame.t, under.ns)) + 0.125f * dy * fabsf(dot(frame.b, under.ns));
                if (!(every > 0.0f)) continue;
                const float at = fmaxf(gone, 0.001f);
                const float3 given = albedo * make_float3(profileShape(at, width.x), profileShape(at, width.y), profileShape(at, width.z))
                                   * (1.0f / (8.0f * ML_PI * at * every));
                if (!finite(given)) continue;
                measured += given;
                found[count] = given; from[count] = above; way[count] = down; span[count] = 2.0f * search; through_[count] = false;
                ++count;
            }
            // Made up to what a flat, endless surface gives, channel by channel, where enough was found to go by.
            measured = measured * (1.0f / float(tries));
            const float3 made = make_float3(measured.x > 0.01f ? albedo.x / measured.x : 1.0f, measured.y > 0.01f ? albedo.y / measured.y : 1.0f,
                                            measured.z > 0.01f ? albedo.z / measured.z : 1.0f);
            for (int i = 0; i < count; ++i) found[i] = found[i] * made;
            // Through the solid: a way in, anywhere within 45 degrees of straight down, to a far side that faces away.
            // Within 85 degrees, as it was, a way in nearly along the surface came out again through the next fold of
            // it, a ridge or a jaw, and added that light to what the probes across the surface had already found and
            // made up to a flat surface's: a bright line along every ridge of a skin, where MoonRay's was smooth. Ears,
            // leaves and lit-from-behind shapes are as before (sss_far, sss_backlit, dwa_skin_thin against MoonRay).
            for (int i = 0; i < tries && count < 8; ++i) {
                seedPhase(seed, QMC_DIFFUSION_FAR, i, 4);
                const float lowest = 0.70710678f;  // cos 45 degrees
                const float z = 1.0f - rnd(seed) * (1.0f - lowest), ring = sqrtf(fmaxf(0.0f, 1.0f - z * z)), turn = 2.0f * ML_PI * rnd(seed);
                const float3 in = -(frame.t * (ring * cosf(turn)) + frame.b * (ring * sinf(turn)) + ns * z);
                const float3 start = offsetOrigin(hit.p, ng, in);
                Hit far;
                traceRadiance(start, in, far, furthest, SEEN_ALL);
                if (!far.valid || far.instance != hit.instance) continue;
                // Its outside is the side the look is heading for; it must face away from where the light went in.
                const float3 outside = dot(far.ns, in) < 0.0f ? -far.ns : far.ns;
                if (dot(outside, ns) > -1e-5f) continue;
                const float gone = fmaxf(far.t, 0.001f);
                const float3 given = albedo * make_float3(profileShape(gone, width.x), profileShape(gone, width.y), profileShape(gone, width.z))
                                   * (gone * gone / (8.0f * ML_PI * gone * fmaxf(fabsf(dot(outside, in)), 0.05f)) * (2.0f * ML_PI * (1.0f - lowest)));
                if (!finite(given)) continue;
                found[count] = given; from[count] = start; way[count] = in; span[count] = far.t * 1.01f + 1e-5f; through_[count] = true;
                ++count;
            }
            // One of them is followed, the likelier the more light it carries, and stands for them all.
            float whole = 0.0f;
            for (int i = 0; i < count; ++i) { heavy[i] = found[i].x + found[i].y + found[i].z; whole += heavy[i]; }
            if (!(whole > 0.0f)) break;
            int taken = count - 1;
            seedPhase(seed, QMC_DIFFUSION, 8, 4);    // which of the tries is followed
            float left = rnd(seed) * whole;
            for (int i = 0; i < count; ++i) { if (left < heavy[i]) { taken = i; break; } left -= heavy[i]; }
            if (!(heavy[taken] > 0.0f)) break;
            // What comes out is diffuse light, already dimmed by what the surface reflected.
            throughput *= (entering(surface, wo) * (1.0f - surface.transmission) / ((1.0f - through) * beneath))
                        * found[taken] * (whole / (heavy[taken] * float(tries)));
            entryInstance = hit.instance;
            origin = from[taken];
            direction = way[taken];
            seen = SEEN_ALL;
            viaMirror = false;
            reach = span[taken];
            probing = true;
            walked = through_[taken];
            --depth;    // coming out again is not a bounce
            continue;
        }

        const bool glossy = rnd(seed) < lobes.specular;
        float3 wi;
        // A highlight sample under a bending coat that the coat turns back: passed through (specularUnder, as drawn).
        bool specularThrough = false;
        float3 specularUnder = vec(0.0f);
#if ML_GLITTER_CODE
        // A glitter sample the coat turns back on its way out: passed through (glitterUnder, as drawn under the coat).
        bool glitterThrough = false;
        float3 glitterUnder = vec(0.0f);
#endif
        if (!glossy) {
            if (lobes.back > 0.0f && rnd(seed) < lobes.back) {
                wi = sampleDiffuse(u1, u2);
                wi.z = -wi.z;
            }
            else if (lobes.sheen > 0.0f && rnd(seed) < lobes.sheen) wi = sampleSheen(wo, u1, u2);
            // Highlights Only: about the diffuse's own normal (Surface::ownDiffuse).
            else wi = ownDiffuse(surface) ? Frame(surface.diffuseNormal).toWorld(sampleDiffuse(u1, u2)) : sampleDiffuse(u1, u2);
        }
        else if (rnd(seed) < lobes.coat) {
            const Frame coatFrame(surface.coatNormal);
            wi = reflectAbout(wo, coatFrame.toWorld(sampleFacet(surface.coatAlpha, coatFrame.toLocal(wo), u1, u2)));
            lobeRough = hit.coatRoughness;
        }
#if ML_GLITTER_CODE
        else if (surface.glitter && rnd(seed) < lobes.glitter) {
            // MoonRay's glitter, drawn as the lobes under the coat see the view, and bent out of the coat as the specular is.
            wi = glitterUnder = glitterSample(*surface.glitter, throughCoat(surface, wo), u1, u2, rnd(seed));
            if (coatBends(surface)) {
                bool out;
                wi = bendAbout(wi, surface.coatNormal, COAT_IOR, out);
                glitterThrough = !out;
            }
            lobeRough = surface.glitter->roughness;
        }
#endif
        else if (rnd(seed) < broadShare(surface)) wi = sampleDiffuse(u1, u2);
        else {
            // Under a coat that bends, drawn from the highlight as seen through it, and bent out again; a direction that
            // cannot leave the coat is passed through as it is, as MoonRay passes it (UnderClearcoatBsdfLobe::sample).
            const float3 uo = throughCoat(surface, wo);
            wi = reflectAbout(uo, surface.beckmann ? sampleBeckmann(surface.alphaX, surface.alphaY, u1, u2) : sampleFacet(surface.alpha, uo, u1, u2));
            if (coatBends(surface)) {
                bool out;
                specularUnder = wi;
                wi = bendAbout(wi, surface.coatNormal, COAT_IOR, out);
                specularThrough = !out && wi.z > 0.0f && !surface.toonSpecular;
            }
            lobeRough = hit.roughness;
        }
        if (params.roughnessClamp > 0.0f)
            leastRough = clamp((glossy ? lobeRough : 1.0f) * params.roughnessClamp, leastRough, 1.0f);
        // Left by a smooth reflection: a mirror bounce, as MoonRay counts it (mirror depth, not glossy, and not one of the
        // rough things the sample clamp counts).
        const bool mirrorLobe = glossy && lobeRough < MIRROR_ROUGHNESS;
        lobeRough = 1.0f;
#if ML_GLITTER_CODE
        surface.glitterThrough = glitterThrough;
        surface.glitterUnder = glitterUnder;
#endif
        surface.specularThrough = specularThrough;
        surface.specularUnder = specularUnder;
        const BsdfEval e = onlyLobes(evalBsdf(surface, lobes, wo, wi), camera ? params.aovPass : 0u);
        surface.specularThrough = false;
        bsdfPdf = lobes.specular * e.specularPdf + (1.0f - lobes.specular) * e.diffusePdf;
        direction = frame.toWorld(wi);
        // A direction through the surface is good only as light passing through it, and one off it only as a reflection
        // (Highlights Only: a diffuse sample by the diffuse's own normal, Surface::ownDiffuse).
        const bool under = ownDiffuse(surface) && !glossy ? dot(surface.diffuseNormal, wi) < 0.0f : wi.z < 0.0f;
        if (bsdfPdf <= 0.0f || (dot(surface.rounded ? surface.roundN : ng, direction) <= 0.0f) != under) break;
        // The reflective lobes were reached by taking neither the transmission branch nor the
        // one beneath the surface.
        const float scale = 1.0f / (bsdfPdf * (1.0f - through) * (1.0f - beneath));
        lightWeight = (e.diffuse + e.specular) * scale;
        {
            // For the environments and lights hidden from some kinds of rays (params.envSplit, seenBy).
            const float3 whole = e.diffuse + e.specular;
            glossyShare = make_float3(whole.x > 0.0f ? e.specular.x / whole.x : 0.0f, whole.y > 0.0f ? e.specular.y / whole.y : 0.0f,
                                      whole.z > 0.0f ? e.specular.z / whole.z : 0.0f);
        }
        if (params.passes && camera) {
            // Whichever lobe the direction was drawn by, what comes back along it is each lobe's in its share.
            const float3 whole = e.diffuse + e.specular;
            PASS_NOW(PASS_SPLIT);
            passShare = make_float3(whole.x > 0.0f ? e.diffuse.x / whole.x : 0.0f, whole.y > 0.0f ? e.diffuse.y / whole.y : 0.0f,
                                    whole.z > 0.0f ? e.diffuse.z / whole.z : 0.0f);
        }
        const bool shineBounces = mirrorLobe ? mirrorBounces : roughBounces;
        bounceWeight = ((diffuseBounces ? e.diffuse : vec(0.0f)) + (shineBounces ? e.specular : vec(0.0f))) * scale;
#if ML_GLITTER_CODE
        if (flakeSum && camera) {
            // What comes back along the bounce from here on, the glitter's part of it (Keep Metallic Flakes).
            const float3 whole = e.diffuse + e.specular, part = glossyBounces ? e.flakes : vec(0.0f);
            flakeShare = make_float3(whole.x > 0.0f ? part.x / whole.x : 0.0f, whole.y > 0.0f ? part.y / whole.y : 0.0f,
                                     whole.z > 0.0f ? part.z / whole.z : 0.0f);
            flakeMark = radiance;
        }
#endif
        bounces = diffuseBounces || shineBounces;
        sharp = false;
        clampFound = roughDepth >= params.sampleClampDepth;
        if (mirrorLobe) ++mirrorDepth;
        else {
            ++roughDepth;
            if (glossy) ++glossyDepth; else ++diffuseDepth;
        }
        // Light through a rough surface is diffuse light; off its shine, a reflection.
        seen = glossy ? SEEN_REFLECTED : SEEN_DIFFUSE;
        viaMirror = mirrorLobe;
        // Off a ribbon strand, as its shadow rays (shadowFrom): from its middle, 1.5 radii along, as MoonRay.
        origin = surface.strandRadius > 0.0f ? surface.strandCentre + direction * (surface.strandRadius * 1.5f)
                                             : leaveFrom(surface, hit.p, ng, direction);
    }
#if ML_GLITTER_CODE
    if (flakeSum) {
        // Summed, not averaged: a pixel's camera rays find glitter in some of its samples and not in others, and its
        // light is the sum over them all over the samples (the host's Impl::flakeMean); cleared as the render starts.
        float3 light = flakeLight + (radiance - flakeMark) * flakeShare;
        if (!finite(radiance) || !finite(light)) light = vec(0.0f);
        *flakeSum = make_float4(flakeSum->x + light.x, flakeSum->y + light.y, flakeSum->z + light.z, 1.0f);
    }
#endif
    if (!finite(radiance)) radiance = vec(0.0f);
    else if (params.passes) passTo(pixel, passNow, radiance, passMark, passShare);
#if ML_LENS
    // See-through as far as it let on the light the lens had let in, however much that was.
    if (glassSeen > 0.0f) glassSeen /= (lensLight.x + lensLight.y + lensLight.z) * (1.0f / 3.0f);
#endif
    if (glassSeen > 0.0f && isfinite(glassSeen)) seenThroughGlass(pixel, glassSeen);

    // Sample 0 overwrites, so a reset needs no clear.
    const float weight = 1.0f / float(params.sample + 1);
    float4* beauty = reinterpret_cast<float4*>(params.beauty) + pixel;
    float4* albedo = reinterpret_cast<float4*>(params.albedo) + pixel;
    float4* normal = reinterpret_cast<float4*>(params.normal) + pixel;
    const float3 b = runningMean(make_float3(beauty->x, beauty->y, beauty->z), radiance, weight);
    const float3 a = runningMean(make_float3(albedo->x, albedo->y, albedo->z), guideAlbedo, weight);
    const float3 n = runningMean(make_float3(normal->x, normal->y, normal->z), guideNormal, weight);
    *beauty = make_float4(b.x, b.y, b.z, 1.0f);
    *albedo = make_float4(a.x, a.y, a.z, params.sample ? albedo->w : guideOf);
    *normal = make_float4(n.x, n.y, n.z, params.sample ? normal->w : guideFar);
    if (params.half && !(params.sample & 1)) {
        // The mean of the even samples alone: how far it is from the mean of them all tells how noisy that still is.
        float4* half = reinterpret_cast<float4*>(params.half) + pixel;
        const float3 h = runningMean(make_float3(half->x, half->y, half->z), radiance, 1.0f / float(params.sample / 2 + 1));
        *half = make_float4(h.x, h.y, h.z, 1.0f);
    }
}

// A point through an instance's transform (OptiX's 3x4 rows), and back through it.
ML_INLINE float3 placeBy(const float* m, float3 p) {
    return make_float3(m[0] * p.x + m[1] * p.y + m[2] * p.z + m[3], m[4] * p.x + m[5] * p.y + m[6] * p.z + m[7],
                       m[8] * p.x + m[9] * p.y + m[10] * p.z + m[11]);
}
ML_INLINE float3 unplaceBy(const float* m, float3 p) {
    const float3 q = make_float3(p.x - m[3], p.y - m[7], p.z - m[11]);
    const float a = m[0], b = m[1], c = m[2], d = m[4], e = m[5], f = m[6], g = m[8], h = m[9], i = m[10];
    const float det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g);
    if (fabsf(det) < 1e-20f) return q;
    const float r = 1.0f / det;
    return make_float3(((e * i - f * h) * q.x + (c * h - b * i) * q.y + (b * f - c * e) * q.z) * r,
                       ((f * g - d * i) * q.x + (a * i - c * g) * q.y + (c * d - a * f) * q.z) * r,
                       ((d * h - e * g) * q.x + (b * g - a * h) * q.y + (a * e - b * d) * q.z) * r);
}
// Where a point is in the picture, in pixels across and up, for a camera (origin, U, V, W as LaunchParams has them); seen
// as cameraDirection sees it, with its film shift. False where it is behind the camera.
ML_INLINE bool inPicture(const float* camera, float3 p, float2& at) {
    const float3 o = make_float3(camera[0], camera[1], camera[2]), u = make_float3(camera[3], camera[4], camera[5]);
    const float3 v = make_float3(camera[6], camera[7], camera[8]), w = make_float3(camera[9], camera[10], camera[11]);
    const float3 d = p - o;
    const float along = dot(d, w) / fmaxf(dot(w, w), 1e-20f);
    if (!(along > 1e-6f)) return false;
    const float sx = dot(d, u) / fmaxf(dot(u, u), 1e-20f) / along - params.cameraShift[0];
    const float sy = dot(d, v) / fmaxf(dot(v, v), 1e-20f) / along - params.cameraShift[1];
    at = make_float2((sx + 1.0f) * 0.5f * float(params.width), (sy + 1.0f) * 0.5f * float(params.height));
    return true;
}

// The geometry AOVs (AovSlot), a program of their own launched after each sample while they are gathered (params.aovs):
// a ray from the camera through the pixel, and what it meets first, through the edges of fog, which are no surface.
extern "C" __global__ void __raygen__aovs() {
    if (!params.aovs) return;
    const uint3 index = optixGetLaunchIndex();
    const unsigned pixel = index.y * params.width + index.x;
    // Glass in alpha: what the beauty's path of this sample saw through glass alone (seenThroughGlass), taken off the
    // alpha. Where the beauty took no sample (a part of the picture already clean) the alpha is held as it is, as the
    // beauty is.
    float throughGlass = 0.0f;
    bool alphaHeld = false, glassMarked = false;
    if (params.glassAlpha) {
        const float4 held = *aovSlot(pixel, AOV_ALPHA);
        throughGlass = fmaxf(fabsf(held.w) - 1.0f, 0.0f);
        glassMarked = held.w < 0.0f || throughGlass > 0.0f;
        if (glassMarked && params.done && params.sample > 0
            && reinterpret_cast<const unsigned char*>(params.done)[(index.y / CLEAN_TILE) * params.doneColumns + index.x / CLEAN_TILE]) {
            aovBegin(pixel);
            aovAdd(pixel, AOV_ALPHA, make_float3(held.x, held.y, held.z));
            alphaHeld = true;
        }
    }
    if (!alphaHeld) aovBegin(pixel);
    markGlass(pixel, glassMarked);
    Seed seed = startSeed(index.x, index.y, pixel, params.sample, params.noiseSeed);
    const float sx = 2.0f * (index.x + rnd(seed)) / params.width - 1.0f;
    const float sy = 2.0f * (index.y + rnd(seed)) / params.height - 1.0f;
    float3 origin = cameraStart(sx, sy);
    bool outside = false;
    float3 direction = cameraDirection(sx, sy, outside);
    if (outside) return;
    domeEye(sx, sy, origin, direction);
    // Through the lens, as the beauty's ray of this sample goes (the same numbers drawn): with depth of field, the
    // alpha and the other AOVs are blurred as the picture is. They were sharp where the picture was not (a report).
#if ML_LENS
    // A sample that a vintage lens stops counts as every other: here it is what stands there that is asked, not its light.
    if (params.lens) glassRay(sx, sy, pixel, origin, direction, seed);
    else lensRay(origin, direction, seed);
#else
    lensRay(origin, direction, seed);
#endif
    const float3 forward = normalize(vec(params.cameraW));
    // Clipped as the beauty's camera ray is (cameraClip), the depth still measured from the camera.
    float reach = 1e16f;
    const float3 unclipped = origin;
    cameraClip(origin, direction, reach);
    float travelled = length(origin - unclipped);
#if ML_LENS
    // A vintage lens's ray starts at its glass, before the film: as far along it as the camera's place would be.
    if (params.lens) travelled += dot(unclipped - vec(params.cameraOrigin), forward) / dot(direction, forward);
#endif
    for (int crossing = 0; crossing < 16; ++crossing) {
        Hit hit;
        traceRadiance(origin, direction, hit, reach, SEEN_CAMERA);
        reach = 1e16f;
        if (!hit.valid) return;
        travelled += hit.t;
        if (hit.flags & MATERIAL_VOLUME) {
            origin = offsetOrigin(hit.p, hit.ng, direction);
            continue;
        }
        const float3 ng = dot(hit.ng, direction) > 0.0f ? -hit.ng : hit.ng;
        const float3 ns = dot(hit.ns, ng) < 0.0f ? -hit.ns : hit.ns;
        aovAdd(pixel, AOV_ALBEDO, hit.albedo);
        const float depth = travelled * dot(direction, forward);
        aovAdd(pixel, AOV_DEPTH, make_float3(depth, depth, depth));
        aovAdd(pixel, AOV_NORMAL, ns);
        aovAdd(pixel, AOV_POSITION, hit.p);
        if (alphaHeld) {
        } else if ((hit.flags & MATERIAL_SHADOW_CATCHER) && (hit.flags & MATERIAL_CATCHER_MATTE)) {
            // A shadow catcher as a matte (MoonRay's modo_shadow_matte): its alpha holds its shadows alone, strength times
            // the share of its light samples that are shadowed, by luminance; drawn as the beauty's first hit draws them.
            bounceSeed(seed, 0);
            seedPhase(seed, QMC_LIGHTS, 0, 12);
            float part;
            catcherShare(hit, direction, seed, reinterpret_cast<const DeviceInstance*>(params.instances)[hit.instance].lightSet, part);
            const float alpha = clamp(hit.catcher * (1.0f - part) - throughGlass, 0.0f, 1.0f);
            aovAdd(pixel, AOV_ALPHA, make_float3(alpha, alpha, alpha));
        } else if (throughGlass > 0.0f) {
            // Seen through glass alone to the sky: as see-through as the light that came through (tools/port_glass_alpha.py).
            const float alpha = clamp(1.0f - throughGlass, 0.0f, 1.0f);
            aovAdd(pixel, AOV_ALPHA, make_float3(alpha, alpha, alpha));
        } else aovAdd(pixel, AOV_ALPHA, make_float3(1.0f, 1.0f, 1.0f));
        markGlass(pixel, glassMarked);
        // The motion vector: the point at the shutter's opening and closing, each seen through the camera then.
        float3 opening = hit.p, closing = hit.p;
        if (params.instanceMotion) {
            const float* ends = reinterpret_cast<const float*>(params.instanceMotion) + size_t(hit.instance) * 24;
            float now[12];
            for (int k = 0; k < 12; ++k) now[k] = ends[k] + (ends[12 + k] - ends[k]) * params.time;
            // In its own space at this moment, then where it was as the shutter opened and will be as it closes: a
            // mesh that changes shape moves there too (Hit::vertexMotion), evenly over the shutter as it is blended.
            const float3 local = unplaceBy(now, hit.p);
            const float3 atOpening = local - hit.vertexMotion * params.time;
            opening = placeBy(ends, atOpening);
            closing = placeBy(ends + 12, atOpening + hit.vertexMotion);
        }
        float2 from, to;
        if (inPicture(params.cameraOpen, opening, from) && inPicture(params.cameraClose, closing, to))
            aovAdd(pixel, AOV_MOTION, make_float3(to.x - from.x, to.y - from.y, 0.0f));
        return;
    }
}

extern "C" __global__ void __miss__radiance() {}

extern "C" __global__ void __miss__shadow() {
    optixSetPayload_0(1);
}

// ---- Material layers ---------------------------------------------------------------------------

// The plugin's ModoTextureMap blend modes, numbered as in its BLENDS table.
ML_INLINE float blendValue(float a, float b, unsigned mode) {
    switch (mode) {
    case 1: return a * b;
    case 2: return a + b;
    case 3: return a - b;
    case 4: return 1.0f - (1.0f - a) * (1.0f - b);
    case 5: return a / fmaxf(1e-6f, b);
    case 6: return fabsf(a - b);
    case 7: return fminf(a, b);
    case 8: return fmaxf(a, b);
    case 9: return a < 0.5f ? 2.0f * a * b : 1.0f - 2.0f * (1.0f - a) * (1.0f - b);
    case 10: return b < 0.5f ? 2.0f * a * b : 1.0f - 2.0f * (1.0f - a) * (1.0f - b);
    case 11: return a + b - 2.0f * a * b;
    case 12: return b <= 0.5f ? a - (1.0f - 2.0f * b) * a * (1.0f - a)
                              : a + (2.0f * b - 1.0f) * ((a <= 0.25f ? ((16.0f * a - 12.0f) * a + 4.0f) * a : sqrtf(fmaxf(0.0f, a))) - a);
    case 13: return b >= 1.0f ? 1.0f : fminf(1.0f, a / fmaxf(1e-6f, 1.0f - b));
    case 14: return b <= 0.0f ? 0.0f : 1.0f - fminf(1.0f, (1.0f - a) / fmaxf(1e-6f, b));
    default: return b;
    }
}
ML_INLINE float3 blendColor(float3 below, float3 value, unsigned mode, float alpha) {
    float3 mixed = make_float3(blendValue(below.x, value.x, mode), blendValue(below.y, value.y, mode),
                               blendValue(below.z, value.z, mode));
    if (mode == 15) {
        // Two normal maps combined so that each keeps its own tilt (reoriented normal mapping).
        const float3 t = below * 2.0f + make_float3(-1.0f, -1.0f, 0.0f);
        const float3 u = value * make_float3(-2.0f, -2.0f, 2.0f) + make_float3(1.0f, 1.0f, -1.0f);
        const float3 n = t * (dot(t, u) / fmaxf(1e-6f, t.z)) - u;
        mixed = dot(n, n) > 1e-12f ? normalize(n) * 0.5f + vec(0.5f) : below;
    }
    return lerp(below, mixed, clamp(alpha, 0.0f, 1.0f));
}

// The curves the plugin puts on a layer's value. Gamma is MoonRay's ColorCorrectGammaMap, bias its
// RemapMap (which also clamps), and gain the plugin's own ModoTextureMap curve.
ML_INLINE float gammaCurve(float value, float gamma) {
    return value > 0.0f ? powf(value, 1.0f / fmaxf(gamma, 1e-6f)) : value;
}
ML_INLINE float biasCurve(float value, float bias) {
    if (bias != 0.5f && value > 0.0f && value < 1.0f) value = bias <= 0.0f ? 0.0f : powf(value, logf(bias) / logf(0.5f));
    return clamp(value, 0.0f, 1.0f);
}
ML_INLINE float gainCurve(float value, float gain) {
    const float x = clamp(value, 0.0f, 1.0f), g = clamp(gain, 0.00001f, 0.99999f);
    const float y = x < 0.5f ? 2.0f * x : 2.0f - 2.0f * x;
    const float b = y / ((1.0f / (1.0f - g) - 2.0f) * (1.0f - y) + 1.0f);
    return x < 0.5f ? 0.5f * b : 1.0f - 0.5f * b;
}
ML_INLINE float3 applyCurves(const DeviceLayer& layer, float3 value) {
    if (layer.bias != 0.5f) value = make_float3(biasCurve(value.x, layer.bias), biasCurve(value.y, layer.bias), biasCurve(value.z, layer.bias));
    if (layer.gainCurve != 0.5f)
        value = make_float3(gainCurve(value.x, layer.gainCurve), gainCurve(value.y, layer.gainCurve), gainCurve(value.z, layer.gainCurve));
    return value;
}

// The plugin's checker and value noise, as its ModoTextureMap computes them.
ML_INLINE float latticeValue(int x, int y) {
    unsigned h = unsigned(x) * 73856093u ^ unsigned(y) * 19349663u;
    h ^= h >> 16; h *= 0x7feb352du; h ^= h >> 15; h *= 0x846ca68bu; h ^= h >> 16;
    return float(h & 0xffffffu) / 16777215.0f;
}
ML_INLINE float valueNoise(float x, float y) {
    const float fx = floorf(x), fy = floorf(y);
    const int ix = int(fx), iy = int(fy);
    float u = x - fx, v = y - fy;
    u = u * u * (3.0f - 2.0f * u);
    v = v * v * (3.0f - 2.0f * v);
    return (1.0f - v) * ((1.0f - u) * latticeValue(ix, iy) + u * latticeValue(ix + 1, iy))
         + v * ((1.0f - u) * latticeValue(ix, iy + 1) + u * latticeValue(ix + 1, iy + 1));
}
ML_INLINE float pattern(const DeviceLayer& layer, float u, float v) {
    if (layer.flags & LAYER_CHECKER) return float((int(floorf(u * 2.0f + 1e-4f)) + int(floorf(v * 2.0f + 1e-4f))) & 1);  // past an edge a surface lies on, as ModoTextureMap
    const int octaves = min(12, max(1, int(layer.octaves)));
    const float lacunarity = fmaxf(0.01f, layer.lacunarity), persistence = clamp(layer.persistence, 0.0f, 1.0f);
    float value = 0.0f, amplitude = 1.0f, total = 0.0f;
    for (int i = 0; i < octaves; ++i) {
        value += amplitude * valueNoise(u, v);
        total += amplitude;
        u *= lacunarity;
        v *= lacunarity;
        amplitude *= persistence;
    }
    return value / total;
}

struct Corners {
    float2 a, b, c;
};

// The three texture coordinates of a triangle in one scene-wide slot; false if the mesh has none.
// How the surface curves over a triangle, as MoonRay's CurvatureMap measures it: how much larger the triangle grows
// pushed out a unit along its corners' normals, times scale; 0.5 flat, towards 1 where it bulges, towards 0 where it
// hollows.
ML_INLINE float curvatureKey(const DeviceMesh& mesh, unsigned primitive, float scale) {
    if (!mesh.normals || mesh.curves) return 0.5f;
    const uint3 triangle = reinterpret_cast<const uint3*>(mesh.indices)[primitive];
    const float3* corners = reinterpret_cast<const float3*>(mesh.positions);
    const float3* normals = reinterpret_cast<const float3*>(mesh.normals);
    const float3 p0 = corners[triangle.x], p1 = corners[triangle.y], p2 = corners[triangle.z];
    const float3 facing = cross(p1 - p0, p2 - p0);
    const float before = dot(facing, facing);
    if (before <= 1e-20f) return 0.5f;
    const float3 q0 = p0 + normalize(normals[triangle.x]), q1 = p1 + normalize(normals[triangle.y]), q2 = p2 + normalize(normals[triangle.z]);
    const float ratio = dot(cross(q1 - q0, q2 - q0), facing) / before;
    const float convex = clamp((ratio - 1.0f) * scale, 0.0f, 1.0f), concave = clamp((1.0f - ratio) * scale, 0.0f, 1.0f);
    return 0.5f + 0.5f * (convex - concave);
}

ML_INLINE bool triangleUvs(const DeviceMesh& mesh, unsigned slot, unsigned primitive, Corners& uv) {
    if (!mesh.uvs || slot >= UV_SLOTS || mesh.uvSet[slot] < 0) return false;
    if (mesh.curves) {
        // A strand has one coordinate, where it grows from; the whole of it is that colour.
        uv.a = uv.b = uv.c = reinterpret_cast<const float2*>(mesh.uvs)[reinterpret_cast<const unsigned*>(mesh.indices)[primitive]];
        return true;
    }
    const float2* values = reinterpret_cast<const float2*>(mesh.uvs) + ((unsigned long long)(mesh.uvSet[slot]) * mesh.triangleCount + primitive) * 3;
    uv.a = values[0];
    uv.b = values[1];
    uv.c = values[2];
    return true;
}

// Which coordinate slots the last normal map and the last bump row used; UV_SLOTS for none.
struct MappedSlots {
    unsigned normal, bump, slope;
    // A bump read through the object (a Solid procedural, a projection), which has no UV map of its own.
    bool solidBump;
};

// How far apart a mesh's vertices are about this triangle, in the mesh's units: as a footprint (evalLayers), the texture
// read as finely as the vertices can follow it. The images' size is then the triangle's in texture space alone, the
// same before a displacement moves the triangle as after.
ML_INLINE float vertexSpacing(const DeviceMesh& mesh, unsigned primitive) {
    const uint3 corners = reinterpret_cast<const uint3*>(mesh.indices)[primitive];
    const float3* at = reinterpret_cast<const float3*>(mesh.positions);
    return sqrtf(length(cross(at[corners.y] - at[corners.x], at[corners.z] - at[corners.x])));
}

// Runs a material's layer stack at a point, bottom row first, as the plugin's texture graph does:
// rows blend over the rows beneath them, a group blends what its rows produced over what was
// there before it, and a mask row scales how strongly its target is applied. shift moves every
// coordinate lookup, which is how a bump map's slope is measured.
// Modo's roughness as the roughness of the lobe that draws the same highlight, for its Blinn (1), Ashikhmin (2)
// and GTR (3) models: read along straight lines between what was measured. Keep in step with shading_models.py.
ML_INLINE float modoRoughness(unsigned model, float roughness, float& strength) {
    const float from[8] = {0.0f, 0.1f, 0.2f, 0.35f, 0.5f, 0.7f, 0.9f, 1.0f};
    // What the highlight's strength is multiplied by at each of those roughnesses.
    const float blinnStrength[8] = {0.301f, 0.301f, 0.363f, 0.520f, 0.590f, 0.598f, 0.730f, 0.730f};
    const float ashikhminStrength[8] = {1.0f, 1.0f, 1.0f, 0.855f, 0.809f, 0.785f, 0.770f, 0.770f};
    const float gtrStrength[8] = {1.0f, 1.0f, 1.0f, 1.0f, 1.0f, 0.848f, 0.762f, 0.762f};
    const float* strong = model == 1 ? blinnStrength : model == 2 ? ashikhminStrength : gtrStrength;
    const float blinn[8] = {0.0f, 0.20f, 0.28f, 0.36f, 0.36f, 0.38f, 0.50f, 0.50f};
    const float ashikhmin[8] = {0.0f, 0.22f, 0.28f, 0.38f, 0.44f, 0.48f, 0.50f, 0.50f};
    const float gtr[8] = {0.0f, 0.16f, 0.22f, 0.36f, 0.50f, 0.70f, 0.90f, 0.90f};
    const float* to = model == 1 ? blinn : model == 2 ? ashikhmin : gtr;
    for (int i = 1; i < 8; ++i)
        if (roughness <= from[i]) {
            const float t = (roughness - from[i - 1]) / (from[i] - from[i - 1]);
            strength = strong[i - 1] + (strong[i] - strong[i - 1]) * t;
            return to[i - 1] + (to[i] - to[i - 1]) * t;
        }
    strength = strong[7];
    return to[7];
}

// One of Modo's Sample or Surface Parameters at a hit (a RAMP_SAMPLE row), scaled from the span the gradient was sampled
// over to 0..1: as measured against Modo's renders (gradients.SAMPLED), 1 less the cosine of the angle to the camera or
// to the layer's locator, the angle from up in radians, distances in the scene's units, the screen's place 0 to 1.
// Where a ray meets a surface, for the layers that go by it: the point, the smooth normal there and the triangle's own.
struct Meeting { float3 p, ns, ng; };

// The same while a ray is still asked whether the surface is there (absent): the closest hit's, before there is one.
ML_INLINE Meeting meetingHere(const DeviceMesh& mesh, unsigned primitive, float2 uv, float3 p) {
    const uint3 triangle = reinterpret_cast<const uint3*>(mesh.indices)[primitive];
    const float3* positions = reinterpret_cast<const float3*>(mesh.positions);
    const float3 ng = cross(positions[triangle.y] - positions[triangle.x], positions[triangle.z] - positions[triangle.x]);
    float3 ns = ng;
    if (mesh.normals) {
        const float3* normals = reinterpret_cast<const float3*>(mesh.normals);
        ns = normals[triangle.x] * (1.0f - uv.x - uv.y) + normals[triangle.y] * uv.x + normals[triangle.z] * uv.y;
    }
    Meeting met;
    met.p = p;
    met.ns = normalize(optixTransformNormalFromObjectToWorldSpace(ns));
    met.ng = normalize(optixTransformNormalFromObjectToWorldSpace(ng));
    return met;
}

ML_INLINE float sampleKey(const DeviceLayer& layer, const Meeting& surface) {
    const float3 p = surface.p, n = surface.ns;
    const float3 toward = make_float3(layer.settings[2], layer.settings[3], layer.settings[4]) - p;
    const float3 along = optixGetWorldRayDirection();
    float v = 0.0f;
    switch (unsigned(layer.settings[1])) {
    case SAMPLE_INCIDENCE: v = 1.0f - dot(n, -normalize(along)); break;
    case SAMPLE_LOCATOR_INCIDENCE: v = 1.0f - dot(n, normalize(toward)); break;
    case SAMPLE_SLOPE: v = acosf(clamp(n.y, -1.0f, 1.0f)); break;
    case SAMPLE_CAMERA_DISTANCE: v = length(p - vec(params.cameraOrigin)); break;
    case SAMPLE_SCREEN_X: case SAMPLE_SCREEN_Y: case SAMPLE_SCREEN_R: {
        // Where the point lies on the picture: across and up from -1 to 1, as camera rays leave (cameraDirection).
        const float3 d = p - vec(params.cameraOrigin), u = vec(params.cameraU), w = vec(params.cameraW), up = vec(params.cameraV);
        const float depth = dot(d, w) / fmaxf(dot(w, w), 1e-20f);
        const float sx = depth != 0.0f ? dot(d, u) / (dot(u, u) * depth) : 0.0f;
        const float sy = depth != 0.0f ? dot(d, up) / (dot(up, up) * depth) : 0.0f;
        const unsigned which = unsigned(layer.settings[1]);
        if (which == SAMPLE_SCREEN_X) v = 0.5f * (sx + 1.0f);
        else if (which == SAMPLE_SCREEN_Y) v = 0.5f * (1.0f - sy);   // cameraV runs down the picture: Modo's runs up it
        else v = sqrtf(sx * sx + sy * sy * float(params.height * params.height) / float(params.width * params.width));
        break;
    }
    case SAMPLE_DISTANCE: v = length(toward); break;
    case SAMPLE_DISTANCE_X: v = fabsf(toward.x); break;
    case SAMPLE_DISTANCE_Y: v = fabsf(toward.y); break;
    case SAMPLE_DISTANCE_Z: v = fabsf(toward.z); break;
    case SAMPLE_BACK_FACING: v = dot(along, surface.ng) > 0.0f ? 1.0f : 0.0f; break;
    case SAMPLE_TEXTURE_LOCAL: {
        // Modo's Texture U or V under a Solid or Planar projection: the point in the texture locator's space along its
        // axis; Planar a half on and wrapped to 0..1.
        v = dot(p - make_float3(layer.settings[2], layer.settings[3], layer.settings[4]),
                make_float3(layer.settings[7], layer.settings[8], layer.settings[9]));
        if (layer.settings[10] > 0.5f) { v += 0.5f; v -= floorf(v); }
        break;
    }
    case SAMPLE_INSTANCE_VALUE:
        // Modo's Variation Texture by Particle: the number of the replica hit.
        v = reinterpret_cast<const DeviceInstance*>(params.instances)[optixGetInstanceId()].value;
        break;
    default: break;
    }
    return (v - layer.settings[5]) * layer.settings[6];
}

ML_INLINE MappedSlots evalLayers(const DeviceMaterial& material, const DeviceMesh& mesh, unsigned primitive,
                                 float2 barycentrics, float3* channel, float2 shift, float3 position, float footprint = 0.0f,
                                 const Hit* surface = nullptr, bool asked = false, unsigned only = 0u) {
    // only: a look at some channels alone, by the layers marked for it (LAYER_FOR_BUMP and those after it, layer_use.h); 0: all of them.
    // Whether a ray meets the surface here, at its closest hit (surface) or while it is asked whether the surface is there
    // (absent, position the point in the world): what goes by the point and its normal is known then, worked out where a
    // layer needs it. Heights are looked up before any ray (displacement), and a strand has no triangle.
    const bool met = surface || (asked && !mesh.curves);
    const auto meeting = [&]() -> Meeting {
        if (surface) return {surface->p, surface->ns, surface->ng};
        return meetingHere(mesh, primitive, barycentrics, position);
    };
    channel[CHANNEL_COLOR] = vec(material.color);
    channel[CHANNEL_COLOR_AMOUNT] = vec(material.colorAmount);
    channel[CHANNEL_ROUGHNESS] = vec(material.roughness);
    channel[CHANNEL_METALLIC] = vec(material.metallic);
    channel[CHANNEL_EMISSION] = vec(material.emission);
    channel[CHANNEL_EMISSION_AMOUNT] = vec(material.emissionAmount);
    channel[CHANNEL_NORMAL] = make_float3(0.5f, 0.5f, 1.0f);
    channel[CHANNEL_TRANSMISSION] = vec(material.transmission);
    channel[CHANNEL_TRANSMISSION_COLOR] = vec(material.transmissionColor);
    channel[CHANNEL_TRANSMISSION_ROUGHNESS] = vec(material.transmissionRoughness);
    channel[CHANNEL_COAT] = vec(material.coat);
    channel[CHANNEL_COAT_ROUGHNESS] = vec(material.coatRoughness);
    channel[CHANNEL_DISSOLVE] = vec(material.dissolve);
    channel[CHANNEL_BUMP] = vec(0.0f);
    channel[CHANNEL_GROUP_MASK] = vec(1.0f);
    channel[CHANNEL_ANISOTROPY] = vec(material.anisotropy);
    channel[CHANNEL_SUBSURFACE] = vec(material.subsurface);
    channel[CHANNEL_SUBSURFACE_COLOR] = vec(material.subsurfaceColor);
    for (unsigned c = CHANNEL_DRIVER; c < CHANNEL_DRIVER + 4; ++c) channel[c] = vec(0.0f);
    channel[CHANNEL_SPECULAR] = vec(1.0f);
    for (unsigned slot = 0; slot < DISPLACE_SLOTS; ++slot) channel[CHANNEL_DISPLACE + slot] = vec(0.0f);
    channel[CHANNEL_STENCIL] = vec(0.0f);
    channel[CHANNEL_BACK] = vec(material.back);
    channel[CHANNEL_SLOPE] = vec(0.0f);
    channel[CHANNEL_COAT_NORMAL] = make_float3(0.5f, 0.5f, 1.0f);
    MappedSlots slots;
    slots.normal = slots.bump = slots.slope = UV_SLOTS;
    slots.solidBump = false;

    float3 saved[GROUP_DEPTH][CHANNEL_COUNT];
    unsigned savedUsed[GROUP_DEPTH];
    unsigned level = 0, used = 0;
    float masks[MASK_REGISTERS] = {1.0f, 1.0f, 1.0f, 1.0f};
    const unsigned colours = (1u << CHANNEL_COLOR) | (1u << CHANNEL_EMISSION) | (1u << CHANNEL_TRANSMISSION_COLOR)
                           | (1u << CHANNEL_SUBSURFACE_COLOR) | (1u << CHANNEL_BACK);

    const DeviceLayer* layers = reinterpret_cast<const DeviceLayer*>(params.layers) + material.layerStart;
    for (unsigned i = 0; i < material.layerCount; ++i) {
        const DeviceLayer& layer = layers[i];
        if (only && !(layer.flags & only)) continue;
        const float masked = (layer.flags & LAYER_MASKED) ? masks[(layer.flags >> LAYER_MASK_SHIFT) & (MASK_REGISTERS - 1)] : 1.0f;
        if (layer.channel == LAYER_GROUP_BEGIN) {
            if (level < GROUP_DEPTH) {
                for (unsigned c = 0; c < CHANNEL_COUNT; ++c) saved[level][c] = channel[c];
                savedUsed[level] = used;
                used = 0;
                channel[CHANNEL_GROUP_MASK] = vec(1.0f);
                ++level;
            }
            continue;
        }
        if (layer.channel == LAYER_GROUP_END) {
            if (level) {
                --level;
                const float groupMask = (used >> CHANNEL_GROUP_MASK) & 1 ? average(channel[CHANNEL_GROUP_MASK]) : 1.0f;
                for (unsigned c = 0; c < CHANNEL_COUNT; ++c) {
                    if (c == CHANNEL_GROUP_MASK || !((used >> c) & 1)) continue;
                    const float3 value = ((layer.flags & LAYER_INVERT) && ((colours >> c) & 1)) ? vec(1.0f) - channel[c] : channel[c];
                    channel[c] = blendColor(saved[level][c], value, layer.blend, layer.opacity * groupMask * masked);
                }
                channel[CHANNEL_GROUP_MASK] = saved[level][CHANNEL_GROUP_MASK];
                used = savedUsed[level] | (used & ~(1u << CHANNEL_GROUP_MASK));
            }
            continue;
        }
        const bool writesMask = layer.channel >= LAYER_MASK_BASE && layer.channel < LAYER_MASK_BASE + MASK_REGISTERS;
        if (layer.channel >= CHANNEL_COUNT && !writesMask) continue;

        float3 value = vec(layer.value);
        float mask = masked;
        const bool patterned = (layer.flags & (LAYER_CHECKER | LAYER_NOISE)) != 0;
        if (ML_HAS(FEATURE_PROCEDURAL) && (layer.flags & LAYER_PROCEDURAL)) {
            // Modo's pattern through the object at this point, in the texture locator's space (modo_patterns.h): how
            // much of the first colour there is, with its bias and gain.
            const float x = layer.rows[0] * position.x + layer.rows[1] * position.y + layer.rows[2] * position.z + layer.rows[3];
            const float y = layer.rows[4] * position.x + layer.rows[5] * position.y + layer.rows[6] * position.z + layer.rows[7];
            const float z = layer.rows[8] * position.x + layer.rows[9] * position.y + layer.rows[10] * position.z + layer.rows[11];
            MP_Settings settings;
            for (int k = 0; k < 24; ++k) settings.v[k] = layer.settings[k];
            const int pattern = int(layer.pattern & 65535u);
            if (pattern >= 400) {
                // A process (Enhance: Modo's RegionalHSV): its colour made from the colour beneath it.
                const float3 beneath = layer.channel < CHANNEL_COUNT ? channel[layer.channel] : vec(1.0f);
                const MP_Rgb made = mp_process(pattern, beneath.x, beneath.y, beneath.z, settings);
                value = make_float3(made.r, made.g, made.b);
            } else {
                const float t = mp_pattern(pattern, int(layer.pattern >> 16), x, y, z, settings);
                value = lerp(vec(layer.color2), vec(layer.value), t);
                mask *= layer.alpha2 + (layer.alpha1 - layer.alpha2) * t;
            }
            if (layer.channel == CHANNEL_BUMP) slots.solidBump = true;
        } else if (layer.flags & LAYER_WIREFRAME) {
            // Modo's Wireframe: the first colour along the polygons' edges. The plugin lays each polygon down as a fan
            // of triangles, (0, 1, 2), (0, 2, 3) and so on, so a triangle's edge is inside its polygon where the
            // triangle before or after it in the list shares it as a fan does.
            if (mesh.curves) continue;
            const uint3* triangles = reinterpret_cast<const uint3*>(mesh.indices);
            const float3* corners = reinterpret_cast<const float3*>(mesh.positions);
            const uint3 triangle = triangles[primitive];
            const float3 p0 = corners[triangle.x], p1 = corners[triangle.y], p2 = corners[triangle.z];
            const float twice = length(cross(p1 - p0, p2 - p0));
            const float w = 1.0f - barycentrics.x - barycentrics.y;
            float edge = w * twice / fmaxf(length(p2 - p1), 1e-12f);
            const bool firstInside = primitive > 0 && triangles[primitive - 1].x == triangle.x && triangles[primitive - 1].z == triangle.y;
            const bool lastInside = primitive + 1 < mesh.triangleCount && triangles[primitive + 1].x == triangle.x && triangles[primitive + 1].y == triangle.z;
            if (!firstInside) edge = fminf(edge, barycentrics.y * twice / fmaxf(length(p1 - p0), 1e-12f));
            if (!lastInside) edge = fminf(edge, barycentrics.x * twice / fmaxf(length(p0 - p2), 1e-12f));
            // Whole out to (1 - Transition Width) of its reach (Line Width), fading to nothing at its reach, the fade
            // shaped by its Bias and Gain, as Modo's render has it (processing suite, 2026-12-02: at Transition Width
            // 0.25 the line darker than at 0.5; Bias 0.25 lighter). A MoonShine WireframeMap comes hard (soft 0).
            const float reach = fmaxf(layer.settings[0], 0.0f);
            const float soft = fmaxf(reach * clamp(layer.settings[1], 0.0f, 1.0f), 1e-7f);
            const float t = gainCurve(biasCurve(1.0f - clamp((edge - (reach - soft)) / soft, 0.0f, 1.0f), layer.settings[2]),
                                      layer.settings[3]);
            value = lerp(vec(layer.color2), value, t);
            mask *= layer.alpha2 + (layer.alpha1 - layer.alpha2) * t;
        } else if ((layer.flags & LAYER_TRIPLANAR) && (layer.flags & LAYER_IMAGE) && met) {
            // Modo's Triplanar (measured on its renders, tools/fit_surface_triplanar.py; MoonRay's ModoProjectionMap 6):
            // three planar lookups of the image in the locator's space, weighted by the shading normal's facing.
            const float qx = layer.rows[0] * position.x + layer.rows[1] * position.y + layer.rows[2] * position.z + layer.rows[3];
            const float qy = layer.rows[4] * position.x + layer.rows[5] * position.y + layer.rows[6] * position.z + layer.rows[7];
            const float qz = layer.rows[8] * position.x + layer.rows[9] * position.y + layer.rows[10] * position.z + layer.rows[11];
            const float3 ns = meeting().ns;
            float3 n = make_float3(layer.rows[0] * ns.x + layer.rows[1] * ns.y + layer.rows[2] * ns.z,
                                   layer.rows[4] * ns.x + layer.rows[5] * ns.y + layer.rows[6] * ns.z,
                                   layer.rows[8] * ns.x + layer.rows[9] * ns.y + layer.rows[10] * ns.z);
            const float nl = length(n);
            if (nl > 0.0f) n = n * (1.0f / nl);
            const float power = 1.0f + 25.0f * fmaxf(0.0f, layer.settings[3]);
            const float a[3] = {fabsf(n.x), fabsf(n.y), fabsf(n.z)};
            float w[3], total = 0.0f;
            for (int k = 0; k < 3; ++k) total += (w[k] = powf(fmaxf(a[k] - 0.5f, 0.0f), power));
            if (!(total > 0.0f)) {
                const int dominant = a[1] > a[0] ? (a[2] > a[1] ? 2 : 1) : (a[2] > a[0] ? 2 : 0);
                for (int k = 0; k < 3; ++k) w[k] = k == dominant ? 1.0f : 0.0f;
                total = 1.0f;
            }
            // The image's density here: the ray's width in the locator's units, through the layer's UV transform.
            const float rowLength = length(make_float3(layer.rows[0], layer.rows[1], layer.rows[2]));
            const float across = footprint > 0.0f ? footprint * rowLength * sqrtf(fabsf(layer.settings[4] * layer.settings[8] - layer.settings[5] * layer.settings[7])) : 0.0f;
            float3 summed = vec(0.0f);
            float alpha = 0.0f;
            for (int k = 0; k < 3; ++k) {
                if (w[k] <= 0.0f) continue;
                const float pu = (k == 0 ? qz : qx) + 0.5f, pv = (k == 1 ? qz : qy) + 0.5f;
                const float u = layer.settings[4] * pu + layer.settings[5] * pv + layer.settings[6];
                const float v = layer.settings[7] * pu + layer.settings[8] * pv + layer.settings[9];
                const float4 texel = sampleImage(layer.texture, u, 1.0f - v, across);
                const float share = w[k] / total;
                summed = summed + share * ((layer.flags & LAYER_ALPHA_ONLY) ? vec(texel.w) : make_float3(texel.x, texel.y, texel.z));
                alpha += share * texel.w;
            }
            value = summed;
            if (layer.flags & LAYER_ALPHA_MASK) mask *= alpha;
            if (layer.channel == CHANNEL_BUMP) slots.solidBump = true;
        } else if (layer.flags & (LAYER_IMAGE | LAYER_UDIM | LAYER_CHECKER | LAYER_NOISE)) {
            Corners uv;
            if (layer.flags & LAYER_SOLID) {
                // Looked up by where the triangle's corners are in the object (a map laid out in the object's space,
                // baked over the box its meshes fill): rows take a point to the image's u and v.
                if (mesh.curves) continue;
                const uint3 corners = reinterpret_cast<const uint3*>(mesh.indices)[primitive];
                const float3* at = reinterpret_cast<const float3*>(mesh.positions);
                const float3 q[3] = {at[corners.x], at[corners.y], at[corners.z]};
                float2 placed[3];
                for (int k = 0; k < 3; ++k)
                    placed[k] = make_float2(layer.rows[0] * q[k].x + layer.rows[1] * q[k].y + layer.rows[2] * q[k].z + layer.rows[3],
                                            layer.rows[4] * q[k].x + layer.rows[5] * q[k].y + layer.rows[6] * q[k].z + layer.rows[7]);
                uv.a = placed[0];
                uv.b = placed[1];
                uv.c = placed[2];
            } else if (!triangleUvs(mesh, layer.uvSlot, primitive, uv)) continue;     // nothing to look the row up with
            const float w = 1.0f - barycentrics.x - barycentrics.y;
            float su = uv.a.x * w + uv.b.x * barycentrics.x + uv.c.x * barycentrics.y + shift.x;
            float sv = uv.a.y * w + uv.b.y * barycentrics.x + uv.c.y * barycentrics.y + shift.y;
            if (layer.flags & LAYER_ROTATED) {
                // Turned before it is scaled, as MoonRay's ImageMap turns its coordinates (rotation_angle, about 0):
                // settings[0] and [1] the angle's cosine and sine.
                const float c = layer.settings[0], s = layer.settings[1], x = su, y = sv;
                su = x * c + y * s;
                sv = -x * s + y * c;
            }
            const float u = su * layer.scale[0];
            const float v = sv * layer.scale[1];
            if (patterned) {
                // The pattern mixes the row's two colours, and how much of the row each covers. A checker on a face edge on
                // to its planar projection (the face's corners baked to a line: no area in the coordinates) is the two
                // colours' average, as Modo draws it (tools/probe_cl_checker_floor.py) and MoonRay's ModoTextureMap.
                const float2 e1 = make_float2(uv.b.x - uv.a.x, uv.b.y - uv.a.y), e2 = make_float2(uv.c.x - uv.a.x, uv.c.y - uv.a.y);
                const float spread = fmaxf(e1.x * e1.x + e1.y * e1.y, e2.x * e2.x + e2.y * e2.y);
                const bool edgeOn = (layer.flags & LAYER_CHECKER) && !(layer.flags & LAYER_SOLID) && spread > 0.0f
                                    && fabsf(e1.x * e2.y - e1.y * e2.x) <= 1e-6f * spread;
                const float t = applyCurves(layer, vec(edgeOn ? 0.5f : pattern(layer, u, v))).x;
                value = lerp(value, vec(layer.color2), t);
                mask *= layer.alpha1 + (layer.alpha2 - layer.alpha1) * t;
            } else {
                unsigned long long texture = layer.texture;
                float tu = u, tv = v;
                if (layer.flags & LAYER_UDIM) {
                    // One image per unit square of the coordinates, ten squares to a row.
                    const unsigned long long* tiles = reinterpret_cast<const unsigned long long*>(layer.texture);
                    const float column = floorf(u), row = floorf(v);
                    if (column < 0.0f || column >= 10.0f || row < 0.0f) continue;
                    const unsigned long long tile = (unsigned long long)(column) + 10ull * (unsigned long long)(row);
                    if (tile >= tiles[0] || !tiles[1 + tile]) continue;
                    texture = tiles[1 + tile];
                    tu = u - column;
                    tv = v - row;
                }
                // How much of the picture the ray's width covers here: its width in the mesh's units, times the
                // texture coordinates' size to the triangle's, as lengths.
                float across = 0.0f;
                if (footprint > 0.0f && !mesh.curves) {
                    const uint3 corners = reinterpret_cast<const uint3*>(mesh.indices)[primitive];
                    const float3* at = reinterpret_cast<const float3*>(mesh.positions);
                    const float area = length(cross(at[corners.y] - at[corners.x], at[corners.z] - at[corners.x]));
                    const float2 du = make_float2(uv.b.x - uv.a.x, uv.b.y - uv.a.y), dv = make_float2(uv.c.x - uv.a.x, uv.c.y - uv.a.y);
                    const float covered = fabsf(du.x * dv.y - du.y * dv.x) * fabsf(layer.scale[0] * layer.scale[1]);
                    if (area > 0.0f) across = footprint * sqrtf(covered / area);
                }
                // What the camera's ray reads the image at, noted for the Texture Manager's On demand: the texels across
                // the picture its footprint asks for here.
                if (across > 0.0f && layer.demand && params.textureDemand && layer.demand <= params.demandSlots)
                    atomicMax(reinterpret_cast<unsigned*>(params.textureDemand) + (layer.demand - 1), unsigned(fminf(ceilf(1.0f / across), 65535.0f)));
                // Images are stored top row first; texture v runs upwards.
                const float4 texel = sampleImage(texture, tu, 1.0f - tv, across);
                value = (layer.flags & LAYER_ALPHA_ONLY) ? vec(texel.w) : make_float3(texel.x, texel.y, texel.z);
                if (layer.flags & LAYER_ALPHA_MASK) mask *= texel.w;
                if (((layer.flags & LAYER_COVERAGE_U) && (u < 0.0f || u > 1.0f)) || ((layer.flags & LAYER_COVERAGE_V) && (v < 0.0f || v > 1.0f)))
                    mask = 0.0f;
            }
            // The coat's own normal map reads the surface's frame as a normal map does: by its UVs where the surface's
            // normal has none of its own.
            if (layer.channel == CHANNEL_NORMAL || (layer.channel == CHANNEL_COAT_NORMAL && slots.normal == UV_SLOTS)) slots.normal = layer.uvSlot;
            if (layer.channel == CHANNEL_BUMP) {
                if (layer.flags & LAYER_SOLID) slots.solidBump = true;
                else slots.bump = layer.uvSlot;
            }
            if (layer.channel == CHANNEL_SLOPE) slots.slope = layer.uvSlot;
        } else if (layer.flags & LAYER_RAMP) {
            // A gradient: 257 colours from 0 to 1, looked up by the first component of another channel; by its own
            // channel's brightness beneath it (Enhance: Modo's EasyGrad); by the surface's curvature; or by a weight map
            // (Modo's Weight Map Texture), settings[1] saying so and settings[2] the coordinates the weight came in, as
            // their first component. A mesh without the map reads 0, as in MoonRay.
            float key;
            if (layer.uvSlot == RAMP_CURVATURE && layer.settings[1] > 0.5f) {
                Corners held;
                key = 0.0f;
                if (triangleUvs(mesh, unsigned(layer.settings[2]), primitive, held))
                    key = held.a.x * (1.0f - barycentrics.x - barycentrics.y) + held.b.x * barycentrics.x + held.c.x * barycentrics.y;
            }
            else if (layer.uvSlot == RAMP_CURVATURE) key = curvatureKey(mesh, primitive, layer.settings[0]);
            else if (layer.uvSlot == RAMP_SAMPLE) {
                // Modo's Sample and Surface Parameters go by where a ray meets the surface; a displacement leaves them out.
                if (!met) continue;
                key = sampleKey(layer, meeting());
            }
            else if (layer.uvSlot >= CHANNEL_COUNT) continue;
            // EasyGrad's brightness as Modo weighs it: Rec. 601 luma on the linear values (Modo's own render,
            // 2026-12-02: linear red 0.72 reads 0.23, blue 0.72 reads 0.11, greys their own value).
            else key = layer.uvSlot == layer.channel
                ? 0.299f * channel[layer.uvSlot].x + 0.587f * channel[layer.uvSlot].y + 0.114f * channel[layer.uvSlot].z
                : channel[layer.uvSlot].x;
            const float4 texel = tex2D<float4>(layer.texture, (clamp(key, 0.0f, 1.0f) * 256.0f + 0.5f) / 257.0f, 0.5f);
            value = make_float3(texel.x, texel.y, texel.z);
            mask *= texel.w;
        }
        if (layer.flags & LAYER_FLIP_RED) value.x = 1.0f - value.x;
        if (layer.flags & LAYER_FLIP_GREEN) value.y = 1.0f - value.y;
        if (layer.flags & LAYER_FLIP_BLUE) value.z = 1.0f - value.z;
        const unsigned pick = (layer.flags >> LAYER_PICK_SHIFT) & 3;
        if (pick) value = vec(pick == 1 ? value.x : pick == 2 ? value.y : value.z);
        if ((layer.flags & LAYER_CURVES) && layer.gamma != 1.0f)
            value = make_float3(gammaCurve(value.x, layer.gamma), gammaCurve(value.y, layer.gamma), gammaCurve(value.z, layer.gamma));
        value = value * layer.gain + vec(layer.offset);
        // A slope is the height's change across one repeat of its image; across the surface's own u and v, the image's
        // repeats times that.
        if (layer.channel == CHANNEL_SLOPE) value = make_float3(value.x * layer.scale[0], value.y * layer.scale[1], 0.0f);
        if ((layer.flags & LAYER_CURVES) && !patterned) value = applyCurves(layer, value);
        if (layer.flags & LAYER_INVERT) value = vec(1.0f) - value;
        if (writesMask) {
            // A mask starts fully open and is blended like any other row.
            masks[layer.channel - LAYER_MASK_BASE] = average(blendColor(vec(1.0f), value, layer.blend, layer.opacity * mask));
            continue;
        }
        channel[layer.channel] = blendColor(channel[layer.channel], value, layer.blend, layer.opacity * mask);
        used |= 1u << layer.channel;
    }
    return slots;
}

// Presence: a surface that is partly absent lets each ray through with that probability, for
// camera and bounce rays, and for shadow rays where presence shadows are on. With them off, as MoonRay has them
// unless asked, a ray looking for a light is stopped by such a surface as by any other.
ML_INLINE void absent(const DeviceMaterial& material, const DeviceMesh& mesh, unsigned primitive, float2 barycentrics) {
    if (!(material.flags & MATERIAL_HAS_PRESENCE)) return;
    if (params.opaqueShadows && (optixGetRayFlags() & OPTIX_RAY_FLAG_DISABLE_CLOSESTHIT)) return;
    float3 channel[CHANNEL_COUNT];
    channel[CHANNEL_DISSOLVE] = vec(material.dissolve);
    channel[CHANNEL_STENCIL] = vec(0.0f);
    if (material.layerCount) evalLayers(material, mesh, primitive, barycentrics, channel, make_float2(0.0f, 0.0f),
                                        optixGetWorldRayOrigin() + optixGetWorldRayDirection() * optixGetRayTmax(), 0.0f, nullptr, true, LAYER_FOR_PRESENCE);
    // What is there of the surface: what the dissolve leaves and the stencil leaves of that, as the plugin gives MoonRay
    // its presence (graph.py).
    float kept = (1.0f - clamp(average(channel[CHANNEL_DISSOLVE]), 0.0f, 1.0f)) * (1.0f - clamp(average(channel[CHANNEL_STENCIL]), 0.0f, 1.0f));
    // Thin glass lets a shadow ray through as far as it lets light through, as MoonRay patched (params.thinGlassShadows,
    // tools/port_thin_glass_shadows.py): its transmission and colour as set, not through a map.
    if (params.thinGlassShadows && (material.flags & MATERIAL_THIN) && (optixGetRayFlags() & OPTIX_RAY_FLAG_DISABLE_CLOSESTHIT)) {
        const float* tc = material.transmissionColor;
        const float through = clamp(material.transmission, 0.0f, 1.0f) *
                              clamp(0.2126f * tc[0] + 0.7152f * tc[1] + 0.0722f * tc[2], 0.0f, 1.0f) * (1.0f - clamp(material.metallic, 0.0f, 1.0f));
        kept *= 1.0f - through;
    }
    // A shadow ray's second payload word is its own stream; a ray looking for what is there carries the address of its
    // hit record, which is the same in every thread (the stack's place), so the pixel and the ray's direction go in too:
    // without them a whole triangle stayed or went for every pixel at once, and a dissolved ball left squares on the floor.
    const uint3 pixel = optixGetLaunchIndex();
    const float3 dir = optixGetWorldRayDirection();
    const unsigned ray = (pixel.x * 0x27d4eb2du) ^ (pixel.y * 0x165667b1u) ^ (__float_as_uint(dir.x) * 0x9e3779b1u) ^
                         (__float_as_uint(dir.y) * 0x85ebca77u) ^ (__float_as_uint(dir.z) * 0xc2b2ae3du);
    unsigned state = tea(optixGetPayload_1() ^ (primitive * 0x9e3779b9u) ^ (optixGetInstanceId() * 0x85ebca6bu) ^ ray,
                         optixGetPayload_0() ^ params.sample);
    if (rnd(state) < 1.0f - kept) optixIgnoreIntersection();
}
// MoonRay's DwaTwoSidedMaterial (MATERIAL_TWO_SIDED): a ray that meets the back of a triangle (its winding's normal
// facing away from the ray's origin) takes the material's back material, as MoonRay's two-sided material picks by
// State::isEntering. One lookup before the material is read: the shading after it is the same code for either side.
ML_INLINE unsigned sidedMaterial(unsigned index, const DeviceMesh& mesh, unsigned primitive) {
    const DeviceMaterial& material = reinterpret_cast<const DeviceMaterial*>(params.materials)[index];
    if (!(material.flags & MATERIAL_TWO_SIDED)) return index;
    const uint3 triangle = reinterpret_cast<const uint3*>(mesh.indices)[primitive];
    const float3* positions = reinterpret_cast<const float3*>(mesh.positions);
    const float3 ng = optixTransformNormalFromObjectToWorldSpace(cross(positions[triangle.y] - positions[triangle.x],
                                                                       positions[triangle.z] - positions[triangle.x]));
    return dot(ng, optixGetWorldRayDirection()) > 0.0f ? material.backMaterial : index;
}

extern "C" __global__ void __anyhit__presence() {
    // Render booleans (booleans/sdf_booleans.h): a hit a cutter takes away is not there, for every ray.
    if (params.booleanRoles && optixGetInstanceId() < params.booleanRoleCount) {
        const sdfb::Role& role = reinterpret_cast<const sdfb::Role*>(params.booleanRoles)[optixGetInstanceId()];
        if (role.count || role.cap >= 0) {
            const float3 at = optixGetWorldRayOrigin() + optixGetWorldRayDirection() * optixGetRayTmax();
            const float p[3] = {at.x, at.y, at.z};
            if (!sdfb::kept(role, reinterpret_cast<const sdfb::Cutter*>(params.cutters), reinterpret_cast<const unsigned*>(params.cutterList), p)) {
                optixIgnoreIntersection();
                return;
            }
        }
    }
    const DeviceInstance& instance = reinterpret_cast<const DeviceInstance*>(params.instances)[optixGetInstanceId()];
    const DeviceMesh& mesh = reinterpret_cast<const DeviceMesh*>(params.meshes)[instance.mesh];
    const unsigned primitive = optixGetPrimitiveIndex();
    const unsigned materialIndex = sidedMaterial(mesh.materialIds ? reinterpret_cast<const unsigned*>(mesh.materialIds)[primitive] : instance.material,
                                                 mesh, primitive);
    const DeviceMaterial& material = reinterpret_cast<const DeviceMaterial*>(params.materials)[materialIndex];
    if (material.flags & MATERIAL_ABSENT) {
        optixIgnoreIntersection();
        return;
    }
    if (material.flags & MATERIAL_VOLUME) {
        // A fog with a grid has no edge to meet: every ray works out for itself where it runs through the grid's cube.
        if (reinterpret_cast<const DeviceVolume*>(params.volumes)[material.hair].grid) {
            optixIgnoreIntersection();
            return;
        }
        // The edge of a fog stops no light itself. A ray looking for a light notes the fog it crosses and goes on; a ray
        // looking for what is there to see takes the edge as its hit, to know it is in fog from there, unless it looks
        // for surfaces only.
        if (!(optixGetRayFlags() & OPTIX_RAY_FLAG_DISABLE_CLOSESTHIT)) {
            if (hitPayload()->valid == HIT_SURFACES_ONLY) optixIgnoreIntersection();
            return;
        }
        const DeviceVolume& fog = reinterpret_cast<const DeviceVolume*>(params.volumes)[material.hair];
        if (fog.switches & FOG_NO_SHADOW) {
            optixIgnoreIntersection();
            return;
        }
        const float sign = optixIsBackFaceHit() ? 1.0f : -1.0f, crossed = sign * optixGetRayTmax();
        optixSetPayload_2(__float_as_uint(__uint_as_float(optixGetPayload_2()) + crossed * fog.extinction[0]));
        optixSetPayload_3(__float_as_uint(__uint_as_float(optixGetPayload_3()) + crossed * fog.extinction[1]));
        optixSetPayload_4(__float_as_uint(__uint_as_float(optixGetPayload_4()) + crossed * fog.extinction[2]));
        optixSetPayload_5(__float_as_uint(__uint_as_float(optixGetPayload_5()) - sign * fog.extinction[0]));
        optixSetPayload_6(__float_as_uint(__uint_as_float(optixGetPayload_6()) - sign * fog.extinction[1]));
        optixSetPayload_7(__float_as_uint(__uint_as_float(optixGetPayload_7()) - sign * fog.extinction[2]));
        optixIgnoreIntersection();
        return;
    }
    absent(material, mesh, primitive, optixGetTriangleBarycentrics());
}

// The same for a strand, which is as absent as its material says.
extern "C" __global__ void __anyhit__curve() {
    const DeviceInstance& instance = reinterpret_cast<const DeviceInstance*>(params.instances)[optixGetInstanceId()];
    const DeviceMaterial& material = reinterpret_cast<const DeviceMaterial*>(params.materials)[instance.material];
    if (material.flags & MATERIAL_VOLUME) return;
    const DeviceMesh& mesh = reinterpret_cast<const DeviceMesh*>(params.meshes)[instance.mesh];
    if ((mesh.curves & 4) && (mesh.curves & 2)) {
        // MoonRay's default strand: a flat ribbon turned to face the ray (Embree's flat curve), met where the ray passes
        // closest to the strand's middle line, if that is within the piece and within its radius there. The round piece
        // OptiX meets is wider than that seen along the strand: end on, a tube (and the balls at its joints) stops a
        // whole disc, a ribbon next to nothing. Fur stands up, and a sun overhead looks along it: MoonLightIPR's fur let
        // 10% of the sun through where MoonRay's lets 16% (geometry sweep, fur length 0.15, 0.61 of MoonRay).
        float4 control[2];
        optixGetLinearCurveVertexData(optixGetGASTraversableHandle(), optixGetPrimitiveIndex(), optixGetSbtGASIndex(), 0.0f, control);
        const float3 p0 = make_float3(control[0].x, control[0].y, control[0].z), a = make_float3(control[1].x, control[1].y, control[1].z) - p0;
        const float3 o = optixGetObjectRayOrigin(), d = optixGetObjectRayDirection();
        const float3 w = o - p0;
        const float dd = dot(d, d), da = dot(d, a), aa = dot(a, a), dw = dot(d, w), aw = dot(a, w);
        const float denominator = dd * aa - da * da;
        if (!(denominator > 1e-12f * dd * aa)) { optixIgnoreIntersection(); return; }   // along the strand: edge on
        const float t = (dd * aw - da * dw) / denominator, s = (da * aw - aa * dw) / denominator;
        if (t < 0.0f || t > 1.0f || s < 0.0f) { optixIgnoreIntersection(); return; }
        const float3 gap = (o + d * s) - (p0 + a * t);
        const float radius = control[0].w + (control[1].w - control[0].w) * t;
        if (dot(gap, gap) > radius * radius) { optixIgnoreIntersection(); return; }
    }
    if ((material.flags & MATERIAL_HAS_PRESENCE) && (mesh.curves & 2) && mesh.normals) {
        // Straight pieces meet in a ball, half of which is inside the strand. Through a strand that is partly absent
        // it would show, so along a strand only the pieces' sides count; its two ends keep their caps.
        const float u = optixGetCurveParameter();
        if (u <= 0.0f || u >= 1.0f) {
            const float along = reinterpret_cast<const float3*>(mesh.normals)[reinterpret_cast<const unsigned*>(mesh.indices)[optixGetPrimitiveIndex()] + (u >= 1.0f ? 1 : 0)].x;
            if (along > 0.0f && along < 1.0f) { optixIgnoreIntersection(); return; }
        }
    }
    absent(material, mesh, optixGetPrimitiveIndex(), make_float2(0.0f, 0.0f));
}

// How the surface runs along texture u and v in one coordinate slot, in world space; false
// without usable coordinates.
// A triangle's own coordinates where nothing else gives it any: laid flat in its plane along its first edge, a unit
// of the scene to a unit of the coordinates, so that a bump's step (0.001) is the same length on a small triangle as on
// a large one.
ML_INLINE Corners flatCorners(float3 e1, float3 e2) {
    const float l1 = length(e1);
    const float3 x = e1 * (1.0f / fmaxf(l1, 1e-20f));
    const float3 across = e2 - x * dot(e2, x);
    const float3 y = across * (1.0f / fmaxf(length(across), 1e-20f));
    Corners corners;
    corners.a = make_float2(0.0f, 0.0f);
    corners.b = make_float2(l1, 0.0f);
    corners.c = make_float2(dot(e2, x), dot(e2, y));
    return corners;
}

// The step across the triangle, in its barycentric coordinates, that moves these coordinates by (du, dv).
ML_INLINE float2 stepAcross(const Corners& corners, float du, float dv) {
    const float2 d1 = make_float2(corners.b.x - corners.a.x, corners.b.y - corners.a.y);
    const float2 d2 = make_float2(corners.c.x - corners.a.x, corners.c.y - corners.a.y);
    const float determinant = d1.x * d2.y - d1.y * d2.x;
    if (fabsf(determinant) <= 1e-20f) return make_float2(0.0f, 0.0f);
    return make_float2((d2.y * du - d2.x * dv) / determinant, (d1.x * dv - d1.y * du) / determinant);
}

// The directions coordinates u and v run across the triangle, from its edges (e1, e2) and the coordinates at its corners.
ML_INLINE bool axesFrom(const Corners& corners, float3 e1, float3 e2, float3& alongU, float3& alongV) {
    const float2 d1 = make_float2(corners.b.x - corners.a.x, corners.b.y - corners.a.y);
    const float2 d2 = make_float2(corners.c.x - corners.a.x, corners.c.y - corners.a.y);
    const float determinant = d1.x * d2.y - d1.y * d2.x;
    if (fabsf(determinant) <= 1e-20f) return false;
    alongU = (e1 * d2.y - e2 * d1.y) * (1.0f / determinant);
    alongV = (e2 * d1.x - e1 * d2.x) * (1.0f / determinant);
    return true;
}

ML_INLINE bool surfaceAxes(const DeviceMesh& mesh, unsigned slot, unsigned primitive, float3 e1, float3 e2,
                           float3& alongU, float3& alongV) {
    Corners corners;
    if (slot >= UV_SLOTS || !triangleUvs(mesh, slot, primitive, corners)) return false;
    return axesFrom(corners, e1, e2, alongU, alongV);
}

// Material colours are worked out in Rec.709 and shaded in the working space.
ML_INLINE float3 working(float3 c) {
    if (!params.working) return c;
    const float* m = params.workingMatrix;
    return make_float3(dot(vec(m), c), dot(vec(m + 3), c), dot(vec(m + 6), c));
}

// The material at a hit, with its layers run: everything about the surface that does not depend on how the
// geometry lies. channel is left holding the layers' results, and anisotropy what the material asks for.
ML_INLINE MappedSlots resolveMaterial(Hit* hit, const DeviceMaterial& material, const DeviceMesh& mesh, unsigned primitive, float2 uv,
                                    float3* channel, float& anisotropy) {
    MappedSlots slots;
    float3 reach;
    float subsurface;
    hit->ior = material.ior;
    hit->specular = material.specular;
    hit->transmissionIor = material.transmissionIor;
    hit->flags = material.flags;
    hit->hair = material.hair;
    hit->iridescence = material.iridescence;
    hit->edge = vec(material.edge);
    hit->catcher = material.catcher;
    hit->priority = material.priority;
    hit->materialId = unsigned(&material - reinterpret_cast<const DeviceMaterial*>(params.materials));
    hit->abbe = material.abbe;
    hit->absorptionDistance = material.absorptionDistance;
    slots.normal = slots.bump = slots.slope = UV_SLOTS;
    slots.solidBump = false;
    if (material.layerCount) {
        // The ray's width where it lands, in the mesh's own units (the triangle's area there to its area in the world),
        // and wider where it meets the surface aslant: the texture sizes read are worked out from it (evalLayers).
        if ((hit->coneWidth > 0.0f || hit->coneSpread > 0.0f) && !mesh.curves) {
            const uint3 corners = reinterpret_cast<const uint3*>(mesh.indices)[primitive];
            const float3* at = reinterpret_cast<const float3*>(mesh.positions);
            const float3 e1 = at[corners.y] - at[corners.x], e2 = at[corners.z] - at[corners.x];
            const float world = length(cross(optixTransformVectorFromObjectToWorldSpace(e1), optixTransformVectorFromObjectToWorldSpace(e2)));
            const float slant = fabsf(dot(optixGetWorldRayDirection(), hit->ng));
            const float width = hit->coneWidth + hit->coneSpread * hit->t;
            hit->footprint = world > 0.0f ? width * sqrtf(length(cross(e1, e2)) / world) * rsqrtf(fmaxf(slant, 0.05f)) : 0.0f;
        }
        slots = evalLayers(material, mesh, primitive, uv, channel, make_float2(0.0f, 0.0f), hit->p, hit->footprint, hit);
        // A stack's highlight: the lobe set for the most any of its rows reflects, weighted by this point's share.
        hit->specular = material.specular * clamp(average(channel[CHANNEL_SPECULAR]), 0.0f, 1.0f);
        // Scalars take the mean of a colour, as MoonRay does for a map bound to a float attribute.
        hit->albedo = channel[CHANNEL_COLOR] * channel[CHANNEL_COLOR_AMOUNT];
        hit->emission = channel[CHANNEL_EMISSION] * channel[CHANNEL_EMISSION_AMOUNT];
        hit->roughness = clamp(average(channel[CHANNEL_ROUGHNESS]), 0.0f, 1.0f);
        if (material.flags & MATERIAL_ROUGH_MASK) {
            // The highlight's strength goes with the roughness, as it does for a roughness that is one value.
            float strength = 1.0f;
            hit->roughness = modoRoughness((material.flags & MATERIAL_ROUGH_MASK) >> MATERIAL_ROUGH_SHIFT, hit->roughness, strength);
            hit->specular = fminf(hit->specular * strength, 1.0f);
        }
        hit->metallic = clamp(average(channel[CHANNEL_METALLIC]), 0.0f, 1.0f);
        hit->transmission = clamp(average(channel[CHANNEL_TRANSMISSION]), 0.0f, 1.0f);
        hit->transmissionColor = channel[CHANNEL_TRANSMISSION_COLOR];
        hit->transmissionRoughness = clamp(average(channel[CHANNEL_TRANSMISSION_ROUGHNESS]), 0.0f, 1.0f);
        hit->coat = clamp(average(channel[CHANNEL_COAT]), 0.0f, 1.0f);
        hit->coatRoughness = clamp(average(channel[CHANNEL_COAT_ROUGHNESS]), 0.0f, 1.0f);
        subsurface = clamp(average(channel[CHANNEL_SUBSURFACE]), 0.0f, 1.0f);
        reach = channel[CHANNEL_SUBSURFACE_COLOR];
        anisotropy = clamp(average(channel[CHANNEL_ANISOTROPY]), -1.0f, 1.0f);
    } else {
        // Most materials have no layers left once the packer has folded their constant rows.
        hit->albedo = vec(material.color) * material.colorAmount;
        hit->emission = vec(material.emission) * material.emissionAmount;
        hit->roughness = material.roughness;
        hit->metallic = material.metallic;
        hit->transmission = material.transmission;
        hit->transmissionColor = vec(material.transmissionColor);
        hit->transmissionRoughness = material.transmissionRoughness;
        hit->coat = material.coat;
        hit->coatRoughness = material.coatRoughness;
        subsurface = material.subsurface;
        reach = vec(material.subsurfaceColor);
        anisotropy = material.anisotropy;
    }
    hit->albedo = working(hit->albedo);
    hit->emission = working(hit->emission);
    hit->transmissionColor = working(hit->transmissionColor);
    hit->underRoughness = material.underRoughness < 0.0f ? hit->roughness : material.underRoughness;
    // A solid that absorbs takes its colour from the distance crossed, not from the surface.
    hit->absorption = hit->transmissionColor;
    if (material.absorptionDistance > 0.0f) hit->transmissionColor = vec(1.0f);
    hit->subsurface = material.subsurfaceRadius > 0.0f ? subsurface : 0.0f;
    reach = working(reach);
    hit->subsurfaceRadius = make_float3(clamp(reach.x, 0.0f, 1.0f), clamp(reach.y, 0.0f, 1.0f), clamp(reach.z, 0.0f, 1.0f))
                          * material.subsurfaceRadius;
    hit->anisotropy = 0.0f;
    hit->tangent = vec(0.0f);
    hit->back = working(vec(material.back));
    hit->frontKeep = vec(material.frontKeep);
    if (material.layerCount) {
        // A map wired to the diffuse transmission colour (CHANNEL_BACK): what passes through, and what MoonRay then
        // leaves on the lit side, as the material blends it: as much of each colour, or as much of every colour as of
        // the strongest (a material's own keep is the same in all three then).
        const float3 back = channel[CHANNEL_BACK];
        const float3 passed = make_float3(clamp(back.x, 0.0f, 1.0f), clamp(back.y, 0.0f, 1.0f), clamp(back.z, 0.0f, 1.0f));
        if (passed.x != material.back[0] || passed.y != material.back[1] || passed.z != material.back[2]) {
            hit->back = working(passed);
            const bool strongest = material.frontKeep[0] == material.frontKeep[1] && material.frontKeep[1] == material.frontKeep[2];
            hit->frontKeep = strongest ? vec(1.0f - maxComponent(passed)) : vec(1.0f) - passed;
        }
    }
    hit->fuzz = material.fuzz;
    hit->fuzzColor = working(vec(material.fuzzColor));
    hit->fuzzRoughness = material.fuzzRoughness;
    hit->fuzzDims = material.fuzzDims;
    return slots;
}

extern "C" __global__ void __closesthit__radiance() {
    Hit* hit = hitPayload();
    const DeviceInstance& instance = reinterpret_cast<const DeviceInstance*>(params.instances)[optixGetInstanceId()];
    const DeviceMesh& mesh = reinterpret_cast<const DeviceMesh*>(params.meshes)[instance.mesh];
    const unsigned primitive = optixGetPrimitiveIndex();
    const uint3 triangle = reinterpret_cast<const uint3*>(mesh.indices)[primitive];
    const float3* positions = reinterpret_cast<const float3*>(mesh.positions);
    const float3 p0 = positions[triangle.x], p1 = positions[triangle.y], p2 = positions[triangle.z];
    const float2 uv = optixGetTriangleBarycentrics();
    const float w = 1.0f - uv.x - uv.y;

    const float3 ng = cross(p1 - p0, p2 - p0);
    float3 ns = ng;
    if (mesh.normals) {
        const float3* normals = reinterpret_cast<const float3*>(mesh.normals);
        ns = normals[triangle.x] * w + normals[triangle.y] * uv.x + normals[triangle.z] * uv.y;
    }
    hit->p = optixTransformPointFromObjectToWorldSpace(p0 * w + p1 * uv.x + p2 * uv.y);
    if (mesh.motion) {
        const float3* moves = reinterpret_cast<const float3*>(mesh.motion);
        hit->vertexMotion = moves[triangle.x] * w + moves[triangle.y] * uv.x + moves[triangle.z] * uv.y;
    }
    hit->ng = normalize(optixTransformNormalFromObjectToWorldSpace(ng));
    hit->ns = normalize(optixTransformNormalFromObjectToWorldSpace(ns));
    hit->coatNormal = vec(0.0f);
    hit->t = optixGetRayTmax();
    hit->instance = optixGetInstanceId();
    hit->light = instance.light;
    hit->valid = 1;
    hit->curve = 0;
    hit->openSurface = mesh.openSurface;

    const unsigned materialIndex = sidedMaterial(mesh.materialIds ? reinterpret_cast<const unsigned*>(mesh.materialIds)[primitive] : instance.material,
                                                 mesh, primitive);
    const DeviceMaterial& material = reinterpret_cast<const DeviceMaterial*>(params.materials)[materialIndex];
    // A toon's way up to the smooth surface: the point moved up to the tangent planes at the triangle's corners,
    // weighted as the point is (Hanika, "Hacking the Shadow Terminator", 2021).
    hit->lift = vec(0.0f);
    if (params.toonTerminator && mesh.normals && (material.flags & MATERIAL_TOON_DIFFUSE) && !(material.flags & (MATERIAL_HAIR | MATERIAL_VOLUME))) {
        const float3* normals = reinterpret_cast<const float3*>(mesh.normals);
        const float3 at = p0 * w + p1 * uv.x + p2 * uv.y;
        const float3 corners[3] = {p0, p1, p2};
        const float3 cornerNormals[3] = {normals[triangle.x], normals[triangle.y], normals[triangle.z]};
        const float weights[3] = {w, uv.x, uv.y};
        float3 lift = vec(0.0f);
        for (int k = 0; k < 3; ++k) {
            const float3 n = normalize(cornerNormals[k]);
            const float below = dot(at - corners[k], n);
            if (below < 0.0f) lift = lift - n * (weights[k] * below);
        }
        hit->lift = optixTransformVectorFromObjectToWorldSpace(lift);
    }
    float3 channel[CHANNEL_COUNT];
    float anisotropy;
    const MappedSlots slots = resolveMaterial(hit, material, mesh, primitive, uv, channel, anisotropy);

    const float3 e1 = optixTransformVectorFromObjectToWorldSpace(p1 - p0), e2 = optixTransformVectorFromObjectToWorldSpace(p2 - p0);
    float3 alongU, alongV;
#if ML_GLITTER_CODE
    // MoonRay's glitter (initializeNoiseSample): for a camera ray, the point in the glitter's space, its normal there, and
    // the ray's footprint there, a pixel's width (as wide as MoonRay's ray differentials are, Hit::coneSpread) over the slant
    // and taken into that space by the triangle's area in it to its area in the world. Object space is the mesh's own; so is
    // reference space, the mesh's points being its rest positions (the kit's reference points), the normal then the rest
    // triangle's. A bounce has no footprint, and takes the flakes' average lobe alone (glitterLobes).
    if (material.flags & MATERIAL_GLITTER) {
        hit->glitterState = 1;
        hit->glitterCompensate = false;
        if (hit->coneWidth > 0.0f || hit->coneSpread > 0.0f) {
            const DeviceGlitter& glitter = glitterOf(material.iridescence);
            const bool reference = glitter.space == GLITTER_REFERENCE_SPACE;
            // An instancer's placement: MoonRay's object space is its reference mesh's, which is the world's here.
            const bool placed = !reference && glitter.instancers && reinterpret_cast<const unsigned char*>(glitter.instancers)[optixGetInstanceId()];
            // In reference space, the mesh's rest positions where it has its own (a deformed mesh's base points), else its points.
            const DevicePtr restAt = reference && glitter.rests ? reinterpret_cast<const DevicePtr*>(glitter.rests)[instance.mesh] : 0;
            const float3* restPoints = restAt ? reinterpret_cast<const float3*>(restAt) : positions;
            const float3 q0 = restPoints[triangle.x], q1 = restPoints[triangle.y], q2 = restPoints[triangle.z];
            const float3 r1 = placed ? e1 : q1 - q0, r2 = placed ? e2 : q2 - q0, rest = cross(r1, r2);
            const float3 normal = reference || placed ? rest : ns;
            const float unit = dot(normal, normal), world = length(cross(e1, e2)), own = length(rest);
            if (unit > 0.0f && world > 0.0f && own > 0.0f) {
                hit->glitterN = placed ? (mesh.normals ? hit->ns : hit->ng) : normal * rsqrtf(unit);
                hit->glitterP = (placed ? hit->p : q0 * w + q1 * uv.x + q2 * uv.y) * glitter.density;
                const float width = hit->coneWidth + hit->coneSpread * hit->t;
                const float slant = fmaxf(fabsf(dot(optixGetWorldRayDirection(), hit->ng)), 0.01f);
                hit->glitterArea = width * width / slant * (own / world) * glitter.density * glitter.density;
                if (reference && glitter.compensate) {
                    // calculateDeformationFactors: how far the surface is stretched along and across its first edge from
                    // its rest, and sheared (the edges standing for MoonRay's dPds and dPdt).
                    const float3 curZ = cross(e1, e2) * (1.0f / world), curX = normalize(e1), curY = normalize(cross(curZ, curX));
                    const float3 refZ = rest * (1.0f / own), refX = normalize(r1), refY = normalize(cross(refZ, refX));
                    hit->glitterStretch[0] = fabsf(dot(e1, curX) / dot(r1, refX));
                    hit->glitterStretch[1] = fabsf(dot(e2, curY) / dot(r2, refY));
                    hit->glitterStretch[2] = dot(normalize(r2), refX) - dot(normalize(e2), curX);
                    hit->glitterAxes[0] = refX;
                    hit->glitterAxes[1] = refY;
                    hit->glitterAxes[2] = refZ;
                    hit->glitterCompensate = true;
                }
                hit->glitterState = 2;
            }
        }
    }
#endif

    // A normal given as a direction in render space (MATERIAL_WORLD_NORMAL: MoonRay's RgbToNormalMap fed a colour, which
    // MoonRay takes as it is and normalizes): the shading normal itself, in place of a tangent-space map's.
    if (material.flags & MATERIAL_WORLD_NORMAL) {
        const float3 w = channel[CHANNEL_NORMAL];
        if (dot(w, w) > 1e-12f) hit->ns = normalize(w);
        channel[CHANNEL_NORMAL] = make_float3(0.5f, 0.5f, 1.0f);
    }
    // Normal and bump maps tilt the shading normal in the frame the plugin's ModoTextureMap and
    // ModoNormalMap use: the direction texture u runs across the surface, the normal, and their
    // cross product.
    // A bump read through the object (a Solid procedural, a projection) has no UV map of its own: the bump's directions
    // are then the first UV map the mesh has, else the triangle's own (flatCorners).
    const bool solidBump = (material.flags & MATERIAL_HAS_BUMP) && slots.solidBump && !mesh.curves;
    const bool bumped = (material.flags & MATERIAL_HAS_BUMP) && (slots.bump < UV_SLOTS || solidBump);
    const bool sloped = (material.flags & MATERIAL_HAS_SLOPE) && slots.slope < UV_SLOTS;
    unsigned axes = bumped ? slots.bump : slots.normal < UV_SLOTS ? slots.normal : slots.slope;
    Corners frame;
    bool framed = (bumped || sloped || slots.normal < UV_SLOTS) && axes < UV_SLOTS && triangleUvs(mesh, axes, primitive, frame);
    if (!framed && bumped && slots.bump >= UV_SLOTS) {
        for (unsigned slot = 0; slot < UV_SLOTS && !framed; ++slot) framed = triangleUvs(mesh, slot, primitive, frame);
        if (!framed) {
            frame = flatCorners(e1, e2);
            framed = true;
        }
    }
    if (framed && axesFrom(frame, e1, e2, alongU, alongV)) {
        const float3 n = hit->ns;
        const float3 tangent = alongU - n * dot(alongU, n);
        const float lengthT = length(tangent);
        if (lengthT > 1e-9f) {
            const float3 t = tangent * (1.0f / lengthT), b = cross(n, t);
            // Slopes of the mapped normal, then of the height field on top of them.
            const float3 encoded = channel[CHANNEL_NORMAL] * 2.0f - vec(1.0f);
            const float nz = fmaxf(0.001f, encoded.z);
            float sx = encoded.x / nz, sy = encoded.y / nz;
            // The material's layers read again beside the point, for a bump (a step each way along u and v: 0 to 3) and
            // for a displaced surface's slope at the vertices' spacing (4): one loop, not unrolled, so that evalLayers,
            // inlined, is one copy here rather than five, which OptiX took the longer to compile.
            float heights[4] = {0.0f, 0.0f, 0.0f, 0.0f};
            float3 coarse[CHANNEL_COUNT];
            const float step = 0.001f;
            const float2 alongStepU = stepAcross(frame, step, 0.0f), alongStepV = stepAcross(frame, 0.0f, step);
            #pragma unroll 1
            for (unsigned side = bumped ? 0u : 4u; side < (sloped ? 5u : 4u); ++side) {
                if (side == 4) {
                    evalLayers(material, mesh, primitive, uv, coarse, make_float2(0.0f, 0.0f), hit->p, vertexSpacing(mesh, primitive), hit, false, LAYER_FOR_SLOPE);
                    break;
                }
                // A step of the bump's coordinates, taken as a step across the triangle and of the point with it: every
                // layer reads where the step takes it, an image by its own UV map, a projection by its corners and a
                // Solid procedural by the point (which read only shifted coordinates, and drew no bump).
                const float2 across = side < 2 ? alongStepU : alongStepV;
                const float3 moved = (side < 2 ? alongU : alongV) * step;
                const bool back = side & 1u;
                float3 other[CHANNEL_COUNT];
                evalLayers(material, mesh, primitive,
                           back ? make_float2(uv.x - across.x, uv.y - across.y) : make_float2(uv.x + across.x, uv.y + across.y),
                           other, make_float2(0.0f, 0.0f), back ? hit->p - moved : hit->p + moved, hit->footprint, hit, false, LAYER_FOR_BUMP);
                heights[side] = average(other[CHANNEL_BUMP]);
            }
            if (bumped) {
                const float right = heights[0], left = heights[1], up = heights[2], down = heights[3];
                const float dx = (right - left) / (2.0f * step * lengthT), dy = (up - down) / (2.0f * step);
                const float crossT = dot(alongV, t), crossB = dot(alongV, b);
                sx -= material.bumpStrength * dx;
                if (fabsf(crossB) > 1e-9f) sy -= material.bumpStrength * (dy - dx * crossT) / crossB;
            }
            if (sloped) {
                // A displaced surface's slope as finely as the ray sees it, less the slope as the vertices follow it
                // (the displacement pass reads its images at their spacing, as here), which the mesh already shows.
                const float dx = (channel[CHANNEL_SLOPE].x - coarse[CHANNEL_SLOPE].x) / lengthT;
                const float dy = channel[CHANNEL_SLOPE].y - coarse[CHANNEL_SLOPE].y;
                const float crossT = dot(alongV, t), crossB = dot(alongV, b);
                sx -= dx;
                if (fabsf(crossB) > 1e-9f) sy -= (dy - dx * crossT) / crossB;
            }
            const float3 bent = t * sx + b * sy + n;
            if (dot(bent, bent) > 1e-12f) hit->ns = normalize(bent);
            // The clear coat takes the maps' tilt as far as its Clearcoat Bump Strength says: not at all at 0, a
            // smooth coat over a bumpy surface.
            if (material.coatBump < 1.0f) hit->coatNormal = normalize((t * sx + b * sy) * material.coatBump + n);
            if (material.flags & MATERIAL_COAT_NORMAL) {
                // Its own normal map (MoonRay's independent_clearcoat_normal), about the surface's smoothed normal.
                const float3 coat = channel[CHANNEL_COAT_NORMAL] * 2.0f - vec(1.0f);
                const float cz = fmaxf(0.001f, coat.z);
                hit->coatNormal = normalize(t * (coat.x / cz) + b * (coat.y / cz) + n);
            }
        }
    }

    // A stretched specular lobe runs along the material's tangent, an angle from texture u.
    if (anisotropy != 0.0f && surfaceAxes(mesh, material.tangentSlot, primitive, e1, e2, alongU, alongV)) {
        const float3 n = hit->ns;
        const float3 tangent = alongU - n * dot(alongU, n);
        const float lengthT = length(tangent);
        if (lengthT > 1e-9f) {
            const float3 t = tangent * (1.0f / lengthT);
            hit->tangent = t * material.tangent[0] + cross(n, t) * material.tangent[1];
            hit->anisotropy = anisotropy;
        }
    }
}

// A hit on a curve: a round segment, straight or a cubic B-spline, whose control points OptiX hands back.
extern "C" __global__ void __closesthit__curve() {
    Hit* hit = hitPayload();
    hit->lift = vec(0.0f);
    const DeviceInstance& instance = reinterpret_cast<const DeviceInstance*>(params.instances)[optixGetInstanceId()];
    const DeviceMesh& mesh = reinterpret_cast<const DeviceMesh*>(params.meshes)[instance.mesh];
    const unsigned primitive = optixGetPrimitiveIndex();
    float4 control[4];
    // Where along the segment, then the middle of the strand there and the way it runs.
    const float u = optixGetCurveParameter(), v = 1.0f - u;
    float3 centre, along;
    if (mesh.curves & 2) {
        optixGetLinearCurveVertexData(optixGetGASTraversableHandle(), primitive, optixGetSbtGASIndex(), 0.0f, control);
        const float3 q0 = make_float3(control[0].x, control[0].y, control[0].z), q1 = make_float3(control[1].x, control[1].y, control[1].z);
        centre = q0 * v + q1 * u;
        along = q1 - q0;
    } else {
        optixGetCubicBSplineVertexData(optixGetGASTraversableHandle(), primitive, optixGetSbtGASIndex(), 0.0f, control);
        const float3 q0 = make_float3(control[0].x, control[0].y, control[0].z), q1 = make_float3(control[1].x, control[1].y, control[1].z);
        const float3 q2 = make_float3(control[2].x, control[2].y, control[2].z), q3 = make_float3(control[3].x, control[3].y, control[3].z);
        centre = (q0 * (v * v * v) + q1 * (3.0f * u * u * u - 6.0f * u * u + 4.0f) + q2 * (-3.0f * u * u * u + 3.0f * u * u + 3.0f * u + 1.0f)
                  + q3 * (u * u * u)) * (1.0f / 6.0f);
        along = (q0 * (-v * v) + q1 * (3.0f * u * u - 4.0f * u) + q2 * (-3.0f * u * u + 2.0f * u + 1.0f) + q3 * (u * u)) * 0.5f;
        if (dot(along, along) <= 1e-24f) along = q2 - q1;
    }
    if (dot(along, along) <= 1e-24f) along = make_float3(0.0f, 1.0f, 0.0f);
    along = normalize(along);

    const float3 world = optixGetWorldRayOrigin() + optixGetWorldRayDirection() * optixGetRayTmax();
    // Out from the strand's middle: at right angles to it, except on the rounded end and joints of straight
    // pieces, which are parts of spheres. On a flat end cap that leaves nothing, and the cap faces the ray.
    float3 out = optixTransformPointFromWorldToObjectSpace(world) - centre;
    const bool side = !(mesh.curves & 2) || (u > 0.0f && u < 1.0f);
    if (side) out = out - along * dot(out, along);
    if (dot(out, out) <= 1e-24f) {
        const float3 arriving = optixTransformVectorFromWorldToObjectSpace(optixGetWorldRayDirection());
        out = dot(arriving, along) > 0.0f ? -along : along;
    }
    hit->p = world;
    hit->ng = hit->ns = normalize(optixTransformNormalFromObjectToWorldSpace(out));
    hit->coatNormal = vec(0.0f);
    // The strand as the ray sees it: the way across it that faces the ray, and how squarely the ray met it.
    const float3 tangent = normalize(optixTransformVectorFromObjectToWorldSpace(along)), back = -optixGetWorldRayDirection();
    const float3 facing = back - tangent * dot(back, tangent);
    const bool edgeOn = dot(facing, facing) <= 1e-12f;
    hit->curveCos = edgeOn ? 1.0f : fabsf(dot(hit->ns, normalize(facing)));
    // MoonRay's default strand is a flat ribbon turned to face each ray, so it is lit as one.
    if ((mesh.curves & 4) && side && !edgeOn) hit->ng = hit->ns = normalize(facing);
    // Its middle line and radius there, where a ribbon strand's shadow rays start (shadowFrom).
    hit->strandRadius = (mesh.curves & 4) && side ? sqrtf(dot(optixTransformVectorFromObjectToWorldSpace(out), optixTransformVectorFromObjectToWorldSpace(out))) : 0.0f;
    hit->strandCentre = optixTransformPointFromObjectToWorldSpace(centre);
    hit->curveAlong = 0.0f;
    hit->curveChance = 0.0f;
    if (mesh.normals) {
        const unsigned first = reinterpret_cast<const unsigned*>(mesh.indices)[primitive] + ((mesh.curves & 2) ? 0 : 1);
        const float3* strand = reinterpret_cast<const float3*>(mesh.normals);
        hit->curveAlong = strand[first].x + (strand[first + 1].x - strand[first].x) * u;
        hit->curveChance = strand[first].y;
    }
    hit->t = optixGetRayTmax();
    hit->instance = optixGetInstanceId();
    hit->light = -1;
    hit->valid = 1;
    hit->curve = 1;
    hit->openSurface = 0;
    hit->curveTangent = tangent;

    const DeviceMaterial& material = reinterpret_cast<const DeviceMaterial*>(params.materials)[instance.material];
    float3 channel[CHANNEL_COUNT];
    float anisotropy;
    resolveMaterial(hit, material, mesh, primitive, make_float2(0.0f, 0.0f), channel, anisotropy);
}

// What a displaced mesh's layers give at each of its vertices (Renderer::displacementValues): each displacement channel,
// looked up on one triangle that has the vertex, by the layers of that triangle's material, as they are for shading.
extern "C" __global__ void __raygen__displace() {
    const unsigned i = optixGetLaunchIndex().x;
    const DeviceDisplacePoint point = reinterpret_cast<const DeviceDisplacePoint*>(params.displacePoints)[i];
    const DeviceMesh& mesh = reinterpret_cast<const DeviceMesh*>(params.meshes)[params.displaceMesh];
    const unsigned materialIndex = mesh.materialIds ? reinterpret_cast<const unsigned*>(mesh.materialIds)[point.primitive] : params.displaceMaterial;
    const DeviceMaterial& material = reinterpret_cast<const DeviceMaterial*>(params.materials)[materialIndex];
    float* found = reinterpret_cast<float*>(params.displaceHeights) + size_t(i) * DISPLACE_SLOTS * 3;
    float3 channel[CHANNEL_COUNT];
    for (unsigned slot = 0; slot < DISPLACE_SLOTS; ++slot) channel[CHANNEL_DISPLACE + slot] = vec(0.0f);
    if (material.layerCount) {
        // The vertex where the mesh has it, which is where a procedural layer is looked up: its own space, as the
        // mesh holds no place in the world here.
        const uint3 triangle = reinterpret_cast<const uint3*>(mesh.indices)[point.primitive];
        const float3* positions = reinterpret_cast<const float3*>(mesh.positions);
        const float3 at = positions[triangle.x] * (1.0f - point.b1 - point.b2) + positions[triangle.y] * point.b1 + positions[triangle.z] * point.b2;
        // Images read as finely as the vertices are apart: detail finer than that would only be sampled at random by
        // them, a jagged surface of spikes. The shading normal takes it instead (CHANNEL_SLOPE).
        evalLayers(material, mesh, point.primitive, make_float2(point.b1, point.b2), channel, make_float2(0.0f, 0.0f), at,
                   vertexSpacing(mesh, point.primitive));
    }
    for (unsigned slot = 0; slot < DISPLACE_SLOTS; ++slot) {
        found[slot * 3] = channel[CHANNEL_DISPLACE + slot].x;
        found[slot * 3 + 1] = channel[CHANNEL_DISPLACE + slot].y;
        found[slot * 3 + 2] = channel[CHANNEL_DISPLACE + slot].z;
    }
}

// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 Raphael Tobar. MoonLightIPR is not affiliated with DreamWorks Animation; see moonlightipr/NOTICE.md.
// Host side of MoonLightIPR: CUDA buffers, OptiX acceleration structures, pipeline and denoiser.
#include "moonlightipr/moonlightipr.h"
#include "device/shared.h"
#include "transform_blend.h"
#include "glitter_host.h"
#include "../../xpu2/interactive/strand_roots.h"
#include "card_picture.h"
#include "layer_use.h"
#include "ready_kernels.h"
#include "step_log.h"

#include <cuda_runtime.h>
#include <optix.h>
#include <optix_function_table_definition.h>
#include <optix_stack_size.h>
#include <optix_stubs.h>

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <condition_variable>
#include <cstring>
#include <deque>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <iterator>
#include <map>
#include <unordered_map>
#include <memory>
#include <stdexcept>
#include <string>
#include <utility>
#include <mutex>
#include <thread>
#include <vector>

// Rainbows in rain: a rain fog's drops' optics (rainbow/mie_tables.cpp), mixed for its rain.
#include "../../rainbow/rain_overlay.h"
#include "../../booleans/sdf_booleans.h"
#include "../../rounding/round_core.h"
#include "../../rounding/round_blend.h"

namespace moonlightipr {

namespace {
std::function<void(bool)> compileNotice;
void tellCompiling(bool compiling) {
    if (compileNotice) compileNotice(compiling);
}
}

void setCompileNotice(std::function<void(bool)> notice) { compileNotice = std::move(notice); }

namespace {
std::function<void(uint32_t)> compileBeside;

// The graphics driver, as what was compiled for it is known by: the file OptiX itself is in.
std::string driverMark() {
    char path[MAX_PATH] = "";
    const HMODULE optix = GetModuleHandleA("nvoptix.dll");
    if (!optix || !GetModuleFileNameA(optix, path, MAX_PATH)) return "unknown";
    std::error_code ignored;
    const auto size = std::filesystem::file_size(path, ignored);
    const auto written = std::filesystem::last_write_time(path, ignored).time_since_epoch().count();
    return std::string(path) + "|" + std::to_string(size) + "|" + std::to_string(written);
}
}

void setCompileBeside(std::function<void(uint32_t)> compile) { compileBeside = std::move(compile); }

namespace {

void check(cudaError_t result, const char* call) {
    if (result != cudaSuccess) throw std::runtime_error(std::string(call) + ": " + cudaGetErrorString(result));
}
void check(OptixResult result, const char* call) {
    if (result != OPTIX_SUCCESS) throw std::runtime_error(std::string(call) + ": " + optixGetErrorName(result));
}
#define ML_CHECK(call) check(call, #call)

// A mesh's sets for the scene-wide coordinate slots: none until the scene says.
std::array<int32_t, UV_SLOTS> noUvSlots() {
    std::array<int32_t, UV_SLOTS> slots;
    slots.fill(-1);
    return slots;
}

// Device allocation that only grows, so repeated edits reuse it.
struct Buffer {
    CUdeviceptr ptr = 0;
    size_t bytes = 0;

    Buffer() = default;
    Buffer(const Buffer&) = delete;
    Buffer& operator=(const Buffer&) = delete;
    ~Buffer() { release(); }

    void release() {
        if (ptr) cudaFree(reinterpret_cast<void*>(ptr));
        ptr = 0;
        bytes = 0;
    }
    void reserve(size_t size) {
        if (size <= bytes) return;
        release();
        void* memory = nullptr;
        ML_CHECK(cudaMalloc(&memory, size));
        ptr = reinterpret_cast<CUdeviceptr>(memory);
        bytes = size;
    }
    void upload(const void* data, size_t size) {
        reserve(size);
        if (size) ML_CHECK(cudaMemcpy(reinterpret_cast<void*>(ptr), data, size, cudaMemcpyHostToDevice));
    }
    template <class T> void upload(const std::vector<T>& values) { upload(values.data(), values.size() * sizeof(T)); }
    void swap(Buffer& other) {
        std::swap(ptr, other.ptr);
        std::swap(bytes, other.bytes);
    }
};

// How a bent mesh's surface comes of its cage, on the card (Renderer::poseMesh): each round's rows, the cage's points, and those between two rounds.
struct PoseTables {
    struct Round { Buffer first, of, shareAt, share; };
    std::shared_ptr<const SurfaceRecipe> recipe;
    std::vector<std::unique_ptr<Round>> rounds;
    Buffer points[2];
    std::shared_ptr<const std::vector<float>> lift;     // (of a displaced mesh)
    Buffer lifts;
};

// Where strands grow on a mesh that bends, on the card (Renderer::poseCurves).
struct StrandTables {
    std::shared_ptr<const strand_roots::Roots> roots;
    Buffer strand, corners, where, local;
};

struct Mesh {
    Buffer positions, normals, indices, materialIds, uvs, accel, widths;
    std::unique_ptr<StrandTables> grows;    // (of strands that do)
    std::unique_ptr<PoseTables> pose;       // (none until it is given another pose)
    uint32_t swayed = 0;                    // how many poses its structure has had, where it is one to be refitted (0: it is not)
    // A mesh that changes shape: each vertex's move from the shutter's opening to its closing (DeviceMesh::motion).
    Buffer motion;
    // Its rest positions (MeshDesc::restPositions), for glitter in reference space; empty where it is its own rest.
    Buffer rest;
    bool curves = false;    // round curve segments: positions, widths and each segment's first point
    bool linear = false;    // those segments are straight, not cubic B-splines
    bool ribbon = false;    // and they are lit as flat ribbons facing the ray
    bool openSurface = false;  // an edge one triangle alone borders (openSurfaceOf; DeviceMesh::openSurface)
    OptixTraversableHandle handle = 0;
    uint32_t triangleCount = 0;
    uint32_t uvSetCount = 0;
    // For a mesh that changes shape during the shutter: its vertices at both ends, kept here to
    // be blended for each sample, and what refitting its acceleration structure needs.
    std::vector<float> open, close;
    // The middle of its points' bounds, in its own space: what a moving instance of it turns about (blendTransform).
    float centre[3] = {0.0f, 0.0f, 0.0f};
    void centreOn(const float* points, size_t count) {
        if (!points || !count) return;
        float low[3] = {points[0], points[1], points[2]}, high[3] = {points[0], points[1], points[2]};
        for (size_t i = 1; i < count; ++i)
            for (int k = 0; k < 3; ++k) {
                const float v = points[i * 3 + k];
                if (!std::isfinite(v)) continue;
                low[k] = std::min(low[k], v), high[k] = std::max(high[k], v);
            }
        for (int k = 0; k < 3; ++k) centre[k] = 0.5f * (low[k] + high[k]);
    }
    size_t vertexCount = 0, updateBytes = 0, accelBytes = 0;
    std::array<int32_t, UV_SLOTS> uvSlots = noUvSlots();
    bool ownsMaterials = false;
    uint32_t maxMaterial = 0;
    std::vector<uint32_t> worn;     // and the materials its triangles have, each once
    // A small mesh's points and triangles kept on the host too (up to HOST_MESH_TRIANGLES): a fog's box, for finding the
    // fog the camera stands in (Impl::updateCameraMedium).
    std::vector<float> hostPositions;
    std::vector<uint32_t> hostIndices;
};
const size_t HOST_MESH_TRIANGLES = 100000;

// In a kernel's number beside its features: it traces a vintage lens (kernel.cu's ML_LENS; Impl::lensKernel). The kernels
// themselves do not know of it.
const unsigned LENS_KERNEL = FEATURE_ALL + 1;

// OptiX's test of a ray against a curve is made for one set of build flags, so every set of curves is built with
// these, whether or not it changes shape during the shutter.
const unsigned CURVE_BUILD_FLAGS = OPTIX_BUILD_FLAG_ALLOW_UPDATE | OPTIX_BUILD_FLAG_ALLOW_COMPACTION | OPTIX_BUILD_FLAG_PREFER_FAST_TRACE;

struct SbtRecord {
    alignas(OPTIX_SBT_RECORD_ALIGNMENT) char header[OPTIX_SBT_RECORD_HEADER_SIZE];
};

void logCallback(unsigned level, const char* tag, const char* message, void*) {
    if (level <= 2) std::cerr << "[MoonLightIPR OptiX] " << tag << ": " << message << std::endl;
}

void subtract(const float* a, const float* b, float* out) { for (int i = 0; i < 3; ++i) out[i] = a[i] - b[i]; }
void cross(const float* a, const float* b, float* out) {
    out[0] = a[1] * b[2] - a[2] * b[1];
    out[1] = a[2] * b[0] - a[0] * b[2];
    out[2] = a[0] * b[1] - a[1] * b[0];
}
void scaleTo(float* v, float length) {
    const float current = std::sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);
    if (!(current > 0.0f)) throw std::runtime_error("MoonLightIPR was given a zero-length camera or light direction");
    for (int i = 0; i < 3; ++i) v[i] *= length / current;
}
// A light's picture transform as the device reads it; a transform that is not finite reads the picture once, as before.
DevicePicture devicePicture(const PictureTransform& in) {
    DevicePicture out{};
    std::copy(in.m, in.m + 6, out.m);
    out.repsU = in.repsU;
    out.repsV = in.repsV;
    std::copy(in.border, in.border + 3, out.border);
    out.flags = in.flags & (PICTURE_TRANSFORMED | PICTURE_MIRROR_U | PICTURE_MIRROR_V);
    bool finite = std::isfinite(out.repsU) && std::isfinite(out.repsV);
    for (float v : out.m) finite = finite && std::isfinite(v);
    if (!finite) out.flags &= ~PICTURE_TRANSFORMED;
    return out;
}

struct Texture {
    cudaArray_t array = nullptr;
    // A picture with its smaller copies (PreparedTexture's levels), in place of array.
    cudaMipmappedArray_t mipmapped = nullptr;
    cudaTextureObject_t object = 0;
    // Out of core (TextureDesc::hostResident): the texels in pinned memory of the computer's, which object reads.
    void* host = nullptr;
    size_t hostBytes = 0;
    // How bright the picture is, on a grid of at most 64 by 64, top row first: what a light that wears it is sampled by.
    std::vector<float> brightness;
    uint32_t gridWidth = 0, gridHeight = 0;
    ~Texture() {
        if (object) cudaDestroyTextureObject(object);
        if (array) cudaFreeArray(array);
        if (mipmapped) cudaFreeMipmappedArray(mipmapped);
        if (host) cudaFreeHost(host);
    }
};

// The albedo of a specular lobe with a Fresnel term of one, by sampling its facets: for each
// roughness and view cosine, and then its cosine-weighted average per roughness.
std::vector<float> albedoTable(bool beckmann) {
    const float pi = 3.14159265358979323846f;
    const int steps = int(ALBEDO_STEPS), strata = 48;
    std::vector<float> table(ALBEDO_TABLE);
    for (int ri = 0; ri < steps; ++ri) {
        const float roughness = float(ri) / (steps - 1), alpha = std::max(roughness * roughness, 0.002f), a2 = alpha * alpha;
        const auto shadowing = [&](float nv) {
            if (nv <= 0.0f) return 0.0f;
            if (!beckmann) return 2.0f * nv / (nv + std::sqrt(a2 + (1.0f - a2) * nv * nv));
            const float a = nv / (alpha * std::sqrt(std::max(1e-12f, 1.0f - nv * nv)));
            return a < 1.6f ? (3.535f * a + 2.181f * a * a) / (1.0f + 2.276f * a + 2.577f * a * a) : 1.0f;
        };
        for (int ci = 0; ci < steps; ++ci) {
            const float cosine = std::max(float(ci) / (steps - 1), 0.02f), sine = std::sqrt(1.0f - cosine * cosine);
            double sum = 0.0;
            for (int i = 0; i < strata; ++i)
                for (int j = 0; j < strata; ++j) {
                    // A facet drawn from the distribution; the reflected light is weighted by what
                    // the density of that draw leaves of the lobe.
                    const float u = (i + 0.5f) / strata, phi = 2.0f * pi * (j + 0.5f) / strata;
                    const float tan2 = beckmann ? -a2 * std::log(1.0f - u) : a2 * u / (1.0f - u);
                    const float hz = 1.0f / std::sqrt(1.0f + tan2), hs = hz * std::sqrt(tan2);
                    const float hx = hs * std::cos(phi), hy = hs * std::sin(phi);
                    const float along = sine * hx + cosine * hz;
                    if (along <= 0.0f) continue;
                    const float wiz = 2.0f * along * hz - cosine;
                    if (wiz <= 0.0f) continue;
                    (void)hy;
                    sum += shadowing(cosine) * shadowing(wiz) * along / (cosine * hz);
                }
            table[ri * steps + ci] = std::min(1.0f, float(sum / (strata * strata)));
        }
        // Average over the hemisphere: 2 * integral of E(mu) mu dmu, by the trapezium rule.
        double average = 0.0;
        for (int ci = 0; ci + 1 < steps; ++ci) {
            const float m0 = float(ci) / (steps - 1), m1 = float(ci + 1) / (steps - 1);
            average += (table[ri * steps + ci] * m0 + table[ri * steps + ci + 1] * m1) * 0.5f * (m1 - m0);
        }
        table[steps * steps + ri] = std::min(1.0f, float(2.0 * average));
    }
    return table;
}

DeviceMaterial toDevice(const Material& m) {
    DeviceMaterial d{};
    std::copy(m.baseColor, m.baseColor + 3, d.color);
    std::copy(m.emission, m.emission + 3, d.emission);
    d.colorAmount = m.baseColorAmount;
    d.emissionAmount = m.emissionAmount;
    d.metallic = std::clamp(m.metallic, 0.0f, 1.0f);
    d.roughness = std::clamp(m.roughness, 0.0f, 1.0f);
    d.ior = std::max(m.ior, 1.0f);
    d.underRoughness = std::min(m.underRoughness, 1.0f);
    std::copy(m.transmissionColor, m.transmissionColor + 3, d.transmissionColor);
    d.transmission = std::clamp(m.transmission, 0.0f, 1.0f);
    d.transmissionRoughness = std::clamp(m.transmissionRoughness, 0.0f, 1.0f);
    d.transmissionIor = std::max(m.transmissionIor, 1.0f);
    d.coat = std::clamp(m.clearcoat, 0.0f, 1.0f);
    d.coatRoughness = std::clamp(m.clearcoatRoughness, 0.0f, 1.0f);
    d.dissolve = std::clamp(m.dissolve, 0.0f, 1.0f);
    d.bumpStrength = m.bumpStrength;
    d.coatBump = std::clamp(m.clearcoatBump, 0.0f, 1.0f);
    d.anisotropy = std::clamp(m.anisotropy, -1.0f, 1.0f);
    std::copy(m.tangent, m.tangent + 2, d.tangent);
    d.tangentSlot = std::min<uint32_t>(m.tangentSlot, UV_SLOTS);
    d.subsurface = std::clamp(m.subsurface, 0.0f, 1.0f);
    std::copy(m.subsurfaceColor, m.subsurfaceColor + 3, d.subsurfaceColor);
    d.subsurfaceRadius = std::max(m.subsurfaceRadius, 0.0f);
    d.absorptionDistance = m.thin ? 0.0f : std::max(m.absorptionDistance, 0.0f);
    d.abbe = std::max(m.abbe, 0.0f);
    d.specular = std::clamp(m.specularWeight, 0.0f, 1.0f);
    for (int c = 0; c < 3; ++c) {
        d.back[c] = std::clamp(m.diffuseTransmission[c], 0.0f, 1.0f);
        d.frontKeep[c] = std::clamp(m.diffuseKept[c], 0.0f, 1.0f);
        d.fuzzColor[c] = std::max(m.fuzzColor[c], 0.0f);
    }
    d.fuzz = std::clamp(m.fuzz, 0.0f, 1.0f);
    d.fuzzRoughness = std::clamp(m.fuzzRoughness, 0.05f, 1.0f);
    // MoonRay's VelvetAttenuator: fibres that do not absorb let through as much as their colour does not reflect.
    d.fuzzDims = d.fuzz * (m.fuzzAbsorbs ? 1.0f : std::max(d.fuzzColor[0], std::max(d.fuzzColor[1], d.fuzzColor[2])));
    d.flags = (m.thin ? MATERIAL_THIN : 0) | (m.clearcoatDims ? MATERIAL_COAT_DIMS : 0) | (m.dissolve > 0.0f ? MATERIAL_HAS_PRESENCE : 0)
            | (m.beckmann ? MATERIAL_BECKMANN : 0) | ((unsigned(m.roughnessCurve) & 3u) << MATERIAL_ROUGH_SHIFT)
            | (m.noCaustics ? MATERIAL_NO_CAUSTICS : 0) | (m.randomWalk ? MATERIAL_RANDOM_WALK : 0)
            | (m.roughnessClamped ? MATERIAL_ROUGHNESS_CLAMPED : 0) | (m.clearcoatStraight ? MATERIAL_COAT_STRAIGHT : 0)
            | (m.conductor ? MATERIAL_CONDUCTOR : 0);
    // The kit's shadow catcher (MATERIAL_SHADOW_CATCHER); not on a fog or a hair.
    if (m.shadowCatcher >= 0.0f && !m.volume && !m.hair) {
        d.flags |= MATERIAL_SHADOW_CATCHER | (m.shadowMatte ? MATERIAL_CATCHER_MATTE : 0u);
        d.catcher = std::clamp(m.shadowCatcher, 0.0f, 1.0f);
    }
    // MoonRay's DwaTwoSidedMaterial (MATERIAL_TWO_SIDED); a fog and a hair have no back.
    if (m.backMaterial >= 0 && !m.volume && !m.hair) {
        d.flags |= MATERIAL_TWO_SIDED;
        d.backMaterial = unsigned(m.backMaterial);
    }
    std::copy(m.edgeColor, m.edgeColor + 3, d.edge);
    d.priority = m.priority;
    if (m.worldNormal && !m.volume && !m.hair) d.flags |= MATERIAL_WORLD_NORMAL;
    if (m.coatNormal && !m.volume && !m.hair) d.flags |= MATERIAL_COAT_NORMAL;
    if (m.singleSided && !m.volume && !m.hair) d.flags |= MATERIAL_SINGLE_SIDED;
    if (m.absent) d.flags |= MATERIAL_ABSENT;
    d.layerStart = m.layerStart;
    d.layerCount = m.layerCount;
    return d;
}

// MoonRay's HairUtil: a roughness as the variance of a lobe along the fibre and as the width of one around it,
// and what turns a hair colour into absorption.
DeviceHair toDeviceHair(const Material& m) {
    DeviceHair d{};
    for (int i = 0; i < 4; ++i) {
        const float r = std::clamp(m.hairRoughness[i], 0.01f, 0.999f);
        const float root = 0.726f * r + 0.812f * r * r + 3.7f * std::pow(r, 20.0f);
        d.variance[i] = root * root;
        const float shift = std::clamp(m.hairOffset[i], -10.0f, 10.0f) * 3.14159265358979323846f / 180.0f;
        d.sinShift[i] = std::sin(shift);
        d.cosShift[i] = std::cos(shift);
    }
    std::copy(m.hairTint, m.hairTint + 9, d.tint);
    const float a = std::clamp(m.hairAzimuthalRoughness, 0.01f, 0.999999f);
    d.azimuthal = std::max(0.626657069f * (0.265f * a + 1.194f * a * a + 5.372f * std::pow(a, 22.0f)), 0.05f);
    d.absorption = 5.969f - 0.215f * a + 2.532f * a * a - 10.73f * a * a * a + 5.574f * a * a * a * a + 0.245f * a * a * a * a * a;
    d.eta = std::max(m.ior, 1.0001f);
    d.saturation = m.hairSaturation;
    d.lobes = m.hairLobes & 15;
    d.lobes |= m.hairGlint ? HAIR_GLINT : 0;
    d.fresnel = std::min<uint32_t>(m.hairFresnel, 2);
    // MoonRay: a cuticle of half a layer to a layer and a half; a glint's width from its roughness.
    d.layers = 0.5f + std::clamp(m.hairCuticle, 0.0f, 1.0f);
    d.glintWidth = std::max(0.125f * m.hairGlintRoughness * m.hairGlintRoughness, 1e-3f);
    d.glintEccentricity = std::clamp(m.hairGlintEccentricity, 0.5f, 1.0f);
    d.glintSaturation = m.hairGlintSaturation;
    std::copy(m.hairTwists, m.hairTwists + 2, d.twists);
    for (int i = 0; i < 4; ++i) d.roughness[i] = std::clamp(m.hairRoughness[i], 0.01f, 0.999f);
    d.azimuthalRoughness = a;
    d.glintRoughness = m.hairGlintRoughness;
    return d;
}

}

struct Renderer::Impl {
    OptixDeviceContext context = nullptr;
    OptixModule module = nullptr, curveModule = nullptr, linearModule = nullptr;
    OptixProgramGroup groups[8] = {};       // the last two, the displacement pass's ray generation and the geometry AOVs'
    OptixPipeline pipeline = nullptr;
    OptixShaderBindingTable sbt = {};
    Buffer raygenRecord, missRecords, hitRecord, displaceRecord, aovsRecord;
    OptixShaderBindingTable displaceSbt = {};
    OptixShaderBindingTable aovsSbt = {};      // the geometry AOVs' program (__raygen__aovs)

    std::vector<std::unique_ptr<Mesh>> meshes;
    std::vector<std::unique_ptr<Texture>> textures;
    std::vector<std::unique_ptr<Texture>> grids;     // 3D, of densities
    std::vector<float> gridPeaks;
    std::vector<int32_t> volumeGrids;       // every grid the current materials use
    std::vector<int32_t> lightGrids;        // and those the lights' filters use
    std::vector<int32_t> layerTextures;     // every texture the current layers use
    std::vector<int32_t> lightTextures;     // and those the lights and their filters use
    std::vector<int32_t> distantTextures;
    std::vector<Instance> instances;
    // Each material's fog among the volumes (its DeviceMaterial's hair where MATERIAL_VOLUME), -1 for none.
    std::vector<int32_t> materialVolume;

    // The fog the camera stands in (the user, 2026-12-16: an ice cloud or fog around the camera showed nothing): a path
    // goes into a fog only by crossing its edge, and a camera inside one never does. Of the fogs' instances whose mesh
    // is kept on the host, the one around the camera by the parity of a ray's crossings; 1 + its volume, 0 for none.
    void updateCameraMedium() {
        params.cameraMedium = 0;
        const float* eye = camera.eye;
        const double d[3] = {0.5773502691896258, 0.5773502691896258 + 1.3e-4, 0.5773502691896258 - 2.1e-4};
        for (const Instance& in : instances) {
            if (in.material >= materialVolume.size() || materialVolume[in.material] < 0 || in.mesh >= meshes.size() || !meshes[in.mesh]) continue;
            const Mesh& m = *meshes[in.mesh];
            if (m.hostIndices.empty() || m.ownsMaterials) continue;
            const float* x = in.transform;
            auto world = [&](uint32_t v, double out[3]) {
                const float* p = &m.hostPositions[size_t(v) * 3];
                for (int r = 0; r < 3; ++r) out[r] = double(x[4 * r]) * p[0] + double(x[4 * r + 1]) * p[1] + double(x[4 * r + 2]) * p[2] + x[4 * r + 3];
            };
            unsigned crossings = 0;
            for (size_t t = 0; t + 2 < m.hostIndices.size(); t += 3) {
                double a[3], b[3], c[3];
                world(m.hostIndices[t], a), world(m.hostIndices[t + 1], b), world(m.hostIndices[t + 2], c);
                const double e1[3] = {b[0] - a[0], b[1] - a[1], b[2] - a[2]}, e2[3] = {c[0] - a[0], c[1] - a[1], c[2] - a[2]};
                const double p[3] = {d[1] * e2[2] - d[2] * e2[1], d[2] * e2[0] - d[0] * e2[2], d[0] * e2[1] - d[1] * e2[0]};
                const double det = e1[0] * p[0] + e1[1] * p[1] + e1[2] * p[2];
                if (std::fabs(det) < 1e-18) continue;
                const double s[3] = {eye[0] - a[0], eye[1] - a[1], eye[2] - a[2]};
                const double u = (s[0] * p[0] + s[1] * p[1] + s[2] * p[2]) / det;
                if (u < 0.0 || u > 1.0) continue;
                const double q[3] = {s[1] * e1[2] - s[2] * e1[1], s[2] * e1[0] - s[0] * e1[2], s[0] * e1[1] - s[1] * e1[0]};
                const double v = (d[0] * q[0] + d[1] * q[1] + d[2] * q[2]) / det;
                if (v < 0.0 || u + v > 1.0) continue;
                if ((e2[0] * q[0] + e2[1] * q[1] + e2[2] * q[2]) / det > 0.0) ++crossings;
            }
            if (crossings & 1u) params.cameraMedium = unsigned(materialVolume[in.material]) + 1u;
        }
    }
    size_t materialCount = 0, layerCount = 0, lightCount = 0;
    bool tableStale = false;    // a passing mesh is another than meshTable says (Renderer::passingMesh)
    // For solid: whether a material may let a ray by, and whether an instance is cut, or shows what a cut opened.
    std::vector<uint8_t> letsBy, cut;
    bool solidStale = false;
    // What the camera reads each image at (LaunchParams::textureDemand), a slot an image then one a UDIM set.
    Buffer textureDemand;
    Buffer meshTable, instanceTable, materialTable, layerTable, tileTable, hairTable, volumeTable, toonTable, iridescenceTable, albedoTables, instanceInput, instanceAccel, accelTemp;
    // The rain fogs' tables (Rainbows in rain): each one's arrays, and their views as the card reads them.
    std::vector<std::unique_ptr<Buffer>> rainbowArrays;
    Buffer rainbowTable;
    Buffer rainOverlayTable;  // the rain curtains drawn as overlays (rainbow::Overlay)
    Buffer cutterTable, cutterListTable, booleanRoleTable;  // render booleans (setBooleans), and their grids' values
    Buffer roundGridTable, roundInstanceTable, roundEdgeTable, roundCellTable, roundListTable, roundCornerTable;  // rounded edges
    Buffer roundBlendTable;                              // where rounding meshes meet (rnde::Blend)
    std::vector<std::unique_ptr<Buffer>> roundBlendFields;  // their fields' values
    std::string rounds;
    std::unordered_map<std::string, unsigned> roundNames;   // the grid of each instance that rounds, by its name
    std::vector<std::unique_ptr<Buffer>> booleanGrids;
    std::string booleans;
    // MoonRay's glitter: each material's tables (glitter::tables), kept by its seed and randomness while materials use them.
    std::vector<std::pair<std::pair<int32_t, float>, std::unique_ptr<Buffer>>> glitterTables;
    Buffer envReflected, envThrough, envReflectedMarginal, envReflectedConditional;
    Buffer envPixels, envBackground, envMarginal, envConditional, distantLights, lights, lightTriangles, lightFilters;
    Buffer lightDistributions, distantDistributions;
    Buffer beauty, albedo, normal, denoised, lighting, paramsBuffer;
    CardPicture pictures;       // what is done with a picture on its way to the screen, on the card
    Buffer leaving, squareNoise, drawnThrough;   // a picture as it leaves the card; each square's noise; the display's table
    Buffer cellLight, laidOver;                  // the light of a picture's cells, and what a hazy lens lays over it from that (SpreadLight)
    uint64_t drawnTable = 0;    // which table that is (Renderer::readDrawn)
    Buffer stirred;             // memory cleared to keep the card awake (Renderer::stir)
    cudaEvent_t stirDone = nullptr;
    bool geometryAovs = true;   // the geometry AOVs gathered with each sample (Renderer::setGeometryAovs)
    // Keep Metallic Flakes (Renderer::setKeepFlakes): asked for; the light of the glitter's flakes, summed over the samples
    // (DeviceGlitter::flakes); the materials' paint slots as uploaded, and which hold glitter, whose flakes pointer is set
    // as a render starts (flakeTarget).
    bool keepFlakes = false;
    bool lightPickScene = false;   // more than four lights: one picked a sample (setLights)
    bool dragShading = false;      // a followed drag's step (setDragShading)
    Buffer flakes, instancers, rests;
    DevicePtr instancersAt = 0, restsAt = 0;
    std::vector<DeviceIridescence> paintSlots;
    std::vector<size_t> glitterSlots;
    DevicePtr flakesAt = 0;
    Buffer aov;     // the geometry AOVs, AOV_SLOTS float[4] per pixel (setAovs), while they are gathered
    Buffer passes;  // and the light passes and the shadow matte beside them, PASS_SLOTS float[4] per pixel (LaunchParams::passes)
    Buffer instanceMotion;  // each instance's transform as the shutter opens and closes, for the motion vectors
    Buffer bokeh;           // the camera's bokeh image as a table to draw lens points by (LaunchParams::bokeh)
    std::vector<float> bokehMade;   // the image it was made from
    Buffer separation;      // a dome camera's interocular distance map (LaunchParams::separation), and what it was made from
    std::vector<float> separationMade;
    // Held at one moment of the shutter (setMotionHeld): no blur, the motion kept for the motion vectors.
    bool motionHeld = false;
    float heldMoment = 0.5f;
    // Stopping once clean (setConvergence): the even samples' mean, and which squares of the picture are done.
    Buffer half, done;
    Buffer lightSetTable;
    float cleanBelow = 0.0f;
    uint32_t nextCheck = 0;
    std::vector<uint8_t> tileDone, tilePassed;
    // Each square's noise as last measured (converge: the mean over its pixels of how far its even samples' mean lies
    // from all of them, as the screen shows it); below 0, not measured. The denoiser keeps the picture's own detail by it.
    std::vector<float> tileNoise;
    std::vector<uint32_t> tileSamples;     // the samples a tile had when it was judged clean (Keep Metallic Flakes' mean)
    bool clean = false;
    // A region that takes every sample (setFocus): where, and its squares (none: all of them are wanted). From the first one on the squares
    // have their samples each (squareTaken; empty: all have as many), and a launch passes those over that are clean, not wanted, or wait
    // for the others to have as many (passed, which the card is told as done): joinAt says when some of these join (0: none does).
    float focus[4] = {0, 0, 1, 1};
    bool focusing = false;
    std::vector<uint8_t> wanted, passed;
    std::vector<uint32_t> squareTaken;
    uint32_t joinAt = 0, fewestWaiting = ~0u;
    // The last sample sent to the graphics card: the next waits for it asleep, rather than in the copy of its
    // settings, which would spin a core of the processor at full power the while. Loading a scene still waits as it did:
    // its many small copies would each lose a moment waking up.
    cudaEvent_t launched = nullptr;

    // How large the picture is; params has what is drawn of it: half its width and height while it is quartered (Renderer::setQuarter).
    uint32_t shownWidth = 0, shownHeight = 0;
    bool quarter = false, enlargerRefused = false;
    bool passing = false;  // the picture passes, a drag's (Renderer::setPassing): the flakes' light is spread, not denoised by itself
    OptixDenoiser enlarger = nullptr;
    OptixDenoiserSizes enlargerSizes = {};
    Buffer enlargerState, enlargerScratch, enlargerColour;
    // A drag's pictures denoised by the help of the one before them (Renderer::setTemporal): that one (there: of this size, and another view of the same), what
    // the denoiser kept of it, the camera it was of and what stood elsewhere than in its scene; the same of the one made now, first; and how far each pixel has
    // come. follower: the denoiser for whole pictures, whose size it was made for.
    bool temporal = false;
    struct Before {
        bool there = false;
        float frame[12] = {};
        std::vector<Renderer::Placed> placed;
        Buffer picture[2], kept[2], flow, moved, back;
        void release() {
            there = false;
            placed.clear();
            for (Buffer* b : {&picture[0], &picture[1], &kept[0], &kept[1], &flow, &moved, &back}) b->release();
        }
    } before;
    std::vector<Renderer::Placed> placedNow;
    OptixDenoiser follower = nullptr;
    OptixDenoiserSizes followerSizes = {};
    Buffer followerState, followerScratch;
    OptixDenoiser denoiser = nullptr;
    OptixDenoiserSizes denoiserSizes = {};
    size_t denoiserScratchBytes = 0;
    Buffer denoiserState, denoiserScratch, denoiserIntensity;

    LaunchParams params = {};
    Camera camera, cameraClose;
    bool cameraMoves = false, instancesMove = false, meshesMove = false, lightsMove = false;
    // The light tables as the shutter opens and as it closes, from which each moment's are blended.
    std::vector<DeviceDistantLight> distantOpen, distantClose;
    std::vector<DeviceLight> lightsOpen, lightsClose;
    uint32_t samples = 0;
    bool validated = false;
    // The kernel loaded: the full one's file, and the features of the one in use (FEATURE_*). A scene whose materials
    // use fewer is rendered by a kernel made without the rest (specialize).
    std::string kernelPath;
    // Where OptiX keeps compiled kernels, and the list of those this machine's scenes have used (usedKernels).
    std::string cacheFolder;
    unsigned kernelFeatures = FEATURE_ALL;
    // The vintage lens the camera's rays are traced through (Renderer::setLens), and its copy on the graphics card.
    std::shared_ptr<const std::vector<uint32_t>> lens;
    Buffer lensBlock;
    // The features last asked of specialize, and whether for a lens: one given or taken away since asks for another kernel.
    unsigned wantedFeatures = 0;
    bool wantedLens = false;
    // The features of each kernel there is for a vintage lens, once looked for (lensKernel).
    std::vector<unsigned> lensKernels;
    bool lensKernelsRead = false;

    ~Impl() {
        if (launched) cudaEventDestroy(launched);
        if (stirDone) cudaEventDestroy(stirDone);
        if (denoiser) optixDenoiserDestroy(denoiser);
        if (enlarger) optixDenoiserDestroy(enlarger);
        if (follower) optixDenoiserDestroy(follower);
        destroyPipeline();
        if (context) optixDeviceContextDestroy(context);
    }

    void destroyPipeline() {
        if (pipeline) optixPipelineDestroy(pipeline);
        for (OptixProgramGroup& group : groups) { if (group) optixProgramGroupDestroy(group); group = nullptr; }
        if (curveModule) optixModuleDestroy(curveModule);
        if (linearModule) optixModuleDestroy(linearModule);
        if (module) optixModuleDestroy(module);
        pipeline = nullptr; curveModule = linearModule = module = nullptr;
    }

    // The kernel made for these features, where it is beside the full one (MoonLightIPRKernel_fNN.ptx); the full one
    // where it is not, or where MOONLIGHTIPR_FULL_KERNEL is set. Only the pipeline is made again: meshes, their
    // acceleration structures and every buffer stay as they are.
    std::string variantPath(unsigned features) const {
        const size_t dot = kernelPath.rfind(".ptx");
        char suffix[16];
        std::snprintf(suffix, sizeof(suffix), "_f%02u", features);
        return dot == std::string::npos ? kernelPath : kernelPath.substr(0, dot) + suffix + kernelPath.substr(dot);
    }

    // The kernel for a vintage lens that has these features and the fewest others. One is not made for every set, as they are
    // for other cameras: a few are, and one with them all (tools/compile_moonlightipr_variants.py). Where there is none, the
    // features as they were given, the camera's thin lens drawn.
    unsigned lensKernel(unsigned features) {
        if (!lensKernelsRead) {
            lensKernelsRead = true;
            for (unsigned made = 0; made <= FEATURE_ALL; ++made)
                if (std::ifstream(variantPath(made | LENS_KERNEL)).good()) lensKernels.push_back(made);
            if (lensKernels.empty())
                std::cerr << "MoonLightIPR draws a vintage lens as a thin one: its kernels are not beside " << kernelPath << std::endl;
        }
        const auto count = [](unsigned bits) {
            unsigned set = 0;
            for (; bits; bits &= bits - 1) ++set;
            return set;
        };
        unsigned best = features;
        for (unsigned made : lensKernels)
            if ((made & features) == features && (!(best & LENS_KERNEL) || count(made) < count(best & FEATURE_ALL))) best = made | LENS_KERNEL;
        return best;
    }

    // Those of them that are compiled (ready_kernels.h), and whether another may stand in for one that is not: not where one is compiled ahead
    // (prepareKernel), nor with MOONLIGHTIPR_EXACT_KERNEL=1.
    std::unique_ptr<ReadyKernels> readyKernels;
    bool standIns = true;
    ReadyKernels& readyOnes() {
        if (!readyKernels) readyKernels.reset(new ReadyKernels(cacheFolder.empty() ? std::string() : cacheFolder + "\\MoonLightIPRCompiled.txt", driverMark()));
        return *readyKernels;
    }
    std::string pathOf(unsigned features) const { return features == FEATURE_ALL ? kernelPath : variantPath(features); }

    void specialize(unsigned features) {
        wantedFeatures = features;
        wantedLens = lens != nullptr;
        if (std::getenv("MOONLIGHTIPR_FULL_KERNEL")) features |= FEATURE_ALL;
        // LENS_KERNEL is in a number of usedKernels alone (prepareKernel); a scene has its lens.
        if (lens || (features & LENS_KERNEL)) features = lensKernel(features & FEATURE_ALL);
        std::string path = kernelPath;
        if (features != FEATURE_ALL) {
            const std::string candidate = variantPath(features);
            if (std::ifstream(candidate).good()) path = candidate;
            else features = FEATURE_ALL;
        }
        if (pipeline && features == kernelFeatures) return;
        if (standIns && !std::getenv("MOONLIGHTIPR_EXACT_KERNEL")) {
            const auto file = [this](unsigned made) { return pathOf(made); };
            const unsigned stand = kernelToUse(features, pipeline ? (long long)kernelFeatures : -1, readyOnes().compiled(file), LENS_KERNEL);
            if (stand != features) {
                if (compileBeside) compileBeside(features);
                if (pipeline && stand == kernelFeatures) return;
                features = stand;
                path = pathOf(stand);
            }
        }
        ML_CHECK(cudaDeviceSynchronize());  // a queued launch may still run the pipeline
        destroyPipeline();
        createPipeline(path);
        kernelFeatures = features;
        remember(features);
    }

    std::string usedList() const {
        return cacheFolder.empty() ? std::string() : cacheFolder + "\\MoonLightIPRKernels.txt";
    }

    std::vector<uint32_t> used() const {
        std::vector<uint32_t> found{0};
        std::ifstream list(usedList());
        for (unsigned features; list >> features;)
            if (features <= (FEATURE_ALL | LENS_KERNEL) && std::find(found.begin(), found.end(), features) == found.end()) found.push_back(features);
        return found;
    }

    // A kernel compiled is written down, once, for the warm-up after the next install (usedKernels).
    void remember(unsigned features) {
        readyOnes().add(features, [this](unsigned made) { return pathOf(made); });
        if (usedList().empty()) return;
        const std::vector<uint32_t> known = used();
        if (std::find(known.begin(), known.end(), features) != known.end()) return;
        std::ofstream(usedList(), std::ios::app) << features << "\n";
    }

    // The kernel a launch runs: the plain one where no scene has chosen one yet.
    void ready() {
        if (!pipeline) specialize(0);
        else if (wantedLens != (lens != nullptr)) specialize(wantedFeatures);
    }

    // Runs OptiX's compile tasks on a pool of threads until none is left: each task may give more to run.
    static OptixResult runCompileTasks(OptixTask first) {
        std::deque<OptixTask> pending{first};
        std::mutex lock;
        std::condition_variable changed;
        unsigned running = 0;
        OptixResult failed = OPTIX_SUCCESS;
        // MOONLIGHTIPR_COMPILE_THREADS: fewer, for a compile in the background while the machine is in use (--warm).
        unsigned count = std::max(1u, std::thread::hardware_concurrency());
        if (const char* threads = std::getenv("MOONLIGHTIPR_COMPILE_THREADS"); threads && std::atoi(threads) > 0)
            count = unsigned(std::atoi(threads));
        std::vector<std::thread> workers;
        for (unsigned w = 0; w < count; ++w) {
            workers.emplace_back([&]() {
                for (;;) {
                    OptixTask task;
                    {
                        std::unique_lock<std::mutex> held(lock);
                        changed.wait(held, [&]() { return !pending.empty() || running == 0 || failed != OPTIX_SUCCESS; });
                        if (pending.empty() || failed != OPTIX_SUCCESS) return;
                        task = pending.front();
                        pending.pop_front();
                        ++running;
                    }
                    OptixTask more[16];
                    unsigned made = 0;
                    const OptixResult result = optixTaskExecute(task, more, 16, &made);
                    {
                        std::lock_guard<std::mutex> held(lock);
                        if (result != OPTIX_SUCCESS) failed = result;
                        for (unsigned i = 0; i < made; ++i) pending.push_back(more[i]);
                        --running;
                    }
                    changed.notify_all();
                }
            });
        }
        for (std::thread& worker : workers) worker.join();
        return failed;
    }

    void createPipeline(const std::string& ptxPath) {
        std::ifstream file(ptxPath, std::ios::binary);
        const std::string ptx((std::istreambuf_iterator<char>(file)), std::istreambuf_iterator<char>());
        if (ptx.empty()) throw std::runtime_error("Cannot read MoonLightIPR device program: " + ptxPath);

        OptixModuleCompileOptions moduleOptions = {};
        moduleOptions.maxRegisterCount = OPTIX_COMPILE_DEFAULT_MAX_REGISTER_COUNT;
        OptixPipelineCompileOptions pipelineOptions = {};
        pipelineOptions.traversableGraphFlags = OPTIX_TRAVERSABLE_GRAPH_FLAG_ALLOW_SINGLE_LEVEL_INSTANCING;
        // Two words carry a radiance ray's hit record; a ray looking for a light uses all eight to add up the fog it crosses.
        pipelineOptions.numPayloadValues = 11;
        pipelineOptions.numAttributeValues = 2;
        pipelineOptions.exceptionFlags = OPTIX_EXCEPTION_FLAG_NONE;
        pipelineOptions.pipelineLaunchParamsVariableName = "params";
        pipelineOptions.usesPrimitiveTypeFlags = OPTIX_PRIMITIVE_TYPE_FLAGS_TRIANGLE | OPTIX_PRIMITIVE_TYPE_FLAGS_ROUND_CUBIC_BSPLINE
                                             | OPTIX_PRIMITIVE_TYPE_FLAGS_ROUND_LINEAR;

        char log[4096];
        size_t logSize = sizeof(log);
        // Compiled in parallel, on every processor thread: OptiX splits the work into tasks, each of which may give more.
        // On one thread a kernel took a minute or more the first time (a cache keeps it after that).
        OptixTask first = nullptr;
        OptixResult compiled = optixModuleCreateFromPTXWithTasks(context, &moduleOptions, &pipelineOptions,
            ptx.data(), ptx.size(), log, &logSize, &module, &first);
        // A kernel OptiX's cache holds is ready in well under a second; one compiled now takes a minute or more, which is
        // said (setCompileNotice) once it has gone on for a second and a half, until it is done. OptiX gives tasks to run
        // either way, so the time is what tells them apart.
        std::mutex noticeLock;
        std::condition_variable noticeDone;
        bool finished = false, told = false;
        std::thread watcher([&]() {
            std::unique_lock<std::mutex> held(noticeLock);
            if (noticeDone.wait_for(held, std::chrono::milliseconds(1500), [&]() { return finished; })) return;
            told = true;
            tellCompiling(true);
        });
        if (compiled == OPTIX_SUCCESS) compiled = runCompileTasks(first);
        {
            std::lock_guard<std::mutex> held(noticeLock);
            finished = true;
        }
        noticeDone.notify_all();
        watcher.join();
        if (told) tellCompiling(false);
        if (compiled == OPTIX_SUCCESS) {
            OptixModuleCompileState state = OPTIX_MODULE_COMPILE_STATE_FAILED;
            optixModuleGetCompilationState(module, &state);
            if (state != OPTIX_MODULE_COMPILE_STATE_COMPLETED) compiled = OPTIX_ERROR_INVALID_PTX;
        }
        if (compiled != OPTIX_SUCCESS) throw std::runtime_error(std::string("MoonLightIPR device program rejected: ") + log);

        // OptiX's own test of a ray against a curve; its options must be those the curves are built with.
        OptixBuiltinISOptions curveOptions = {};
        curveOptions.builtinISModuleType = OPTIX_PRIMITIVE_TYPE_ROUND_CUBIC_BSPLINE;
        curveOptions.buildFlags = CURVE_BUILD_FLAGS;
        curveOptions.curveEndcapFlags = OPTIX_CURVE_ENDCAP_ON;
        ML_CHECK(optixBuiltinISModuleGet(context, &moduleOptions, &pipelineOptions, &curveOptions, &curveModule));
        curveOptions.builtinISModuleType = OPTIX_PRIMITIVE_TYPE_ROUND_LINEAR;
        curveOptions.curveEndcapFlags = OPTIX_CURVE_ENDCAP_DEFAULT;
        ML_CHECK(optixBuiltinISModuleGet(context, &moduleOptions, &pipelineOptions, &curveOptions, &linearModule));

        OptixProgramGroupDesc descriptions[8] = {};
        descriptions[0].kind = OPTIX_PROGRAM_GROUP_KIND_RAYGEN;
        descriptions[0].raygen.module = module;
        descriptions[0].raygen.entryFunctionName = "__raygen__moonlightipr";
        descriptions[1].kind = OPTIX_PROGRAM_GROUP_KIND_MISS;
        descriptions[1].miss.module = module;
        descriptions[1].miss.entryFunctionName = "__miss__radiance";
        descriptions[2].kind = OPTIX_PROGRAM_GROUP_KIND_MISS;
        descriptions[2].miss.module = module;
        descriptions[2].miss.entryFunctionName = "__miss__shadow";
        descriptions[3].kind = OPTIX_PROGRAM_GROUP_KIND_HITGROUP;
        descriptions[3].hitgroup.moduleCH = module;
        descriptions[3].hitgroup.entryFunctionNameCH = "__closesthit__radiance";
        descriptions[3].hitgroup.moduleAH = module;
        descriptions[3].hitgroup.entryFunctionNameAH = "__anyhit__presence";
        descriptions[4].kind = OPTIX_PROGRAM_GROUP_KIND_HITGROUP;
        descriptions[4].hitgroup.moduleCH = module;
        descriptions[4].hitgroup.entryFunctionNameCH = "__closesthit__curve";
        descriptions[4].hitgroup.moduleAH = module;
        descriptions[4].hitgroup.entryFunctionNameAH = "__anyhit__curve";
        descriptions[4].hitgroup.moduleIS = curveModule;
        descriptions[5] = descriptions[4];
        descriptions[5].hitgroup.moduleIS = linearModule;
        descriptions[6].kind = OPTIX_PROGRAM_GROUP_KIND_RAYGEN;
        descriptions[6].raygen.module = module;
        descriptions[6].raygen.entryFunctionName = "__raygen__displace";
        descriptions[7].kind = OPTIX_PROGRAM_GROUP_KIND_RAYGEN;
        descriptions[7].raygen.module = module;
        descriptions[7].raygen.entryFunctionName = "__raygen__aovs";
        OptixProgramGroupOptions groupOptions = {};
        logSize = sizeof(log);
        ML_CHECK(optixProgramGroupCreate(context, descriptions, 8, &groupOptions, log, &logSize, groups));

        // Shading runs in the ray generation program, so traces never nest.
        OptixPipelineLinkOptions linkOptions = {};
        linkOptions.maxTraceDepth = 1;
        logSize = sizeof(log);
        ML_CHECK(optixPipelineCreate(context, &pipelineOptions, &linkOptions, groups, 8, log, &logSize, &pipeline));
        OptixStackSizes stackSizes = {};
        for (OptixProgramGroup group : groups) ML_CHECK(optixUtilAccumulateStackSizes(group, &stackSizes));
        unsigned fromTraversal = 0, fromState = 0, continuation = 0;
        ML_CHECK(optixUtilComputeStackSizes(&stackSizes, 1, 0, 0, &fromTraversal, &fromState, &continuation));
        ML_CHECK(optixPipelineSetStackSize(pipeline, fromTraversal, fromState, continuation, 2));

        // Geometry is found through the instance id, so one hit record serves every mesh and one each kind of curve.
        SbtRecord raygen, miss[2], hit[3];
        ML_CHECK(optixSbtRecordPackHeader(groups[0], &raygen));
        ML_CHECK(optixSbtRecordPackHeader(groups[1], &miss[0]));
        ML_CHECK(optixSbtRecordPackHeader(groups[2], &miss[1]));
        ML_CHECK(optixSbtRecordPackHeader(groups[3], &hit[0]));
        ML_CHECK(optixSbtRecordPackHeader(groups[4], &hit[1]));
        ML_CHECK(optixSbtRecordPackHeader(groups[5], &hit[2]));
        raygenRecord.upload(&raygen, sizeof(raygen));
        missRecords.upload(miss, sizeof(miss));
        hitRecord.upload(hit, sizeof(hit));
        sbt.raygenRecord = raygenRecord.ptr;
        sbt.missRecordBase = missRecords.ptr;
        sbt.missRecordStrideInBytes = sizeof(SbtRecord);
        sbt.missRecordCount = 2;
        sbt.hitgroupRecordBase = hitRecord.ptr;
        sbt.hitgroupRecordStrideInBytes = sizeof(SbtRecord);
        sbt.hitgroupRecordCount = 3;
        // The displacement pass runs with its own ray generation and the same records otherwise.
        SbtRecord displace;
        ML_CHECK(optixSbtRecordPackHeader(groups[6], &displace));
        displaceRecord.upload(&displace, sizeof(displace));
        displaceSbt = sbt;
        displaceSbt.raygenRecord = displaceRecord.ptr;
        // And the geometry AOVs' program likewise.
        SbtRecord aovsHeader;
        ML_CHECK(optixSbtRecordPackHeader(groups[7], &aovsHeader));
        aovsRecord.upload(&aovsHeader, sizeof(aovsHeader));
        aovsSbt = sbt;
        aovsSbt.raygenRecord = aovsRecord.ptr;
    }

    // Where a mesh goes among them.
    uint32_t keep(std::unique_ptr<Mesh> mesh) {
        auto slot = std::find(meshes.begin(), meshes.end(), nullptr);
        if (slot == meshes.end()) slot = meshes.emplace(slot);
        *slot = std::move(mesh);
        return uint32_t(slot - meshes.begin());
    }

    // refit moves an existing structure to the vertices now in the mesh's buffer. passing: it is there for one step of a drag.
    // swayed: of a mesh that something bends in a drag: built so that it can be refitted, which the steps after this one are (refit).
    void buildMesh(Mesh& mesh, size_t vertexCount, size_t triangleCount, bool refit = false, bool passing = false, bool swayed = false) {
        // Rays switch the any-hit test off themselves unless the scene has a partly absent material or a fog, whose
        // edges must each be counted once.
        const unsigned flags = OPTIX_GEOMETRY_FLAG_REQUIRE_SINGLE_ANYHIT_CALL;
        OptixBuildInput input = {};
        input.type = OPTIX_BUILD_INPUT_TYPE_TRIANGLES;
        input.triangleArray.vertexBuffers = &mesh.positions.ptr;
        input.triangleArray.numVertices = unsigned(vertexCount);
        input.triangleArray.vertexFormat = OPTIX_VERTEX_FORMAT_FLOAT3;
        input.triangleArray.vertexStrideInBytes = 3 * sizeof(float);
        input.triangleArray.indexBuffer = mesh.indices.ptr;
        input.triangleArray.numIndexTriplets = unsigned(triangleCount);
        input.triangleArray.indexFormat = OPTIX_INDICES_FORMAT_UNSIGNED_INT3;
        input.triangleArray.indexStrideInBytes = 3 * sizeof(uint32_t);
        input.triangleArray.flags = &flags;
        input.triangleArray.numSbtRecords = 1;
        if (mesh.curves) {
            input = OptixBuildInput{};
            input.type = OPTIX_BUILD_INPUT_TYPE_CURVES;
            input.curveArray.curveType = mesh.linear ? OPTIX_PRIMITIVE_TYPE_ROUND_LINEAR : OPTIX_PRIMITIVE_TYPE_ROUND_CUBIC_BSPLINE;
            input.curveArray.numPrimitives = unsigned(triangleCount);
            input.curveArray.vertexBuffers = &mesh.positions.ptr;
            input.curveArray.numVertices = unsigned(vertexCount);
            input.curveArray.vertexStrideInBytes = 3 * sizeof(float);
            input.curveArray.widthBuffers = &mesh.widths.ptr;
            input.curveArray.widthStrideInBytes = sizeof(float);
            input.curveArray.indexBuffer = mesh.indices.ptr;
            input.curveArray.indexStrideInBytes = sizeof(uint32_t);
            input.curveArray.flag = OPTIX_GEOMETRY_FLAG_REQUIRE_SINGLE_ANYHIT_CALL;
            input.curveArray.endcapFlags = mesh.linear ? OPTIX_CURVE_ENDCAP_DEFAULT : OPTIX_CURVE_ENDCAP_ON;
        }

        OptixAccelBuildOptions options = {};
        if (!mesh.close.empty() || swayed) {
            // A mesh that changes shape is refitted for every sample, so it is not compacted.
            options.buildFlags = mesh.curves ? CURVE_BUILD_FLAGS : OPTIX_BUILD_FLAG_ALLOW_UPDATE | OPTIX_BUILD_FLAG_PREFER_FAST_TRACE;
            options.operation = refit ? OPTIX_BUILD_OPERATION_UPDATE : OPTIX_BUILD_OPERATION_BUILD;
            if (refit) {
                accelTemp.reserve(mesh.updateBytes);
                ML_CHECK(optixAccelBuild(context, nullptr, &options, &input, 1, accelTemp.ptr, mesh.updateBytes,
                    mesh.accel.ptr, mesh.accelBytes, &mesh.handle, nullptr, 0));
                return;
            }
            OptixAccelBufferSizes sizes = {};
            ML_CHECK(optixAccelComputeMemoryUsage(context, &options, &input, 1, &sizes));
            accelTemp.reserve(sizes.tempSizeInBytes);
            mesh.accel.reserve(sizes.outputSizeInBytes);
            mesh.updateBytes = sizes.tempUpdateSizeInBytes;
            mesh.accelBytes = sizes.outputSizeInBytes;
            ML_CHECK(optixAccelBuild(context, nullptr, &options, &input, 1, accelTemp.ptr, sizes.tempSizeInBytes,
                mesh.accel.ptr, sizes.outputSizeInBytes, &mesh.handle, nullptr, 0));
            return;
        }
        options.buildFlags = mesh.curves ? CURVE_BUILD_FLAGS : passing ? OPTIX_BUILD_FLAG_PREFER_FAST_BUILD
                                         : OPTIX_BUILD_FLAG_ALLOW_COMPACTION | OPTIX_BUILD_FLAG_PREFER_FAST_TRACE;
        options.operation = OPTIX_BUILD_OPERATION_BUILD;
        OptixAccelBufferSizes sizes = {};
        ML_CHECK(optixAccelComputeMemoryUsage(context, &options, &input, 1, &sizes));
        accelTemp.reserve(sizes.tempSizeInBytes);
        mesh.accel.reserve(sizes.outputSizeInBytes);
        if (passing) {
            ML_CHECK(optixAccelBuild(context, nullptr, &options, &input, 1, accelTemp.ptr, sizes.tempSizeInBytes,
                mesh.accel.ptr, sizes.outputSizeInBytes, &mesh.handle, nullptr, 0));
            return;
        }
        Buffer compactedSize;
        compactedSize.reserve(sizeof(uint64_t));
        OptixAccelEmitDesc emit = {};
        emit.result = compactedSize.ptr;
        emit.type = OPTIX_PROPERTY_TYPE_COMPACTED_SIZE;
        ML_CHECK(optixAccelBuild(context, nullptr, &options, &input, 1, accelTemp.ptr, sizes.tempSizeInBytes,
            mesh.accel.ptr, sizes.outputSizeInBytes, &mesh.handle, &emit, 1));

        uint64_t compacted = 0;
        ML_CHECK(cudaMemcpy(&compacted, reinterpret_cast<void*>(compactedSize.ptr), sizeof(compacted), cudaMemcpyDeviceToHost));
        if (compacted && compacted < sizes.outputSizeInBytes) {
            Buffer smaller;
            smaller.reserve(compacted);
            ML_CHECK(optixAccelCompact(context, nullptr, mesh.handle, smaller.ptr, compacted, &mesh.handle));
            ML_CHECK(cudaDeviceSynchronize());
            mesh.accel.swap(smaller);
        }
    }

    void uploadMeshTable() {
        std::vector<DeviceMesh> table;
        for (const auto& mesh : meshes) {
            DeviceMesh entry = {};
            if (mesh) {
                entry.positions = mesh->positions.ptr;
                entry.normals = mesh->normals.ptr;
                entry.indices = mesh->indices.ptr;
                entry.materialIds = mesh->materialIds.ptr;
                entry.uvs = mesh->uvs.ptr;
                entry.motion = mesh->close.empty() || mesh->curves ? 0 : mesh->motion.ptr;
                entry.triangleCount = mesh->triangleCount;
                entry.curves = mesh->curves ? (mesh->linear ? 2 : 1) | (mesh->ribbon ? 4 : 0) : 0;
                entry.openSurface = mesh->openSurface ? 1u : 0u;
                // A slot may only name a set this mesh has; the kernel does not check.
                for (unsigned slot = 0; slot < UV_SLOTS; ++slot)
                    entry.uvSet[slot] = mesh->uvSlots[slot] >= 0 && uint32_t(mesh->uvSlots[slot]) < mesh->uvSetCount ? mesh->uvSlots[slot] : -1;
            }
            table.push_back(entry);
        }
        meshTable.upload(table);
        params.meshes = meshTable.ptr;
        tableStale = false;
    }

    // Which of an instance's own moments (Instance::steps) is the last one at or before a time, the closing's never.
    static size_t stepBefore(const Instance& held, float time) {
        const size_t count = held.steps.size() / 12;
        return count < 2 ? 0 : std::min(count - 2, size_t(std::max(time, 0.0f) * float(count - 1)));
    }

    // Whether every ray that meets this one is stopped by it: the any-hit test (kernel.cu, __anyhit__presence) lets none by where none of a
    // mesh's materials is partly absent, thin glass, a fog's edge or left out, and no cutter takes anything of it away. A ray then need not
    // run it there. One windscreen in a scene had it run for every triangle that any shadow ray met: two thirds of a drag's picture of
    // a car. (Strands have a test of their own shape; a ray that asks for the test, at a rounded edge, has it all the same:
    // OPTIX_RAY_FLAG_ENFORCE_ANYHIT.) MOONLIGHTIPR_SOLID=0: run everywhere, as before.
    bool solid(size_t i, std::vector<signed char>& known) const {
        static const bool on = [] {
            const char* value = std::getenv("MOONLIGHTIPR_SOLID");
            return !value || value[0] != '0';
        }();
        const Instance& held = instances[i];
        const Mesh& mesh = *meshes[held.mesh];
        if (!on || mesh.curves || (params.booleanRoles && (i >= cut.size() || cut[i]))) return false;
        const auto stops = [&](uint32_t material) { return material < letsBy.size() && !letsBy[material]; };
        if (!mesh.ownsMaterials) return stops(held.material);
        signed char& all = known[held.mesh];
        if (all < 0) all = std::all_of(mesh.worn.begin(), mesh.worn.end(), stops) ? 1 : 0;
        return all != 0;
    }

    // What stands where from now on; not laid out for the card yet (buildInstances).
    void place(const Instance* placed, size_t count) {
        for (size_t i = 0; i < count; ++i)
            if (placed[i].mesh >= meshes.size() || !meshes[placed[i].mesh]) throw std::runtime_error("MoonLightIPR instance refers to a missing mesh");
        instances.assign(placed, placed + count);
        instancesMove = meshesMove = false;
        for (const Instance& instance : instances) {
            instancesMove = instancesMove || instance.moves;
            meshesMove = meshesMove || !meshes[instance.mesh]->close.empty();
        }
        if (tableStale) uploadMeshTable();
        updateCameraMedium();  // the fogs' boxes may have moved
        restart();
    }

    // time runs from 0, the shutter opening, to 1, its closing.
    void buildInstances(float time = 0.0f) {
        std::vector<signed char> stopsAll(meshes.size(), -1);
        solidStale = false;
        std::vector<OptixInstance> input(instances.size());
        std::vector<DeviceInstance> table(instances.size());
        bool mixed = false;
        for (size_t i = 0; i < instances.size(); ++i) {
            const Instance& held = instances[i];
            if (!held.moves) std::copy(held.transform, held.transform + 12, input[i].transform);
            else if (held.framed && std::fabs(time - held.frameMoment) < 1e-5f) std::copy(held.frameTransform, held.frameTransform + 12, input[i].transform);
            // Its own moments, between the two about the time.
            else if (const size_t k = stepBefore(held, time), last = held.steps.size() / 12; last > 1)
                blendTransform(&held.steps[12 * k], &held.steps[12 * (k + 1)], time * float(last - 1) - float(k), input[i].transform, meshes[held.mesh]->centre);
            else if (!held.framed) blendTransform(held.transform, held.closeTransform, time, input[i].transform, meshes[held.mesh]->centre);
            // Each half of the shutter from where it stands at the frame: the frame itself where the moment is held.
            else if (time < held.frameMoment)
                blendTransform(held.transform, held.frameTransform, time / held.frameMoment, input[i].transform, meshes[held.mesh]->centre);
            else
                blendTransform(held.frameTransform, held.closeTransform, held.frameMoment < 1.0f ? (time - held.frameMoment) / (1.0f - held.frameMoment) : 1.0f,
                               input[i].transform, meshes[held.mesh]->centre);
            input[i].instanceId = unsigned(i);
            input[i].sbtOffset = meshes[instances[i].mesh]->curves ? (meshes[instances[i].mesh]->linear ? 2 : 1) : 0;
            input[i].visibilityMask = instances[i].visibility & 255u;
            // (One that nothing sees, a cut face the cutter has left in this step of a drag, is no reason to ask of any other.)
            if ((instances[i].visibility & 255u) && (instances[i].visibility & 31u) != 31u) mixed = true;
            input[i].flags = solid(i, stopsAll) ? OPTIX_INSTANCE_FLAG_DISABLE_ANYHIT : OPTIX_INSTANCE_FLAG_NONE;
            input[i].traversableHandle = meshes[instances[i].mesh]->handle;
            table[i] = {instances[i].mesh, instances[i].material, instances[i].light, instances[i].visibility >> 8, instances[i].value};
        }
        params.mixedVisibility = mixed ? 1 : 0;
        instanceTable.upload(table);
        // The two ends of each instance's shutter, for the motion vectors, where any instance moves.
        if ((instancesMove || meshesMove) && !instances.empty()) {
            std::vector<float> ends(instances.size() * 24);
            for (size_t i = 0; i < instances.size(); ++i)
                for (int k = 0; k < 12; ++k) {
                    ends[i * 24 + k] = instances[i].transform[k];
                    ends[i * 24 + 12 + k] = instances[i].moves ? instances[i].closeTransform[k] : instances[i].transform[k];
                    // With moments of its own, as fast as it goes at this one: it is where it was as the shutter closes after
                    // a whole turn, and has not stood still.
                    if (const size_t count = instances[i].steps.size() / 12; instances[i].moves && count > 1) {
                        const float* step = &instances[i].steps[12 * stepBefore(instances[i], time)];
                        const float speed = (step[12 + k] - step[k]) * float(count - 1);
                        ends[i * 24 + k] = input[i].transform[k] - speed * time;
                        ends[i * 24 + 12 + k] = input[i].transform[k] + speed * (1.0f - time);
                    }
                }
            instanceMotion.upload(ends);
            params.instanceMotion = instanceMotion.ptr;
        } else {
            params.instanceMotion = 0;
        }
        params.instances = instanceTable.ptr;
        params.traversable = 0;     // tracing an empty scene always misses
        if (instances.empty()) return;

        instanceInput.upload(input);
        OptixBuildInput build = {};
        build.type = OPTIX_BUILD_INPUT_TYPE_INSTANCES;
        build.instanceArray.instances = instanceInput.ptr;
        build.instanceArray.numInstances = unsigned(input.size());
        OptixAccelBuildOptions options = {};
        options.buildFlags = OPTIX_BUILD_FLAG_PREFER_FAST_BUILD;
        options.operation = OPTIX_BUILD_OPERATION_BUILD;
        OptixAccelBufferSizes sizes = {};
        ML_CHECK(optixAccelComputeMemoryUsage(context, &options, &build, 1, &sizes));
        accelTemp.reserve(sizes.tempSizeInBytes);
        instanceAccel.reserve(sizes.outputSizeInBytes);
        OptixTraversableHandle handle = 0;
        ML_CHECK(optixAccelBuild(context, nullptr, &options, &build, 1, accelTemp.ptr, sizes.tempSizeInBytes,
            instanceAccel.ptr, sizes.outputSizeInBytes, &handle, nullptr, 0));
        params.traversable = handle;
    }

    // Puts the scene where it is at one moment of the shutter: the camera, the meshes that change
    // shape, and then the instance layer, which holds what moves and bounds what changed.
    void setTime(float time) {
        params.time = time;
        if (cameraMoves) {
            const Camera held = camera;
            for (int i = 0; i < 3; ++i) {
                camera.eye[i] += (cameraClose.eye[i] - camera.eye[i]) * time;
                camera.target[i] += (cameraClose.target[i] - camera.target[i]) * time;
                camera.up[i] += (cameraClose.up[i] - camera.up[i]) * time;
            }
            camera.verticalFovDegrees += (cameraClose.verticalFovDegrees - camera.verticalFovDegrees) * time;
            updateCamera(false);
            camera = held;
        }
        if (meshesMove) {
            std::vector<float> blended;
            for (const auto& mesh : meshes) {
                if (!mesh || mesh->close.empty()) continue;
                blended.resize(mesh->open.size());
                for (size_t i = 0; i < blended.size(); ++i) blended[i] = mesh->open[i] + (mesh->close[i] - mesh->open[i]) * time;
                mesh->positions.upload(blended);
                buildMesh(*mesh, mesh->vertexCount, mesh->triangleCount, true);
            }
        }
        if (instancesMove || meshesMove) buildInstances(time);
        if (lightsMove) {
            const auto blend = [time](const float* a, const float* b, float* out, bool unitLength) {
                for (int k = 0; k < 3; ++k) out[k] = a[k] + (b[k] - a[k]) * time;
                if (unitLength) scaleTo(out, 1.0f);
            };
            std::vector<DeviceDistantLight> distant = distantOpen;
            for (size_t i = 0; i < distant.size(); ++i) {
                blend(distantOpen[i].direction, distantClose[i].direction, distant[i].direction, true);
                blend(distantOpen[i].u, distantClose[i].u, distant[i].u, distant[i].texture != 0);
                blend(distantOpen[i].v, distantClose[i].v, distant[i].v, distant[i].texture != 0);
            }
            std::vector<DeviceLight> local = lightsOpen;
            for (size_t i = 0; i < local.size(); ++i) {
                if (local[i].type == LIGHT_MESH) continue;
                blend(lightsOpen[i].position, lightsClose[i].position, local[i].position, false);
                blend(lightsOpen[i].u, lightsClose[i].u, local[i].u, false);
                blend(lightsOpen[i].v, lightsClose[i].v, local[i].v, false);
                blend(lightsOpen[i].normal, lightsClose[i].normal, local[i].normal, true);
            }
            if (!distant.empty()) {
                distantLights.upload(distant);
                params.distantLights = distantLights.ptr;
            }
            if (!local.empty()) {
                lights.upload(local);
                params.lights = lights.ptr;
            }
        }
    }

    // A camera's origin and the three directions of its image plane (cameraU, cameraV, cameraW), twelve floats.
    void cameraFrame(const Camera& c, float* out) const {
        float w[3], u[3], v[3];
        subtract(c.target, c.eye, w);
        scaleTo(w, 1.0f);
        cross(w, c.up, u);
        const float halfHeight = std::tan(c.verticalFovDegrees * 3.14159265358979323846f / 360.0f);
        scaleTo(u, halfHeight * float(params.width) / float(params.height));
        cross(u, w, v);
        // A perspective camera's pixel aspect ratio (projectionValues[1], 0 read as 1): its window is shorter by it, as
        // MoonRay's PerspectiveCamera divides the window's height by it, and as wide (the picture stretched up and down).
        const float aspect = camera.projection == 0 && camera.projectionValues[1] > 0.0f ? camera.projectionValues[1] : 1.0f;
        scaleTo(v, halfHeight / aspect);
        std::copy(c.eye, c.eye + 3, out);
        std::copy(u, u + 3, out + 3);
        std::copy(v, v + 3, out + 6);
        std::copy(w, w + 3, out + 9);
    }

    // ends: the camera at the shutter's two ends as well, for the motion vectors (not while setTime places it between).
    void updateCamera(bool ends = true) {
        if (!params.width || !params.height) return;
        updateCameraMedium();
        float frame[12];
        cameraFrame(camera, frame);
        std::copy(frame, frame + 3, params.cameraOrigin);
        std::copy(frame + 3, frame + 6, params.cameraU);
        std::copy(frame + 6, frame + 9, params.cameraV);
        std::copy(frame + 9, frame + 12, params.cameraW);
        if (ends) {
            std::copy(frame, frame + 12, params.cameraOpen);
            if (cameraMoves) cameraFrame(cameraClose, params.cameraClose);
            else std::copy(frame, frame + 12, params.cameraClose);
        }
        params.lensRadius = std::max(camera.lensRadius, 0.0f);
        params.focusDistance = std::max(camera.focusDistance, 1e-6f);
        params.lensBlades = camera.blades >= 3 ? std::min<uint32_t>(camera.blades, 64) : 0;
        params.lensAngle = camera.bladeAngle;
        // The bokeh image as running sums: down its rows, then across each, each ending at 1; made again only when the
        // image changes. An image with nothing bright in it is no bokeh image.
        const uint32_t n = lens ? 0 : camera.bokehSize;
        if (!n || camera.bokeh.size() != size_t(n) * n) {
            params.bokeh = 0;
            params.bokehSize = 0;
            bokehMade.clear();
        } else if (camera.bokeh != bokehMade || !params.bokeh) {
            std::vector<float> table(size_t(n + 1) + size_t(n) * (n + 1), 0.0f);
            double total = 0.0;
            for (uint32_t y = 0; y < n; ++y) {
                float* across = table.data() + (n + 1) + size_t(y) * (n + 1);
                double row = 0.0;
                for (uint32_t x = 0; x < n; ++x) {
                    const float v = camera.bokeh[size_t(y) * n + x];
                    row += std::isfinite(v) && v > 0.0f ? v : 0.0f;
                    across[x + 1] = float(row);
                }
                for (uint32_t x = 1; x <= n; ++x) across[x] = row > 0.0 ? float(across[x] / row) : float(x) / float(n);
                total += row;
                table[y + 1] = float(total);
            }
            if (total > 0.0) {
                for (uint32_t y = 1; y <= n; ++y) table[y] = float(table[y] / total);
                bokeh.upload(table);
                params.bokeh = bokeh.ptr;
                params.bokehSize = n;
                bokehMade = camera.bokeh;
            } else {
                params.bokeh = 0;
                params.bokehSize = 0;
                bokehMade.clear();
            }
        }
        // A vintage lens, which has an iris of its own, takes its place.
        params.lens = lens ? 1u : 0u;
        if (lens) params.bokeh = lensBlock.ptr;
        params.cameraProjection = camera.projection <= 3 ? camera.projection : 0;
        std::copy(camera.projectionValues, camera.projectionValues + 4, params.cameraProjectionValues);
        // Rows count upward from the picture's foot; the region's top and bottom are measured from its head.
        const auto edge = [](float fraction, unsigned size) { return unsigned(std::lround(std::clamp(fraction, 0.0f, 1.0f) * float(size))); };
        params.draft = camera.draft <= 2 ? camera.draft : 0;
        // The film offset is in halves of the film's width; up the picture, a half of its height is less by its shape.
        params.cameraShift[0] = camera.filmShift[0];
        params.cameraShift[1] = camera.filmShift[1] * float(params.width) / float(params.height);
        params.focusTilt[0] = std::isfinite(camera.focusTilt[0]) ? camera.focusTilt[0] : 0.0f;
        params.focusTilt[1] = std::isfinite(camera.focusTilt[1]) ? camera.focusTilt[1] : 0.0f;
        const auto positive = [](float v) { return std::isfinite(v) && v > 0.0f ? v : 0.0f; };
        params.cameraNear = positive(camera.nearClip);
        params.cameraFar = positive(camera.farClip);
        params.domeOffset = std::isfinite(camera.domeOffset) ? camera.domeOffset : 0.0f;
        params.domeParallax = positive(camera.domeParallax);
        // Form 'i': a spherical camera's Inside Out with an offset radius, and a dome's interocular distance map.
        params.cameraInsideOut = camera.insideOut ? 1u : 0u;
        params.cameraOffsetRadius = std::isfinite(camera.offsetRadius) ? camera.offsetRadius : 0.0f;
        const uint32_t across = camera.separationSize;
        if (!across || camera.separation.size() != size_t(across) * across) {
            params.separation = 0;
            params.separationSize = 0;
            separationMade.clear();
        } else if (camera.separation != separationMade || !params.separation) {
            separation.upload(camera.separation);
            params.separation = separation.ptr;
            params.separationSize = across;
            separationMade = camera.separation;
        }
        params.region[0] = edge(camera.region[0], params.width);
        params.region[2] = edge(camera.region[2], params.width);
        params.region[1] = edge(1.0f - camera.region[3], params.height);
        params.region[3] = edge(1.0f - camera.region[1], params.height);
        if (params.region[2] <= params.region[0] || params.region[3] <= params.region[1]) {
            params.region[0] = params.region[1] = 0;
            params.region[2] = params.width;
            params.region[3] = params.height;
        }
    }

    // Material indices are followed on the GPU without bounds checks, so reject bad ones here.
    void validate() {
        if (validated) return;
        if (!params.width || !params.height) throw std::runtime_error("MoonLightIPR has no image size; call resize first");
        for (const Instance& instance : instances) {
            const Mesh& mesh = *meshes[instance.mesh];
            const uint32_t highest = mesh.ownsMaterials ? mesh.maxMaterial : instance.material;
            if (highest >= materialCount) throw std::runtime_error("MoonLightIPR instance refers to a missing material");
            if (instance.light >= 0 && size_t(instance.light) >= lightCount)
                throw std::runtime_error("MoonLightIPR instance refers to a missing light");
        }
        // Materials or cuts changed since the instances were laid out: what stops every ray may be another (solid).
        if (solidStale) buildInstances();
        validated = true;
    }

    void restart() {
        samples = 0;
        validated = false;
        clean = false;
        wanted.clear(), passed.clear(), squareTaken.clear();
        joinAt = 0, fewestWaiting = ~0u;
    }

    // The samples of the square that has the fewest, of those that are wanted: the picture is trusted as far as that.
    uint32_t least() const { return std::min(samples, fewestWaiting); }
    // When a picture of so many samples is next judged: often at first, when a simple one may already be clean, then every 256.
    static uint32_t checkAfter(uint32_t samples) {
        uint32_t next = 16;
        while (next <= samples) next = next < 256 ? next * 2 : next + 256;
        return next;
    }
    size_t squares() const { return size_t(params.doneColumns) * ((params.height + CLEAN_TILE - 1) / CLEAN_TILE); }
    // The region's squares, whole ones. (Rows count upward from the picture's foot; its top and bottom are measured from its head.)
    void markFocus() {
        wanted.clear();
        if (!focusing) return;
        wanted.assign(squares(), 0);
        const auto edge = [](float at, uint32_t size) { return std::clamp(at, 0.0f, 1.0f) * float(size); };
        const uint32_t columns = params.doneColumns, rows = uint32_t(wanted.size() / columns);
        const uint32_t left = uint32_t(edge(focus[0], params.width)) / CLEAN_TILE, foot = uint32_t(edge(1.0f - focus[3], params.height)) / CLEAN_TILE;
        const uint32_t right = std::min(columns, (uint32_t(std::ceil(edge(focus[2], params.width))) + CLEAN_TILE - 1) / CLEAN_TILE);
        const uint32_t head = std::min(rows, (uint32_t(std::ceil(edge(1.0f - focus[1], params.height))) + CLEAN_TILE - 1) / CLEAN_TILE);
        for (uint32_t y = foot; y < head; ++y)
            for (uint32_t x = left; x < right; ++x) wanted[size_t(y) * columns + x] = 1;
    }
    // Each square's samples, as they stand now.
    void countSquares() {
        const size_t count = squares();
        if (!params.half) tileDone.assign(count, 0);     // (nothing is judged)
        const bool anew = squareTaken.size() != count;
        if (anew) squareTaken.assign(count, samples), passed.assign(count, 0);
        for (size_t t = 0; t < count; ++t)
            if (!anew) squareTaken[t] = passed[t] ? squareTaken[t] : samples;
            else if (tileDone[t]) squareTaken[t] = tileSamples[t];
    }
    // Which squares the next samples are for (after countSquares). All that a launch renders has one count (LaunchParams::sample), so of those
    // that are wanted and not clean the ones with the fewest samples go first, until they have as many as the next.
    void choose() {
        const size_t count = squareTaken.size();
        uint32_t first = ~0u;
        joinAt = ~0u;
        const auto asked = [&](size_t t) { return (wanted.empty() || wanted[t]) && !tileDone[t]; };
        for (size_t t = 0; t < count; ++t)
            if (asked(t)) {
                if (squareTaken[t] < first) joinAt = first, first = squareTaken[t];
                else if (squareTaken[t] > first) joinAt = std::min(joinAt, squareTaken[t]);
            }
        clean = first == ~0u;
        if (joinAt == ~0u) joinAt = 0;
        if (!clean) samples = first;
        fewestWaiting = ~0u;
        for (size_t t = 0; t < count; ++t) {
            passed[t] = !asked(t) || squareTaken[t] != first;
            if (passed[t] && (wanted.empty() || wanted[t])) fewestWaiting = std::min(fewestWaiting, squareTaken[t]);
        }
        done.upload(passed);
        params.done = done.ptr;
        nextCheck = checkAfter(samples);
    }
    // The samples a square has where that is not what the picture is at; 0: it is.
    uint32_t otherwise(size_t square) const {
        if (!passed.empty()) return square < passed.size() && passed[square] ? squareTaken[square] : 0u;
        return square < tileDone.size() && tileDone[square] ? tileSamples[square] : 0u;
    }

    // Keep Metallic Flakes, as a render starts: the glitter records point at the flakes' light, cleared (summed over the
    // samples from here), or at nothing where it is off or no material has glitter.
    void flakeTarget() {
        // And which instances are an instancer's placements (Instance::instanced), for the glitter's object space.
        DevicePtr placed = 0;
        if (!glitterSlots.empty() && std::any_of(instances.begin(), instances.end(), [](const Instance& i) { return i.instanced; })) {
            std::vector<unsigned char> bytes(instances.size());
            for (size_t i = 0; i < instances.size(); ++i) bytes[i] = instances[i].instanced ? 1 : 0;
            instancers.upload(bytes);
            placed = instancers.ptr;
        }
        // And the meshes' rest positions, by mesh, for glitter in reference space.
        DevicePtr rested = 0;
        if (!glitterSlots.empty() && std::any_of(meshes.begin(), meshes.end(), [](const std::unique_ptr<Mesh>& m) { return m && m->rest.ptr; })) {
            std::vector<DevicePtr> table(meshes.size(), 0);
            for (size_t i = 0; i < meshes.size(); ++i) table[i] = meshes[i] ? meshes[i]->rest.ptr : 0;
            rests.upload(table);
            rested = rests.ptr;
        }
        const bool wanted = keepFlakes && !glitterSlots.empty();
        const size_t bytes = size_t(params.width) * params.height * sizeof(float) * 4;
        if (wanted) {
            flakes.reserve(bytes);
            ML_CHECK(cudaMemset(reinterpret_cast<void*>(flakes.ptr), 0, bytes));
        }
        const DevicePtr at = wanted ? flakes.ptr : 0;
        if (at == flakesAt && placed == instancersAt && rested == restsAt) return;
        for (size_t slot : glitterSlots) {
            DeviceGlitter g;
            std::memcpy(&g, &paintSlots[slot], sizeof(g));
            g.flakes = at;
            g.instancers = placed;
            g.rests = rested;
            std::memcpy(&paintSlots[slot], &g, sizeof(g));
        }
        iridescenceTable.upload(paintSlots);
        params.iridescences = iridescenceTable.ptr;
        flakesAt = at;
        instancersAt = placed;
        restsAt = rested;
    }

    // How a difference shows on the screen: the light squeezed into 0 to 1, then encoded as sRGB is, so that noise
    // in the dark counts as much as the eye sees it there.
    static float shown(float value) {
        const float squeezed = std::max(value, 0.0f) / (1.0f + std::max(value, 0.0f));
        return squeezed <= 0.0031308f ? 12.92f * squeezed : 1.055f * std::pow(squeezed, 1.0f / 2.4f) - 0.055f;
    }

    // Each square of the picture is judged by how far the mean of its even samples lies from the mean of them all,
    // which is about how noisy the picture there still is. A square under cleanBelow at two checks running takes no
    // more samples; once every square has, the picture is clean and the render can rest.
    void converge() {
        const uint32_t width = params.width, height = params.height;
        const size_t count = size_t(width) * height;
        const uint32_t columns = params.doneColumns, rows = (height + CLEAN_TILE - 1) / CLEAN_TILE;
        const bool card = pictures.ready();
        std::vector<float> all, even, sums(card ? size_t(columns) * rows : 0);
        if (card) {
            squareNoise.reserve(sums.size() * sizeof(float));
            ML_CHECK(pictures.run(CardPicture::Noise, sums.size(), beauty.ptr, half.ptr, done.ptr, unsigned(width), unsigned(height), CLEAN_TILE, unsigned(columns),
                                  unsigned(sums.size()), squareNoise.ptr));
            ML_CHECK(cudaMemcpy(sums.data(), reinterpret_cast<void*>(squareNoise.ptr), sums.size() * sizeof(float), cudaMemcpyDeviceToHost));
        } else {
            all.resize(count * 4), even.resize(count * 4);
            ML_CHECK(cudaMemcpy(all.data(), reinterpret_cast<void*>(beauty.ptr), all.size() * sizeof(float), cudaMemcpyDeviceToHost));
            ML_CHECK(cudaMemcpy(even.data(), reinterpret_cast<void*>(half.ptr), even.size() * sizeof(float), cudaMemcpyDeviceToHost));
        }
        bool everywhere = true;
        for (uint32_t row = 0; row < rows; ++row)
            for (uint32_t column = 0; column < columns; ++column) {
                const size_t tile = size_t(row) * columns + column;
                if (tileDone[tile]) continue;
                if (!passed.empty() && passed[tile]) continue;     // (not rendered now)
                float noise = card ? sums[tile] : 0.0f;
                uint32_t pixels = card ? (std::min(height, (row + 1) * CLEAN_TILE) - row * CLEAN_TILE) * (std::min(width, (column + 1) * CLEAN_TILE) - column * CLEAN_TILE) : 0;
                for (uint32_t y = row * CLEAN_TILE; !card && y < std::min(height, (row + 1) * CLEAN_TILE); ++y)
                    for (uint32_t x = column * CLEAN_TILE; x < std::min(width, (column + 1) * CLEAN_TILE); ++x, ++pixels) {
                        const size_t i = (size_t(y) * width + x) * 4;
                        float apart = 0.0f;
                        for (int c = 0; c < 3; ++c) apart = std::max(apart, std::fabs(shown(all[i + c]) - shown(even[i + c])));
                        noise += apart;
                    }
                const bool passes = noise < cleanBelow * float(pixels);
                if (tile < tileNoise.size()) tileNoise[tile] = noise / float(std::max(pixels, 1u));
                if (passes && tilePassed[tile]) {
                    tileDone[tile] = 1;
                    tileSamples[tile] = samples;
                }
                tilePassed[tile] = passes ? 1 : 0;
                everywhere = everywhere && tileDone[tile];
            }
        if (!squareTaken.empty()) return countSquares(), choose();
        done.upload(tileDone);
        clean = everywhere;
    }

    void download(const Buffer& source, float* rgb) {
        if (quarter) {
            // Each pixel of a quartered picture four times; or, of one denoised and enlarged, that one, whose rows are even in length.
            const bool larger = &source == &denoised;
            const size_t across = larger ? size_t(params.width) * 2 : params.width, down = larger ? size_t(params.height) * 2 : params.height;
            std::vector<float> pixels(across * down * 4);
            ML_CHECK(cudaMemcpy(pixels.data(), reinterpret_cast<void*>(source.ptr), pixels.size() * sizeof(float), cudaMemcpyDeviceToHost));
            for (size_t y = 0; y < shownHeight; ++y)
                for (size_t x = 0; x < shownWidth; ++x)
                    std::copy_n(&pixels[((larger ? y : y / 2) * across + (larger ? x : x / 2)) * 4], 3, rgb + (y * shownWidth + x) * 3);
            return;
        }
        const size_t count = size_t(params.width) * params.height;
        if (pictures.ready()) {
            leaving.reserve(count * 3 * sizeof(float));
            ML_CHECK(pictures.run(CardPicture::Threes, count, source.ptr, leaving.ptr, unsigned(count)));
            ML_CHECK(cudaMemcpy(rgb, reinterpret_cast<void*>(leaving.ptr), count * 3 * sizeof(float), cudaMemcpyDeviceToHost));
            return;
        }
        std::vector<float> pixels(count * 4);
        ML_CHECK(cudaMemcpy(pixels.data(), reinterpret_cast<void*>(source.ptr), pixels.size() * sizeof(float), cudaMemcpyDeviceToHost));
        for (size_t i = 0; i < count; ++i) std::copy(&pixels[i * 4], &pixels[i * 4] + 3, rgb + i * 3);
    }

    OptixImage2D image(const Buffer& buffer) const {
        OptixImage2D result = {};
        result.data = buffer.ptr;
        result.width = params.width;
        result.height = params.height;
        result.rowStrideInBytes = params.width * 4 * sizeof(float);
        result.pixelStrideInBytes = 4 * sizeof(float);
        result.format = OPTIX_PIXEL_FORMAT_FLOAT4;
        return result;
    }

    // How the denoiser is used. Once a picture has gathered its samples, textures survive it best when it is given the light alone: the
    // picture is divided by the surface colour first, denoised, and multiplied by it again, so that what is in the colour (a wood grain, a
    // printed pattern) is never the denoiser's to smooth. A picture of few samples is given to it as it is: at an edge a pixel then has the
    // colour of the one surface or of the other, the light laid over it is of both, and multiplied they stood there as a row of bright and
    // dark dots (a tyre, a wiper arm: every picture of a drag). From LIGHT_ALONE_FROM samples on the two are as near to a finished picture as
    // each other, and a wallpaper's pattern keeps more of itself divided; at 16 it was the other way round. As a picture gathers samples
    // its own detail is trusted more, and a growing share of it is kept beside the denoised one.
    // MOONLIGHTIPR_DENOISE chooses for experiments: "plain" is the denoiser alone, "light" the light alone, at any samples.
    static constexpr uint32_t LIGHT_ALONE_FROM = 64;
    bool lightAlone() const {
        const char* mode = std::getenv("MOONLIGHTIPR_DENOISE");
        return mode ? std::string(mode) != "plain" : least() >= LIGHT_ALONE_FROM;
    }
    float keptShare() const {
        const char* mode = std::getenv("MOONLIGHTIPR_DENOISE_KEEP");
        if (mode) return std::clamp(float(std::atof(mode)), 0.0f, 1.0f);
        // None of the picture's own noise up to 32 samples, half of it at 256, four fifths from 1024 on: about
        // the shares at which the two, measured against a finished picture, are as wrong as each other.
        return std::clamp((std::log2(float(std::max(least(), 1u))) - 5.0f) / 6.0f, 0.0f, 0.8f);
    }

    // The denoiser that gives back a picture of twice the width and height of the one it is given, made for the size there is.
    size_t enlargerRoom() const { return std::max(enlargerSizes.withoutOverlapScratchSizeInBytes, enlargerSizes.computeAverageColorSizeInBytes); }
    bool enlargerReady() {
        if (enlarger) return true;
        if (enlargerRefused || !pictures.ready() || shownWidth < 64 || shownHeight < 64) return false;
        const uint32_t width = (shownWidth + 1) / 2, height = (shownHeight + 1) / 2;
        try {
            OptixDenoiserOptions options = {};
            options.guideAlbedo = 1;
            options.guideNormal = 1;
            ML_CHECK(optixDenoiserCreate(context, temporal ? OPTIX_DENOISER_MODEL_KIND_TEMPORAL_UPSCALE2X : OPTIX_DENOISER_MODEL_KIND_UPSCALE2X, &options, &enlarger));
            ML_CHECK(optixDenoiserComputeMemoryResources(enlarger, width, height, &enlargerSizes));
            enlargerState.reserve(enlargerSizes.stateSizeInBytes);
            enlargerScratch.reserve(enlargerRoom());
            enlargerColour.reserve(3 * sizeof(float));
            ML_CHECK(optixDenoiserSetup(enlarger, nullptr, width, height, enlargerState.ptr, enlargerSizes.stateSizeInBytes, enlargerScratch.ptr, enlargerRoom()));
        } catch (const std::exception& error) {
            // (A driver without that model, or no room for it: without the picture before, then, or whole.)
            if (enlarger) optixDenoiserDestroy(enlarger);
            enlarger = nullptr;
            enlargerState.release();
            enlargerScratch.release();
            if (temporal) return refuseTemporal(error), enlargerReady();
            std::cerr << "MoonLightIPR draws a drag's pictures whole: " << error.what() << std::endl;
            enlargerRefused = true;
        }
        return enlarger != nullptr;
    }
    void refuseTemporal(const std::exception& error) {
        std::cerr << "MoonLightIPR denoises a drag's pictures each by itself: " << error.what() << std::endl;
        temporal = before.there = false;
    }
    // The denoiser of a drag's whole pictures that goes by the one before them.
    size_t followerRoom() const { return std::max(followerSizes.withoutOverlapScratchSizeInBytes, followerSizes.computeIntensitySizeInBytes); }
    bool followerReady() {
        if (follower) return true;
        if (!temporal || !pictures.ready()) return false;
        try {
            OptixDenoiserOptions options = {};
            options.guideAlbedo = 1;
            options.guideNormal = 1;
            ML_CHECK(optixDenoiserCreate(context, OPTIX_DENOISER_MODEL_KIND_TEMPORAL, &options, &follower));
            ML_CHECK(optixDenoiserComputeMemoryResources(follower, shownWidth, shownHeight, &followerSizes));
            followerState.reserve(followerSizes.stateSizeInBytes);
            followerScratch.reserve(followerRoom());
            denoiserIntensity.reserve(sizeof(float));
            ML_CHECK(optixDenoiserSetup(follower, nullptr, shownWidth, shownHeight, followerState.ptr, followerSizes.stateSizeInBytes, followerScratch.ptr, followerRoom()));
        } catch (const std::exception& error) {
            dropFollower();
            refuseTemporal(error);
        }
        return follower != nullptr;
    }
    void dropFollower() {
        if (follower) optixDenoiserDestroy(follower);
        follower = nullptr;
        followerState.release();
        followerScratch.release();
        before.there = false;
    }

    // What the denoiser goes by beside a drag's picture: the one before it, and where each pixel was in that. Its output is so many times as wide and high as
    // what it is given, into before.picture[0], rows without a gap. Whether there is one to go by.
    bool goBy(const OptixDenoiserSizes& sizes, uint32_t times, OptixDenoiserGuideLayer& guides, OptixDenoiserLayer& layer) {
        const size_t count = size_t(params.width) * params.height, larger = count * times * times, each = sizes.internalGuideLayerPixelSizeInBytes;
        const bool there = before.there && passing;
        before.picture[0].swap(before.picture[1]), before.kept[0].swap(before.kept[1]);
        for (Buffer& b : before.picture) b.reserve(larger * 4 * sizeof(float));
        for (Buffer& b : before.kept)
            if (b.reserve(larger * each); !there && each) ML_CHECK(cudaMemset(reinterpret_cast<void*>(b.ptr), 0, larger * each));
        before.flow.reserve(count * 2 * sizeof(float));
        struct Frame { float f[12]; } now, was;
        cameraFrame(camera, now.f);
        std::copy(there ? before.frame : now.f, (there ? before.frame : now.f) + 12, was.f);
        const bool moved = there && waysBack();
        ML_CHECK(pictures.run(CardPicture::Flow, count, normal.ptr, albedo.ptr, moved ? before.moved.ptr : CUdeviceptr(0), before.back.ptr, unsigned(params.width),
                              unsigned(count), now, was, before.flow.ptr));
        std::copy(now.f, now.f + 12, before.frame);
        before.placed = placedNow;
        before.there = passing && camera.projection == 0 && !(cameraMoves || instancesMove || meshesMove);
        guides.flow = image(before.flow);
        guides.flow.pixelStrideInBytes = 2 * sizeof(float), guides.flow.rowStrideInBytes = params.width * 2 * sizeof(float), guides.flow.format = OPTIX_PIXEL_FORMAT_FLOAT2;
        layer.output = image(before.picture[0]);
        layer.output.width *= times, layer.output.height *= times, layer.output.rowStrideInBytes *= times;
        layer.previousOutput = layer.output;
        layer.previousOutput.data = before.picture[1].ptr;
        for (int k = 0; k < 2 && each; ++k) {
            OptixImage2D& to = k ? guides.previousOutputInternalGuideLayer : guides.outputInternalGuideLayer;
            to = layer.output;
            to.data = before.kept[k].ptr, to.pixelStrideInBytes = unsigned(each), to.rowStrideInBytes = to.width * to.pixelStrideInBytes;
            to.format = OPTIX_PIXEL_FORMAT_INTERNAL_GUIDE_LAYER;
        }
        return there;
    }
    // Of each instance that stands elsewhere than in the picture before, the way back from a place on it to where that was then. False: all stand where they did.
    bool waysBack() {
        std::map<uint32_t, std::pair<const float*, const float*>> places;     // now, and then
        for (const Renderer::Placed& p : placedNow) places[p.instance] = {p.now, p.home};
        for (const Renderer::Placed& p : before.placed) {
            auto [at, fresh] = places.emplace(p.instance, std::pair<const float*, const float*>(p.home, p.now));
            if (!fresh) at->second.second = p.now;
        }
        std::vector<unsigned> which(instances.size(), 0u);
        std::vector<float> back;
        for (const auto& [instance, at] : places) {
            const float *a = at.first, *b = at.second;
            if (instance >= which.size() || std::equal(a, a + 12, b)) continue;
            // (The one's turn and size undone, then the other's.)
            const double c[3] = {double(a[5]) * a[10] - double(a[6]) * a[9], double(a[6]) * a[8] - double(a[4]) * a[10], double(a[4]) * a[9] - double(a[5]) * a[8]};
            const double all = a[0] * c[0] + a[1] * c[1] + a[2] * c[2];
            if (!(std::fabs(all) > 1e-30)) continue;
            const double in[9] = {c[0] / all, (double(a[2]) * a[9] - double(a[1]) * a[10]) / all, (double(a[1]) * a[6] - double(a[2]) * a[5]) / all,
                                  c[1] / all, (double(a[0]) * a[10] - double(a[2]) * a[8]) / all, (double(a[2]) * a[4] - double(a[0]) * a[6]) / all,
                                  c[2] / all, (double(a[1]) * a[8] - double(a[0]) * a[9]) / all, (double(a[0]) * a[5] - double(a[1]) * a[4]) / all};
            for (int r = 0; r < 3; ++r) {
                double row[3], to = b[4 * r + 3];
                for (int k = 0; k < 3; ++k) row[k] = b[4 * r] * in[k] + b[4 * r + 1] * in[3 + k] + b[4 * r + 2] * in[6 + k], to -= row[k] * a[4 * k + 3];
                for (const double v : {row[0], row[1], row[2], to}) back.push_back(float(v));
            }
            which[instance] = unsigned(back.size() / 12);
        }
        if (back.empty()) return false;
        before.moved.upload(which), before.back.upload(back);
        return true;
    }

    // A quartered picture denoised and enlarged, into denoised, in rows of twice the quarter's. Its colour with it: divided by its surfaces'
    // first, as a whole one is (denoise), it took the quarter's coarse edges back with them.
    void enlarge() {
        OptixDenoiserGuideLayer guides = {};
        guides.albedo = image(albedo);
        guides.normal = image(normal);
        OptixDenoiserLayer layer = {};
        layer.input = image(beauty);
        layer.output = image(denoised);
        layer.output.width *= 2, layer.output.height *= 2, layer.output.rowStrideInBytes *= 2;
        const bool goesOn = temporal && goBy(enlargerSizes, 2, guides, layer);
        ML_CHECK(optixDenoiserComputeAverageColor(enlarger, nullptr, &layer.input, enlargerColour.ptr, enlargerScratch.ptr, enlargerRoom()));
        OptixDenoiserParams asked = {};
        asked.denoiseAlpha = OPTIX_DENOISER_ALPHA_MODE_COPY;
        asked.hdrAverageColor = enlargerColour.ptr;
        asked.temporalModeUsePreviousLayers = goesOn;
        ML_CHECK(optixDenoiserInvoke(enlarger, nullptr, &asked, enlargerState.ptr, enlargerSizes.stateSizeInBytes, &guides, &layer, 1, 0, 0, enlargerScratch.ptr, enlargerRoom()));
        if (temporal)
            ML_CHECK(cudaMemcpyAsync(reinterpret_cast<void*>(denoised.ptr), reinterpret_cast<const void*>(layer.output.data),
                                     size_t(layer.output.rowStrideInBytes) * layer.output.height, cudaMemcpyDeviceToDevice, nullptr));
        if (stepLog().on) ML_CHECK(cudaDeviceSynchronize()), stepLog()("denoised and enlarged");
    }

    void denoise() {
        if (quarter) return enlarge();
        const bool alone = lightAlone();   // read once: it asks the environment
        const size_t count = size_t(params.width) * params.height;
        // The surface colour is never quite nothing, so that dividing by it is safe; the same is multiplied back.
        const float floor = 0.05f;
        const bool card = pictures.ready(), parted = flakesAt && samples;
        const auto at = [](const Buffer& buffer) { return buffer.ptr; };
        const CUdeviceptr none = 0;
        std::vector<float> colour, light;
        if (card && parted) {
            // Keep Metallic Flakes, on the card: as below.
            const size_t bytes = count * 4 * sizeof(float);
            for (Buffer* buffer : {&lighting, &flakeRest, &flakeMean, &flakesCleaned}) buffer->reserve(bytes);
            std::vector<unsigned> taken;
            if (params.done) {
                taken.assign(squares(), 0u);
                for (size_t t = 0; t < taken.size(); ++t) taken[t] = otherwise(t);
                squareSamples.upload(taken);
            }
            ML_CHECK(pictures.run(CardPicture::Parted, count, at(beauty), alone ? at(albedo) : none, CUdeviceptr(flakesAt), taken.empty() ? none : at(squareSamples),
                                  unsigned(samples), unsigned(params.width), unsigned(count), CLEAN_TILE, unsigned(params.doneColumns), floor, at(flakeMean), at(lighting),
                                  at(flakeRest)));
        } else if (alone && card) {
            lighting.reserve(count * 4 * sizeof(float));
            ML_CHECK(pictures.run(CardPicture::Light, count, beauty.ptr, albedo.ptr, lighting.ptr, unsigned(count), floor));
        } else if (alone) {
            colour.resize(count * 4);
            light.resize(count * 4);
            ML_CHECK(cudaMemcpy(colour.data(), reinterpret_cast<void*>(albedo.ptr), colour.size() * sizeof(float), cudaMemcpyDeviceToHost));
            ML_CHECK(cudaMemcpy(light.data(), reinterpret_cast<void*>(beauty.ptr), light.size() * sizeof(float), cudaMemcpyDeviceToHost));
            for (size_t i = 0; i < count; ++i)
                for (int c = 0; c < 3; ++c) light[i * 4 + c] /= std::max(colour[i * 4 + c], 0.0f) + floor;
            lighting.upload(light.data(), light.size() * sizeof(float));
            stepLog()("divided by its colour");
        }
        // Keep Metallic Flakes: the flakes' light (its sum over the samples, averaged) out of the picture before it is
        // denoised, and the light itself denoised apart (the kit's denoising.flake_steps, FLAKES_KEPT of it as rendered).
        std::vector<float> flakeLight;
        if (parted && !card) {
            flakeLight.resize(count * 4);
            ML_CHECK(cudaMemcpy(flakeLight.data(), reinterpret_cast<void*>(flakes.ptr), flakeLight.size() * sizeof(float), cudaMemcpyDeviceToHost));
            std::vector<float> rest(count * 4);
            ML_CHECK(cudaMemcpy(rest.data(), reinterpret_cast<void*>(beauty.ptr), rest.size() * sizeof(float), cudaMemcpyDeviceToHost));
            for (size_t i = 0; i < count; ++i)
                for (int c = 0; c < 3; ++c) {
                    // Over the samples the pixel took: a tile judged clean took no more.
                    const size_t tile = params.done ? (i / params.width / CLEAN_TILE) * params.doneColumns + (i % params.width) / CLEAN_TILE : 0;
                    const uint32_t other = params.done ? otherwise(tile) : 0u, taken = other ? other : samples;
                    flakeLight[i * 4 + c] /= float(taken);
                    rest[i * 4 + c] -= flakeLight[i * 4 + c];
                    if (alone) rest[i * 4 + c] /= std::max(colour[i * 4 + c], 0.0f) + floor;
                }
            (alone ? lighting : flakeRest).upload(rest.data(), rest.size() * sizeof(float));
        }
        if (!denoiser) {
            OptixDenoiserOptions options = {};
            options.guideAlbedo = 1;
            options.guideNormal = 1;
            ML_CHECK(optixDenoiserCreate(context, OPTIX_DENOISER_MODEL_KIND_HDR, &options, &denoiser));
            ML_CHECK(optixDenoiserComputeMemoryResources(denoiser, params.width, params.height, &denoiserSizes));
            denoiserScratchBytes = std::max(denoiserSizes.withoutOverlapScratchSizeInBytes, denoiserSizes.computeIntensitySizeInBytes);
            denoiserState.reserve(denoiserSizes.stateSizeInBytes);
            denoiserScratch.reserve(denoiserScratchBytes);
            denoiserIntensity.reserve(sizeof(float));
            ML_CHECK(optixDenoiserSetup(denoiser, nullptr, params.width, params.height, denoiserState.ptr,
                denoiserSizes.stateSizeInBytes, denoiserScratch.ptr, denoiserScratchBytes));
        }
        OptixDenoiserGuideLayer guides = {};
        guides.albedo = image(albedo);
        guides.normal = image(normal);
        OptixDenoiserParams denoiserParams = {};
        denoiserParams.denoiseAlpha = OPTIX_DENOISER_ALPHA_MODE_COPY;
        denoiserParams.hdrIntensity = denoiserIntensity.ptr;
        // The picture's own detail is put back afterwards, square by square, as far as its noise allows (keepDetail),
        // not by the denoiser's one share for the whole picture.
        const char* fixedShare = std::getenv("MOONLIGHTIPR_DENOISE_KEEP");
        denoiserParams.blendFactor = fixedShare ? keptShare() : 0.0f;
        auto run = [&](Buffer& input, Buffer& output) {
            OptixDenoiserLayer layer = {};
            layer.input = image(input);
            layer.output = image(output);
            if (passing && &output == &denoised && followerReady()) {
                // (A drag's, by the help of the one before it. What is done to the picture after this is none of what the next goes by.)
                OptixDenoiserGuideLayer by = guides;
                OptixDenoiserParams asked = denoiserParams;
                asked.blendFactor = 0.0f;
                asked.temporalModeUsePreviousLayers = goBy(followerSizes, 1, by, layer);
                if (!asked.temporalModeUsePreviousLayers) layer.previousOutput = layer.input;
                ML_CHECK(optixDenoiserComputeIntensity(follower, nullptr, &layer.input, denoiserIntensity.ptr, followerScratch.ptr, followerRoom()));
                ML_CHECK(optixDenoiserInvoke(follower, nullptr, &asked, followerState.ptr, followerSizes.stateSizeInBytes, &by, &layer, 1, 0, 0, followerScratch.ptr,
                                             followerRoom()));
                ML_CHECK(cudaMemcpyAsync(reinterpret_cast<void*>(output.ptr), reinterpret_cast<const void*>(layer.output.data), count * 4 * sizeof(float),
                                         cudaMemcpyDeviceToDevice, nullptr));
                return;
            }
            ML_CHECK(optixDenoiserComputeIntensity(denoiser, nullptr, &layer.input, denoiserIntensity.ptr,
                denoiserScratch.ptr, denoiserScratchBytes));
            ML_CHECK(optixDenoiserInvoke(denoiser, nullptr, &denoiserParams, denoiserState.ptr, denoiserSizes.stateSizeInBytes,
                &guides, &layer, 1, 0, 0, denoiserScratch.ptr, denoiserScratchBytes));
        };
        std::vector<float> flakesDone;
        if (!flakeLight.empty()) {
            // The flakes' light on its own first, as the rest is (by the surface colour where the light alone is denoised).
            std::vector<float> own = flakeLight;
            if (alone)
                for (size_t i = 0; i < count; ++i)
                    for (int c = 0; c < 3; ++c) own[i * 4 + c] /= std::max(colour[i * 4 + c], 0.0f) + floor;
            flakeRest.upload(own.data(), own.size() * sizeof(float));
            run(flakeRest, denoised);
            flakesDone.resize(count * 4);
            ML_CHECK(cudaMemcpy(flakesDone.data(), reinterpret_cast<void*>(denoised.ptr), flakesDone.size() * sizeof(float), cudaMemcpyDeviceToHost));
            // The picture without them, back where denoise reads it.
            if (!alone) {
                std::vector<float> rest(count * 4);
                ML_CHECK(cudaMemcpy(rest.data(), reinterpret_cast<void*>(beauty.ptr), rest.size() * sizeof(float), cudaMemcpyDeviceToHost));
                for (size_t i = 0; i < count; ++i)
                    for (int c = 0; c < 3; ++c) rest[i * 4 + c] -= flakeLight[i * 4 + c];
                flakeRest.upload(rest.data(), rest.size() * sizeof(float));
            }
        }
        const bool spread = card && parted && passing;
        if (spread)
            for (int step : {1, 3}) {
                Buffer &from = step == 1 ? flakeRest : flakesCleaned, &to = step == 1 ? flakesCleaned : flakeRest;
                ML_CHECK(pictures.run(CardPicture::Spread, count, at(from), at(albedo), at(normal), unsigned(params.width), unsigned(count), step, at(to)));
            }
        else if (card && parted) run(flakeRest, flakesCleaned);
        run(alone || (card && parted) ? lighting : flakeLight.empty() ? beauty : flakeRest, denoised);
        if (stepLog().on) ML_CHECK(cudaDeviceSynchronize()), stepLog()("denoised");
        if (card) {
            // By the colour again, and the picture's own detail put back (keepDetail).
            const float most = keptShare();
            const bool detail = !fixedShare && most > 0.0f && !tileNoise.empty() && params.doneColumns;
            if (detail) squareNoise.upload(tileNoise);
            if (alone || detail || parted)
                ML_CHECK(pictures.run(CardPicture::Back, count, at(denoised), alone ? at(albedo) : none, at(beauty), detail ? at(squareNoise) : none, unsigned(params.width),
                                      unsigned(count), CLEAN_TILE, unsigned(params.doneColumns), floor, most, DETAIL_NOISE, parted ? at(flakeMean) : none,
                                      parted ? at(spread ? flakeRest : flakesCleaned) : none, FLAKES_KEPT));
            return;
        }
        if (alone || !flakeLight.empty()) {
            light.resize(count * 4);
            ML_CHECK(cudaMemcpy(light.data(), reinterpret_cast<void*>(denoised.ptr), light.size() * sizeof(float), cudaMemcpyDeviceToHost));
            for (size_t i = 0; i < count; ++i)
                for (int c = 0; c < 3; ++c) {
                    const float by = alone ? std::max(colour[i * 4 + c], 0.0f) + floor : 1.0f;
                    light[i * 4 + c] *= by;
                    if (!flakeLight.empty())
                        light[i * 4 + c] += FLAKES_KEPT * flakeLight[i * 4 + c] + (1.0f - FLAKES_KEPT) * flakesDone[i * 4 + c] * by;
                }
            denoised.upload(light.data(), light.size() * sizeof(float));
            stepLog()("multiplied back");
        }
        if (!fixedShare) keepDetail(count);
    }
    // The noise the picture's own detail may bring back into the denoised one, as the screen shows it: half a step of an
    // 8-bit screen. A tester (2026-11-29): with MoonLightIPR's denoiser on in realtime "the image converges well, but there
    // is still noise leaking into the denoised image": a share of the picture as rendered was kept beside the denoised one
    // by its samples alone (keptShare: half at 256, four fifths from 1024), whatever noise it still had, and glass,
    // caustics and small bright lights keep theirs long after. Now each square keeps keptShare at most, and no more than
    // lets its measured noise (tileNoise) come back as this much; an unmeasured square keeps none.
    static constexpr float DETAIL_NOISE = 0.5f / 255.0f;
    void keepDetail(size_t count) {
        const float most = keptShare();
        if (most <= 0.0f || tileNoise.empty() || !params.doneColumns) return;
        std::vector<float> clean(count * 4), rendered(count * 4);
        ML_CHECK(cudaMemcpy(clean.data(), reinterpret_cast<void*>(denoised.ptr), clean.size() * sizeof(float), cudaMemcpyDeviceToHost));
        ML_CHECK(cudaMemcpy(rendered.data(), reinterpret_cast<void*>(beauty.ptr), rendered.size() * sizeof(float), cudaMemcpyDeviceToHost));
        bool any = false;
        for (size_t i = 0; i < count; ++i) {
            const size_t tile = (i / params.width / CLEAN_TILE) * params.doneColumns + (i % params.width) / CLEAN_TILE;
            const float noise = tile < tileNoise.size() ? tileNoise[tile] : -1.0f;
            if (noise < 0.0f) continue;
            const float share = std::min(most, DETAIL_NOISE / std::max(noise, 1e-6f));
            if (share <= 0.0f) continue;
            any = true;
            for (int c = 0; c < 3; ++c) clean[i * 4 + c] += share * (rendered[i * 4 + c] - clean[i * 4 + c]);
        }
        if (any) denoised.upload(clean.data(), clean.size() * sizeof(float));
    }
    // Keep Metallic Flakes: how much of the flakes' light is put back as rendered (the kit's denoising.FLAKES_KEPT).
    static constexpr float FLAKES_KEPT = 0.5f;
    Buffer flakeRest;
    // On the card: the flakes' light as a mean over the samples, that denoised, and the samples each square took.
    Buffer flakeMean, flakesCleaned, squareSamples;
};

Renderer::Renderer(const std::string& ptxPath) : impl(new Impl) {
    ML_CHECK(cudaFree(nullptr));    // creates the CUDA context OptiX attaches to
    if (optixInit() != OPTIX_SUCCESS)
        throw std::runtime_error("OptiX is unavailable; MoonLightIPR needs an NVIDIA RTX driver");
    OptixDeviceContextOptions options = {};
    options.logCallbackFunction = &logCallback;
    options.logCallbackLevel = 2;
    // MOONLIGHTIPR_VALIDATE=1: OptiX checks every launch and says what went wrong, at a cost in speed (a diagnostic,
    // for a crash on a card that is not here to test on).
    if (const char* validate = std::getenv("MOONLIGHTIPR_VALIDATE"); validate && *validate && *validate != '0') {
        options.validationMode = OPTIX_DEVICE_CONTEXT_VALIDATION_MODE_ALL;
        options.logCallbackLevel = 4;
        std::cerr << "MoonLightIPR: OptiX validation on (MOONLIGHTIPR_VALIDATE)" << std::endl;
    }
    ML_CHECK(optixDeviceContextCreate(nullptr, &options, &impl->context));
    // Compiled kernels kept in a cache of MoonLightIPR's own, with room for all of them: a kernel takes a minute or more
    // to compile, and in OptiX's shared cache, filled by MoonRay's XPU mode and other programs, they were turned out
    // and compiled again, the session waiting at its start each time. OPTIX_CACHE_PATH, where set, has the last word.
    if (!std::getenv("OPTIX_CACHE_PATH")) {
        if (const char* local = std::getenv("LOCALAPPDATA")) {
            const std::string folder = std::string(local) + "\\MoonRayForModo\\OptixCache";
            std::error_code ignored;
            std::filesystem::create_directories(folder, ignored);
            if (optixDeviceContextSetCacheLocation(impl->context, folder.c_str()) == OPTIX_SUCCESS) {
                optixDeviceContextSetCacheDatabaseSizes(impl->context, size_t(3) << 30, size_t(4) << 30);
                impl->cacheFolder = folder;
            }
        }
    } else {
        impl->cacheFolder = std::getenv("OPTIX_CACHE_PATH");
    }
    impl->kernelPath = ptxPath;
    // No kernel yet: the first scene's materials choose it (setMaterials, specialize), and only that one is compiled.
    // Begun on the plain kernel, a scene with subsurface scattering, fog or the like waited for that one to compile
    // (a minute the first time) and then for its own. A launch with no scene yet takes the plain one (ready).
    // MoonRay's defaults, including its sample_clamping_value.
    impl->params.maxDepth = 4;
    impl->params.maxDiffuseDepth = impl->params.maxGlossyDepth = 2;
    impl->params.maxMirrorDepth = 4;
    impl->params.maxSubsurface = 1;
    impl->params.maxVolumeDepth = 1;
    impl->params.sampleClamp = 10.0f;
    impl->params.sampleClampDepth = 1;
    impl->params.volumeAttenuation = impl->params.volumeContribution = 0.65f;
    impl->params.volumePhaseAttenuation = 0.5f;
    {
        // On unless the variable is 0, as MoonRay reads it (the kit sets it from its preference, on by default).
        const char* toon = std::getenv("MOONRAY_MODO_TOON_TERMINATOR");
        impl->params.toonTerminator = !toon || toon[0] != '0';
        // Glass in alpha (tools/port_glass_alpha.py): likewise on unless the variable is 0.
        const char* glass = std::getenv("MOONRAY_MODO_GLASS_ALPHA");
        impl->params.glassAlpha = !glass || glass[0] != '0';
        // Thin glass in shadows (tools/port_thin_glass_shadows.py): likewise.
        const char* thin = std::getenv("MOONRAY_MODO_THIN_GLASS_SHADOWS");
        impl->params.thinGlassShadows = !thin || thin[0] != '0';
        // Smooth glass past Total bounces (tools/port_mirror_outside_total.py): likewise.
        const char* mirror = std::getenv("MOONRAY_MODO_MIRROR_OUTSIDE_TOTAL");
        impl->params.mirrorOutsideTotal = !mirror || mirror[0] != '0';
    }
    std::vector<float> albedo = albedoTable(false);
    const std::vector<float> beckmann = albedoTable(true);
    albedo.insert(albedo.end(), beckmann.begin(), beckmann.end());
    impl->albedoTables.upload(albedo);
    impl->params.albedo2 = impl->albedoTables.ptr;
    setEnvironment(Environment());
}

Renderer::~Renderer() = default;

// Whether a mesh is open: an edge that one triangle alone borders, its vertices told apart by place (a vertex split at a
// UV seam or a hard edge opens nothing). With MOONRAY_MODO_OPEN_MESH_REFRACTION on (unset is on), as MoonRay's Source
// Override (tools/port_open_mesh_refraction.py) and XPU2 (cpu::openSurface) have it.
static bool openSurfaceOf(const float* positions, size_t vertexCount, const uint32_t* indices, size_t triangleCount) {
    static const bool on = [] {
        const char* value = std::getenv("MOONRAY_MODO_OPEN_MESH_REFRACTION");
        return !value || value[0] != '0';
    }();
    if (!on || !positions || !indices) return false;
    struct Key {
        uint32_t x, y, z;
        bool operator==(const Key& o) const { return x == o.x && y == o.y && z == o.z; }
    };
    struct Hash {
        size_t operator()(const Key& k) const {
            return size_t(k.x) * 0x9E3779B97F4A7C15ull ^ size_t(k.y) * 0xC2B2AE3D27D4EB4Full ^ size_t(k.z) * 0x165667B19E3779F9ull;
        }
    };
    std::unordered_map<Key, uint32_t, Hash> places;
    places.reserve(vertexCount);
    std::vector<uint32_t> canon(vertexCount);
    for (size_t i = 0; i < vertexCount; ++i) {
        Key k;
        std::memcpy(&k, positions + 3 * i, sizeof(k));
        canon[i] = places.emplace(k, uint32_t(places.size())).first->second;
    }
    std::unordered_map<uint64_t, uint32_t> edges;
    edges.reserve(triangleCount * 2);
    for (size_t t = 0; t < triangleCount; ++t) {
        const uint32_t v[3] = {canon[indices[3 * t]], canon[indices[3 * t + 1]], canon[indices[3 * t + 2]]};
        if (v[0] == v[1] || v[1] == v[2] || v[0] == v[2]) continue;  // degenerate: no edge of the surface
        for (int e = 0; e < 3; ++e) {
            const uint32_t a = v[e], b = v[(e + 1) % 3];
            ++edges[(uint64_t(std::min(a, b)) << 32) | std::max(a, b)];
        }
    }
    bool open = false;
    for (const auto& e : edges)
        if (e.second == 1) { open = true; break; }
    if (!open) return false;
    // A sheet, not a solid with a hole (a glass ball open at its poles, a room missing a wall): what it encloses about its
    // vertices' middle, against its area^1.5, under 0.04 (a flat sheet 0, a strip curved 30 degrees 0.02, a ball 0.094).
    double c[3] = {0, 0, 0};
    for (size_t i = 0; i < vertexCount; ++i)
        for (int k = 0; k < 3; ++k) c[k] += positions[3 * i + k];
    for (double& x : c) x /= double(vertexCount);
    double volume = 0, area = 0;
    for (size_t t = 0; t < triangleCount; ++t) {
        double q[3][3];
        for (int k = 0; k < 3; ++k)
            for (int j = 0; j < 3; ++j) q[k][j] = positions[3 * indices[3 * t + k] + j] - c[j];
        const double *a = q[0], *b = q[1], *d = q[2];
        volume += (a[0] * (b[1] * d[2] - b[2] * d[1]) + a[1] * (b[2] * d[0] - b[0] * d[2]) + a[2] * (b[0] * d[1] - b[1] * d[0])) / 6.0;
        const double e[3] = {b[0] - a[0], b[1] - a[1], b[2] - a[2]}, g[3] = {d[0] - a[0], d[1] - a[1], d[2] - a[2]};
        const double x = e[1] * g[2] - e[2] * g[1], y = e[2] * g[0] - e[0] * g[2], z = e[0] * g[1] - e[1] * g[0];
        area += 0.5 * std::sqrt(x * x + y * y + z * z);
    }
    return area > 0 && std::fabs(volume) < 0.04 * area * std::sqrt(area);
}

// A mesh's points, its triangles and all else it is described by, on the card. Throws where they do not hold together.
static void fill(Mesh* mesh, const MeshDesc& desc) {
    if (!desc.positions || !desc.indices || !desc.vertexCount || !desc.triangleCount)
        throw std::runtime_error("MoonLightIPR mesh needs positions and triangle indices");
    if (desc.vertexCount > 0xffffffffu || desc.triangleCount > 0xffffffffu)
        throw std::runtime_error("MoonLightIPR mesh is too large");
    for (size_t i = 0; i < desc.triangleCount * 3; ++i)
        if (desc.indices[i] >= desc.vertexCount) throw std::runtime_error("MoonLightIPR mesh index is out of range");

    mesh->centreOn(desc.positions, desc.vertexCount);
    mesh->positions.upload(desc.positions, desc.vertexCount * 3 * sizeof(float));
    if (desc.restPositions) mesh->rest.upload(desc.restPositions, desc.vertexCount * 3 * sizeof(float));
    mesh->indices.upload(desc.indices, desc.triangleCount * 3 * sizeof(uint32_t));
    mesh->openSurface = openSurfaceOf(desc.positions, desc.vertexCount, desc.indices, desc.triangleCount);
    if (desc.normals) mesh->normals.upload(desc.normals, desc.vertexCount * 3 * sizeof(float));
    if (desc.materialIds) {
        mesh->materialIds.upload(desc.materialIds, desc.triangleCount * sizeof(uint32_t));
        mesh->ownsMaterials = true;
        mesh->maxMaterial = *std::max_element(desc.materialIds, desc.materialIds + desc.triangleCount);
        if (mesh->maxMaterial < (1u << 20)) {
            std::vector<char> found(size_t(mesh->maxMaterial) + 1, 0);
            for (size_t t = 0; t < desc.triangleCount; ++t) found[desc.materialIds[t]] = 1;
            for (uint32_t m = 0; m <= mesh->maxMaterial; ++m)
                if (found[m]) mesh->worn.push_back(m);
        } else {
            mesh->worn.push_back(mesh->maxMaterial);    // (no such material: validate says so)
        }
    }
    mesh->triangleCount = uint32_t(desc.triangleCount);
    mesh->vertexCount = desc.vertexCount;
    if (desc.triangleCount <= HOST_MESH_TRIANGLES) {
        mesh->hostPositions.assign(desc.positions, desc.positions + desc.vertexCount * 3);
        mesh->hostIndices.assign(desc.indices, desc.indices + desc.triangleCount * 3);
    }
    if (desc.closePositions) {
        mesh->open.assign(desc.positions, desc.positions + desc.vertexCount * 3);
        mesh->close.assign(desc.closePositions, desc.closePositions + desc.vertexCount * 3);
        std::vector<float> moves(mesh->open.size());
        for (size_t i = 0; i < moves.size(); ++i) moves[i] = mesh->close[i] - mesh->open[i];
        mesh->motion.upload(moves);
    }
    if (desc.uvSetCount) {
        const size_t perSet = desc.triangleCount * 6;
        std::vector<float> all(perSet * desc.uvSetCount);
        for (size_t set = 0; set < desc.uvSetCount; ++set)
            std::copy(desc.uvSets[set], desc.uvSets[set] + perSet, all.begin() + set * perSet);
        mesh->uvs.upload(all);
        mesh->uvSetCount = uint32_t(desc.uvSetCount);
    }
}

uint32_t Renderer::addMesh(const MeshDesc& desc) {
    auto mesh = std::make_unique<Mesh>();
    fill(mesh.get(), desc);
    impl->buildMesh(*mesh, desc.vertexCount, desc.triangleCount);
    const uint32_t index = impl->keep(std::move(mesh));
    impl->uploadMeshTable();
    impl->restart();
    return index;
}

uint32_t Renderer::passingMesh(const MeshDesc& desc, uint32_t index) {
    if (desc.closePositions) throw std::runtime_error("MoonLightIPR mesh of a step changes its shape while the shutter is open");
    if (index == NO_MESH) index = impl->keep(std::make_unique<Mesh>());
    else if (index >= impl->meshes.size() || !impl->meshes[index]) throw std::runtime_error("MoonLightIPR mesh does not exist");
    Mesh& mesh = *impl->meshes[index];
    // What the one before it had and this one has not is not its own.
    if (!desc.normals) mesh.normals.release();
    if (!desc.restPositions) mesh.rest.release();
    if (!desc.materialIds) mesh.materialIds.release();
    if (!desc.uvSetCount) mesh.uvs.release();
    mesh.ownsMaterials = false;
    mesh.maxMaterial = 0;
    mesh.worn.clear();
    mesh.uvSetCount = 0;
    fill(&mesh, desc);
    impl->buildMesh(mesh, desc.vertexCount, desc.triangleCount, false, true);
    impl->tableStale = true;
    impl->restart();
    return index;
}

uint32_t Renderer::addCurves(const CurveDesc& desc) {
    if (!desc.positions || !desc.radii || !desc.segments || !desc.pointCount || !desc.segmentCount)
        throw std::runtime_error("MoonLightIPR curves need control points, radii and segments");
    if (desc.pointCount > 0xffffffffu || desc.segmentCount > 0xffffffffu) throw std::runtime_error("MoonLightIPR curves are too large");
    for (size_t i = 0; i < desc.segmentCount; ++i)
        if (size_t(desc.segments[i]) + (desc.linear ? 2 : 4) > desc.pointCount) throw std::runtime_error("MoonLightIPR curve segment is out of range");
    for (size_t i = 0; i < desc.pointCount; ++i)
        if (!(desc.radii[i] >= 0.0f) || !std::isfinite(desc.radii[i])) throw std::runtime_error("MoonLightIPR curve radius is invalid");
    auto mesh = std::make_unique<Mesh>();
    mesh->curves = true;
    mesh->centreOn(desc.positions, desc.pointCount);
    mesh->linear = desc.linear;
    mesh->ribbon = desc.ribbon;
    if (desc.strands) mesh->normals.upload(desc.strands, desc.pointCount * 3 * sizeof(float));
    if (desc.closePositions) {
        mesh->open.assign(desc.positions, desc.positions + desc.pointCount * 3);
        mesh->close.assign(desc.closePositions, desc.closePositions + desc.pointCount * 3);
    }
    mesh->positions.upload(desc.positions, desc.pointCount * 3 * sizeof(float));
    mesh->widths.upload(desc.radii, desc.pointCount * sizeof(float));
    mesh->indices.upload(desc.segments, desc.segmentCount * sizeof(uint32_t));
    if (desc.uvs) {
        mesh->uvs.upload(desc.uvs, desc.pointCount * 2 * sizeof(float));
        mesh->uvSetCount = 1;
    }
    mesh->triangleCount = uint32_t(desc.segmentCount);
    mesh->vertexCount = desc.pointCount;
    impl->buildMesh(*mesh, desc.pointCount, desc.segmentCount);
    const uint32_t index = impl->keep(std::move(mesh));
    impl->uploadMeshTable();
    impl->restart();
    return index;
}

void Renderer::removeMesh(uint32_t mesh) {
    if (mesh >= impl->meshes.size() || !impl->meshes[mesh]) throw std::runtime_error("MoonLightIPR mesh does not exist");
    for (const Instance& instance : impl->instances)
        if (instance.mesh == mesh) throw std::runtime_error("MoonLightIPR mesh is still instanced");
    ML_CHECK(cudaDeviceSynchronize());  // a queued launch may still read its buffers
    impl->meshes[mesh].reset();
    impl->uploadMeshTable();
}

void Renderer::setInstances(const Instance* instances, size_t count) {
    impl->place(instances, count);
    impl->buildInstances();
}

void Renderer::setInstances(const Instance* instances, size_t count, const std::string& booleans) {
    impl->place(instances, count);
    setBooleans(booleans);
    impl->solidStale = true;    // (laid out once they are looked through: Impl::validate)
}

void Renderer::setMeshUvSlots(uint32_t mesh, const int32_t slots[UV_SLOT_COUNT]) {
    if (mesh >= impl->meshes.size() || !impl->meshes[mesh]) throw std::runtime_error("MoonLightIPR mesh does not exist");
    static_assert(UV_SLOT_COUNT == UV_SLOTS, "the scene's coordinate slots are the kernel's");
    if (std::equal(slots, slots + UV_SLOTS, impl->meshes[mesh]->uvSlots.begin())) return;
    std::copy(slots, slots + UV_SLOTS, impl->meshes[mesh]->uvSlots.begin());
    impl->uploadMeshTable();
    impl->restart();
}

namespace {

uint16_t toHalf(float value) {
    uint32_t bits;
    std::memcpy(&bits, &value, 4);
    const uint32_t sign = (bits >> 16) & 0x8000u;
    const int32_t exponent = int32_t((bits >> 23) & 0xffu) - 127 + 15;
    uint32_t mantissa = bits & 0x7fffffu;
    if (((bits >> 23) & 0xffu) == 0xffu) return uint16_t(sign | 0x7c00u | (mantissa ? 0x200u : 0u));   // not a number, or infinite
    if (exponent >= 31) return uint16_t(sign | 0x7c00u);                                               // too large: infinite
    if (exponent <= 0) {
        if (exponent < -10) return uint16_t(sign);                                                     // too small: nothing
        mantissa |= 0x800000u;
        const uint32_t shift = uint32_t(14 - exponent);
        uint32_t half = mantissa >> shift;
        if ((mantissa >> (shift - 1)) & 1u) ++half;                                                    // rounded
        return uint16_t(sign | half);
    }
    uint32_t half = sign | (uint32_t(exponent) << 10) | (mantissa >> 13);
    if (mantissa & 0x1000u) ++half;                                                                    // rounded
    return uint16_t(half);
}

float fromSrgb(float c) { return c <= 0.04045f ? c / 12.92f : std::pow((c + 0.055f) / 1.055f, 2.4f); }
float toSrgb(float c) { return c <= 0.0031308f ? c * 12.92f : 1.055f * std::pow(c, 1.0f / 2.4f) - 0.055f; }

// A picture of four floats a texel, halved across and down, each texel the mean of the four (or two, at an odd edge)
// it covers.
void halve(std::vector<float>& rgba, uint32_t& width, uint32_t& height) {
    const uint32_t w = std::max(1u, width / 2), h = std::max(1u, height / 2);
    std::vector<float> out(size_t(w) * h * 4);
    for (uint32_t y = 0; y < h; ++y)
        for (uint32_t x = 0; x < w; ++x) {
            float sum[4] = {0, 0, 0, 0};
            int count = 0;
            for (uint32_t dy = 0; dy < 2; ++dy)
                for (uint32_t dx = 0; dx < 2; ++dx) {
                    const uint32_t sx = std::min(width - 1, x * 2 + dx), sy = std::min(height - 1, y * 2 + dy);
                    const float* in = &rgba[(size_t(sy) * width + sx) * 4];
                    for (int c = 0; c < 4; ++c) sum[c] += in[c];
                    ++count;
                }
            for (int c = 0; c < 4; ++c) out[(size_t(y) * w + x) * 4 + c] = sum[c] / float(count);
        }
    rgba.swap(out);
    width = w;
    height = h;
}

}

// A prepared texture on the card: its levels in one mipmapped array (or a plain one, for a single level), read with
// filtering within each level and between them, compressed blocks decoded by the card as they are read.
std::unique_ptr<Texture> uploadPrepared(const PreparedTexture& prepared, const TextureDesc& desc) {
    if (prepared.levels.empty() || !prepared.width || !prepared.height)
        throw std::runtime_error("MoonLightIPR texture was prepared empty");
    auto texture = std::make_unique<Texture>();
    cudaChannelFormatDesc format;
    switch (prepared.format) {
    case PreparedTexture::Halves: format = cudaCreateChannelDesc(16, 16, 16, 16, cudaChannelFormatKindFloat); break;
    case PreparedTexture::BC7:
        format = prepared.srgb ? cudaCreateChannelDesc<cudaChannelFormatKindUnsignedBlockCompressed7SRGB>()
                               : cudaCreateChannelDesc<cudaChannelFormatKindUnsignedBlockCompressed7>();
        break;
    case PreparedTexture::BC6H: format = cudaCreateChannelDesc<cudaChannelFormatKindUnsignedBlockCompressed6H>(); break;
    default: format = cudaCreateChannelDesc(8, 8, 8, 8, cudaChannelFormatKindUnsigned); break;
    }
    const bool blocks = prepared.format == PreparedTexture::BC7 || prepared.format == PreparedTexture::BC6H;
    // A row of a level as the copy counts it: of blocks, for a compressed one, four texel rows at a time.
    const auto copy = [&](cudaArray_t to, uint32_t level) {
        const uint32_t w = std::max(1u, prepared.width >> level), h = std::max(1u, prepared.height >> level);
        const size_t rowBytes = blocks ? size_t(w / 4) * 16 : size_t(w) * (prepared.format == PreparedTexture::Halves ? 8 : 4);
        const size_t rows = blocks ? h / 4 : h;
        if (prepared.levels[level].size() != rowBytes * rows) throw std::runtime_error("MoonLightIPR texture level is the wrong size");
        ML_CHECK(cudaMemcpy2DToArray(to, 0, 0, prepared.levels[level].data(), rowBytes, rowBytes, rows, cudaMemcpyHostToDevice));
    };
    cudaResourceDesc resource = {};
    const uint32_t levels = uint32_t(prepared.levels.size());
    if (levels == 1) {
        ML_CHECK(cudaMallocArray(&texture->array, &format, prepared.width, prepared.height));
        copy(texture->array, 0);
        resource.resType = cudaResourceTypeArray;
        resource.res.array.array = texture->array;
    } else {
        ML_CHECK(cudaMallocMipmappedArray(&texture->mipmapped, &format, make_cudaExtent(prepared.width, prepared.height, 0), levels));
        for (uint32_t level = 0; level < levels; ++level) {
            cudaArray_t array = nullptr;
            ML_CHECK(cudaGetMipmappedArrayLevel(&array, texture->mipmapped, level));
            copy(array, level);
        }
        resource.resType = cudaResourceTypeMipmappedArray;
        resource.res.mipmap.mipmap = texture->mipmapped;
    }
    const cudaTextureAddressMode modes[] = {cudaAddressModeWrap, cudaAddressModeClamp, cudaAddressModeMirror, cudaAddressModeBorder};
    cudaTextureDesc sampling = {};
    sampling.addressMode[0] = modes[std::min<uint32_t>(desc.wrapU, 3)];
    sampling.addressMode[1] = modes[std::min<uint32_t>(desc.wrapV, 3)];
    sampling.filterMode = cudaFilterModeLinear;
    const bool floats = prepared.format == PreparedTexture::Halves || prepared.format == PreparedTexture::BC6H;
    sampling.readMode = floats ? cudaReadModeElementType : cudaReadModeNormalizedFloat;
    sampling.normalizedCoords = 1;
    sampling.sRGB = prepared.srgb;
    sampling.mipmapFilterMode = cudaFilterModeLinear;
    sampling.minMipmapLevelClamp = 0.0f;
    sampling.maxMipmapLevelClamp = float(levels - 1);
    ML_CHECK(cudaCreateTextureObject(&texture->object, &resource, &sampling, nullptr));
    texture->gridWidth = prepared.gridWidth;
    texture->gridHeight = prepared.gridHeight;
    texture->brightness = prepared.brightness;
    return texture;
}

uint32_t Renderer::addTexture(const TextureDesc& desc) {
    std::unique_ptr<Texture> texture;
    if (!desc.hostResident) {
        // On the card: as it was prepared, or prepared now as it is (one level, uncompressed).
        if (desc.prepared) texture = uploadPrepared(*desc.prepared, desc);
        else texture = uploadPrepared(prepareTexture(desc, false, false), desc);
        auto slot = std::find(impl->textures.begin(), impl->textures.end(), nullptr);
        if (slot == impl->textures.end()) slot = impl->textures.emplace(slot);
        *slot = std::move(texture);
        return uint32_t(slot - impl->textures.begin());
    }
    if (!desc.pixels || !desc.width || !desc.height || desc.width > 16384 || desc.height > 16384)
        throw std::runtime_error("MoonLightIPR texture has no pixels or is too large");
    texture = std::make_unique<Texture>();
    // What the card is given: the picture as it is, or halved to its size limit, with a picture of high dynamic range
    // as halves. Bytes are halved as light, from sRGB where they are sRGB, so that a smaller picture is not darker.
    uint32_t width = desc.width, height = desc.height;
    std::vector<unsigned char> bytes;
    std::vector<uint16_t> halves;
    const bool smaller = desc.maxSize && std::max(width, height) > desc.maxSize;
    if (desc.floatData || smaller) {
        std::vector<float> rgba(size_t(width) * height * 4);
        for (size_t i = 0; i < rgba.size(); ++i) {
            if (desc.floatData) rgba[i] = static_cast<const float*>(desc.pixels)[i];
            else {
                const float v = static_cast<const unsigned char*>(desc.pixels)[i] / 255.0f;
                rgba[i] = desc.srgb && (i % 4) != 3 ? fromSrgb(v) : v;
            }
        }
        while (desc.maxSize && std::max(width, height) > desc.maxSize) halve(rgba, width, height);
        if (desc.floatData) {
            halves.resize(rgba.size());
            for (size_t i = 0; i < rgba.size(); ++i) halves[i] = toHalf(rgba[i]);
        } else {
            bytes.resize(rgba.size());
            for (size_t i = 0; i < rgba.size(); ++i) {
                const float v = desc.srgb && (i % 4) != 3 ? toSrgb(rgba[i]) : rgba[i];
                bytes[i] = static_cast<unsigned char>(std::lround(std::min(1.0f, std::max(0.0f, v)) * 255.0f));
            }
        }
    }
    const void* uploaded = desc.floatData ? static_cast<const void*>(halves.data()) : (bytes.empty() ? desc.pixels : bytes.data());
    const size_t rowBytes = size_t(width) * (desc.floatData ? 8 : 4);
    {
        // Out of core: the texels in pinned memory of the computer's, mapped for the card, which its texture unit reads
        // across the bus as it reads a picture of its own (filtered, wrapped and decoded alike): the kernel does not
        // know the difference. Rows are spaced as the card's texture unit needs them.
        int device = 0, alignment = 32;
        cudaGetDevice(&device);
        cudaDeviceGetAttribute(&alignment, cudaDevAttrTexturePitchAlignment, device);
        const size_t pitch = (rowBytes + size_t(alignment) - 1) / size_t(alignment) * size_t(alignment);
        texture->hostBytes = pitch * height;
        ML_CHECK(cudaHostAlloc(&texture->host, texture->hostBytes, cudaHostAllocMapped | cudaHostAllocPortable));
        for (uint32_t y = 0; y < height; ++y)
            std::memcpy(static_cast<char*>(texture->host) + pitch * y, static_cast<const char*>(uploaded) + rowBytes * y, rowBytes);
        void* onCard = nullptr;
        ML_CHECK(cudaHostGetDevicePointer(&onCard, texture->host, 0));
        cudaResourceDesc resource = {};
        resource.resType = cudaResourceTypePitch2D;
        resource.res.pitch2D.devPtr = onCard;
        resource.res.pitch2D.desc = desc.floatData ? cudaCreateChannelDesc(16, 16, 16, 16, cudaChannelFormatKindFloat)
                                                   : cudaCreateChannelDesc(8, 8, 8, 8, cudaChannelFormatKindUnsigned);
        resource.res.pitch2D.width = width;
        resource.res.pitch2D.height = height;
        resource.res.pitch2D.pitchInBytes = pitch;
        const cudaTextureAddressMode modes[] = {cudaAddressModeWrap, cudaAddressModeClamp, cudaAddressModeMirror, cudaAddressModeBorder};
        cudaTextureDesc sampling = {};
        sampling.addressMode[0] = modes[std::min<uint32_t>(desc.wrapU, 3)];
        sampling.addressMode[1] = modes[std::min<uint32_t>(desc.wrapV, 3)];
        sampling.filterMode = cudaFilterModeLinear;
        sampling.readMode = desc.floatData ? cudaReadModeElementType : cudaReadModeNormalizedFloat;
        sampling.normalizedCoords = 1;
        sampling.sRGB = desc.srgb && !desc.floatData;
        ML_CHECK(cudaCreateTextureObject(&texture->object, &resource, &sampling, nullptr));
    }
    texture->gridWidth = std::min<uint32_t>(desc.width, 64);
    texture->gridHeight = std::min<uint32_t>(desc.height, 64);
    texture->brightness.assign(size_t(texture->gridWidth) * texture->gridHeight, 0.0f);
    for (uint32_t y = 0; y < desc.height; ++y)
        for (uint32_t x = 0; x < desc.width; ++x) {
            const size_t i = (size_t(y) * desc.width + x) * 4;
            float rgb[3];
            for (int c = 0; c < 3; ++c)
                rgb[c] = desc.floatData ? static_cast<const float*>(desc.pixels)[i + c] : static_cast<const unsigned char*>(desc.pixels)[i + c] / 255.0f;
            const float value = 0.2126f * rgb[0] + 0.7152f * rgb[1] + 0.0722f * rgb[2];
            if (std::isfinite(value) && value > 0.0f)
                texture->brightness[size_t(uint64_t(y) * texture->gridHeight / desc.height) * texture->gridWidth + size_t(uint64_t(x) * texture->gridWidth / desc.width)] += value;
        }
    auto slot = std::find(impl->textures.begin(), impl->textures.end(), nullptr);
    if (slot == impl->textures.end()) slot = impl->textures.emplace(slot);
    *slot = std::move(texture);
    return uint32_t(slot - impl->textures.begin());
}

uint32_t Renderer::addGrid(const GridDesc& desc) {
    const size_t count = size_t(desc.counts[0]) * desc.counts[1] * desc.counts[2];
    if (!desc.values || !count || desc.counts[0] > 2048 || desc.counts[1] > 2048 || desc.counts[2] > 2048)
        throw std::runtime_error("MoonLightIPR grid has no values or is too large");
    auto grid = std::make_unique<Texture>();
    const bool colours = desc.channels == 4;
    const cudaChannelFormatDesc format = cudaCreateChannelDesc(32, colours ? 32 : 0, colours ? 32 : 0, colours ? 32 : 0, cudaChannelFormatKindFloat);
    const cudaExtent extent = make_cudaExtent(desc.counts[0], desc.counts[1], desc.counts[2]);
    ML_CHECK(cudaMalloc3DArray(&grid->array, &format, extent));
    cudaMemcpy3DParms copy = {};
    copy.srcPtr = make_cudaPitchedPtr(const_cast<float*>(desc.values), desc.counts[0] * sizeof(float) * (colours ? 4 : 1), desc.counts[0], desc.counts[1]);
    copy.dstArray = grid->array;
    copy.extent = extent;
    copy.kind = cudaMemcpyHostToDevice;
    ML_CHECK(cudaMemcpy3D(&copy));
    cudaResourceDesc resource = {};
    resource.resType = cudaResourceTypeArray;
    resource.res.array.array = grid->array;
    cudaTextureDesc sampling = {};
    // Outside the grid there is no fog.
    for (int axis = 0; axis < 3; ++axis) sampling.addressMode[axis] = cudaAddressModeBorder;
    sampling.filterMode = cudaFilterModeLinear;
    sampling.readMode = cudaReadModeElementType;
    sampling.normalizedCoords = 1;
    ML_CHECK(cudaCreateTextureObject(&grid->object, &resource, &sampling, nullptr));
    auto slot = std::find(impl->grids.begin(), impl->grids.end(), nullptr);
    if (slot == impl->grids.end()) { slot = impl->grids.emplace(slot); impl->gridPeaks.push_back(0.0f); }
    *slot = std::move(grid);
    // A grid of colours is told from one of numbers by a peak below nothing: the two are read differently on the GPU.
    impl->gridPeaks[slot - impl->grids.begin()] = colours ? -1.0f : std::max(desc.peak, 0.0f);
    return uint32_t(slot - impl->grids.begin());
}

void Renderer::removeGrid(uint32_t grid) {
    if (grid >= impl->grids.size() || !impl->grids[grid]) throw std::runtime_error("MoonLightIPR grid does not exist");
    if (std::find(impl->volumeGrids.begin(), impl->volumeGrids.end(), int32_t(grid)) != impl->volumeGrids.end()
        || std::find(impl->lightGrids.begin(), impl->lightGrids.end(), int32_t(grid)) != impl->lightGrids.end())
        throw std::runtime_error("MoonLightIPR grid is still used by a material");
    ML_CHECK(cudaDeviceSynchronize());
    impl->grids[grid].reset();
}

void Renderer::removeTexture(uint32_t texture) {
    if (texture >= impl->textures.size() || !impl->textures[texture]) throw std::runtime_error("MoonLightIPR texture does not exist");
    if (std::find(impl->layerTextures.begin(), impl->layerTextures.end(), int32_t(texture)) != impl->layerTextures.end()
        || std::find(impl->lightTextures.begin(), impl->lightTextures.end(), int32_t(texture)) != impl->lightTextures.end()
        || std::find(impl->distantTextures.begin(), impl->distantTextures.end(), int32_t(texture)) != impl->distantTextures.end())
        throw std::runtime_error("MoonLightIPR texture is still used by a material or a light");
    ML_CHECK(cudaDeviceSynchronize());  // a queued launch may still sample it
    impl->textures[texture].reset();
}

void Renderer::setMaterials(const Material* materials, size_t count, const Layer* layers, size_t layerCount,
                            const int32_t* tiles, size_t tileCount) {
    // The kernel for what these materials use: without the code of the heavy features none of them has.
    unsigned features = 0;
    for (size_t i = 0; i < count; ++i) {
        const Material& m = materials[i];
        if (m.volume) features |= FEATURE_FOG;
        if (m.hair) features |= FEATURE_HAIR;
        if (m.subsurface > 0.0f && m.subsurfaceRadius > 0.0f) features |= FEATURE_SUBSURFACE;
        if (m.toonDiffuse || m.toonSpecular) features |= FEATURE_TOON;
        if (m.fuzz > 0.0f) features |= FEATURE_FUZZ;
        if (m.iridescent && m.iridescenceStrength > 0.0f && !m.hair && !m.volume) features |= FEATURE_IRIDESCENCE;
        // MoonRay's glitter shares iridescence's kernels (FEATURE_IRIDESCENCE, "special paint lobes").
        if (m.glitter && m.glitterMask > 0.0f && !m.hair && !m.volume) features |= FEATURE_IRIDESCENCE;
    }
    for (size_t i = 0; i < layerCount; ++i) {
        if (layers[i].channel == CHANNEL_SUBSURFACE || layers[i].channel == CHANNEL_SUBSURFACE_COLOR) features |= FEATURE_SUBSURFACE;
        if (layers[i].flags & LAYER_PROCEDURAL) features |= FEATURE_PROCEDURAL;
    }
    impl->specialize(features);
    std::vector<DeviceMaterial> table(count);
    impl->materialVolume.assign(count, -1);
    std::transform(materials, materials + count, table.begin(), toDevice);
    std::vector<DeviceHair> hairs;
    for (size_t i = 0; i < count; ++i) {
        if (!materials[i].hair) continue;
        table[i].flags |= MATERIAL_HAIR;
        table[i].hair = unsigned(hairs.size());
        hairs.push_back(toDeviceHair(materials[i]));
    }
    impl->hairTable.upload(hairs);
    impl->params.hairs = impl->hairTable.ptr;
    // Toon materials: their ramps, by the same number a hair or a fog would have had.
    std::vector<DeviceToon> toons;
    for (size_t i = 0; i < count; ++i) {
        const Material& m = materials[i];
        const size_t first = TOON_STEPS * 4 + 8 + 8, extra = TOON_STEPS + 8 + 5;
        if (m.hair || m.volume || !(m.toonDiffuse || m.toonSpecular) || m.toon.size() != first + m.toonMore * extra) continue;
        // A highlight's numbers: its ramp's input scale, intensity, Fresnel blend, tint, normalization, then what it is
        // (a surface's or a hair fibre's), its roughness, whether its Fresnel is glass's, and the roughness it dims
        // what is under it with, and its ramp's value past its end.
        auto highlight = [](DeviceToon& d, const float* ramp, const float* numbers, const float* kind) {
            std::copy(ramp, ramp + TOON_STEPS, d.specular);
            d.specularScale = std::max(numbers[1], 1e-4f);
            d.intensity = numbers[2];
            d.blend = std::clamp(numbers[3], 0.0f, 1.0f);
            std::copy(numbers + 4, numbers + 7, d.tint);
            d.level = numbers[7];
            d.model = kind[0] > 0.5f ? TOON_HAIR : TOON_SURFACE;
            // MoonRay's HairUtil: a roughness as the variance of the reflection along the fibre.
            const float r = std::clamp(kind[1], 0.01f, 0.999f);
            const float root = 0.726f * r + 0.812f * r * r + 3.7f * std::pow(r, 20.0f);
            d.variance = root * root;
            d.plain = kind[2] > 0.5f ? 1u : 0u;
            const float smooth = 1.0f - kind[3] * kind[3];
            d.underBlend = std::clamp(1.0f - smooth * smooth * smooth, 0.0f, 1.0f);
            d.specularBeyond = kind[4];
        };
        DeviceToon d{};
        std::copy(m.toon.begin(), m.toon.begin() + TOON_STEPS * 3, d.diffuse);
        const float* numbers = m.toon.data() + TOON_STEPS * 4;
        d.diffuseScale = std::max(numbers[0], 1e-4f);
        std::copy(numbers + 8, numbers + 11, d.diffuseBeyond);
        highlight(d, m.toon.data() + TOON_STEPS * 3, numbers, numbers + 11);
        d.more = m.toonMore;
        table[i].flags |= (m.toonDiffuse ? MATERIAL_TOON_DIFFUSE : 0) | (m.toonSpecular ? MATERIAL_TOON_SPECULAR : 0);
        table[i].hair = unsigned(toons.size());
        toons.push_back(d);
        // A hair toon's further highlights, straight after its first.
        for (unsigned k = 0; k < m.toonMore; ++k) {
            const float* block = m.toon.data() + first + k * extra;
            DeviceToon e{};
            highlight(e, block, block + TOON_STEPS, block + TOON_STEPS + 8);
            toons.push_back(e);
        }
    }
    impl->toonTable.upload(toons);
    impl->params.toons = impl->toonTable.ptr;
    // MoonRay's iridescence: each material's colours by angle, and the numbers that read them.
    std::vector<DeviceIridescence> iridescences;
    for (size_t i = 0; i < count; ++i) {
        const Material& m = materials[i];
        if (!m.iridescent || m.hair || m.volume || !(m.iridescenceStrength > 0.0f) || m.iridescenceColors.size() != IRIDESCENCE_STEPS * 3) continue;
        DeviceIridescence d{};
        d.strength = std::clamp(m.iridescenceStrength, 0.0f, 1.0f);
        d.exponent = std::max(m.iridescenceExponent, 0.0f);
        d.thickness = std::max(m.iridescenceThickness, 0.0f);
        d.at0 = std::clamp(m.iridescenceAt0, 0.0f, 1.0f);
        d.at90 = std::clamp(m.iridescenceAt90, 0.0f, 1.0f);
        d.coat = m.iridescenceCoat ? 1u : 0u;
        std::copy(m.iridescenceColors.begin(), m.iridescenceColors.end(), d.colors);
        table[i].flags |= MATERIAL_IRIDESCENT;
        table[i].iridescence = unsigned(iridescences.size());
        iridescences.push_back(d);
    }
    // MoonRay's glitter: a record in a slot of the same table after the iridescences, the slot the high half of the
    // material's number there (DeviceGlitter), and its tables, shared by the materials of one seed and randomness.
    std::vector<std::pair<std::pair<int32_t, float>, std::unique_ptr<Buffer>>> glitterTables;
    static_assert(sizeof(DeviceGlitter) <= sizeof(DeviceIridescence), "a glitter record fills one slot of the iridescences' table");
    for (size_t i = 0; i < count; ++i) {
        const Material& m = materials[i];
        if (!m.glitter || m.hair || m.volume || !(m.glitterMask > 0.0f)) continue;
        if (iridescences.size() >= 0xffffu || table[i].iridescence > 0xffffu) break;
        DeviceGlitter g{};
        g.mask = std::clamp(m.glitterMask, 0.0f, 1.0f);
        g.space = m.glitterSpace == GLITTER_OBJECT_SPACE ? GLITTER_OBJECT_SPACE : GLITTER_REFERENCE_SPACE;
        g.compensate = m.glitterCompensate ? 1u : 0u;
        g.approximate = m.glitterApproximate ? 1u : 0u;
        g.additive = m.glitterAdditive ? 1u : 0u;
        g.seed = std::max(m.glitterSeed, 0) % int32_t(GLITTER_TABLE_SIZE);
        g.randomness = 0.6f * std::clamp(m.glitterRandomness, 0.0f, 1.0f);
        g.density = m.glitterDensity;
        g.jitter = m.glitterJitter;
        const float quality = std::clamp(m.glitterLodQuality, 0.0f, 1.0f);
        g.blendStart = int(100 + quality * 800);
        g.blendEnd = std::min(g.blendStart + int(3.0f * float(g.blendStart)), int(GLITTER_MAX_FLAKES));
        for (int k = 0; k < 2; ++k) {
            g.frequency[k] = m.glitterFrequency[k];
            g.size[k] = m.glitterSize[k];
            g.roughness[k] = m.glitterRoughness[k];
        }
        std::copy(m.glitterColor, m.glitterColor + 6, g.color);
        std::copy(m.glitterVariation, m.glitterVariation + 3, g.variation);
        g.coverage = glitter::coverage((g.size[0] * g.frequency[0] + g.size[1] * g.frequency[1]) * g.density);
        glitter::average(g, g.average);
        const std::pair<int32_t, float> key(int32_t(std::max(m.glitterSeed, 0)), g.randomness);
        auto found = std::find_if(glitterTables.begin(), glitterTables.end(), [&](const auto& held) { return held.first == key; });
        if (found == glitterTables.end()) {
            auto kept = std::find_if(impl->glitterTables.begin(), impl->glitterTables.end(), [&](const auto& held) { return held.first == key && held.second; });
            std::unique_ptr<Buffer> buffer;
            if (kept != impl->glitterTables.end()) buffer = std::move(kept->second);
            else {
                buffer = std::make_unique<Buffer>();
                buffer->upload(glitter::tables(key.first, g.randomness));
            }
            glitterTables.emplace_back(key, std::move(buffer));
            found = glitterTables.end() - 1;
        }
        g.tables = found->second->ptr;
        DeviceIridescence slot{};
        std::memcpy(&slot, &g, sizeof(g));
        table[i].flags |= MATERIAL_GLITTER;
        table[i].iridescence = (table[i].flags & MATERIAL_IRIDESCENT ? table[i].iridescence & 0xffffu : 0u) | (unsigned(iridescences.size()) << 16);
        iridescences.push_back(slot);
    }
    impl->glitterTables.swap(glitterTables);
    impl->glitterSlots.clear();
    for (size_t i = 0; i < count; ++i)
        if (table[i].flags & MATERIAL_GLITTER) impl->glitterSlots.push_back(table[i].iridescence >> 16);
    impl->paintSlots = iridescences;
    impl->flakesAt = impl->instancersAt = impl->restsAt = 0;    // the records as packed have none; flakeTarget sets them as the render starts
    impl->iridescenceTable.upload(iridescences);
    impl->params.iridescences = impl->iridescenceTable.ptr;
    std::vector<DeviceVolume> volumes;
    std::vector<int32_t> usedGrids;
    std::vector<rainbow::Mixer> rainMixers;
    std::vector<rainbow::View> rainViews;
    std::vector<rainbow::Overlay> rainOverlays;
    for (size_t i = 0; i < count; ++i) {
        if (!materials[i].volume) continue;
        DeviceVolume fog{};
        for (int c = 0; c < 3; ++c) {
            fog.extinction[c] = std::max(materials[i].volumeExtinction[c], 0.0f);
            // Not held to 1: a fog may scatter more than it stops, as MoonRay's color_mult allows (a Modo Sprite's
            // brightness, particles.SPRITE_BRIGHTNESS).
            fog.albedo[c] = std::max(materials[i].volumeAlbedo[c], 0.0f);
            fog.emission[c] = std::max(materials[i].volumeEmission[c], 0.0f);
        }
        fog.anisotropy = std::clamp(materials[i].volumeAnisotropy, -0.99f, 0.99f);
        fog.switches = materials[i].volumeSwitches;
        if (materials[i].volumeGrid >= 0) {
            const int32_t grid = materials[i].volumeGrid;
            if (size_t(grid) >= impl->grids.size() || !impl->grids[grid] || impl->gridPeaks[grid] < 0.0f) throw std::runtime_error("MoonLightIPR volume refers to a missing grid");
            fog.grid = static_cast<unsigned long long>(impl->grids[grid]->object);
            fog.peak = impl->gridPeaks[grid];
            std::copy(materials[i].volumeRows, materials[i].volumeRows + 12, fog.rows);
            usedGrids.push_back(grid);
            if (materials[i].volumeGlowGrid >= 0) {
                const int32_t glow = materials[i].volumeGlowGrid;
                if (size_t(glow) >= impl->grids.size() || !impl->grids[glow] || impl->gridPeaks[glow] >= 0.0f) throw std::runtime_error("MoonLightIPR volume refers to a missing grid");
                fog.glow = static_cast<unsigned long long>(impl->grids[glow]->object);
                std::copy(materials[i].volumeGlowRows, materials[i].volumeGlowRows + 12, fog.glowRows);
                usedGrids.push_back(glow);
            }
        }
        if (materials[i].volumeRain) {
            // Rain (Rainbows in rain): its drops' table mixed for its rain, as MoonRay's RainVolume mixes it; what of
            // the drops' scattering is their forward peak goes on as it was, so the fog stops that much less.
            static std::mutex tablesLock;
            static std::map<std::string, std::shared_ptr<rainbow::Table>> tables;
            std::shared_ptr<rainbow::Table> held;
            {
                std::lock_guard<std::mutex> guard(tablesLock);
                auto found = tables.find(materials[i].volumeRainbowTable);
                if (found == tables.end()) {
                    auto t = std::make_shared<rainbow::Table>();
                    if (!t->load(materials[i].volumeRainbowTable)) t.reset();
                    found = tables.emplace(materials[i].volumeRainbowTable, t).first;
                }
                held = found->second;
            }
            rainbow::Mixer mixer;
            mixer.bands = int(materials[i].volumeRainBands);
            mixer.bowOnly = (materials[i].volumeRainOverlay & 2u) != 0;  // Hide Drops: the bows' colours alone
            const bool made = held && (materials[i].volumeRainRate > 0.0f ? mixer.makeRain(*held, materials[i].volumeRainRate)
                                                                         : mixer.make(*held, materials[i].volumeDropRadius, materials[i].volumeDropSpread));
            if (made && materials[i].volumeRainOverlay) {
                // An overlay (Infinite Depth, Hide Drops: rainbow/rain_overlay.h): no medium, the bow added along each
                // ray crossing the curtain (kernel.cu).
                rainbow::Overlay o;
                std::copy(materials[i].volumeRainToLocal, materials[i].volumeRainToLocal + 12, o.curtain.toLocal);
                std::copy(materials[i].volumeRainHalf, materials[i].volumeRainHalf + 3, o.curtain.half);
                std::copy(materials[i].volumeRainSunDirection, materials[i].volumeRainSunDirection + 3, o.curtain.sunDirection);
                std::copy(materials[i].volumeRainSun, materials[i].volumeRainSun + 3, o.curtain.sun);
                o.curtain.feather = std::clamp(materials[i].volumeRainFeather, 0.0f, 1.0f);
                o.curtain.infinite = (materials[i].volumeRainOverlay & 1u) ? 1 : 0;
                o.curtain.sigma = (fog.extinction[0] * mixer.keep[0] + fog.extinction[1] * mixer.keep[1] + fog.extinction[2] * mixer.keep[2]) / 3.0f;
                for (int c = 0; c < 3; ++c) fog.extinction[c] = 0.0f, fog.albedo[c] = 0.0f;
                o.view = unsigned(rainViews.size());
                rainViews.push_back(mixer.view());
                rainMixers.push_back(std::move(mixer));
                rainOverlays.push_back(o);
            } else if (made) {
                // Oriented ice crystals (form 'n', dwIceCloud's Crystal Orientation; RainVolume.cc): their phase for the
                // sun's light, before the extinction takes the mix's keep. The scene is in world space, Modo's y up.
                const float plates = std::max(0.0f, materials[i].volumeHaloPlates), columns = std::max(0.0f, materials[i].volumeHaloColumns);
                if (plates + columns > 0.0f && !materials[i].volumeHaloMaps.empty()) {
                    static std::mutex mapsLock;
                    static std::map<std::string, std::shared_ptr<rainbow::HaloMaps>> allMaps;
                    std::shared_ptr<rainbow::HaloMaps> maps;
                    {
                        std::lock_guard<std::mutex> guard(mapsLock);
                        auto found = allMaps.find(materials[i].volumeHaloMaps);
                        if (found == allMaps.end()) {
                            auto m = std::make_shared<rainbow::HaloMaps>();
                            if (!m->load(materials[i].volumeHaloMaps)) m.reset();
                            found = allMaps.emplace(materials[i].volumeHaloMaps, m).first;
                        }
                        maps = found->second;
                    }
                    const float up[3] = {0.0f, 1.0f, 0.0f};
                    if (maps) mixer.orient(*maps, plates, columns, materials[i].volumeHaloWobble, materials[i].volumeRainSunDirection, up);
                }
                // A haze takes each colour by its own and absorbs some of what it stops (its table: RainVolume.cc's).
                for (int c = 0; c < 3; ++c) fog.extinction[c] *= mixer.keep[c] * mixer.extinction[c], fog.albedo[c] *= mixer.albedo[c];
                rainViews.push_back(mixer.view());
                rainMixers.push_back(std::move(mixer));
                fog.rainbow = unsigned(rainViews.size());
                // An iridescent cloud (form 'm'): its droplets from the edge's size to the core's, a table each after the
                // one above (which stays first's place-holder: the sizes follow it), picked by its depth grid in the kernel.
                const float edge = materials[i].volumeRainEdgeRadius;
                const int32_t depth = materials[i].volumeRainDepthGrid;
                if (edge > 0.0f && materials[i].volumeRainRate <= 0.0f && depth >= 0 && size_t(depth) < impl->grids.size() && impl->grids[depth]) {
                    constexpr int n = 16;
                    const double e = std::max(1e-4f, edge), core = std::max(1e-4f, materials[i].volumeDropRadius);
                    const unsigned first = unsigned(rainViews.size());
                    bool all = true;
                    for (int k = 0; k < n && all; ++k) {
                        rainbow::Mixer sized;
                        all = sized.make(*held, float(e * std::pow(core / e, double(k) / (n - 1))), materials[i].volumeDropSpread);
                        if (all) rainViews.push_back(sized.view()), rainMixers.push_back(std::move(sized));
                    }
                    if (all) {
                        fog.rainbow = first + 1, fog.rainSizes = n;
                        fog.depth = static_cast<unsigned long long>(impl->grids[depth]->object);
                        std::copy(materials[i].volumeRainDepthRows, materials[i].volumeRainDepthRows + 12, fog.depthRows);
                        fog.coreDepth = std::max(1e-6f, materials[i].volumeRainCoreDepth);
                        usedGrids.push_back(depth);
                    }
                }
            }
        }
        table[i].flags = (table[i].flags & ~MATERIAL_HAIR) | MATERIAL_VOLUME;
        table[i].hair = unsigned(volumes.size());
        impl->materialVolume[i] = int32_t(volumes.size());
        volumes.push_back(fog);
    }
    // The rain tables on the card: each one's arrays, then the views pointing at them.
    impl->rainbowArrays.clear();
    for (size_t k = 0; k < rainMixers.size(); ++k) {
        const rainbow::Mixer& m = rainMixers[k];
        auto array = [&](const std::vector<float>& values) {
            impl->rainbowArrays.push_back(std::make_unique<Buffer>());
            impl->rainbowArrays.back()->upload(values);
            return reinterpret_cast<const float*>(impl->rainbowArrays.back()->ptr);
        };
        rainViews[k].theta = array(m.theta);
        rainViews[k].rgb = array(m.rgb);
        rainViews[k].cdf = array(m.cdf);
        // Oriented ice crystals' map for the sun (rainbow_phase.h View::oriented).
        if (!m.orientedMap.empty()) rainViews[k].oriented = array(m.orientedMap);
    }
    if (!rainViews.empty()) impl->rainbowTable.upload(rainViews);
    impl->params.rainbows = rainViews.empty() ? 0 : impl->rainbowTable.ptr;
    impl->params.rainbowCount = unsigned(rainViews.size());
    if (!rainOverlays.empty()) impl->rainOverlayTable.upload(rainOverlays);
    impl->params.rainOverlays = rainOverlays.empty() ? 0 : impl->rainOverlayTable.ptr;
    impl->params.rainOverlayCount = unsigned(rainOverlays.size());
    impl->volumeTable.upload(volumes);
    impl->volumeGrids = std::move(usedGrids);
    impl->params.volumes = impl->volumeTable.ptr;
    impl->params.volumeCount = unsigned(volumes.size());
    impl->updateCameraMedium();  // the fogs may be others now
    // Layers and textures are followed on the GPU without checks, so settle them here.
    for (const DeviceMaterial& material : table)
        if (size_t(material.layerStart) + material.layerCount > layerCount) throw std::runtime_error("MoonLightIPR material refers to missing layers");
    std::vector<DeviceLayer> layerTable(layerCount);
    std::vector<int32_t> used;
    const auto object = [&](int32_t texture) {
        if (texture < 0 || size_t(texture) >= impl->textures.size() || !impl->textures[texture])
            throw std::runtime_error("MoonLightIPR layer refers to a missing texture");
        used.push_back(texture);
        return static_cast<unsigned long long>(impl->textures[texture]->object);
    };
    // The tile list as the kernel reads it: texture objects in place of indices, 0 for none.
    std::vector<unsigned long long> tileTable(tileCount);
    for (size_t i = 0; i < tileCount;) {
        const size_t run = tiles[i] < 0 ? tileCount : size_t(tiles[i]);
        if (run >= tileCount - i) throw std::runtime_error("MoonLightIPR tile list is malformed");
        tileTable[i] = run;
        for (size_t t = 1; t <= run; ++t) tileTable[i + t] = tiles[i + t] < 0 ? 0 : object(tiles[i + t]);
        i += run + 1;
    }
    impl->tileTable.upload(tileTable);
    // A slot for each layer's demand (Layer::demand, in the scene's numbering), each 0: what the camera reads its image at,
    // noted as it renders.
    {
        uint32_t slots = 1;
        for (size_t i = 0; i < layerCount; ++i) slots = std::max(slots, layers[i].demand);
        const std::vector<uint32_t> zero(slots, 0u);
        impl->textureDemand.upload(zero);
        impl->params.textureDemand = impl->textureDemand.ptr;
        impl->params.demandSlots = unsigned(zero.size());
    }
    for (size_t i = 0; i < layerCount; ++i) {
        const Layer& layer = layers[i];
        DeviceLayer& out = layerTable[i];
        out.channel = layer.channel;
        out.blend = layer.blend;
        out.flags = layer.flags & ~(LAYER_IMAGE | LAYER_CURVES);
        out.uvSlot = layer.uvSlot;
        std::copy(layer.value, layer.value + 3, out.value);
        out.opacity = layer.opacity;
        out.gain = layer.gain;
        out.offset = layer.offset;
        std::copy(layer.scale, layer.scale + 2, out.scale);
        out.gamma = layer.gamma;
        out.bias = layer.bias;
        out.gainCurve = layer.gainCurve;
        std::copy(layer.color2, layer.color2 + 3, out.color2);
        out.alpha1 = layer.alpha1;
        out.alpha2 = layer.alpha2;
        out.octaves = layer.octaves;
        out.lacunarity = layer.lacunarity;
        out.persistence = layer.persistence;
        out.pattern = layer.pattern;
        std::copy(layer.settings, layer.settings + 24, out.settings);
        std::copy(layer.rows, layer.rows + 12, out.rows);
        out.demand = layer.demand;
        if (layer.gamma != 1.0f || layer.bias != 0.5f || layer.gainCurve != 0.5f) out.flags |= LAYER_CURVES;
        // Coordinates and channels are followed on the GPU without checks.
        const unsigned sources = out.flags & (LAYER_RAMP | LAYER_CHECKER | LAYER_NOISE | LAYER_UDIM | LAYER_PROCEDURAL | LAYER_WIREFRAME);
        if (sources & (sources - 1)) throw std::runtime_error("MoonLightIPR layer has more than one source");
        if (out.flags & LAYER_RAMP) {
            if (layer.uvSlot >= CHANNEL_COUNT && layer.uvSlot != RAMP_CURVATURE && layer.uvSlot != RAMP_SAMPLE) throw std::runtime_error("MoonLightIPR gradient layer refers to a missing channel");
            out.texture = object(layer.texture);
        } else if (out.flags & LAYER_UDIM) {
            if (layer.texture < 0 || size_t(layer.texture) >= tileCount || layer.uvSlot >= UV_SLOTS)
                throw std::runtime_error("MoonLightIPR layer refers to missing tiles or a missing coordinate slot");
            out.texture = impl->tileTable.ptr + size_t(layer.texture) * sizeof(unsigned long long);
        } else if (out.flags & (LAYER_CHECKER | LAYER_NOISE)) {
            if (layer.uvSlot >= UV_SLOTS) throw std::runtime_error("MoonLightIPR layer refers to a missing coordinate slot");
        } else if (out.flags & LAYER_WIREFRAME) {
        } else if (layer.texture >= 0) {
            if (layer.uvSlot >= UV_SLOTS) throw std::runtime_error("MoonLightIPR layer refers to a missing coordinate slot");
            out.texture = object(layer.texture);
            out.flags |= LAYER_IMAGE;
        }
    }
    // A material can be partly absent through its own value or a layer on that channel; only then
    // do rays pay for the any-hit test.
    impl->params.presence = 0;
    // Overlapping dielectrics: the kernel keeps a path's priority media only where a material has a priority.
    impl->params.dielectrics = 0;
    for (const DeviceMaterial& material : table)
        if (material.priority > 0) impl->params.dielectrics = 1;
    for (DeviceMaterial& material : table) {
        if (material.layerCount) markLayers(&layerTable[material.layerStart], material.layerCount);
        for (unsigned i = 0; i < material.layerCount; ++i)
            if (layerTable[material.layerStart + i].channel == CHANNEL_DISSOLVE || layerTable[material.layerStart + i].channel == CHANNEL_STENCIL)
                material.flags |= MATERIAL_HAS_PRESENCE;
            else if (layerTable[material.layerStart + i].channel == CHANNEL_BUMP && material.bumpStrength != 0.0f) material.flags |= MATERIAL_HAS_BUMP;
            else if (layerTable[material.layerStart + i].channel == CHANNEL_SLOPE) material.flags |= MATERIAL_HAS_SLOPE;
        // Thin glass that lets light through is taken by shadow rays' any-hit test too (thinGlassShadows).
        if (impl->params.thinGlassShadows && (material.flags & MATERIAL_THIN) && material.transmission > 0.0f)
            material.flags |= MATERIAL_HAS_PRESENCE;
        if (material.flags & (MATERIAL_HAS_PRESENCE | MATERIAL_VOLUME | MATERIAL_ABSENT)) impl->params.presence = 1;
    }
    std::vector<uint8_t> letsBy(table.size());
    const auto may = [&](size_t i) { return (table[i].flags & (MATERIAL_HAS_PRESENCE | MATERIAL_VOLUME | MATERIAL_ABSENT)) != 0; };
    for (size_t i = 0; i < table.size(); ++i)
        letsBy[i] = may(i) || ((table[i].flags & MATERIAL_TWO_SIDED) && (size_t(table[i].backMaterial) >= table.size() || may(size_t(table[i].backMaterial))));
    if (letsBy != impl->letsBy) impl->letsBy = std::move(letsBy), impl->solidStale = true;
    impl->layerTable.upload(layerTable);
    impl->params.layers = impl->layerTable.ptr;
    impl->layerTextures = std::move(used);
    impl->layerCount = layerCount;
    impl->materialTable.upload(table);
    impl->params.materials = impl->materialTable.ptr;
    impl->materialCount = count;
    impl->restart();
}

void Renderer::setMaterial(uint32_t index, const Material& material) {
    if (index >= impl->materialCount) throw std::runtime_error("MoonLightIPR material index is out of range");
    if (size_t(material.layerStart) + material.layerCount > impl->layerCount)
        throw std::runtime_error("MoonLightIPR material refers to missing layers");
    const DeviceMaterial value = toDevice(material);
    ML_CHECK(cudaMemcpy(reinterpret_cast<void*>(impl->materialTable.ptr + index * sizeof(DeviceMaterial)), &value,
        sizeof(value), cudaMemcpyHostToDevice));
    if (!impl->letsBy[index]) impl->letsBy[index] = 1, impl->solidStale = true;      // (not looked into: the test says)
    impl->restart();
}

void Renderer::setEnvironment(const Environment& environment) {
    // A constant colour still gets a small map, so one sampling path serves both cases.
    const bool mapped = environment.pixels != nullptr;
    const uint32_t width = mapped ? environment.width : 16, height = mapped ? environment.height : 8;
    if (!width || !height || width > 16384 || height > 16384) throw std::runtime_error("MoonLightIPR environment size is invalid");

    // A map as the kernel reads it, from 3 floats a pixel (null: the colour alone), and the distribution its samples
    // are drawn by.
    const auto build = [&](const float* source, std::vector<float>& pixels, std::vector<float>& marginal, std::vector<float>& conditional) {
        pixels.assign(size_t(width) * height * 4, 0.0f);
        marginal.assign(height + 1, 0.0f);
        conditional.assign(size_t(height) * (width + 1), 0.0f);
        for (uint32_t y = 0; y < height; ++y) {
            const float sinTheta = std::sin((y + 0.5f) / height * 3.14159265358979323846f);
            float* cdf = &conditional[size_t(y) * (width + 1)];
            cdf[0] = 0.0f;
            for (uint32_t x = 0; x < width; ++x) {
                float* out = &pixels[(size_t(y) * width + x) * 4];
                for (int c = 0; c < 3; ++c) {
                    const float value = environment.color[c] * (source ? source[(size_t(y) * width + x) * 3 + c] : 1.0f);
                    out[c] = std::isfinite(value) ? std::max(value, 0.0f) : 0.0f;
                }
                out[3] = 1.0f;
                cdf[x + 1] = cdf[x] + (0.2126f * out[0] + 0.7152f * out[1] + 0.0722f * out[2]) * sinTheta;
            }
            marginal[y + 1] = marginal[y] + cdf[width];
            // A black row is never chosen, but keep its distribution well formed.
            for (uint32_t x = 1; x <= width; ++x) cdf[x] = cdf[width] > 0.0f ? cdf[x] / cdf[width] : float(x) / width;
            cdf[width] = 1.0f;
        }
        const float total = marginal[height];
        for (uint32_t y = 1; y <= height; ++y) marginal[y] = total > 0.0f ? marginal[y] / total : float(y) / height;
        marginal[height] = 1.0f;
    };
    std::vector<float> pixels, marginal, conditional;
    build(mapped ? environment.pixels : nullptr, pixels, marginal, conditional);

    // Environments seen by some kinds of rays only: reflections and refractions get maps of their own.
    const bool split = mapped && (environment.reflected || environment.through);
    impl->params.envSplit = split ? 1u : 0u;
    if (split) {
        std::vector<float> seen, seenMarginal, seenConditional;
        build(environment.reflected ? environment.reflected : environment.pixels, seen, seenMarginal, seenConditional);
        impl->envReflected.upload(seen);
        impl->envReflectedMarginal.upload(seenMarginal);
        impl->envReflectedConditional.upload(seenConditional);
        build(environment.through ? environment.through : environment.pixels, seen, seenMarginal, seenConditional);
        impl->envThrough.upload(seen);
        impl->params.envReflected = impl->envReflected.ptr;
        impl->params.envReflectedMarginal = impl->envReflectedMarginal.ptr;
        impl->params.envReflectedConditional = impl->envReflectedConditional.ptr;
        impl->params.envThrough = impl->envThrough.ptr;
        std::copy(environment.reflected ? environment.reflectedRotation : environment.rotation,
                  (environment.reflected ? environment.reflectedRotation : environment.rotation) + 9, impl->params.envReflectedRotation);
        std::copy(environment.through ? environment.throughRotation : environment.rotation,
                  (environment.through ? environment.throughRotation : environment.rotation) + 9, impl->params.envThroughRotation);
        for (float* rows : {impl->params.envReflectedRotation, impl->params.envThroughRotation})
            for (int row = 0; row < 3; ++row) scaleTo(rows + row * 3, 1.0f);
    } else {
        // Nothing of their own: let the memory go.
        for (Buffer* buffer : {&impl->envReflected, &impl->envThrough, &impl->envReflectedMarginal, &impl->envReflectedConditional})
            buffer->release();
        impl->params.envReflected = impl->params.envThrough = 0;
        impl->params.envReflectedMarginal = impl->params.envReflectedConditional = 0;
    }

    impl->envPixels.upload(pixels);
    if (mapped && environment.background) {
        for (size_t i = 0; i < size_t(width) * height; ++i)
            for (int c = 0; c < 3; ++c) {
                const float value = environment.color[c] * environment.background[i * 3 + c];
                pixels[i * 4 + c] = std::isfinite(value) ? std::max(value, 0.0f) : 0.0f;
            }
    }
    impl->envBackground.upload(pixels);
    impl->params.envBackground = impl->envBackground.ptr;
    impl->envMarginal.upload(marginal);
    impl->envConditional.upload(conditional);
    impl->params.envPixels = impl->envPixels.ptr;
    impl->params.envMarginal = impl->envMarginal.ptr;
    impl->params.envConditional = impl->envConditional.ptr;
    impl->params.envWidth = width;
    impl->params.envHeight = height;
    std::copy(environment.rotation, environment.rotation + 9, impl->params.envRotation);
    std::copy(environment.backgroundRotation, environment.backgroundRotation + 9, impl->params.envBackgroundRotation);
    for (float* rows : {impl->params.envRotation, impl->params.envBackgroundRotation})
        for (int row = 0; row < 3; ++row) scaleTo(rows + row * 3, 1.0f);
    impl->restart();
}

// Where a picture is bright, as the kernel draws points from it: its width and height, a running total over its
// rows, then one over each row's columns. Every part of the picture keeps a little chance, so that none of the
// light is lost; with round, only the circle inside the square counts, as for a disc.
static void appendDistribution(const Texture& texture, bool round, std::vector<float>& out) {
    const uint32_t width = texture.gridWidth, height = texture.gridHeight;
    std::vector<float> cells(texture.brightness);
    double total = 0.0;
    for (float value : cells) total += value;
    const float least = total > 0.0 ? float(0.05 * total / cells.size()) : 1.0f;
    for (uint32_t y = 0; y < height; ++y)
        for (uint32_t x = 0; x < width; ++x) {
            const float dx = (x + 0.5f) / width - 0.5f, dy = (y + 0.5f) / height - 0.5f;
            float& cell = cells[size_t(y) * width + x];
            // A cell the circle only touches still counts, since part of it is lit.
            const float margin = 0.75f / std::min(width, height);
            cell = round && std::sqrt(dx * dx + dy * dy) > 0.5f + margin ? 0.0f : cell + least;
        }
    out.push_back(float(width));
    out.push_back(float(height));
    const size_t rows = out.size();
    out.resize(out.size() + height + 1 + size_t(height) * (width + 1), 0.0f);
    for (uint32_t y = 0; y < height; ++y) {
        float* columns = &out[rows + height + 1 + size_t(y) * (width + 1)];
        for (uint32_t x = 0; x < width; ++x) columns[x + 1] = columns[x] + cells[size_t(y) * width + x];
        const float sum = columns[width];
        out[rows + y + 1] = out[rows + y] + sum;
        for (uint32_t x = 1; x <= width; ++x) columns[x] = sum > 0.0f ? columns[x] / sum : float(x) / width;
        columns[width] = 1.0f;
    }
    const float sum = out[rows + height];
    for (uint32_t y = 1; y <= height; ++y) out[rows + y] = sum > 0.0f ? out[rows + y] / sum : float(y) / height;
    out[rows + height] = 1.0f;
}

void Renderer::setDistantLights(const DistantLight* lights, size_t count) {
    std::vector<DeviceDistantLight> table(count);
    std::vector<int32_t> used;
    std::vector<float> distributions;
    std::vector<size_t> distributionStart(count, size_t(-1));
    for (size_t i = 0; i < count; ++i) {
        table[i] = DeviceDistantLight{};
        std::copy(lights[i].direction, lights[i].direction + 3, table[i].direction);
        scaleTo(table[i].direction, 1.0f);
        std::copy(lights[i].radiance, lights[i].radiance + 3, table[i].radiance);
        // 1 - cos(t) = 2 sin(t/2)^2 avoids cancellation for a small disc.
        const float radius = std::clamp(lights[i].angularExtentDegrees, 0.01f, 360.0f) * 3.14159265358979323846f / 360.0f;
        const float sinHalf = std::sin(0.5f * radius);
        table[i].versine = 2.0f * sinHalf * sinHalf;
        table[i].visible = lights[i].visibleInCamera && !lights[i].terminator ? 1.0f : 0.0f;
        table[i].hidden = (lights[i].hiddenFrom & 63u) | (lights[i].terminator ? LIGHT_TERMINATOR : 0u);
        // Its shadow distances (form 'i'): none below 0, and none at all past what a float holds.
        table[i].shadowNear = std::isfinite(lights[i].shadowNear) ? std::max(lights[i].shadowNear, 0.0f) : 0.0f;
        table[i].shadowFar = std::isfinite(lights[i].shadowFar) ? std::max(lights[i].shadowFar, 0.0f) : 0.0f;
        std::copy(lights[i].seenRadiance, lights[i].seenRadiance + 3, table[i].seen);
        const float seenHalf = std::sin(0.5f * std::clamp(lights[i].seenExtentDegrees, 0.01f, 360.0f) * 3.14159265358979323846f / 360.0f);
        table[i].seenVersine = 2.0f * seenHalf * seenHalf;
        if (lights[i].texture >= 0) {
            if (size_t(lights[i].texture) >= impl->textures.size() || !impl->textures[lights[i].texture])
                throw std::runtime_error("MoonLightIPR light refers to a missing texture");
            used.push_back(lights[i].texture);
            table[i].texture = static_cast<unsigned long long>(impl->textures[lights[i].texture]->object);
            std::copy(lights[i].axisX, lights[i].axisX + 3, table[i].u);
            std::copy(lights[i].axisY, lights[i].axisY + 3, table[i].v);
            scaleTo(table[i].u, 1.0f);
            scaleTo(table[i].v, 1.0f);
            // MoonRay's DistantLight: half the square root of a half, over the sine of half the disc's radius.
            table[i].uvScale = 0.5f * std::sqrt(0.5f) / sinHalf;
            table[i].picture = devicePicture(lights[i].picture);
            // Directions drawn where the picture is bright, unless it is repeated, turned or moved: the brightness the
            // distribution holds is then not where the picture shows, and directions are drawn evenly instead.
            if (!(table[i].picture.flags & PICTURE_TRANSFORMED)) {
                distributionStart[i] = distributions.size();
                appendDistribution(*impl->textures[lights[i].texture], true, distributions);
            }
        }
    }
    impl->distantDistributions.upload(distributions);
    for (size_t i = 0; i < count; ++i)
        if (distributionStart[i] != size_t(-1)) table[i].distribution = impl->distantDistributions.ptr + distributionStart[i] * sizeof(float);
    impl->distantTextures = std::move(used);
    impl->distantLights.upload(table);
    impl->params.distantLights = impl->distantLights.ptr;
    impl->params.distantLightCount = unsigned(count);
    // Bit 1 of params.terminators: some distant light is a ray termination light (form 'i').
    impl->params.terminators &= ~1u;
    for (size_t i = 0; i < count; ++i)
        if (lights[i].terminator) impl->params.terminators |= 1u;
    impl->distantOpen = table;
    impl->lightsMove = false;
    impl->restart();
}

void Renderer::setLights(const Light* lights, size_t count) {
    const float pi = 3.14159265358979323846f;
    std::vector<DeviceLight> table(count);
    std::vector<float> triangles;       // of every mesh light, 10 floats each
    std::vector<size_t> triangleStart(count, 0);
    std::vector<DeviceFilter> filters;
    std::vector<int32_t> usedGrids;
    std::vector<int32_t> used;
    std::vector<float> distributions;
    std::vector<size_t> distributionStart(count, size_t(-1));
    const auto object = [&](int32_t texture) {
        if (texture < 0 || size_t(texture) >= impl->textures.size() || !impl->textures[texture])
            throw std::runtime_error("MoonLightIPR light refers to a missing texture");
        used.push_back(texture);
        return static_cast<unsigned long long>(impl->textures[texture]->object);
    };
    impl->params.envPortal = 0;
    for (size_t i = 0; i < count; ++i) {
        const Light& light = lights[i];
        DeviceLight& out = table[i];
        out = DeviceLight{};
        out.type = light.kind;
        std::copy(light.radiance, light.radiance + 3, out.radiance);
        if (light.texture >= 0 && light.kind != Light::Portal && light.kind != Light::Mesh) {
            out.texture = object(light.texture);
            out.picture = devicePicture(light.picture);
        }
        // The flat lights and the cylinder are sampled where their picture is bright; a sphere's and a spot's evenly, and
        // any whose picture is repeated, turned or moved (the distribution is of the picture laid once across the light).
        if (out.texture && !(out.picture.flags & PICTURE_TRANSFORMED)
            && (light.kind == Light::Rect || light.kind == Light::Disk || light.kind == Light::Cylinder)) {
            distributionStart[i] = distributions.size();
            appendDistribution(*impl->textures[light.texture], light.kind == Light::Disk, distributions);
        }
        out.filterStart = unsigned(filters.size());
        out.filterCount = unsigned(light.filterCount);
        for (size_t f = 0; f < light.filterCount; ++f) {
            const LightFilter& in = light.filters[f];
            DeviceFilter filter = {};
            filter.type = in.kind;
            filter.flags = in.flags;
            std::copy(in.values, in.values + 4, filter.a);
            std::copy(in.rows, in.rows + 12, filter.rows);
            std::copy(in.more, in.more + 12, filter.b);
            if (in.kind == LightFilter::Cookie) filter.texture = object(in.texture);
            if (in.ramp >= 0 && (in.kind == LightFilter::Rod || in.kind == LightFilter::Vdb)) filter.ramp = object(in.ramp);
            if (in.kind == LightFilter::Vdb) {
                if (in.texture < 0 || size_t(in.texture) >= impl->grids.size() || !impl->grids[in.texture] || impl->gridPeaks[in.texture] < 0.0f)
                    throw std::runtime_error("MoonLightIPR light filter refers to a missing grid");
                filter.texture = static_cast<unsigned long long>(impl->grids[in.texture]->object);
                usedGrids.push_back(in.texture);
            }
            if (in.kind == LightFilter::Ramp) {
                if (!(in.values[1] > in.values[0])) throw std::runtime_error("MoonLightIPR ramp filter has no length");
                filter.texture = object(in.texture);
            }
            filters.push_back(filter);
        }
        // Whether the camera sees the light itself, as MoonRay shows a light whose Visible in Camera is on.
        out.pad = (light.visibleInCamera && light.kind != Light::Portal && !light.terminator ? LIGHT_SEEN : 0u) | (light.alone ? LIGHT_ALONE : 0u)
                | ((light.hiddenFrom & 63u) << LIGHT_HIDDEN_SHIFT)
                // Form 'i': a two-sided rect or disc, a ray termination light, a spot's falloff curve.
                | (light.twoSided && (light.kind == Light::Rect || light.kind == Light::Disk) ? LIGHT_TWO_SIDED : 0u)
                | (light.terminator ? LIGHT_TERMINATOR : 0u) | ((std::min(light.falloffType, 4u) & 7u) << LIGHT_FALLOFF_SHIFT);
        out.shadowNear = std::isfinite(light.shadowNear) ? std::max(light.shadowNear, 0.0f) : 0.0f;
        out.shadowFar = std::isfinite(light.shadowFar) ? std::max(light.shadowFar, 0.0f) : 0.0f;
        out.rcpAspect = 1.0f;
        if (light.kind == Light::Mesh) {
            // A corner, two edges and the running share of the area, which picks a triangle.
            if (!light.triangles || !light.triangleCount || light.triangleCount > 0xffffffffu)
                throw std::runtime_error("MoonLightIPR mesh light has no triangles");
            triangleStart[i] = triangles.size();
            double total = 0.0;
            for (size_t t = 0; t < light.triangleCount; ++t) {
                const float* p = light.triangles + t * 9;
                float e1[3], e2[3], n[3];
                subtract(p + 3, p, e1);
                subtract(p + 6, p, e2);
                cross(e1, e2, n);
                total += 0.5 * std::sqrt(double(n[0]) * n[0] + double(n[1]) * n[1] + double(n[2]) * n[2]);
                triangles.insert(triangles.end(), p, p + 3);
                triangles.insert(triangles.end(), e1, e1 + 3);
                triangles.insert(triangles.end(), e2, e2 + 3);
                triangles.push_back(float(total));
            }
            if (!(total > 0.0) || !std::isfinite(total)) throw std::runtime_error("MoonLightIPR mesh light has no area");
            for (size_t t = 0; t < light.triangleCount; ++t) triangles[triangleStart[i] + t * 10 + 9] /= float(total);
            triangles.back() = 1.0f;
            out.area = float(total);
            out.triangleCount = uint32_t(light.triangleCount);
            continue;
        }
        if (!(light.radius > 0.0f) || !(light.width > 0.0f) || !(light.height > 0.0f))
            throw std::runtime_error("MoonLightIPR light has no size");
        if (light.kind == Light::Cylinder) {
            // Its axis, and the two directions across it.
            out.radius = light.radius;
            out.halfHeight = 0.5f * light.height;
            std::copy(light.position, light.position + 3, out.position);
            std::copy(light.axisX, light.axisX + 3, out.u);
            std::copy(light.axisY, light.axisY + 3, out.v);
            std::copy(light.direction, light.direction + 3, out.normal);
            for (float* axis : {out.u, out.v, out.normal}) scaleTo(axis, 1.0f);
            out.area = 2.0f * pi * light.radius * light.height;
            continue;
        }
        if (light.kind == Light::Portal) impl->params.envPortal = 1;
        out.radius = light.radius;
        std::copy(light.position, light.position + 3, out.position);
        std::copy(light.axisX, light.axisX + 3, out.u);
        std::copy(light.axisY, light.axisY + 3, out.v);
        std::copy(light.direction, light.direction + 3, out.normal);
        const bool rect = light.kind == Light::Rect || light.kind == Light::Portal;
        scaleTo(out.u, rect ? 0.5f * light.width : 1.0f);
        scaleTo(out.v, rect ? 0.5f * light.height : 1.0f);
        scaleTo(out.normal, 1.0f);
        out.area = rect ? light.width * light.height : 3.14159265358979323846f * light.radius * light.radius;
        if (light.kind == Light::Rect && light.outerConeDegrees < 89.99f) {
            // MoonRay's Spread (the kit sends it as 90 degrees times it, in the cone): the tangent of its pyramid.
            out.focalDistance = std::tan(std::clamp(light.outerConeDegrees, 0.01f, 90.0f) * 3.14159265358979323846f / 180.0f);
        }
        if (light.kind == Light::Spot) {
            // The falloff is measured on its focal plane (focal_plane_distance, MoonRay's default far down the axis), as
            // MoonRay's SpotLight sets it up; its lens and that disc are taller than wide by its aspect ratio (form 'i').
            const float outer = std::clamp(light.outerConeDegrees, 0.01f, 179.0f);
            const float inner = std::clamp(light.innerConeDegrees, 0.0f, outer);
            const float tanOuter = std::tan(outer * 3.14159265358979323846f / 360.0f);
            const float tanInner = std::tan(inner * 3.14159265358979323846f / 360.0f);
            out.focalDistance = std::isfinite(light.focalPlane) ? std::max(light.focalPlane, 0.0001f) : 1.0e10f;
            out.rcpAspect = std::isfinite(light.aspect) && light.aspect > 0.0f ? 1.0f / light.aspect : 1.0f;
            out.area *= out.rcpAspect;
            const float focalRadius = tanOuter * out.focalDistance + light.radius;
            out.rcpFocalRadius = 1.0f / focalRadius;
            out.falloffGradient = focalRadius / std::max((tanOuter - tanInner) * out.focalDistance, 1.0e-10f);
        }
    }
    // Past a handful, a shadow ray to every light at every bounce costs more than the noise of
    // sampling one, chosen by how much light it puts out.
    float total = 0.0f;
    for (DeviceLight& light : table) {
        const float area = light.type == LIGHT_SPHERE ? 4.0f * 3.14159265358979323846f * light.radius * light.radius : light.area;
        light.pick = std::max(1e-6f, (0.2126f * light.radiance[0] + 0.7152f * light.radiance[1] + 0.0722f * light.radiance[2]) * area);
        // A ray termination light is no light the lights' samples look for (MoonRay leaves it out of them, form 'i').
        if (light.pad & LIGHT_TERMINATOR) light.pick = 1e-6f;
        total += light.pick;
    }
    float running = 0.0f;
    for (DeviceLight& light : table) {
        light.pick /= total;
        light.cumulative = running += light.pick;
    }
    if (!table.empty()) table.back().cumulative = 1.0f;
    impl->lightPickScene = count > 4;
    impl->params.lightPick = impl->lightPickScene || (impl->dragShading && count > 1);   // params.lightCount is set below
    impl->lightDistributions.upload(distributions);
    for (size_t i = 0; i < count; ++i)
        if (distributionStart[i] != size_t(-1)) table[i].distribution = impl->lightDistributions.ptr + distributionStart[i] * sizeof(float);
    impl->lightTriangles.upload(triangles);
    for (size_t i = 0; i < count; ++i)
        if (table[i].type == LIGHT_MESH) table[i].triangles = impl->lightTriangles.ptr + triangleStart[i] * sizeof(float);
    impl->lights.upload(table);
    impl->params.lights = impl->lights.ptr;
    impl->params.lightCount = unsigned(count);
    // Bit 2 of params.terminators: some other light is a ray termination light (form 'i').
    impl->params.terminators &= ~2u;
    for (size_t i = 0; i < count; ++i)
        if (lights[i].terminator) impl->params.terminators |= 2u;
    impl->lightsOpen = table;
    impl->lightsMove = false;
    impl->lightCount = count;
    impl->lightFilters.upload(filters);
    impl->params.lightFilters = impl->lightFilters.ptr;
    impl->lightTextures = std::move(used);
    impl->lightGrids = std::move(usedGrids);
    impl->restart();
}

void Renderer::setLightMotion(const DistantLight* distantClose, size_t distantCount, const Light* close, size_t count) {
    impl->lightsMove = false;
    impl->distantClose = impl->distantOpen;
    impl->lightsClose = impl->lightsOpen;
    if (distantCount && distantCount != impl->distantOpen.size()) throw std::runtime_error("MoonLightIPR closing distant lights do not match the lights");
    if (count && count != impl->lightsOpen.size()) throw std::runtime_error("MoonLightIPR closing lights do not match the lights");
    const auto differ = [](const float* a, const float* b) { return a[0] != b[0] || a[1] != b[1] || a[2] != b[2]; };
    for (size_t i = 0; i < distantCount; ++i) {
        DeviceDistantLight& out = impl->distantClose[i];
        std::copy(distantClose[i].direction, distantClose[i].direction + 3, out.direction);
        scaleTo(out.direction, 1.0f);
        if (out.texture) {
            std::copy(distantClose[i].axisX, distantClose[i].axisX + 3, out.u);
            std::copy(distantClose[i].axisY, distantClose[i].axisY + 3, out.v);
            scaleTo(out.u, 1.0f);
            scaleTo(out.v, 1.0f);
        }
        if (differ(out.direction, impl->distantOpen[i].direction)) impl->lightsMove = true;
    }
    for (size_t i = 0; i < count; ++i) {
        const Light& light = close[i];
        DeviceLight& out = impl->lightsClose[i];
        if (out.type == LIGHT_MESH) continue;
        // As setLights places it: a rect's and a portal's axes are its half extents, the others' unit.
        const bool rect = light.kind == Light::Rect || light.kind == Light::Portal;
        std::copy(light.position, light.position + 3, out.position);
        std::copy(light.axisX, light.axisX + 3, out.u);
        std::copy(light.axisY, light.axisY + 3, out.v);
        std::copy(light.direction, light.direction + 3, out.normal);
        scaleTo(out.u, rect ? 0.5f * light.width : 1.0f);
        scaleTo(out.v, rect ? 0.5f * light.height : 1.0f);
        scaleTo(out.normal, 1.0f);
        const DeviceLight& open = impl->lightsOpen[i];
        if (differ(out.position, open.position) || differ(out.u, open.u) || differ(out.v, open.v) || differ(out.normal, open.normal))
            impl->lightsMove = true;
    }
    impl->restart();
}

void Renderer::setCameraMotion(const Camera* close) {
    impl->cameraMoves = close != nullptr;
    if (close) impl->cameraClose = *close;
    impl->updateCamera();
    impl->restart();
}

void Renderer::setLens(std::shared_ptr<const std::vector<uint32_t>> words) {
    if (words && words->empty()) words.reset();
    // The one there already, as while the camera moves (SceneLoader holds on to it): nothing to send.
    if (words == impl->lens) return;
    impl->lens = std::move(words);
    if (impl->lens) impl->lensBlock.upload(*impl->lens);
    impl->updateCamera();
    impl->restart();
}

void Renderer::setWorkingSpace(const float* matrix) {
    impl->params.working = matrix != nullptr;
    if (matrix) std::copy(matrix, matrix + 9, impl->params.workingMatrix);
    impl->restart();
}

void Renderer::setCamera(const Camera& camera) {
    impl->camera = camera;
    impl->updateCamera();
    impl->restart();
}

void Renderer::resize(uint32_t width, uint32_t height) {
    if (!width || !height || width > 16384 || height > 16384) throw std::runtime_error("MoonLightIPR image size is invalid");
    const size_t bytes = size_t(width) * height * 4 * sizeof(float);
    for (Buffer* buffer : {&impl->beauty, &impl->albedo, &impl->normal, &impl->half}) buffer->reserve(bytes);
    impl->denoised.reserve(size_t(width + (width & 1)) * (height + (height & 1)) * 4 * sizeof(float));      // (enlarge gives an even number of each)
    impl->params.beauty = impl->beauty.ptr;
    impl->params.albedo = impl->albedo.ptr;
    impl->params.normal = impl->normal.ptr;
    if (impl->params.aovs) {
        impl->aov.reserve(bytes * AOV_SLOTS);
        impl->params.aovs = impl->aov.ptr;
        impl->passes.reserve(bytes * PASS_SLOTS);
        impl->params.passes = impl->passes.ptr;
    }
    impl->shownWidth = width;
    impl->shownHeight = height;
    impl->quarter = false;
    impl->params.width = width;
    impl->params.height = height;
    // A denoiser is sized for one resolution; it is recreated on the next request.
    if (impl->denoiser) ML_CHECK(optixDenoiserDestroy(impl->denoiser));
    impl->denoiser = nullptr;
    if (impl->enlarger) ML_CHECK(optixDenoiserDestroy(impl->enlarger));
    impl->enlarger = nullptr;
    impl->dropFollower();
    impl->updateCamera();
    impl->restart();
}

void Renderer::setVolumeScattering(float attenuation, float contribution, float phaseAttenuation) {
    impl->params.volumeAttenuation = std::clamp(attenuation, 0.0f, 1.0f);
    impl->params.volumeContribution = std::clamp(contribution, 0.0f, 1.0f);
    impl->params.volumePhaseAttenuation = std::clamp(phaseAttenuation, 0.0f, 1.0f);
    impl->restart();
}

void Renderer::setRoughnessClamp(float factor) {
    factor = std::clamp(factor, 0.0f, 1.0f);
    if (factor == impl->params.roughnessClamp) return;
    impl->params.roughnessClamp = factor;
    impl->restart();
}

void Renderer::setSampleClamp(float value, uint32_t depth) {
    impl->params.sampleClamp = std::max(value, 0.0f);
    impl->params.sampleClampDepth = depth;
    impl->restart();
}

void Renderer::setMaxSubsurface(uint32_t perPath) {
    impl->params.maxSubsurface = perPath;
    impl->restart();
}

void Renderer::setDragShading(bool on) {
    // One light a sample, picked by power, while a drag is followed (as a scene of more than four lights always is):
    // only with two lights or more. The kernel reads the light it picks, and with none (a scene lit by its environment
    // alone, the AC Cobra) that read was past the table's end: CUDA error 700 on the first drag step.
    if (impl->dragShading == on) return;
    impl->dragShading = on;
    impl->params.lightPick = impl->lightPickScene || (on && impl->params.lightCount > 1);
    impl->restart();
}

void Renderer::setMaxDepth(uint32_t bounces, uint32_t diffuseBounces, uint32_t glossyBounces, uint32_t volumeBounces, bool presenceShadows,
                           uint32_t mirrorBounces) {
    impl->params.opaqueShadows = presenceShadows ? 0 : 1;
    impl->params.maxMirrorDepth = mirrorBounces;
    impl->params.maxVolumeDepth = volumeBounces;
    impl->params.maxDepth = bounces;
    impl->params.maxDiffuseDepth = diffuseBounces;
    impl->params.maxGlossyDepth = glossyBounces;
    impl->restart();
}

std::vector<uint32_t> Renderer::textureDemand() const {
    std::vector<uint32_t> held(impl->params.textureDemand ? impl->params.demandSlots : 0u);
    if (!held.empty())
        ML_CHECK(cudaMemcpy(held.data(), reinterpret_cast<const void*>(impl->textureDemand.ptr), held.size() * sizeof(uint32_t), cudaMemcpyDeviceToHost));
    return held;
}

void Renderer::setRenderSettings(const RenderSettings& settings) {
    if (impl->params.noiseSeed == settings.noiseSeed) return;
    impl->params.noiseSeed = settings.noiseSeed;
    impl->restart();
}

void Renderer::render() {
    impl->validate();
    impl->ready();
    if (impl->samples == 0) {
        // Stopping once clean, for a picture that is rendered (a draft's lines are as clean as they will be at once).
        const bool judged = impl->cleanBelow > 0.0f && impl->params.draft == 0;
        impl->params.half = judged ? impl->half.ptr : 0;
        impl->params.done = 0;
        impl->params.doneColumns = (impl->params.width + CLEAN_TILE - 1) / CLEAN_TILE;
        if (judged) {
            const size_t tiles = size_t(impl->params.doneColumns) * ((impl->params.height + CLEAN_TILE - 1) / CLEAN_TILE);
            impl->tileDone.assign(tiles, 0);
            impl->tilePassed.assign(tiles, 0);
            impl->tileSamples.assign(tiles, 0);
            impl->tileNoise.assign(tiles, -1.0f);
            impl->done.upload(impl->tileDone);
            impl->params.done = impl->done.ptr;
            impl->nextCheck = Impl::checkAfter(0);
        }
    }
    if (impl->motionHeld && (impl->cameraMoves || impl->instancesMove || impl->meshesMove || impl->lightsMove)) {
        // Held at one moment: placed there once, as the render begins.
        if (impl->samples == 0) impl->setTime(impl->heldMoment);
    } else if (impl->cameraMoves || impl->instancesMove || impl->meshesMove || impl->lightsMove) {
        // One moment per sample: the bits of the sample index reversed, which spreads any number
        // of samples evenly over the shutter.
        uint32_t bits = impl->samples, reversed = 0;
        for (int i = 0; i < 16; ++i, bits >>= 1) reversed = (reversed << 1) | (bits & 1);
        impl->setTime((reversed + 0.5f) / 65536.0f);
    }
    if (impl->samples == 0) impl->flakeTarget();
    impl->params.sample = impl->samples;
    if (impl->launched) ML_CHECK(cudaEventSynchronize(impl->launched));
    else ML_CHECK(cudaEventCreateWithFlags(&impl->launched, cudaEventBlockingSync | cudaEventDisableTiming));
    impl->paramsBuffer.upload(&impl->params, sizeof(LaunchParams));
    ML_CHECK(optixLaunch(impl->pipeline, nullptr, impl->paramsBuffer.ptr, sizeof(LaunchParams), &impl->sbt,
        impl->params.width, impl->params.height, 1));
    if (stepLog().on) ML_CHECK(cudaDeviceSynchronize()), stepLog()("rendered");
    // The geometry AOVs, where they are gathered: a program of their own, one ray a pixel.
    if (impl->params.aovs && impl->geometryAovs)
        ML_CHECK(optixLaunch(impl->pipeline, nullptr, impl->paramsBuffer.ptr, sizeof(LaunchParams), &impl->aovsSbt,
            impl->params.width, impl->params.height, 1));
    if (stepLog().on) ML_CHECK(cudaDeviceSynchronize()), stepLog()("geometry AOVs");
    ML_CHECK(cudaEventRecord(impl->launched, nullptr));
    ++impl->samples;
    if (impl->params.half && impl->samples == impl->nextCheck) {
        impl->nextCheck = Impl::checkAfter(impl->samples);
        impl->converge();
    }
    if (impl->joinAt && impl->samples >= impl->joinAt) impl->countSquares(), impl->choose();
    // A new picture with a region set: what it has everywhere is enough for the rest of it.
    else if (impl->focusing && impl->squareTaken.empty() && !impl->passing && impl->samples >= FOCUS_FROM) impl->markFocus(), impl->countSquares(), impl->choose();
}

void Renderer::setFocus(const float* region) {
    impl->focusing = region != nullptr;
    if (region) std::copy_n(region, 4, impl->focus);
    // (One of fewer samples has those first, all of it: render.)
    if (!impl->samples || (impl->squareTaken.empty() && (!region || impl->samples < FOCUS_FROM || impl->passing))) return;
    impl->markFocus();
    impl->countSquares();
    // What was clean enough for the whole picture goes on where it is looked at closely.
    if (impl->params.half)
        for (size_t t = 0; t < impl->wanted.size(); ++t)
            if (impl->wanted[t]) impl->tileDone[t] = impl->tilePassed[t] = 0;
    impl->choose();
}

void Renderer::setBooleans(const std::string& description) {
    if (description == impl->booleans && (description.empty() || impl->params.booleanRoleCount == impl->instances.size())) return;
    impl->booleans = description;
    impl->params.cutters = impl->params.cutterList = impl->params.booleanRoles = 0;
    impl->params.booleanRoleCount = 0;
    impl->booleanGrids.clear();
    impl->cut.clear();
    impl->solidStale = true;
    if (description.empty()) return;
    // Its surfaces are instances, in world space as the cutters are.
    sdfb::Scene scene;
    const double identity[16] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1};
    if (!scene.read(description, identity)) throw std::runtime_error("MoonLightIPR render booleans: " + scene.error);
    std::vector<sdfb::Role> roles(impl->instances.size());
    bool any = false;
    for (size_t i = 0; i < roles.size(); ++i) {
        auto found = scene.roles.find("i" + std::to_string(i));
        if (found != scene.roles.end()) roles[i] = found->second, any = true;
    }
    if (!any) return;
    for (const sdfb::Role& role : roles) impl->cut.push_back(role.count || role.cap >= 0 ? 1 : 0);
    std::map<const float*, CUdeviceptr> sent;
    auto grid = [&](sdfb::Grid& g) {
        if (!g.values) return;
        auto known = sent.find(g.values);
        if (known == sent.end()) {
            impl->booleanGrids.push_back(std::make_unique<Buffer>());
            impl->booleanGrids.back()->upload(std::vector<float>(g.values, g.values + size_t(g.n[0]) * g.n[1] * g.n[2]));
            known = sent.emplace(g.values, impl->booleanGrids.back()->ptr).first;
        }
        g.values = reinterpret_cast<const float*>(known->second);
    };
    std::vector<sdfb::Cutter> cutters(scene.cutters);
    for (auto& c : cutters) grid(c.grid);
    for (auto& r : roles) grid(r.inside);
    if (cutters.empty()) cutters.resize(1);
    std::vector<unsigned> list(scene.cutterList);
    if (list.empty()) list.push_back(0u);
    impl->cutterTable.upload(cutters);
    impl->cutterListTable.upload(list);
    impl->booleanRoleTable.upload(roles);
    impl->params.cutters = impl->cutterTable.ptr;
    impl->params.cutterList = impl->cutterListTable.ptr;
    impl->params.booleanRoles = impl->booleanRoleTable.ptr;
    impl->params.booleanRoleCount = unsigned(roles.size());
}

void Renderer::setRoundEdges(const std::string& description) {
    if (description == impl->rounds) {
        if (description.empty() || impl->params.roundInstanceCount == impl->instances.size()) return;
        // The same edges, on the card already, in a scene with placements more or fewer (a cut face come or gone): which of these round is
        // all that is told anew.
        if (impl->params.roundGrids && !impl->params.roundBlendCount) {
            std::vector<int> grids(impl->instances.size(), -1);
            for (size_t i = 0; i < grids.size(); ++i) {
                const auto found = impl->roundNames.find("i" + std::to_string(i));
                if (found != impl->roundNames.end()) grids[i] = int(found->second);
            }
            impl->roundInstanceTable.upload(grids);
            impl->params.roundInstanceGrid = impl->roundInstanceTable.ptr;
            impl->params.roundInstanceCount = unsigned(grids.size());
            return;
        }
    }
    impl->rounds = description;
    impl->params.roundGrids = impl->params.roundInstanceGrid = impl->params.roundEdges = impl->params.roundCells = impl->params.roundList =
        impl->params.roundCorners = 0;
    impl->params.roundInstanceCount = impl->params.roundGridCount = 0;
    impl->params.roundBlends = 0;
    impl->params.roundBlendCount = 0;
    if (description.empty()) return;
    // Its meshes are instances, in world space as the edges are.
    rnde::Scene scene;
    if (!scene.read(description)) throw std::runtime_error("MoonLightIPR rounded edges: " + scene.error);
    // Where two rounding meshes meet: their fields uploaded, each blend's two instances by their names (iN); the blends
    // themselves once the rounding tables are on the card (each points at its meshes' grids there, sendBlends).
    std::vector<rnde::Blend> kept;
    std::vector<std::pair<int, int>> keptGrids;  // each kept blend's two meshes' grids (-1: none)
    auto sendBlends = [&](bool tables) {
        if (kept.empty()) return;
        for (size_t i = 0; i < kept.size(); ++i) {
            rnde::Blend& bl = kept[i];
            if (!tables) continue;
            const CUdeviceptr grids = impl->roundGridTable.ptr;
            bl.roundA = keptGrids[i].first >= 0 ? reinterpret_cast<const rnde::Grid*>(grids) + keptGrids[i].first : nullptr;
            bl.roundB = keptGrids[i].second >= 0 ? reinterpret_cast<const rnde::Grid*>(grids) + keptGrids[i].second : nullptr;
            bl.edges = reinterpret_cast<const rnde::Edge*>(impl->roundEdgeTable.ptr);
            bl.corners = reinterpret_cast<const rnde::Corner*>(impl->roundCornerTable.ptr);
            bl.cells = reinterpret_cast<const unsigned*>(impl->roundCellTable.ptr);
            bl.list = reinterpret_cast<const unsigned*>(impl->roundListTable.ptr);
        }
        impl->roundBlendTable.upload(kept);
        impl->params.roundBlends = impl->roundBlendTable.ptr;
        impl->params.roundBlendCount = unsigned(kept.size());
    };
    if (!scene.blends.empty()) {
        rnde::BlendSet set;
        if (!set.load(scene.blends)) throw std::runtime_error("MoonLightIPR rounded edges: " + set.error);
        auto instanceOf = [&](const std::string& name) -> int {
            if (name.size() < 2 || name[0] != 'i') return -1;
            const long index = std::strtol(name.c_str() + 1, nullptr, 10);
            return index >= 0 && size_t(index) < impl->instances.size() ? int(index) : -1;
        };
        std::unordered_map<const float*, CUdeviceptr> onDevice;
        impl->roundBlendFields.clear();
        auto gridNamed = [&](const std::string& name) -> int {
            auto found = scene.byName.find(name);
            return found == scene.byName.end() ? -1 : int(found->second);
        };
        for (size_t i = 0; i < set.blends.size(); ++i) {
            rnde::Blend bl = set.blends[i];
            bl.first = instanceOf(set.names[i].first);
            bl.second = instanceOf(set.names[i].second);
            if (bl.first < 0 || bl.second < 0) continue;
            for (sdfb::Grid* g : {&bl.a, &bl.b}) {
                auto found = onDevice.find(g->values);
                if (found == onDevice.end()) {
                    auto buffer = std::make_unique<Buffer>();
                    buffer->upload(g->values, size_t(g->n[0]) * g->n[1] * g->n[2] * sizeof(float));
                    found = onDevice.emplace(g->values, buffer->ptr).first;
                    impl->roundBlendFields.push_back(std::move(buffer));
                }
                g->values = reinterpret_cast<const float*>(found->second);
            }
            kept.push_back(bl);
            keptGrids.emplace_back(gridNamed(set.names[i].first), gridNamed(set.names[i].second));
        }
    }
    std::vector<int> grids(impl->instances.size(), -1);
    bool any = false;
    for (size_t i = 0; i < grids.size(); ++i) {
        auto found = scene.byName.find("i" + std::to_string(i));
        if (found != scene.byName.end()) grids[i] = int(found->second), any = true;
    }
    if (!any) {
        sendBlends(false);
        return;
    }
    if (scene.list.empty()) scene.list.push_back(0u);
    impl->roundGridTable.upload(scene.grids);
    impl->roundInstanceTable.upload(grids);
    impl->roundEdgeTable.upload(scene.edges);
    impl->roundCellTable.upload(scene.cells);
    impl->roundListTable.upload(scene.list);
    if (scene.corners.empty()) scene.corners.resize(1);
    impl->roundCornerTable.upload(scene.corners);
    impl->params.roundCorners = impl->roundCornerTable.ptr;
    impl->params.roundGrids = impl->roundGridTable.ptr;
    impl->params.roundInstanceGrid = impl->roundInstanceTable.ptr;
    impl->params.roundEdges = impl->roundEdgeTable.ptr;
    impl->params.roundCells = impl->roundCellTable.ptr;
    impl->params.roundList = impl->roundListTable.ptr;
    impl->params.roundInstanceCount = unsigned(grids.size());
    impl->params.roundGridCount = unsigned(scene.grids.size());
    impl->roundNames = std::move(scene.byName);
    sendBlends(true);
}

void Renderer::setLightSets(const uint32_t* sets, uint32_t words, size_t count) {
    impl->lightSetTable.upload(sets, size_t(words) * count * sizeof(uint32_t));
    impl->params.lightSets = impl->lightSetTable.ptr;
    impl->params.lightSetWords = words;
    impl->restart();
}

void Renderer::displacementValues(uint32_t mesh, uint32_t material, const uint32_t* primitives, const float* barycentrics,
                                  size_t count, float* values) {
    if (!count) return;
    impl->ready();
    if (mesh >= impl->meshes.size() || !impl->meshes[mesh] || impl->meshes[mesh]->curves)
        throw std::runtime_error("MoonLightIPR displacement refers to a missing mesh");
    if (!impl->meshes[mesh]->ownsMaterials && material >= impl->materialCount)
        throw std::runtime_error("MoonLightIPR displacement refers to a missing material");
    std::vector<DeviceDisplacePoint> points(count);
    for (size_t i = 0; i < count; ++i) {
        if (primitives[i] >= impl->meshes[mesh]->triangleCount) throw std::runtime_error("MoonLightIPR displacement refers to a missing triangle");
        points[i] = {primitives[i], barycentrics[i * 2], barycentrics[i * 2 + 1], 0};
    }
    Buffer place, found, settings;
    place.upload(points);
    found.reserve(count * DISPLACE_SLOTS * 3 * sizeof(float));
    LaunchParams launch = impl->params;
    launch.displacePoints = place.ptr;
    launch.displaceHeights = found.ptr;
    launch.displaceMesh = mesh;
    launch.displaceMaterial = material;
    settings.upload(&launch, sizeof(launch));
    ML_CHECK(optixLaunch(impl->pipeline, nullptr, settings.ptr, sizeof(LaunchParams), &impl->displaceSbt, unsigned(count), 1, 1));
    ML_CHECK(cudaMemcpy(values, reinterpret_cast<void*>(found.ptr), count * DISPLACE_SLOTS * 3 * sizeof(float), cudaMemcpyDeviceToHost));
}

void Renderer::reshapeMesh(uint32_t index, const float* positions, const float* normals, const float* closePositions) {
    if (index >= impl->meshes.size() || !impl->meshes[index] || impl->meshes[index]->curves)
        throw std::runtime_error("MoonLightIPR reshape refers to a missing mesh");
    Mesh& mesh = *impl->meshes[index];
    ML_CHECK(cudaDeviceSynchronize());  // a queued launch may still read the mesh
    mesh.positions.upload(positions, mesh.vertexCount * 3 * sizeof(float));
    mesh.centreOn(positions, mesh.vertexCount);
    if (!mesh.hostIndices.empty()) mesh.hostPositions.assign(positions, positions + mesh.vertexCount * 3);
    // A mesh that changes shape is blended between these for each moment of the shutter.
    if (closePositions) {
        mesh.open.assign(positions, positions + mesh.vertexCount * 3);
        mesh.close.assign(closePositions, closePositions + mesh.vertexCount * 3);
        std::vector<float> moves(mesh.open.size());
        for (size_t i = 0; i < moves.size(); ++i) moves[i] = mesh.close[i] - mesh.open[i];
        mesh.motion.upload(moves);
    } else {
        mesh.open.clear();
        mesh.close.clear();
        mesh.motion.release();
    }
    if (normals) mesh.normals.upload(normals, mesh.vertexCount * 3 * sizeof(float));
    else mesh.normals.release();
    impl->buildMesh(mesh, mesh.vertexCount, mesh.triangleCount);
    impl->uploadMeshTable();
    impl->restart();
}

bool Renderer::poseMesh(uint32_t index, const std::shared_ptr<const SurfaceRecipe>& recipe, const float* points, size_t count, const float* normals, bool smooth,
                        bool passing, const std::shared_ptr<const std::vector<float>>& lifts) {
    if (index >= impl->meshes.size() || !impl->meshes[index] || impl->meshes[index]->curves) throw std::runtime_error("MoonLightIPR pose refers to a missing mesh");
    Mesh& mesh = *impl->meshes[index];
    const bool mixed = recipe && !recipe->rounds.empty();
    if (!mesh.close.empty() || count != (mixed ? recipe->cage : mesh.vertexCount) || (mixed && recipe->vertices() != mesh.vertexCount) ||
        (lifts && lifts->size() != mesh.vertexCount))
        throw std::runtime_error("MoonLightIPR pose is another mesh's");
    if ((mixed || lifts || (smooth && !normals)) && !impl->pictures.ready()) return false;
    // (All of it goes by the card's own order of work: what it was told to draw before this has the mesh as it was.)
    const size_t bytes = mesh.vertexCount * 3 * sizeof(float);
    if (mixed) {
        if (!mesh.pose || mesh.pose->recipe != recipe) {
            auto tables = std::make_unique<PoseTables>();
            size_t between = size_t(recipe->cage);
            for (const SurfaceRecipe::Round& round : recipe->rounds) {
                tables->rounds.push_back(std::make_unique<PoseTables::Round>());
                PoseTables::Round& to = *tables->rounds.back();
                to.first.upload(round.first), to.of.upload(round.of), to.shareAt.upload(round.shareAt), to.share.upload(round.share);
                if (&round != &recipe->rounds.back()) between = std::max(between, size_t(round.points()));
            }
            for (Buffer& b : tables->points) b.reserve(between * 3 * sizeof(float));
            tables->recipe = recipe;
            mesh.pose = std::move(tables);
        }
        PoseTables& pose = *mesh.pose;
        pose.points[0].upload(points, count * 3 * sizeof(float));
        for (size_t r = 0; r < recipe->rounds.size(); ++r) {
            const SurfaceRecipe::Round& round = recipe->rounds[r];
            const PoseTables::Round& on = *pose.rounds[r];
            const CUdeviceptr from = pose.points[r & 1].ptr, to = r + 1 == recipe->rounds.size() ? mesh.positions.ptr : pose.points[(r & 1) ^ 1].ptr;
            for (const auto& [begin, rows] : {std::pair<unsigned, unsigned>(0u, round.faces), std::pair<unsigned, unsigned>(round.faces, round.own)})
                if (rows) ML_CHECK(impl->pictures.run(CardPicture::PosedRound, rows, on.first.ptr, on.of.ptr, on.shareAt.ptr, on.share.ptr, from, to, unsigned(round.before),
                                            unsigned(round.own), unsigned(round.faces), begin, rows));
        }
    } else mesh.positions.upload(points, bytes);
    const auto face = [&] {
        mesh.normals.reserve(bytes);
        ML_CHECK(cudaMemset(reinterpret_cast<void*>(mesh.normals.ptr), 0, bytes));
        ML_CHECK(impl->pictures.run(CardPicture::PosedFaces, mesh.triangleCount, mesh.indices.ptr, mesh.positions.ptr, mesh.normals.ptr, unsigned(mesh.triangleCount)));
        ML_CHECK(impl->pictures.run(CardPicture::PosedFacing, mesh.vertexCount, mesh.normals.ptr, unsigned(mesh.vertexCount)));
    };
    if (lifts) {
        if (!mesh.pose) mesh.pose = std::make_unique<PoseTables>(), mesh.pose->recipe = recipe;
        if (mesh.pose->lift != lifts) mesh.pose->lifts.upload(*lifts), mesh.pose->lift = lifts;
        face();
        ML_CHECK(impl->pictures.run(CardPicture::PosedLift, mesh.vertexCount, mesh.pose->lifts.ptr, mesh.normals.ptr, mesh.positions.ptr, unsigned(mesh.vertexCount)));
    }
    if (normals) mesh.normals.upload(normals, bytes);
    else if (smooth) face();
    else mesh.normals.release();
    if (!mesh.hostIndices.empty()) ML_CHECK(cudaMemcpy(mesh.hostPositions.data(), reinterpret_cast<const void*>(mesh.positions.ptr), bytes, cudaMemcpyDeviceToHost));
    if (stepLog().on) ML_CHECK(cudaDeviceSynchronize()), stepLog()("a pose's surface");
    // A drag's first step builds its structure, those after it refit that: each part of a limb moves with what is beside it, and so do its boxes. Built
    // anew every so often all the same, for what has gone far from where it was; and tightly once the mouse is let go.
    const bool refit = passing && mesh.swayed && mesh.swayed < 32;
    impl->buildMesh(mesh, mesh.vertexCount, mesh.triangleCount, refit, false, passing);
    mesh.swayed = passing ? refit ? mesh.swayed + 1 : 1 : 0;
    impl->tableStale = true;
    impl->restart();
    if (stepLog().on) ML_CHECK(cudaDeviceSynchronize()), stepLog()(refit ? "its structure refitted" : "its structure built");
    return true;
}

bool Renderer::posesMeshes() { return impl->pictures.ready(); }

void Renderer::readMesh(uint32_t index, std::vector<float>& positions, std::vector<uint32_t>& indices) {
    if (index >= impl->meshes.size() || !impl->meshes[index]) throw std::runtime_error("MoonLightIPR mesh does not exist");
    const Mesh& mesh = *impl->meshes[index];
    positions.resize(mesh.vertexCount * 3), indices.resize(size_t(mesh.triangleCount) * (mesh.curves ? 1 : 3));
    ML_CHECK(cudaMemcpy(positions.data(), reinterpret_cast<const void*>(mesh.positions.ptr), positions.size() * sizeof(float), cudaMemcpyDeviceToHost));
    ML_CHECK(cudaMemcpy(indices.data(), reinterpret_cast<const void*>(mesh.indices.ptr), indices.size() * sizeof(uint32_t), cudaMemcpyDeviceToHost));
}

bool Renderer::poseCurves(uint32_t index, const std::shared_ptr<const strand_roots::Roots>& roots, uint32_t skin, bool passing) {
    if (index >= impl->meshes.size() || !impl->meshes[index] || !impl->meshes[index]->curves || skin >= impl->meshes.size() || !impl->meshes[skin] || !roots)
        throw std::runtime_error("MoonLightIPR pose refers to strands that are not there");
    Mesh &mesh = *impl->meshes[index], &under = *impl->meshes[skin];
    if (!mesh.close.empty() || roots->points() != mesh.vertexCount) throw std::runtime_error("MoonLightIPR pose is other strands'");
    for (unsigned corner : roots->corners)
        if (corner >= under.vertexCount) throw std::runtime_error("MoonLightIPR strands grow on another mesh");
    if (!impl->pictures.ready()) return false;
    if (!mesh.grows || mesh.grows->roots != roots) {
        auto tables = std::make_unique<StrandTables>();
        tables->strand.upload(roots->strand), tables->corners.upload(roots->corners), tables->where.upload(roots->where), tables->local.upload(roots->local);
        tables->roots = roots;
        mesh.grows = std::move(tables);
    }
    const StrandTables& on = *mesh.grows;
    ML_CHECK(impl->pictures.run(CardPicture::PosedStrands, mesh.vertexCount, on.strand.ptr, on.corners.ptr, on.where.ptr, on.local.ptr, under.positions.ptr, mesh.positions.ptr,
                                unsigned(mesh.vertexCount)));
    const bool refit = passing && mesh.swayed && mesh.swayed < 32;
    impl->buildMesh(mesh, mesh.vertexCount, mesh.triangleCount, refit, false, passing);
    mesh.swayed = passing ? refit ? mesh.swayed + 1 : 1 : 0;
    impl->tableStale = true;
    impl->restart();
    if (stepLog().on) ML_CHECK(cudaDeviceSynchronize()), stepLog()("strands on a pose");
    return true;
}

void Renderer::setConvergence(float noise) {
    impl->cleanBelow = std::max(noise, 0.0f);
}

bool Renderer::converged() const { return impl->clean; }

uint32_t Renderer::sampleCount() const { return impl->samples; }
uint32_t Renderer::width() const { return impl->shownWidth; }
uint32_t Renderer::height() const { return impl->shownHeight; }

bool Renderer::readyQuarter() { return impl->enlargerReady(); }
bool Renderer::readyPassing(bool quartered) { return quartered ? impl->enlargerReady() : !impl->temporal || impl->followerReady(); }
void Renderer::setPassing(bool on) {
    impl->passing = on;
    if (!on) impl->before.there = false;
}
void Renderer::setTemporal(bool on) {
    if (on == impl->temporal) return;
    impl->temporal = on;
    // (Each is of a model of its own: made anew for the next drag.)
    if (impl->enlarger && !impl->quarter) ML_CHECK(optixDenoiserDestroy(impl->enlarger)), impl->enlarger = nullptr;
    impl->dropFollower();
    if (!on) impl->before.release();
}
void Renderer::setStood(std::vector<Placed> placed, bool alike) {
    impl->placedNow = std::move(placed);
    if (!alike) impl->before.there = false;
}
bool Renderer::quartered() const { return impl->quarter; }

bool Renderer::setQuarter(bool on) {
    on = on && impl->enlargerReady();
    if (on == impl->quarter) return on;
    impl->quarter = on;
    impl->before.there = false;
    impl->params.width = on ? (impl->shownWidth + 1) / 2 : impl->shownWidth;
    impl->params.height = on ? (impl->shownHeight + 1) / 2 : impl->shownHeight;
    impl->updateCamera();
    impl->restart();
    return on;
}

void Renderer::readBeauty(float* rgb) {
    if (!impl->samples) throw std::runtime_error("MoonLightIPR has no samples to read");
    impl->download(impl->beauty, rgb);
}

void Renderer::setKeepFlakes(bool on) {
    if (on == impl->keepFlakes) return;
    impl->keepFlakes = on;
    impl->restart();
}

void Renderer::readDenoised(float* rgb) {
    if (!impl->samples) throw std::runtime_error("MoonLightIPR has no samples to read");
    impl->denoise();
    impl->download(impl->denoised, rgb);
}

bool Renderer::readDrawn(const DisplayLattice& table, bool clean, uint8_t* rgba, const SpreadLight* spread) {
    if (!impl->samples) throw std::runtime_error("MoonLightIPR has no samples to read");
    if (!impl->pictures.ready() || table.size < 2 || !table.colours) return false;
    clean = clean || impl->quarter;
    if (clean) impl->denoise();
    const size_t count = size_t(impl->shownWidth) * impl->shownHeight;
    if (impl->drawnTable != table.number || !impl->drawnThrough.ptr) {
        impl->drawnThrough.upload(table.colours, size_t(table.size) * table.size * table.size * 4);
        impl->drawnTable = table.number;
    }
    impl->leaving.reserve(count * 4);
    const DevicePtr picture = (clean ? impl->denoised : impl->beauty).ptr;
    const unsigned width = impl->shownWidth, height = impl->shownHeight, wide = impl->quarter ? impl->params.width * 2 : impl->params.width;
    DevicePtr over = 0;
    SpreadLight none;
    if (spread && spread->size && spread->across && spread->down) {
        const size_t cells = size_t(spread->across) * spread->down;
        impl->cellLight.reserve(cells * 3 * sizeof(float));
        ML_CHECK(impl->pictures.run(CardPicture::Cells, cells, picture, width, height, wide, unsigned(spread->size), unsigned(spread->across), unsigned(cells),
                                    impl->cellLight.ptr));
        std::vector<float> sums(cells * 3);
        ML_CHECK(cudaMemcpy(sums.data(), reinterpret_cast<void*>(impl->cellLight.ptr), sums.size() * sizeof(float), cudaMemcpyDeviceToHost));
        impl->laidOver.upload(spread->laid(sums.data()), sums.size() * sizeof(float));
        over = impl->laidOver.ptr;
    } else {
        spread = &none;
    }
    ML_CHECK(impl->pictures.run(CardPicture::Drawn, count, picture, impl->drawnThrough.ptr, unsigned(table.size), table.shaper, table.scale, width, height, wide,
                                impl->leaving.ptr, over, unsigned(spread->size), unsigned(spread->across), unsigned(spread->down), spread->kept[0], spread->kept[1],
                                spread->kept[2]));
    ML_CHECK(cudaMemcpy(rgba, reinterpret_cast<void*>(impl->leaving.ptr), count * 4, cudaMemcpyDeviceToHost));
    return true;
}

void Renderer::setGeometryAovs(bool on) { impl->geometryAovs = on; }

void Renderer::setAovs(bool on) {
    if (on == (impl->params.aovs != 0)) return;
    if (on) {
        const size_t pixels = size_t(std::max(impl->params.width, 1u)) * std::max(impl->params.height, 1u);
        impl->aov.reserve(pixels * AOV_SLOTS * 4 * sizeof(float));
        impl->params.aovs = impl->aov.ptr;
        // The light passes come with them, from the beauty's own paths, so that switching to one renders nothing again.
        impl->passes.reserve(pixels * PASS_SLOTS * 4 * sizeof(float));
        impl->params.passes = impl->passes.ptr;
    } else {
        impl->params.aovs = 0;
        impl->params.passes = 0;
    }
    impl->restart();
}

bool Renderer::aovs() const { return impl->params.aovs != 0; }

void Renderer::setPass(uint32_t pass) {
    if (pass > PASS_BACKGROUND) throw std::runtime_error("MoonLightIPR has no such light pass");
    if (pass == impl->params.aovPass) return;
    impl->params.aovPass = pass;
    impl->restart();
}

uint32_t Renderer::pass() const { return impl->params.aovPass; }

void Renderer::setMotionHeld(bool held, float moment) {
    moment = std::clamp(moment, 0.0f, 1.0f);
    if (held == impl->motionHeld && (!held || moment == impl->heldMoment)) return;
    impl->motionHeld = held;
    impl->heldMoment = moment;
    impl->restart();
}

void Renderer::readAov(uint32_t slot, float* rgb) {
    if (!impl->samples) throw std::runtime_error("MoonLightIPR has no samples to read");
    if (!impl->params.aovs || slot >= AOV_SLOTS) throw std::runtime_error("MoonLightIPR gathers no such AOV");
    // That slot of every pixel: one float[4] in each pixel's AOV_SLOTS.
    const size_t count = size_t(impl->params.width) * impl->params.height;
    std::vector<float> pixels(count * 4);
    ML_CHECK(cudaMemcpy2D(pixels.data(), 4 * sizeof(float), reinterpret_cast<const char*>(impl->params.aovs) + slot * 4 * sizeof(float),
                          AOV_SLOTS * 4 * sizeof(float), 4 * sizeof(float), count, cudaMemcpyDeviceToHost));
    for (size_t i = 0; i < count; ++i) std::copy(&pixels[i * 4], &pixels[i * 4] + 3, rgb + i * 3);
}

void Renderer::readPass(uint32_t pass, float* rgb) {
    if (!impl->samples) throw std::runtime_error("MoonLightIPR has no samples to read");
    if (!impl->params.passes || pass < 1 || pass > PASS_SLOTS) throw std::runtime_error("MoonLightIPR gathers no such light pass");
    const size_t count = size_t(impl->params.width) * impl->params.height;
    std::vector<float> pixels(count * 4);
    ML_CHECK(cudaMemcpy2D(pixels.data(), 4 * sizeof(float), reinterpret_cast<const char*>(impl->params.passes) + (pass - 1) * 4 * sizeof(float),
                          PASS_SLOTS * 4 * sizeof(float), 4 * sizeof(float), count, cudaMemcpyDeviceToHost));
    for (size_t i = 0; i < count; ++i) std::copy(&pixels[i * 4], &pixels[i * 4] + 3, rgb + i * 3);
}

void Renderer::stir() {
    impl->stirred.reserve(size_t(16) << 20);
    for (int k = 0; k < 8; ++k) ML_CHECK(cudaMemsetAsync(reinterpret_cast<void*>(impl->stirred.ptr), 0, impl->stirred.bytes, nullptr));
    if (!impl->stirDone) ML_CHECK(cudaEventCreateWithFlags(&impl->stirDone, cudaEventDisableTiming));
    ML_CHECK(cudaEventRecord(impl->stirDone, nullptr));
    while (cudaEventQuery(impl->stirDone) == cudaErrorNotReady) std::this_thread::yield();
}

void Renderer::synchronize() { ML_CHECK(cudaDeviceSynchronize()); }

void Renderer::prepareKernel(uint32_t features) {
    impl->standIns = false;
    impl->specialize(features & (FEATURE_ALL | LENS_KERNEL));
    impl->standIns = true;
}

std::vector<uint32_t> Renderer::usedKernels() const {
    // And the one with every feature last, which stands in for any that is not compiled yet (ready_kernels.h).
    std::vector<uint32_t> found = impl->used();
    if (std::find(found.begin(), found.end(), uint32_t(FEATURE_ALL)) == found.end()) found.push_back(FEATURE_ALL);
    return found;
}

size_t Renderer::freeMemory() const {
    size_t free = 0, total = 0;
    ML_CHECK(cudaMemGetInfo(&free, &total));
    return free;
}

std::string Renderer::deviceName() const {
    int device = 0;
    cudaDeviceProp properties;
    ML_CHECK(cudaGetDevice(&device));
    ML_CHECK(cudaGetDeviceProperties(&properties, device));
    return properties.name;
}

}

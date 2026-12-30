// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The GPU program's material module (INDEXER.md, 5): a hit's material, its Bsdf with the map interpreter
// (shade_material.h), and a material's presence, as direct callables. OptiX compiles this module beside the path
// tracer's (async_gpu.cu), in parallel, and never inlines a callable into its caller. They trace no rays.
#include "async_gpu_device.h"

// A frame stopped (GpuLane::cutShort): the claim counter of its launch, this one, is past every item it has, and each of its paths
// ends at the next surface that it, or a shadow ray of its, comes to, set aside as one whose texture is not there yet, which reaches no
// film. A launch has all it was given in hand at once, a sample a thread: stopped with none left to take, it still ran to its end, up to
// half a second through a lens and glass, and what stopped it (the first step of a drag) waited. (mode 0: the path tracer's launches
// alone have such a counter; the slot of any other names one that may have been cut.)
static __device__ bool cutShort() {
    return params.mode == 0 && *const_cast<const volatile U32*>(&params.state->claimed[params.slot]) >= 0x80000000u;
}

extern "C" __device__ unsigned __direct_callable__shade(const shade::MaterialRecord* m, const float* pool, const shade::State* st,
                                                        const DeviceTextures* textures, shade::Bsdf* bsdf, float* presence,
                                                        shade::DwaParams* slots, shade::GlitterScratch* glitter) {
    if (cutShort()) return tex::Miss;
    return shade::shadeMaterial(*m, pool, *st, *textures, *bsdf, *presence, slots, glitter);
}

extern "C" __device__ unsigned __direct_callable__presence(const shade::MaterialRecord* m, const float* pool, const shade::State* st,
                                                           const DeviceTextures* textures, float* presence) {
    if (cutShort()) return tex::Miss;
    return shade::materialPresence(*m, pool, *st, *textures, *presence);
}

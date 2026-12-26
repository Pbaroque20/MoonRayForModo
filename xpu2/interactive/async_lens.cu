// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The GPU program's lens module: a VintageCamera's ray through the glass of its lens (camera_core.h lensSample,
// vintage/lens_trace.h), a direct callable of the camera's signature (async_extras.cu). In the pipeline made for a scene
// that has such a camera it stands at that callable's place; no other scene compiles or loads it, and the path tracer's
// own program is the same for both.
#define XPU2_LENS_MODULE 1
#include "async_gpu_device.h"

// out: the ray of a surface::LensRay, its first member (surface::cameraSample).
extern "C" __device__ unsigned __direct_callable__lens(const surface::Camera* c, float x, float y, float lensU, float lensV, float time,
                                                       surface::Ray* out) {
    return unsigned(surface::lensSample(*c, x, y, lensU, lensV, time, *reinterpret_cast<surface::LensRay*>(out)));
}

// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Rhea's light alone on the graphics card (rhea/DESIGN.md 52): a ray generation program of its own, in a module of its
// own, so that the path tracer's modules stay as they were compiled. It shades a view's points (rhea_light_core.h) with
// the path tracer's hit and miss programs and its material, lobe and light callables; its pipeline links them
// (GpuLane::RheaLight). Its launch's settings and points lie where the first hits' store does (LaunchParams::rheaStore).
//
// As many threads as a frame's launch has, each with a frame's thread's scratch, and each taking points until there are
// no more. Every ray leaves from one place and every shadow ray from one (rhea_light_core.h, take).
#include "async_gpu_device.h"
#include "rhea_light_core.h"

extern "C" __global__ void __raygen__rheaLight() {
    const rhealight::Launch& L = *static_cast<const rhealight::Launch*>(params.rheaStore);
    GpuBackend backend;
    backend.setTime(0.0f);
    rhealight::Point p;
    surface::Ray ray;
    U32 at = 0;
    bool busy = false;
    // A ray a pass: a thread done with its point takes the next in the same loop, so that its neighbours' rays are not
    // waited for.
    for (;;) {
        if (!busy || !rhealight::nextRay(L.s, p, ray)) {
            if (busy) {
                rhealight::finish(backend, L.s, p);
                L.out[at] = p.o;
            }
            at = atomicAdd(L.next, 1u);
            if (at >= L.count) break;
            rhealight::begin(p, L.asks[at]);
            busy = true;
            if (surface::cameraSampleAt(*L.camera, p.ask.x, p.ask.y, 0.0f, 0.0f, ray) != surface::CameraResult::Made) {
                if (L.met) L.met[at].obj = rhealight::NoRay;
                else L.out[at].geom = rhealight::NoRay;
                busy = false;
                continue;
            }
            ray.mask = 1u;
        }
        const resume::Hit hit = backend.trace(ray);
        if (L.met) {
            rhealight::metOf(L.s, ray, hit, p, L.met[at]);
            busy = false;
        } else
            rhealight::take(backend, L.s, p, ray, hit);
    }
}

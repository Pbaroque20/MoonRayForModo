// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Rhea's light alone on the graphics card (rhea/DESIGN.md 52): a ray generation program of its own, in a module of its
// own, so that the path tracer's modules stay as they were compiled. It shades a view's points (rhea_light_core.h) with
// the path tracer's hit and miss programs and its material, lobe and light callables; its pipeline links them
// (GpuLane::RheaLight). Its launch's settings and points lie where the first hits' store does (LaunchParams::rheaStore).
//
// As many threads as a frame's launch has, each with a frame's thread's scratch, and each taking points until there are
// no more. Every ray leaves from one place and every shadow ray from one (rhea_light_core.h, take).
//
// Its threads may leave off once their time is up and be gone on with by the next launch (Launch::ticks).
//
// And ahead of it, where the store has not seen all of the view, a program of rays alone (rhea/DESIGN.md 59): the shadow rays
// of what it does not know, and a few for what comes from about it. No material is read there: a point that asks for many
// rays among others that read theirs waits for them at each one.
#include "async_gpu_device.h"
#include "rhea_light_core.h"

extern "C" __global__ void __raygen__rheaLight() {
    const rhealight::Launch& L = *static_cast<const rhealight::Launch*>(params.rheaStore);
    GpuBackend backend;
    backend.setTime(0.0f);
    rhealight::Point p;
    surface::Ray ray;
    U32 at = 0;
    bool busy = false, given = false;  // given: the ray at hand is one the launch before was about to send
    rhealight::InHand* const kept = L.ticks ? L.kept + optixGetLaunchIndex().x : nullptr;
    const unsigned long long began = kept ? (unsigned long long)clock64() : 0ull;
    if (kept && L.goesOn && kept->busy) p = kept->p, ray = kept->ray, at = kept->at, busy = given = true;
    // A point's answer: in its place, or where they come one after another as they are done, in the next one.
    const auto say = [&L](U32 k, const rhealight::Lit& o) {
        if (!L.which) {
            L.out[k] = o;
            if (L.answered) atomicAdd(L.answered, 1u);
            return;
        }
        const U32 to = atomicAdd(L.said, 1u);
        L.out[to] = o;
        L.which[to] = k;
        __threadfence();
        atomicAdd(L.blocks + (to >> L.blockShift), 1u);
    };
    // A ray a pass: a thread done with its point takes the next in the same loop, so that its neighbours' rays are not
    // waited for.
    for (;;) {
        if (!given && (!busy || !rhealight::nextRay(L.s, p, ray))) {
            if (busy) {
                rhealight::finish(backend, L.s, p);
                say(at, p.o);
            }
            at = atomicAdd(L.next, 1u);
            if (at >= L.count) {
                if (kept) kept->busy = 0u;
                break;
            }
            rhealight::begin(p, L.asks[at], L.own ? L.own + at : nullptr);
            busy = true;
            float x = p.ask.x, y = p.ask.y;
            rhealight::throughLens(L.s, x, y);
            if (surface::cameraSampleAt(*L.camera, x, y, 0.0f, 0.0f, ray) != surface::CameraResult::Made) {
                if (L.met) L.met[at].obj = rhealight::NoRay;
                else {
                    p.o.geom = rhealight::NoRay;
                    say(at, p.o);
                }
                busy = false;
                continue;
            }
            ray.mask = 1u;
        }
        given = false;
        if (kept && (unsigned long long)clock64() - began > L.ticks) {
            kept->p = p, kept->ray = ray, kept->at = at, kept->busy = 1u;
            break;
        }
        const resume::Hit hit = backend.trace(ray);
        if (L.met) {
            rhealight::metOf(L.s, ray, hit, p, L.met[at]);
            busy = false;
        } else
            rhealight::take(backend, L.s, p, ray, hit);
    }
}

extern "C" __global__ void __raygen__rheaShadows() {
    const rhealight::Launch& L = *static_cast<const rhealight::Launch*>(params.rheaStore);
    GpuBackend backend;
    backend.setTime(0.0f);
    rhealight::Spot p;
    surface::Ray ray;
    U32 at = 0;
    bool busy = false;
    for (;;) {
        if (!busy || !rhealight::spotRay(L.s, p, ray)) {
            if (busy) rhealight::spotDone(L.s, p, L.own[at]);
            busy = false;
            at = atomicAdd(L.nextOwn, 1u);
            if (at >= L.count) break;
            L.own[at].asked = 0u;
            const rhealight::Ask& ask = L.asks[at];
            float x = ask.x, y = ask.y;
            rhealight::throughLens(L.s, x, y);
            if ((ask.how & rhealight::Sure) || surface::cameraSampleAt(*L.camera, x, y, 0.0f, 0.0f, ray) != surface::CameraResult::Made) continue;
            ray.mask = 1u;
            p = rhealight::Spot{};
        }
        const resume::Hit hit = backend.trace(ray);
        busy = rhealight::spotTake(backend, L.s, L.asks[at], p, ray, hit, L.own[at]);
    }
}

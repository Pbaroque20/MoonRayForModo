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
// And ahead of it, where the store has not seen all of the view, a program of rays alone (rhea/DESIGN.md 59): the shadow rays
// of what it does not know, and a few for what comes from about it. No material is read there: a point that asks for many
// rays among others that read theirs waits for them at each one.
//
// In a drag that leaves the camera where it is both have the scene as it was before the drag as well (Seer, rhea/DESIGN.md 73).
#include "async_gpu_device.h"
#include "rhea_light_core.h"

// The path tracer's scene, and beside it that scene as the light that stands knew it (rhealight::Before): other trees, and its meshes where they
// were. All else the two share.
struct Seer : GpuBackend {
    const rhealight::Before* before;
    __device__ explicit Seer(const rhealight::Launch& l) : before(&l.before) { setTime(0.0f); }
    __device__ bool overlapping() const { return (params.config->modoSwitches & 64u) != 0; }  // (the scene has dielectrics with priorities)
    // A mesh's triangle as it was.
    __device__ void triangleOnce(U32 geom, U32 prim, surface::V3& a, surface::V3& b, surface::V3& c) const {
        const mixed::Geometry& m = static_cast<const mixed::Geometry*>(before->geometry)[geom];
        const shade::MeshAttributes& x = static_cast<const shade::MeshAttributes*>(before->attributes)[geom];
        const surface::Triangle& t = m.triangles[prim];
        a = m.vertices[t.a], b = m.vertices[t.b], c = m.vertices[t.c];
        if (x.instance) a = shade::placedPoint(x, a), b = shade::placedPoint(x, b), c = shade::placedPoint(x, c);
    }
    // Whether a way is open in the one scene or the other, and what a ray from a surface meets there (GpuBackend::visible, traceSurfacesOnce; no face is
    // passed by). Each written once for both: OptiX makes the code about every place that traces anew.
    __device__ __noinline__ bool openIn(surface::V3 o, surface::V3 d, float near, float distance, bool once) const {
        unsigned occluded = 1, unused = 0;
        optixTrace(once ? before->top : params.traversable, f3(o), f3(d), near, distance, time, 2u,
                   anyHitFlag() | OPTIX_RAY_FLAG_DISABLE_CLOSESTHIT | OPTIX_RAY_FLAG_TERMINATE_ON_FIRST_HIT, 0, 1, 1, occluded, unused);
        return occluded == 0;
    }
    __device__ __noinline__ resume::Hit traceIn(const surface::Ray& ray, bool once) const {
        unsigned instance = ~0u, primitive = 0;
        optixTrace(once ? before->top : params.traversable, f3(ray.origin), f3(ray.direction), ray.nearT, ray.farT, time, ray.mask & 0xffu, anyHitFlag(), 0, 1, 0, instance, primitive);
        resume::Hit h;
        if (instance == ~0u || instance >= params.config->meshes) return h;
        h.geom = instance, h.prim = primitive;
        const shade::MeshAttributes& x = once ? static_cast<const shade::MeshAttributes*>(before->attributes)[instance] : params.meshAttributes[instance];
        if (x.curve.basis) return curveHit(x.curve, ray, h) ? h : resume::Hit{};
        if (pointRadii(instance)) return pointHit(ray, h) ? h : resume::Hit{};
        const mixed::Geometry& m = once ? static_cast<const mixed::Geometry*>(before->geometry)[instance] : params.geometry[instance];
        if (primitive >= m.triangleCount) {
            h.normal = {};
            return h;
        }
        surface::V3 a, b, c;
        if (once) triangleOnce(instance, primitive, a, b, c);
        else triangleAt(instance, m, m.triangles[primitive], a, b, c);
        if (!resume::geometryHit(h, ray, a, b, c)) h.normal = {};
        return h;
    }
    // Whether what a ray of this scene met lies where it lay: a part that did not bend, of something that did.
    __device__ __noinline__ bool stayed(const resume::Hit& hit) const {
        const mixed::Geometry& m = params.geometry[hit.geom];
        if (hit.prim >= m.triangleCount || params.meshAttributes[hit.geom].curve.basis || pointRadii(hit.geom)) return false;
        surface::V3 is[3], was[3];
        triangleAt(hit.geom, m, m.triangles[hit.prim], is[0], is[1], is[2]);
        triangleOnce(hit.geom, hit.prim, was[0], was[1], was[2]);
        for (int k = 0; k < 3; ++k)
            if (is[k].x != was[k].x || is[k].y != was[k].y || is[k].z != was[k].z) return false;
        return true;
    }
};
namespace xpu2::interactive::rhealight {
template <>
struct Remembers<Seer> {
    static constexpr bool is = true;
};
}  // namespace xpu2::interactive::rhealight

extern "C" __global__ void __raygen__rheaLight() {
    const rhealight::Launch& L = *static_cast<const rhealight::Launch*>(params.rheaStore);
    Seer backend(L);
    rhealight::Point p;
    surface::Ray ray;
    U32 at = 0;
    bool busy = false;
    // A point's answer: in its place, or where they come one after another as they are done, in the next one.
    const auto say = [&L](U32 k, const rhealight::Lit& o) {
        if (!L.which) {
            L.out[k] = o;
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
        if (!busy || !rhealight::nextRay(L.s, p, ray)) {
            if (busy) {
                rhealight::finish(backend, L.s, p, at);
                say(at, p.o);
                busy = false;
            }
            at = atomicAdd(L.next, 1u);
            if (at >= L.count) break;
            if (L.own && (L.own[at].asked & rhealight::Stays)) {  // (one of the grid's lies where its answer would go)
                if (!(L.asks[at].how & rhealight::OfGrid)) L.out[at].flags = rhealight::Same;
                continue;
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
    Seer backend(L);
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
            if ((ask.how & rhealight::MayStay) && rhealight::stays(backend, L.s, ask, at)) {
                L.own[at].asked = rhealight::Stays;
                continue;
            }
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

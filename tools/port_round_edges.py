# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's rounded edges in MoonRay: a material's Rounded Edge Width, Rounded Edge Angle and Round Same Surface Only, as
virtual fillets (the user, 2026-12-09: "the rays are still hitting the hard edges... those meshes that have rounded
edges should be virtualized", with "a shader cheat" rather than new geometry).

The kit finds each rounding mesh's sharp edges and corners (kit round_edges.py) and writes them, in world space, as the
UserData "/modo/round_edges" (its one string: rounding/round_core.h's text). Each edge carries its fillet, a cylinder
tangent to both faces at the width; each corner where three convex edges meet, a sphere. MoonRay reads it twice, each
copy in render space:
- as the scene's acceleration structure is built (rt/EmbreeAccelerator.cc): a filter on each rounding mesh drops a hit
  in the corner a convex fillet cuts away (round_core.h virtualHit: VirtualPass), for every ray, shadow rays among them;
- before each frame (pbr/core/Scene.cc preFrame): where a hit is made ready for shading (the scalar integrator after
  initIntersectionPhase2, both recursions; vector and XPU modes' shading handler after initIntersectionFull), a hit near
  a sharp edge is moved onto its fillet, with the fillet's normal (VirtualHit).
The mesh itself is left as it is: any polygons will do. Scene classes are left as they are (XPU2 reads scenes through a
pinned scene library). MOONRAY_MODO_ROUND_EDGES=0 (the plugin's preference off), or no such UserData: MoonRay as its
source has it."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RENDERING = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering'
MARK = 'modoRoundEdges'

DECLARATIONS = '''// Modo: rounded edges (tools/port_round_edges.py). modoRoundEdgesUpdate reads, before each frame, the sharp edges the
// scene's /modo/round_edges UserData holds; modoRoundEdges moves a hit near one of them onto its fillet. Both do
// nothing where MoonRay was started with MOONRAY_MODO_ROUND_EDGES=0.
void modoRoundEdgesUpdate(const scene_rdl2::rdl2::SceneContext *context, const scene_rdl2::rdl2::Layer *layer);
void modoRoundEdges(mcrt_common::ThreadLocalState *tls, const Scene *scene, shading::Intersection &isect,
                    const mcrt_common::Ray &ray);

'''
DECLARATIONS_ANCHOR = '/// This converts a lobe type to the corresponding embree compatible ray mask.\n'
HEADER_INCLUDES_ANCHOR = '#include <scene_rdl2/scene/rdl2/Material.h>\n'
HEADER_INCLUDES = '#include <scene_rdl2/scene/rdl2/Layer.h>\n#include <scene_rdl2/scene/rdl2/SceneContext.h>\n'

INCLUDES = '''#include <scene_rdl2/scene/rdl2/Geometry.h>
#include <scene_rdl2/scene/rdl2/Layer.h>
#include <scene_rdl2/scene/rdl2/SceneContext.h>
#include <scene_rdl2/scene/rdl2/UserData.h>
#include "round_core.h"
#include "round_blend.h"
#include <cstdio>
#include <cstdlib>
#include <memory>
'''
INCLUDES_ANCHOR = '#include "PathIntegratorUtil.h"\n'

# Shared by both copies: the kit's text read into render space (world to render: the inverse of render to world, whose
# row vectors take a point as (p, 1) * M).
READ = '''    const std::string name("/modo/round_edges");
    if (!context->sceneObjectExists(name)) {
        return nullptr;
    }
    const scene_rdl2::rdl2::UserData *data = context->getSceneObject(name)->asA<scene_rdl2::rdl2::UserData>();
    if (!data || !data->hasStringData() || data->getStringValues().empty()) {
        return nullptr;
    }
    const scene_rdl2::math::Mat4d w = context->getRender2World()->inverse();
    const float rows[12] = {float(w.vx.x), float(w.vy.x), float(w.vz.x), float(w.vw.x),
                            float(w.vx.y), float(w.vy.y), float(w.vz.y), float(w.vw.y),
                            float(w.vx.z), float(w.vy.z), float(w.vz.z), float(w.vw.z)};
    auto scene = std::make_unique<rnde::Scene>();
    if (!scene->read(data->getStringValues()[0], rows)) {
        std::fprintf(stderr, "Rounded edges: %s\\n", scene->error.c_str());
        return nullptr;
    }
    return scene;
'''

DEFINITIONS = '''
//----------------------------------------------------------------------------
// Modo: rounded edges (tools/port_round_edges.py, rounding/round_core.h).

namespace {

// The scene's rounding meshes' sharp edges, in render space: read before each frame, read while it renders. And
// where two rounding meshes meet (rounding/round_blend.h): their fields, measured in render space.
std::unique_ptr<rnde::Scene> sModoRoundEdges;
std::unique_ptr<rnde::BlendSet> sModoRoundBlends;

bool
modoRoundEdgesOn()
{
    static const bool on = [] {
        const char *value = std::getenv("MOONRAY_MODO_ROUND_EDGES");
        return !value || value[0] != '0';
    }();
    return on;
}

std::unique_ptr<rnde::Scene>
modoRoundEdgesRead(const scene_rdl2::rdl2::SceneContext *context)
{
''' + READ + '''}

} // namespace

void
modoRoundEdgesUpdate(const scene_rdl2::rdl2::SceneContext *context, const scene_rdl2::rdl2::Layer *)
{
    sModoRoundEdges.reset();
    sModoRoundBlends.reset();
    if (modoRoundEdgesOn() && context) {
        sModoRoundEdges = modoRoundEdgesRead(context);
    }
    if (sModoRoundEdges && !sModoRoundEdges->blends.empty()) {
        // Render to world (row vectors: world = (p, 1) * M), as three rows of (x, y, z, offset).
        const scene_rdl2::math::Mat4d &w = *context->getRender2World();
        const float toWorld[12] = {float(w.vx.x), float(w.vy.x), float(w.vz.x), float(w.vw.x),
                                   float(w.vx.y), float(w.vy.y), float(w.vz.y), float(w.vw.y),
                                   float(w.vx.z), float(w.vy.z), float(w.vz.z), float(w.vw.z)};
        auto blends = std::make_unique<rnde::BlendSet>();
        if (blends->load(sModoRoundEdges->blends, toWorld)) {
            // Each mesh's own rounding (round_blend.h roundedDistance), in the edges' arrays.
            const rnde::Scene &edges = *sModoRoundEdges;
            for (size_t i = 0; i < blends->blends.size(); ++i) {
                rnde::Blend &bl = blends->blends[i];
                const auto a = edges.byName.find(blends->names[i].first), b = edges.byName.find(blends->names[i].second);
                bl.roundA = a != edges.byName.end() ? &edges.grids[a->second] : nullptr;
                bl.roundB = b != edges.byName.end() ? &edges.grids[b->second] : nullptr;
                bl.edges = edges.edges.data();
                bl.corners = edges.corners.data();
                bl.cells = edges.cells.data();
                bl.list = edges.list.data();
            }
            sModoRoundBlends = std::move(blends);
        } else {
            std::fprintf(stderr, "Rounded edges where meshes meet: %s\\n", blends->error.c_str());
        }
    }
}

void
modoRoundEdges(mcrt_common::ThreadLocalState *, const Scene *, shading::Intersection &isect, const mcrt_common::Ray &ray)
{
    if (!sModoRoundEdges) {
        return;
    }
    const scene_rdl2::rdl2::Geometry *geometry = isect.getGeometryObject();
    if (!geometry) {
        return;
    }
    const std::string &name = geometry->getName();
    const auto found = sModoRoundEdges->byName.find(name);
    const scene_rdl2::math::Vec3f &O = ray.getOrigin();
    const scene_rdl2::math::Vec3f D = scene_rdl2::math::normalize(ray.getDirection());
    const float scale = scene_rdl2::math::length(ray.getDirection());
    const float o[3] = {O.x, O.y, O.z}, d[3] = {D.x, D.y, D.z};
    const rnde::Scene &edges = *sModoRoundEdges;
    float t, n[3];
    bool moved = found != sModoRoundEdges->byName.end() &&
                 rnde::virtualHit(edges.grids[found->second], edges.edges.data(), edges.corners.data(), edges.cells.data(),
                                  edges.list.data(), o, d, ray.getEnd() * scale, t, n) == rnde::VirtualHit;
    // Else a hit EmbreeAccelerator::intersect left where a ray from a cut-away corner enters the fillet: on it already.
    if (!moved && found != sModoRoundEdges->byName.end()) {
        t = ray.getEnd() * scale;
        const float p[3] = {o[0] + t * d[0], o[1] + t * d[1], o[2] + t * d[2]};
        moved = rnde::filletNormal(edges.grids[found->second], edges.edges.data(), edges.corners.data(), edges.cells.data(),
                                   edges.list.data(), p, n);
    }
    // Else the filled crease where it meets another rounding mesh, in front of the hit (rounding/round_blend.h).
    if (!moved && sModoRoundBlends) {
        for (size_t i = 0; i < sModoRoundBlends->blends.size() && !moved; ++i) {
            if (sModoRoundBlends->names[i].first == name || sModoRoundBlends->names[i].second == name) {
                moved = rnde::blendHit(sModoRoundBlends->blends[i], o, d, ray.getEnd() * scale, t, n);
            }
        }
    }
    if (!moved) {
        return;
    }
    // On the fillet: its point and normal; the normals toward the ray where it meets the fillet from behind, as
    // initIntersectionPhase1 turns a face's.
    const scene_rdl2::math::Vec3f N(n[0], n[1], n[2]);
    const bool entering = scene_rdl2::math::dot(N, D) < 0.0f;
    // A smoothed face's shading normal at the hit (the triangle's, before they are the fillet's): its smoothing carried
    // across the fillet, so it meets each face's shading normal at its tangent line (rnde::smoothedFillet).
    scene_rdl2::math::Vec3f shading = entering ? N : -N;
    if (found != sModoRoundEdges->byName.end()) {
        const scene_rdl2::math::Vec3f at = O + D * t;
        const float q[3] = {at.x, at.y, at.z};
        float nf[3];
        int edge = -1;
        if (rnde::filletNormal(edges.grids[found->second], edges.edges.data(), edges.corners.data(), edges.cells.data(),
                               edges.list.data(), q, nf, &edge) && edge >= 0) {
            const scene_rdl2::math::Vec3f ng0 = isect.getNg();
            scene_rdl2::math::Vec3f ns0 = isect.getN();
            if (scene_rdl2::math::dot(ns0, ng0) < 0.0f) ns0 = -ns0;
            const float side = entering ? 1.0f : -1.0f;
            float dev[3] = {ns0.x - ng0.x, ns0.y - ng0.y, ns0.z - ng0.z};
            const float s3[3] = {side * n[0], side * n[1], side * n[2]};
            if (ng0.x * s3[0] + ng0.y * s3[1] + ng0.z * s3[2] < 0.0f) dev[0] = -dev[0], dev[1] = -dev[1], dev[2] = -dev[2];
            const float g3[3] = {ng0.x, ng0.y, ng0.z};
            float out[3];
            rnde::smoothedFillet(edges.edges[size_t(edge)], n, side, g3, dev, out);
            shading = scene_rdl2::math::Vec3f(out[0], out[1], out[2]);
        }
    }
    isect.setP(O + D * t);
    isect.setIsEntering(entering);
    isect.setNg(entering ? N : -N);
    isect.setN(shading);
}

'''
DEFINITIONS_ANCHOR = 'namespace moonray {\nnamespace pbr {\n'

PHASE2 = '''    geom::initIntersectionPhase2(isect,
                                 pbrTls->mTopLevelTls,
                                 pv.mirrorDepth,
                                 pv.glossyDepth,
                                 pv.diffuseDepth,
                                 isSubsurfaceAllowed(pv.subsurfaceDepth),
                                 pv.minRoughness,
                                 -ray.getDirection());
'''
PHASE2_HOOK = PHASE2 + '''    // Modo: a hit near a rounding mesh's sharp edge is on its fillet (tools/port_round_edges.py).
    modoRoundEdges(pbrTls->mTopLevelTls, scene, isect, ray);
'''

PREFRAME = '''    const rdl2::SceneVariables &vars = mRdlSceneContext->getSceneVariables();
'''
PREFRAME_HOOK = PREFRAME + '''
    // Modo: the rounding meshes' sharp edges this frame (tools/port_round_edges.py).
    modoRoundEdgesUpdate(mRdlSceneContext, mRdlLayer);
'''

BUNDLE = '''
        shading::Intersection *isect = &isectMemory[i];
'''
BUNDLE_HOOK = BUNDLE + '''        // Modo: a hit near a rounding mesh's sharp edge is on its fillet (tools/port_round_edges.py).
        modoRoundEdges(tls, scene, *isect, *ray);
'''

# The ray tracing's own copy (rt/EmbreeAccelerator.cc), read as the structure is built: a filter on each rounding mesh.
ACCEL_INCLUDE_ANCHOR = '#include "sdf_booleans.h"\n'
ACCEL_INCLUDE = '#include "round_core.h"\n'
ACCEL_BLOCK_ANCHOR = '''// Modo: render booleans (tools/port_booleans.py). The kit's description, read as the scene's acceleration structure is
'''
ACCEL_BLOCK = '''// Modo: rounded edges (tools/port_round_edges.py). The rounding meshes' sharp edges, read as the acceleration structure
// is built, and each filtered mesh's grid by its Embree user data: a hit in the corner a convex fillet cuts away is no hit.
namespace {
std::unique_ptr<rnde::Scene> sModoRoundEdges;
std::unordered_map<const void*, unsigned> sModoRoundGrids;

std::unique_ptr<rnde::Scene> modoRoundEdgesRead(const scene_rdl2::rdl2::SceneContext* context)
{
''' + READ + '''}

void modoRoundEdgesLoad(const scene_rdl2::rdl2::Layer* layer)
{
    sModoRoundGrids.clear();
    sModoRoundEdges.reset();
    const char* value = std::getenv("MOONRAY_MODO_ROUND_EDGES");
    if ((value && value[0] == '0') || !layer) return;
    sModoRoundEdges = modoRoundEdgesRead(layer->getSceneClass().getSceneContext());
}

int modoRoundGrid(const scene_rdl2::rdl2::Geometry* geometry)
{
    if (!sModoRoundEdges || !geometry) return -1;
    auto found = sModoRoundEdges->byName.find(geometry->getName());
    return found == sModoRoundEdges->byName.end() ? -1 : int(found->second);
}

// Set while intersect traces again keeping the cut-away corners (a ray from under a rounded rim, in intersect).
thread_local bool sModoRoundHard = false;

void modoRoundFilter(const RTCFilterFunctionNArguments* args)
{
    if (sModoRoundHard) return;
    auto found = sModoRoundGrids.find(args->geometryUserPtr);
    if (found == sModoRoundGrids.end() || !sModoRoundEdges) return;
    const rnde::Scene& edges = *sModoRoundEdges;
    const rnde::Grid& grid = edges.grids[found->second];
    int* valid = args->valid;
    RTCRayN* rays = args->ray;
    const unsigned N = args->N;
    for (unsigned i = 0; i < N; ++i) {
        if (valid[i] == 0) continue;
        float d[3] = {RTCRayN_dir_x(rays, N, i), RTCRayN_dir_y(rays, N, i), RTCRayN_dir_z(rays, N, i)};
        const float l = std::sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]);
        if (!(l > 0.0f)) continue;
        for (float& v : d) v /= l;
        const float o[3] = {RTCRayN_org_x(rays, N, i), RTCRayN_org_y(rays, N, i), RTCRayN_org_z(rays, N, i)};
        float t, n[3];
        if (rnde::virtualHit(grid, edges.edges.data(), edges.corners.data(), edges.cells.data(), edges.list.data(), o, d,
                             RTCRayN_tfar(rays, N, i) * l, t, n) == rnde::VirtualPass) valid[i] = 0;
    }
}
}  // namespace

'''
ACCEL_FILTER_ANCHOR = '''        const sdfb::Role* modoRole = modoBooleanRole(mGeometry);
'''
ACCEL_FILTER = '''        // Modo: a rounding mesh's cut-away corners (tools/port_round_edges.py).
        const int modoRound = modoRoundGrid(mGeometry);
        if (modoRound >= 0) {
            filterManager->addIntersectionFilter(&modoRoundFilter);
            filterManager->addOcclusionFilter(&modoRoundFilter);
        }
'''
ACCEL_USER_ANCHOR = '''        if (modoRole) sModoBooleanRoles[(const void*)userData] = modoRole;
'''
ACCEL_USER = '''        if (modoRound >= 0) sModoRoundGrids[(const void*)userData] = unsigned(modoRound);
'''
ACCEL_READ_ANCHOR = '''    if (changeFlag == ChangeFlag::ALL) modoBooleansRead(layer);
'''
ACCEL_READ = '''    // Modo: the rounding meshes' sharp edges (tools/port_round_edges.py), read afresh with them.
    if (changeFlag == ChangeFlag::ALL) modoRoundEdgesLoad(layer);
'''


def patch(path, changes):
    raw = path.read_bytes().decode('utf-8')
    crlf = '\r\n' in raw
    text = raw.replace('\r\n', '\n')
    if MARK in text or 'modoRoundEdgesLoad' in text:
        print('already applied', path.name)
        return
    for old, new, count in changes:
        if text.count(old) != count:
            raise SystemExit('%s: expected %d, found %d: %s' % (path.name, count, text.count(old), old[:70]))
        text = text.replace(old, new)
    path.write_bytes((text.replace('\n', '\r\n') if crlf else text).encode('utf-8'))
    print('patched', path.name)


def main():
    integrator = RENDERING / 'pbr/integrator'
    patch(integrator / 'PathIntegratorUtil.h', [(HEADER_INCLUDES_ANCHOR, HEADER_INCLUDES_ANCHOR + HEADER_INCLUDES, 1),
                                                (DECLARATIONS_ANCHOR, DECLARATIONS + DECLARATIONS_ANCHOR, 1)])
    patch(integrator / 'PathIntegratorUtil.cc', [(INCLUDES_ANCHOR, INCLUDES_ANCHOR + INCLUDES, 1),
                                                 (DEFINITIONS_ANCHOR, DEFINITIONS_ANCHOR + DEFINITIONS, 1)])
    patch(integrator / 'PathIntegrator.cc', [(PHASE2, PHASE2_HOOK, 2)])
    patch(RENDERING / 'pbr/core/Scene.cc', [(PREFRAME, PREFRAME_HOOK, 1)])
    patch(RENDERING / 'pbr/handlers/ShadeBundleHandler.cc', [(BUNDLE, BUNDLE_HOOK, 1)])
    # The ray tracing's filter, after the render booleans' (tools/port_booleans.py), which it is placed beside.
    patch(RENDERING / 'rt/EmbreeAccelerator.cc', [(ACCEL_INCLUDE_ANCHOR, ACCEL_INCLUDE_ANCHOR + ACCEL_INCLUDE, 1),
                                                  (ACCEL_BLOCK_ANCHOR, ACCEL_BLOCK + ACCEL_BLOCK_ANCHOR, 1),
                                                  (ACCEL_FILTER_ANCHOR, ACCEL_FILTER + ACCEL_FILTER_ANCHOR, 1),
                                                  (ACCEL_USER_ANCHOR, ACCEL_USER_ANCHOR + ACCEL_USER, 1),
                                                  (ACCEL_READ_ANCHOR, ACCEL_READ_ANCHOR + ACCEL_READ, 1)])


# A shadow ray that starts in a corner a convex fillet cuts away (the floor under a rounded bottom edge, which the camera
# sees through it) is inside the hard mesh already: none of its faces is met on the way, and only the fillet stands
# between it and the light (round_core.h pocketBlocks). Every occlusion test goes through EmbreeAccelerator::occluded.
OCCLUDED_MARK = 'modoRoundPocket'
OCCLUDED_ANCHOR = """    ray.id = 0;
    mcrt_common::IntersectContext context;
    context.mRayExtension = &ray.ext;

    RTCOccludedArguments args;
    rtcInitOccludedArguments(&args);"""
OCCLUDED_HOOK = """    // Modo: a ray from a corner a rounded edge's fillet cuts away, blocked by the fillet (tools/port_round_edges.py,
    // modoRoundPocket).
    if (sModoRoundEdges) {
        const float length = scene_rdl2::math::length(ray.dir);
        if (length > 0.0f) {
            const float d[3] = {ray.dir.x / length, ray.dir.y / length, ray.dir.z / length};
            const float o[3] = {ray.org.x + ray.dir.x * ray.tnear, ray.org.y + ray.dir.y * ray.tnear, ray.org.z + ray.dir.z * ray.tnear};
            const float reach = (ray.tfar - ray.tnear) * length;
            const float near0 = 1e-5f * (1.0f + std::fabs(o[0]) + std::fabs(o[1]) + std::fabs(o[2]));
            const rnde::Scene& edges = *sModoRoundEdges;
            for (const rnde::Grid& grid : edges.grids)
                if (rnde::pocketBlocks(grid, edges.edges.data(), edges.corners.data(), edges.cells.data(), edges.list.data(), o, d, near0, reach))
                    return true;
        }
    }

""" + OCCLUDED_ANCHOR


def patch_occluded():
    path = RENDERING / 'rt/EmbreeAccelerator.cc'
    raw = path.read_bytes().decode('utf-8')
    crlf = '\r\n' in raw
    text = raw.replace('\r\n', '\n')
    if OCCLUDED_MARK in text:
        print('already applied', path.name, OCCLUDED_MARK)
        return
    # The second of the two (intersect's comes first, the same lines): occluded's, after its "occluded(" line.
    at = text.index('EmbreeAccelerator::occluded(mcrt_common::Ray& ray) const')
    found = text.index(OCCLUDED_ANCHOR, at)
    text = text[:found] + OCCLUDED_HOOK + text[found + len(OCCLUDED_ANCHOR):]
    path.write_bytes((text.replace('\n', '\r\n') if crlf else text).encode('utf-8'))
    print('patched', path.name, OCCLUDED_MARK)



# A ray from a corner a convex fillet cuts away (the floor under a rounded rim) that enters the rounded mesh before what
# it met: traced again keeping the cut-away corners, left at the fillet for modoRoundEdges (EmbreeAccelerator::intersect).
BOUNCE_MARK = 'modoRoundPocketBounce'
INTERSECT_OLD = '    rtcIntersect1(mRootScene, (RTCRayHit*)&ray, &args);\n\n    if (ray.geomID != RTC_INVALID_GEOMETRY_ID &&\n        ray.instID == RTC_INVALID_GEOMETRY_ID) {'
INTERSECT_NEW = "    // Modo: a ray from a corner a rounded edge's fillet cuts away (the floor under a rounded rim) that enters the rounded\n    // mesh before what it met is on the fillet there (tools/port_round_edges.py, modoRoundPocketBounce): traced again\n    // keeping the cut-away corners, its hit is the mesh's own face behind the fillet, left at the fillet's distance for\n    // modoRoundEdges to take its point and normal. From inside the hard mesh its faces say nothing, and it went on.\n    const bool modoRounds = sModoRoundEdges && !sModoRoundEdges->grids.empty();\n    std::optional<mcrt_common::Ray> modoBefore;\n    if (modoRounds) modoBefore.emplace(ray);\n\n    rtcIntersect1(mRootScene, (RTCRayHit*)&ray, &args);\n\n    if (modoRounds) {\n        const float length = scene_rdl2::math::length(ray.dir);\n        if (length > 0.0f) {\n            const float d[3] = {ray.dir.x / length, ray.dir.y / length, ray.dir.z / length};\n            const float o[3] = {ray.org.x + ray.dir.x * ray.tnear, ray.org.y + ray.dir.y * ray.tnear, ray.org.z + ray.dir.z * ray.tnear};\n            const float reach = (ray.tfar - ray.tnear) * length;\n            const float near0 = 1e-5f * (1.0f + std::fabs(o[0]) + std::fabs(o[1]) + std::fabs(o[2]));\n            const rnde::Scene& edges = *sModoRoundEdges;\n            float best = -1.0f;\n            for (const rnde::Grid& grid : edges.grids) {\n                const float tp = rnde::pocketHit(grid, edges.edges.data(), edges.corners.data(), edges.cells.data(), edges.list.data(),\n                                                 o, d, near0, reach);\n                if (tp > 0.0f && (best < 0.0f || tp < best)) best = tp;\n            }\n            if (best > 0.0f) {\n                mcrt_common::Ray again = *modoBefore;\n                mcrt_common::IntersectContext hardContext;\n                hardContext.mRayExtension = &again.ext;\n                RTCIntersectArguments hardArgs;\n                rtcInitIntersectArguments(&hardArgs);\n                hardArgs.context = &hardContext.mRtcContext;\n                sModoRoundHard = true;\n                rtcIntersect1(mRootScene, (RTCRayHit*)&again, &hardArgs);\n                sModoRoundHard = false;\n                const float at = ray.tnear + best / length;\n                if (again.geomID != RTC_INVALID_GEOMETRY_ID && again.tfar >= at) {\n                    again.tfar = at;\n                    ray = again;\n                }\n            }\n        }\n    }\n\n    if (ray.geomID != RTC_INVALID_GEOMETRY_ID &&\n        ray.instID == RTC_INVALID_GEOMETRY_ID) {"


def patch_bounce():
    path = RENDERING / 'rt/EmbreeAccelerator.cc'
    raw = path.read_bytes().decode('utf-8')
    crlf = '\r\n' in raw
    text = raw.replace('\r\n', '\n')
    if BOUNCE_MARK in text:
        print('already applied', path.name, BOUNCE_MARK)
        return
    at = text.index('EmbreeAccelerator::intersect(mcrt_common::Ray& ray) const')
    found = text.index(INTERSECT_OLD, at)
    text = text[:found] + INTERSECT_NEW + text[found + len(INTERSECT_OLD):]
    if '#include <optional>' not in text:
        text = text.replace('#include "sdf_booleans.h"\n', '#include "sdf_booleans.h"\n#include <optional>\n', 1)
    path.write_bytes((text.replace('\n', '\r\n') if crlf else text).encode('utf-8'))
    print('patched', path.name, BOUNCE_MARK)


if __name__ == '__main__':
    main()
    patch_occluded()
    patch_bounce()

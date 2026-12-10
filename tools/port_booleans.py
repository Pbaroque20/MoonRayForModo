# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Render booleans by signed distance fields for MoonRay (MoonRay Source Override "Render booleans", MOONRAY_MODO_BOOLEANS).

Modo's Render Boolean items cut the surfaces they overlap as the scene renders; MoonRay has nothing of the kind. The kit
describes each cutter (a primitive's signed distance field, or a mesh's baked one, booleans/sdf_bake.cpp), which meshes
it cuts, and the cut faces it writes (the cutter's surface turned inward, one for each mesh cut), in a UserData named
/modo/render_booleans. This makes MoonRay's ray tracing use it (rt/EmbreeAccelerator.cc):

- as the acceleration structure is built, the description is read (booleans/sdf_booleans.h's Scene, its fields put
  into render space);
- each mesh it names (a mesh cut, or a cut face) is given one more intersection and occlusion filter, which turns a
  candidate hit away where sdf_booleans.h's kept() says the point is not there: inside a cutter of a mesh it cuts, or,
  on a cut face, outside the mesh it is the face of. Camera rays, reflections and shadows alike.

With MOONRAY_MODO_BOOLEANS=0 the description is not read, and no surface is cut (the cut faces, which the kit does not
write then, are not there either). Unset, it is on.

Run on the upstream tree before building; it can be run again (each step checks it is done)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ACCEL = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering/rt/EmbreeAccelerator.cc'


def edit(text, old, new):
    if new in text:
        return text
    if text.count(old) != 1:
        raise SystemExit('EmbreeAccelerator.cc: %r is there %d times, not once' % (old[:70], text.count(old)))
    return text.replace(old, new)


text = ACCEL.read_text(encoding='utf-8')
text = edit(text, """#include <tbb/concurrent_unordered_map.h>
""", """#include <tbb/concurrent_unordered_map.h>

// Modo: render booleans by signed distance fields (tools/port_booleans.py, MOONRAY_MODO_BOOLEANS).
#include "sdf_booleans.h"
#include <cstdio>
#include <cstdlib>
#include <memory>
#include <unordered_map>
""")
text = edit(text, """namespace moonray {
namespace rt {

""", """namespace moonray {
namespace rt {

// Modo: render booleans (tools/port_booleans.py). The kit's description, read as the scene's acceleration structure is
// built, and each filtered surface's role by its Embree user data. Written while building, read while rendering.
namespace {
std::unique_ptr<sdfb::Scene> sModoBooleans;
std::unordered_map<const void*, const sdfb::Role*> sModoBooleanRoles;

bool modoBooleansOn()
{
    static const bool on = [] {
        const char* value = std::getenv("MOONRAY_MODO_BOOLEANS");
        return !value || value[0] != '0';
    }();
    return on;
}

void modoBooleansRead(const scene_rdl2::rdl2::Layer* layer)
{
    sModoBooleanRoles.clear();
    sModoBooleans.reset();
    if (!modoBooleansOn() || !layer) return;
    const scene_rdl2::rdl2::SceneContext* context = layer->getSceneClass().getSceneContext();
    const std::string name = "/modo/render_booleans";
    if (!context->sceneObjectExists(name)) return;
    const scene_rdl2::rdl2::UserData* data = context->getSceneObject(name)->asA<scene_rdl2::rdl2::UserData>();
    if (!data || !data->hasStringData() || data->getStringValues().empty()) return;
    const scene_rdl2::math::Mat4d& m = *context->getRender2World();
    const double r2w[16] = {m.vx.x, m.vx.y, m.vx.z, m.vx.w, m.vy.x, m.vy.y, m.vy.z, m.vy.w,
                            m.vz.x, m.vz.y, m.vz.z, m.vz.w, m.vw.x, m.vw.y, m.vw.z, m.vw.w};
    auto scene = std::make_unique<sdfb::Scene>();
    if (!scene->read(data->getStringValues()[0], r2w)) {
        std::fprintf(stderr, "Render booleans: %s\\n", scene->error.c_str());
        return;
    }
    sModoBooleans = std::move(scene);
}

const sdfb::Role* modoBooleanRole(const scene_rdl2::rdl2::Geometry* geometry)
{
    if (!sModoBooleans || !geometry) return nullptr;
    auto found = sModoBooleans->roles.find(geometry->getName());
    return found == sModoBooleans->roles.end() ? nullptr : &found->second;
}

// A candidate hit turned away where the cutters say the point is not there (sdf_booleans.h's kept).
void modoBooleanFilter(const RTCFilterFunctionNArguments* args)
{
    auto found = sModoBooleanRoles.find(args->geometryUserPtr);
    if (found == sModoBooleanRoles.end() || !sModoBooleans) return;
    const sdfb::Role& role = *found->second;
    const sdfb::Cutter* cutters = sModoBooleans->cutters.data();
    const unsigned* list = sModoBooleans->cutterList.data();
    int* valid = args->valid;
    RTCRayN* rays = args->ray;
    const unsigned N = args->N;
    for (unsigned i = 0; i < N; ++i) {
        if (valid[i] == 0) continue;
        const float t = RTCRayN_tfar(rays, N, i);
        const float p[3] = {RTCRayN_org_x(rays, N, i) + t * RTCRayN_dir_x(rays, N, i),
                            RTCRayN_org_y(rays, N, i) + t * RTCRayN_dir_y(rays, N, i),
                            RTCRayN_org_z(rays, N, i) + t * RTCRayN_dir_z(rays, N, i)};
        if (!sdfb::kept(role, cutters, list, p)) valid[i] = 0;
    }
}
}  // namespace

""")
# The mesh's filters: the boolean's, where the description names it.
text = edit(text, """        filterManager->addOcclusionFilter(&skipOcclusionFilter);
        installFilterCallbacks(rtcGeom, filterManager);

        // set user data
        geom::internal::BVHUserData* userData =
            new geom::internal::BVHUserData(mLayer, &geomMesh, filterManager);
        mBVHUserData.emplace_back(userData);
        rtcSetGeometryUserData(rtcGeom, (void*)userData);
        geomMesh.mEmbreeUserData = (void*)userData;
""", """        filterManager->addOcclusionFilter(&skipOcclusionFilter);
        // Modo: a mesh render booleans cut, or a cut face (tools/port_booleans.py).
        const sdfb::Role* modoRole = modoBooleanRole(mGeometry);
        if (modoRole) {
            filterManager->addIntersectionFilter(&modoBooleanFilter);
            filterManager->addOcclusionFilter(&modoBooleanFilter);
        }
        installFilterCallbacks(rtcGeom, filterManager);

        // set user data
        geom::internal::BVHUserData* userData =
            new geom::internal::BVHUserData(mLayer, &geomMesh, filterManager);
        mBVHUserData.emplace_back(userData);
        rtcSetGeometryUserData(rtcGeom, (void*)userData);
        geomMesh.mEmbreeUserData = (void*)userData;
        if (modoRole) sModoBooleanRoles[(const void*)userData] = modoRole;
""")
# The description read as the scene's structure is built anew.
text = edit(text, """    scene_rdl2::rec_time::RecTime recTime;

    recTime.start();
    SharedSceneMap visitedBVHScene;""", """    scene_rdl2::rec_time::RecTime recTime;

    // Modo: render booleans (tools/port_booleans.py): the kit's description, read afresh when the whole structure is
    // built again (a partial update keeps the meshes it does not rebuild, and their roles).
    if (changeFlag == ChangeFlag::ALL) modoBooleansRead(layer);

    recTime.start();
    SharedSceneMap visitedBVHScene;""")
ACCEL.write_text(text, encoding='utf-8', newline='\n')
print('ported', ACCEL.relative_to(ROOT))

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's rounded edges in MoonRay, as shading (the user's choice, 2026-12-12: "i'm not asking for mathematically
precise but perceptual correctness, so you can use cheap techniques to get it, as long as it works for textures and
ngons"). Source Override "Rounded edges" (MOONRAY_MODO_ROUND_EDGES).

The kit finds each rounding mesh's sharp edges and corners (kit round_edges.py) and writes them, in world space, as the
UserData "/modo/round_edges" (its one string: rounding/round_core.h's text). MoonRay reads it before each frame
(pbr/core/Scene.cc preFrame), in render space. Where a hit is made ready for shading (the scalar integrator after
initIntersectionPhase2, both recursions; vector and XPU modes' shading handler after initIntersectionFull: on the
processor in every mode), a hit near a sharp edge stays where it is, with its UVs: its normals turn as across the
edge's fillet (a corner's ball; rnde::bend), the geometric one, which sides MoonRay's lights and sampled directions, and
the shading one (its smoothing kept; a bump turns it from there) by as much. Its point moves out along the turned
normal to the plane through the edge (rnde::liftPast, a fifth of the width at most on a square edge), from where no ray
it starts on the turned side meets the hard corner: the face turned from a light past its edge was else shadowed by its
own corner (a dark band along every edge), and its reflections went into the mesh. A mesh whose material lets light
through keeps its point (the kit's 'through' line): the light it refracts in starts there. A mesh rounded in its
highlights only (its MoonRay tab's Highlights Only, the kit's 'highlights' line) has the turn kept on the hit
(Intersection::mModoRoundDelta, a new member in the intersection's padding), and MoonRay's DwaBase material lights its
diffuse without it, its reflections with it (patch_highlights).

Nothing is traced differently: the ray tracing (Embree, and the graphics card in XPU mode) sees each mesh as it is, so
XPU mode renders rounded edges as the processor modes do. The mesh itself is left as it is: any polygons will do.
MOONRAY_MODO_ROUND_EDGES=0 (the plugin's preference off), or no such UserData: MoonRay as its source has it.

Until 2026-12-12 the corners were cut away with a filter on Embree's ray tracing (round_core.h's virtual fillets),
which XPU mode's graphics card does not run (black bands along rounded edges there); migrate() takes those changes out
of a tree they were applied to."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RENDERING = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering'
INTEGRATOR = RENDERING / 'pbr/integrator'
MARK = 'modoRoundEdges'
SHADING_MARK = 'Modo: rounded edges as shading'

DECLARATIONS = '''// Modo: rounded edges (tools/port_round_edges.py). modoRoundEdgesUpdate reads, before each frame, the sharp edges the
// scene's /modo/round_edges UserData holds; modoRoundEdges turns a hit's normals near one of them as across its fillet.
// Both do nothing where MoonRay was started with MOONRAY_MODO_ROUND_EDGES=0.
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
#include <cstdio>
#include <cstdlib>
#include <memory>
'''
INCLUDES_ANCHOR = '#include "PathIntegratorUtil.h"\n'

# The kit's text read into render space (world to render: the inverse of render to world, whose row vectors take a
# point as (p, 1) * M).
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
// ''' + SHADING_MARK + ''' (tools/port_round_edges.py, rounding/round_core.h).

namespace {

// The scene's rounding meshes' sharp edges, in render space: read before each frame, read while it renders.
std::unique_ptr<rnde::Scene> sModoRoundEdges;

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
    if (modoRoundEdgesOn() && context) {
        sModoRoundEdges = modoRoundEdgesRead(context);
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
    const rnde::Scene &edges = *sModoRoundEdges;
    const auto found = edges.byName.find(geometry->getName());
    if (found == edges.byName.end()) {
        return;
    }
    // The hit's normals on the side the ray arrived on: initIntersectionPhase1 turned them to it, but for a mesh with
    // explicit attributes, whose own sides are kept (turned back below).
    const scene_rdl2::math::Vec3f D = scene_rdl2::math::normalize(ray.getDirection());
    const bool facing = scene_rdl2::math::dot(isect.getNg(), D) <= 0.0f;
    const scene_rdl2::math::Vec3f ng = facing ? isect.getNg() : -isect.getNg();
    scene_rdl2::math::Vec3f ns = facing ? isect.getN() : -isect.getN();
    if (scene_rdl2::math::dot(ns, ng) < 0.0f) {
        ns = -ns;
    }
    const scene_rdl2::math::Vec3f P = isect.getP();
    const float p[3] = {P.x, P.y, P.z}, g[3] = {ng.x, ng.y, ng.z};
    float turn[3], lift = 0.0f;
    if (!rnde::bend(edges.grids[found->second], edges.edges.data(), edges.corners.data(), edges.cells.data(),
                    edges.list.data(), p, g, turn, lift)) {
        return;
    }
    // The geometric normal turned as across the fillet, kept facing the viewer (rnde::turned): the side MoonRay takes its
    // lights and sampled directions on, as a fillet's. The shading normal (its smoothing kept) turned by as much.
    const float wo[3] = {-D.x, -D.y, -D.z};
    float nb[3] = {g[0], g[1], g[2]};
    rnde::turned(nb, turn, wo);
    const scene_rdl2::math::Vec3f bent(nb[0], nb[1], nb[2]);
    scene_rdl2::math::Vec3f shading = ns + scene_rdl2::math::Vec3f(turn[0], turn[1], turn[2]);
    const float length = scene_rdl2::math::length(shading);
    shading = length > 0.0f ? shading / length : bent;
    isect.setN(facing ? shading : -shading);
    // Highlights Only (the object's MoonRay tab, rnde::GridHighlightsOnly): the turn in the shading normal alone, which
    // the reflections are lit by; the geometric normal (the side lights are taken on), the point (where its rays start)
    // and the diffuse keep the face's own. What the turn moved the shading normal by goes on the hit, for MoonRay's
    // material to light its diffuse without it (Intersection::mModoRoundDelta, DwaBase.ispc): the edges catch the light
    // in their reflections and never darken.
    if (edges.grids[found->second].flags & rnde::GridHighlightsOnly) {
        const scene_rdl2::math::Vec3f delta = shading - ns;
        isect.setModoRoundDelta(facing ? delta : -delta);
        return;
    }
    isect.setNg(facing ? bent : -bent);
    // Every ray from the hit starts at its point: moved out along the turned normal to the plane through the edge
    // (rnde::liftPast), from where a ray on the turned side never meets the hard corner, which would else shadow the face
    // turned from a light past its edge (a dark band along every edge) and stand in its reflections. A mesh whose
    // material lets light through keeps its point (the kit's 'through'): the light it refracts in starts there.
    if (lift > 0.0f && !edges.through.count(found->first)) {
        isect.setP(P + bent * lift);
    }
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
HOOK_COMMENT = "    // Modo: a hit near a rounding mesh's sharp edge is shaded as its fillet (tools/port_round_edges.py).\n"
PHASE2_HOOK = PHASE2 + HOOK_COMMENT + '''    modoRoundEdges(pbrTls->mTopLevelTls, scene, isect, ray);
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
BUNDLE_HOOK = BUNDLE + '    ' + HOOK_COMMENT + '''        modoRoundEdges(tls, scene, *isect, *ray);
'''


SHADING = RENDERING / 'shading'
DWABASE = ROOT / 'upstream/openmoonray/moonray/moonshine/lib/material/dwabase/ispc/DwaBase.ispc'
USD_PREVIEW = ROOT / 'upstream/openmoonray/moonray/moonray/dso/material/UsdPreviewSurface/UsdPreviewSurface.ispc'
HIGHLIGHTS_MARK = 'mModoRoundDelta'
HIGHLIGHTS = {
    SHADING / 'ispc/Intersection.hh': [
        ("    HVD_MEMBER(HVD_NAMESPACE(scene_rdl2::math, Vec3f), mModoSmoothOffset);  \\\n"
         "    HVD_ISPC_PAD(mPad2, 32)\n",
         "    HVD_MEMBER(HVD_NAMESPACE(scene_rdl2::math, Vec3f), mModoSmoothOffset);  \\\n"
         "    /* Modo: a rounded edge's turn, where the diffuse is lit without it */ \\\n"
         "    HVD_MEMBER(HVD_NAMESPACE(scene_rdl2::math, Vec3f), mModoRoundDelta);    \\\n"
         "    HVD_ISPC_PAD(mPad2, 20)\n"),
        ("    HVD_VALIDATE(Intersection, mModoSmoothOffset);                          \\\n",
         "    HVD_VALIDATE(Intersection, mModoSmoothOffset);                          \\\n"
         "    HVD_VALIDATE(Intersection, mModoRoundDelta);                            \\\n"),
    ],
    SHADING / 'Intersection.h': [
        ("    finline const scene_rdl2::math::Vec3f &getModoSmoothOffset() const { return mModoSmoothOffset; }\n",
         "    finline const scene_rdl2::math::Vec3f &getModoSmoothOffset() const { return mModoSmoothOffset; }\n\n"
         "    // Modo: on a rounded edge rounded in its highlights only (tools/port_round_edges.py), what the turn moved the\n"
         "    // shading normal by (N less the face's own, as N faces); the material lights its diffuse without it. Zero\n"
         "    // elsewhere (init clears it).\n"
         "    finline void setModoRoundDelta(const scene_rdl2::math::Vec3f &delta) { mModoRoundDelta = delta; }\n"
         "    finline const scene_rdl2::math::Vec3f &getModoRoundDelta() const { return mModoRoundDelta; }\n"),
    ],
    SHADING / 'ispc/State.isph': [
        ("    uIntersection.mModoSmoothOffset.z = extract(vState.mModoSmoothOffset.z, lane);\n",
         "    uIntersection.mModoSmoothOffset.z = extract(vState.mModoSmoothOffset.z, lane);\n\n"
         "    uIntersection.mModoRoundDelta.x = extract(vState.mModoRoundDelta.x, lane);\n"
         "    uIntersection.mModoRoundDelta.y = extract(vState.mModoRoundDelta.y, lane);\n"
         "    uIntersection.mModoRoundDelta.z = extract(vState.mModoRoundDelta.z, lane);\n"),
    ],
    DWABASE: [
        ("    } else {\n"
         "        params->mNormal = state.mN;\n"
         "        params->mDiffuseNormal = state.mN;\n"
         "    }\n"
         "}\n",
         "    } else {\n"
         "        params->mNormal = state.mN;\n"
         "        params->mDiffuseNormal = state.mN;\n"
         "    }\n\n"
         "    // Modo: a rounded edge rounded in its highlights only (tools/port_round_edges.py, the intersection's\n"
         "    // mModoRoundDelta): the diffuse lit by the face's own normal, the reflections (mNormal) by the turned one.\n"
         "    const varying Vec3f modoRoundDelta = state.mModoRoundDelta;\n"
         "    if (dot(modoRoundDelta, modoRoundDelta) > 0.0f) {\n"
         "        const varying Vec3f face = params->mDiffuseNormal - modoRoundDelta;\n"
         "        if (dot(face, face) > 0.0f) params->mDiffuseNormal = normalize(face);\n"
         "    }\n"
         "}\n"),
    ],
    # The kit's plain materials are UsdPreviewSurface: its Lambertian, by the face's own normal there too.
    USD_PREVIEW: [
        ("    // Diffuse\n"
         "    if (!isBlack(albedo)) {\n"
         "        LambertianBRDF diffuseRefl;\n"
         "        LambertianBRDF_init(diffuseRefl, N, albedo);\n",
         "    // Diffuse\n"
         "    if (!isBlack(albedo)) {\n"
         "        // Modo: a rounded edge rounded in its highlights only (tools/port_round_edges.py, the intersection's\n"
         "        // mModoRoundDelta): the diffuse lit by the face's own normal, the reflections (N) by the turned one.\n"
         "        varying Vec3f diffuseN = N;\n"
         "        const varying Vec3f modoRoundDelta = state.mModoRoundDelta;\n"
         "        if (dot(modoRoundDelta, modoRoundDelta) > 0.0f) {\n"
         "            const varying Vec3f face = N - modoRoundDelta;\n"
         "            if (dot(face, face) > 0.0f) diffuseN = normalize(face);\n"
         "        }\n"
         "        LambertianBRDF diffuseRefl;\n"
         "        LambertianBRDF_init(diffuseRefl, diffuseN, albedo);\n"),
    ],
}


def patch_highlights():
    """Highlights Only: the intersection's mModoRoundDelta (in its padding, so its size and every other member's place
    stay as they are), its accessors and lane copy, and DwaBase's diffuse normal without it. Each file once."""
    for path, changes in HIGHLIGHTS.items():
        text, crlf = read(path)
        if HIGHLIGHTS_MARK in text:
            print('already applied', path.name, HIGHLIGHTS_MARK)
            continue
        for old, new in changes:
            if text.count(old) != 1:
                raise SystemExit('rounded edges: %s has %d of %r' % (path.name, text.count(old), old[:60]))
            text = text.replace(old, new)
        write(path, text, crlf)
        print('patched', path.name, HIGHLIGHTS_MARK)


def read(path):
    raw = path.read_bytes().decode('utf-8')
    return raw.replace('\r\n', '\n'), '\r\n' in raw


def write(path, text, crlf):
    path.write_bytes((text.replace('\n', '\r\n') if crlf else text).encode('utf-8'))


def cut(text, start, end, keep_end=True, after=0):
    """text without the part from start up to end (the first after start; kept, or cut too): unchanged where start is not
    there."""
    at = text.find(start, after)
    if at < 0:
        return text, False
    stop = text.find(end, at + len(start))
    if stop < 0:
        raise SystemExit('rounded edges: no end %r after %r' % (end[:50], start[:50]))
    return text[:at] + text[stop if keep_end else stop + len(end):], True


# The geometric version's own lines (2026-12-09 to 12-11), each told by its start and end, or whole.
OLD_HOOK_COMMENT = "// Modo: a hit near a rounding mesh's sharp edge is on its fillet (tools/port_round_edges.py).\n"
OLD_DECLARATIONS_START = '// Modo: rounded edges (tools/port_round_edges.py). modoRoundEdgesUpdate reads, before each frame, the sharp edges the\n'
OLD_DECLARATIONS_END = '                    const mcrt_common::Ray &ray);\n\n'
OLD_DEFINITIONS_START = '\n//----------------------------------------------------------------------------\n// Modo: rounded edges (tools/port_round_edges.py, rounding/round_core.h).\n'
OLD_DEFINITIONS_LAST = '\nmodoRoundEdges(mcrt_common::ThreadLocalState *, const Scene *, shading::Intersection &isect, const mcrt_common::Ray &ray)\n{\n'
OLD_ACCEL_INCLUDE = '#include "round_core.h"\n'
OLD_ACCEL_BLOCK_START = "// Modo: rounded edges (tools/port_round_edges.py). The rounding meshes' sharp edges, read as the acceleration structure\n"
OLD_ACCEL_BLOCK_END = '}  // namespace\n\n'
OLD_ACCEL_FILTER = '''        // Modo: a rounding mesh's cut-away corners (tools/port_round_edges.py).
        const int modoRound = modoRoundGrid(mGeometry);
        if (modoRound >= 0) {
            filterManager->addIntersectionFilter(&modoRoundFilter);
            filterManager->addOcclusionFilter(&modoRoundFilter);
        }
'''
OLD_ACCEL_USER = '''        if (modoRound >= 0) sModoRoundGrids[(const void*)userData] = unsigned(modoRound);
'''
OLD_ACCEL_READ = '''    // Modo: the rounding meshes' sharp edges (tools/port_round_edges.py), read afresh with them.
    if (changeFlag == ChangeFlag::ALL) modoRoundEdgesLoad(layer);
'''
OLD_OCCLUDED_START = "    // Modo: a ray from a corner a rounded edge's fillet cuts away, blocked by the fillet (tools/port_round_edges.py,\n"
OLD_OCCLUDED_END = '    ray.id = 0;\n'
OLD_INTERSECT_START = "    // Modo: a ray from a corner a rounded edge's fillet cuts away (the floor under a rounded rim) that enters the rounded\n"
OLD_INTERSECT_END = '    rtcIntersect1(mRootScene, (RTCRayHit*)&ray, &args);\n'
OLD_RETRACE_START = '    if (modoRounds) {\n'
OLD_RETRACE_END = '    if (ray.geomID != RTC_INVALID_GEOMETRY_ID &&\n'
OLD_WORDS = ('modoRoundFilter', 'modoRoundPocket', 'sModoRoundHard', 'round_blend.h', 'virtualHit', 'pocketHit',
             'pocketBlocks', 'filletNormal', 'smoothedFillet', 'blendHit', 'BlendSet', 'modoRoundEdgesLoad', 'modoRounds')


def migrate():
    """The geometric version's changes out of a tree they were applied to; the shading version's hooks in their place."""
    changed = []
    path = INTEGRATOR / 'PathIntegratorUtil.h'
    text, crlf = read(path)
    if OLD_DECLARATIONS_START in text and 'onto its fillet' in text:
        text, _ = cut(text, OLD_DECLARATIONS_START, OLD_DECLARATIONS_END, keep_end=False)
        text = text.replace(DECLARATIONS_ANCHOR, DECLARATIONS + DECLARATIONS_ANCHOR, 1)
        write(path, text, crlf)
        changed.append(path.name)
    path = INTEGRATOR / 'PathIntegratorUtil.cc'
    text, crlf = read(path)
    if SHADING_MARK in text and DEFINITIONS not in text:
        # An earlier shading version (before Highlights Only): its definitions replaced by these.
        at = text.index('\n//----------------------------------------------------------------------------\n// ' + SHADING_MARK)
        last = text.index(OLD_DEFINITIONS_LAST, at)
        stop = text.index('\n}\n', last) + len('\n}\n')
        text = text[:at] + DEFINITIONS.rstrip('\n') + '\n' + text[stop:]
        write(path, text, crlf)
        changed.append(path.name + ' (definitions)')
        text, crlf = read(path)
    if OLD_DEFINITIONS_START in text and SHADING_MARK not in text:
        at = text.index(OLD_DEFINITIONS_START)
        last = text.index(OLD_DEFINITIONS_LAST, at)
        stop = text.index('\n}\n', last) + len('\n}\n')
        # The blank line that followed the old definitions stays (the new ones end with their own).
        text = text[:at] + DEFINITIONS.rstrip('\n') + '\n' + text[stop:]
        text = text.replace('#include "round_core.h"\n#include "round_blend.h"\n', '#include "round_core.h"\n', 1)
        write(path, text, crlf)
        changed.append(path.name)
    for path, count in ((INTEGRATOR / 'PathIntegrator.cc', 2), (RENDERING / 'pbr/handlers/ShadeBundleHandler.cc', 1)):
        text, crlf = read(path)
        if text.count(OLD_HOOK_COMMENT) == count:
            text = text.replace('    ' + OLD_HOOK_COMMENT, HOOK_COMMENT).replace(OLD_HOOK_COMMENT, HOOK_COMMENT.lstrip(' '))
            write(path, text, crlf)
            changed.append(path.name)
    path = RENDERING / 'rt/EmbreeAccelerator.cc'
    text, crlf = read(path)
    if 'modoRoundFilter' in text:
        text = text.replace(OLD_ACCEL_INCLUDE, '', 1)
        text, _ = cut(text, OLD_ACCEL_BLOCK_START, OLD_ACCEL_BLOCK_END, keep_end=False)
        for old in (OLD_ACCEL_FILTER, OLD_ACCEL_USER, OLD_ACCEL_READ):
            if text.count(old) != 1:
                raise SystemExit('rounded edges: EmbreeAccelerator.cc has %d of %r' % (text.count(old), old[:60]))
            text = text.replace(old, '')
        text, _ = cut(text, OLD_OCCLUDED_START, OLD_OCCLUDED_END)
        text, found = cut(text, OLD_INTERSECT_START, OLD_INTERSECT_END)
        if found:
            at = text.index('EmbreeAccelerator::intersect(mcrt_common::Ray& ray) const')
            text, _ = cut(text, OLD_RETRACE_START, OLD_RETRACE_END, after=at)
        if 'std::optional' not in text:
            text = text.replace('#include <optional>\n', '', 1)
        write(path, text, crlf)
        changed.append(path.name)
    for path in (INTEGRATOR / 'PathIntegratorUtil.h', INTEGRATOR / 'PathIntegratorUtil.cc', INTEGRATOR / 'PathIntegrator.cc',
                 RENDERING / 'pbr/handlers/ShadeBundleHandler.cc', RENDERING / 'rt/EmbreeAccelerator.cc'):
        left = [word for word in OLD_WORDS if word in read(path)[0]]
        if left:
            raise SystemExit('rounded edges: %s still has %s' % (path.name, ', '.join(left)))
    for name in changed:
        print('migrated', name)


def patch(path, changes):
    text, crlf = read(path)
    if MARK in text:
        print('already applied', path.name)
        return
    for old, new, count in changes:
        if text.count(old) != count:
            raise SystemExit('%s: expected %d, found %d: %s' % (path.name, count, text.count(old), old[:70]))
        text = text.replace(old, new)
    write(path, text, crlf)
    print('patched', path.name)


def main():
    migrate()
    patch(INTEGRATOR / 'PathIntegratorUtil.h', [(HEADER_INCLUDES_ANCHOR, HEADER_INCLUDES_ANCHOR + HEADER_INCLUDES, 1),
                                                (DECLARATIONS_ANCHOR, DECLARATIONS + DECLARATIONS_ANCHOR, 1)])
    patch(INTEGRATOR / 'PathIntegratorUtil.cc', [(INCLUDES_ANCHOR, INCLUDES_ANCHOR + INCLUDES, 1),
                                                 (DEFINITIONS_ANCHOR, DEFINITIONS_ANCHOR + DEFINITIONS, 1)])
    patch(INTEGRATOR / 'PathIntegrator.cc', [(PHASE2, PHASE2_HOOK, 2)])
    patch(RENDERING / 'pbr/core/Scene.cc', [(PREFRAME, PREFRAME_HOOK, 1)])
    patch(RENDERING / 'pbr/handlers/ShadeBundleHandler.cc', [(BUNDLE, BUNDLE_HOOK, 1)])
    patch_highlights()


if __name__ == '__main__':
    main()

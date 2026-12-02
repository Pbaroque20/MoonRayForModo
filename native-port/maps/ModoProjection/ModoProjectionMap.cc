// Modo's Texture Locator projections worked out at each point of the surface (moonray_modo/coordinates.py has the same
// arithmetic for the corners it bakes): an image laid on by Planar, Cubic, Cylindrical, Spherical or Front is read at
// the coordinates of the very point MoonRay shades, so a curved projection no longer needs a finely cut mesh and a
// spherical or cylindrical one has no seam to mend. Its output is (u, v, 0), for an Image Map's input texture
// coordinates or whatever else the kit reads a layer's coordinates with. The same in the ISPC code.
#include "attributes.cc"
#include "ModoProjectionMap_ispc_stubs.h"
#include <moonray/rendering/shading/MapApi.h>
#include <moonray/rendering/shading/Xform.h>
#include <cmath>
#include <memory>
using namespace scene_rdl2::math;
using namespace moonray::shading;

RDL2_DSO_CLASS_BEGIN(ModoProjectionMap, scene_rdl2::rdl2::Map)
public:
    ispc::ModoProjectionMap mData;  // first, where the ISPC code finds it
    std::unique_ptr<Xform> mXform;
    ModoProjectionMap(const scene_rdl2::rdl2::SceneClass& sc, const std::string& name) : Parent(sc, name) {
        mSampleFunc = sample;
        mSampleFuncv = (scene_rdl2::rdl2::SampleFuncv)ispc::ModoProjectionMap_getSampleFunc();
    }
    void update() override {
        mXform = std::make_unique<Xform>(this, nullptr, nullptr, nullptr);
        mData.mXform = mXform->getIspcXform();
    }
    static Vec3f byAxis(const Vec3f& p, int axis) {
        // The locator's Projection Axis: X looks along x, Y along y (coordinates.face).
        return axis == 0 ? Vec3f(p.y, p.z, p.x) : axis == 1 ? Vec3f(p.x, p.z, p.y) : p;
    }
    static void sample(const scene_rdl2::rdl2::Map* self, TLState* tls, const State& state, Color* out) {
        const auto* me = static_cast<const ModoProjectionMap*>(self);
        const int projection = me->get(attrProjection);
        const bool objectSpace = me->get(attrObjectSpace);
        const int space = objectSpace ? ispc::SHADING_SPACE_OBJECT : ispc::SHADING_SPACE_WORLD;
        float u = 0.0f, v = 0.0f;
        if (projection == 5) {
            // Front: where the point falls on the render camera's picture; where it stands in the world always counts.
            const Vec3f w = me->mXform->transformPoint(ispc::SHADING_SPACE_RENDER, ispc::SHADING_SPACE_WORLD, state, state.getP());
            const Vec4f c0 = me->get(attrCamera0), c1 = me->get(attrCamera1), c2 = me->get(attrCamera2);
            const float x = c0.x * w.x + c0.y * w.y + c0.z * w.z + c0.w;
            const float y = c1.x * w.x + c1.y * w.y + c1.z * w.z + c1.w;
            const float z = c2.x * w.x + c2.y * w.y + c2.z * w.z + c2.w;
            const Vec4f lens = me->get(attrLens);
            const Vec3f shift = me->get(attrShift);
            if (lens.w > 0.5f) {
                u = x / shift.z + 0.5f;
                v = y / (shift.z * lens.z / lens.y) + 0.5f;
            } else if (z < -1e-6f) {
                u = (x / -z * lens.x - shift.x) / lens.y + 0.5f;
                v = (y / -z * lens.x - shift.y) / lens.z + 0.5f;
            }
        } else {
            const Vec3f p = me->mXform->transformPoint(ispc::SHADING_SPACE_RENDER, space, state, state.getP());
            const Vec4f r0 = me->get(attrRow0), r1 = me->get(attrRow1), r2 = me->get(attrRow2);
            const int axis = me->get(attrAxis);
            const Vec3f q = byAxis(Vec3f(r0.x * p.x + r0.y * p.y + r0.z * p.z + r0.w,
                                         r1.x * p.x + r1.y * p.y + r1.z * p.z + r1.w,
                                         r2.x * p.x + r2.y * p.y + r2.z * p.z + r2.w), axis);
            if (projection == 1) {
                u = q.x + 0.5f; v = q.y + 0.5f;
            } else if (projection == 2) {
                u = 0.5f + std::atan2(q.x, q.z) / (2.0f * sPi); v = q.y + 0.5f;
            } else if (projection == 3) {
                const float length = std::max(1e-12f, std::sqrt(q.x * q.x + q.y * q.y + q.z * q.z));
                u = 0.5f + std::atan2(q.x, q.z) / (2.0f * sPi);
                v = 0.5f + std::asin(std::max(-1.0f, std::min(1.0f, q.y / length))) / sPi;
            } else if (projection == 4) {
                // Cubic: the side the surface faces most, by its own normal in the locator's space (the polygon's, where
                // the corners are baked).
                // The polygon's own facing, as its winding gives it: MoonRay turns Ng toward the viewer, which seen from behind
                // would choose the opposite side and mirror the image.
                const Vec3f facing = state.isEntering() ? state.getNg() : -state.getNg();
                const Vec3f ng = me->mXform->transformNormal(ispc::SHADING_SPACE_RENDER, space, state, facing);
                const Vec3f m0 = me->get(attrNormal0), m1 = me->get(attrNormal1), m2 = me->get(attrNormal2);
                // Over on Y: the bake crosses the points as the axis reorders them, and Y's reorder is a swap, which turns a cross product over.
                const Vec3f n = byAxis(Vec3f(dot(m0, ng), dot(m1, ng), dot(m2, ng)), axis) * (axis == 1 ? -1.0f : 1.0f);
                int dominant = 0;
                if (std::fabs(n.y) > std::fabs(n.x)) dominant = 1;
                if (std::fabs(n.z) > std::fabs(dominant == 0 ? n.x : n.y)) dominant = 2;
                const float sign = (dominant == 0 ? n.x : dominant == 1 ? n.y : n.z) >= 0.0f ? 1.0f : -1.0f;
                if (dominant == 0) { u = -sign * q.z + 0.5f; v = q.y + 0.5f; }
                else if (dominant == 1) { u = q.x + 0.5f; v = -sign * q.z + 0.5f; }
                else { u = sign * q.x + 0.5f; v = q.y + 0.5f; }
            }
        }
        // The layer's own placement of them: its UV matrix, rotation and wraps (coordinates.transform_uv).
        const Vec3f tu = me->get(attrUvU), tv = me->get(attrUvV);
        *out = Color(tu.x * u + tu.y * v + tu.z, tv.x * u + tv.y * v + tv.z, 0.0f);
    }
RDL2_DSO_CLASS_END(ModoProjectionMap)

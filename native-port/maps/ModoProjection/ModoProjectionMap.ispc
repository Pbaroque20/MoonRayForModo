// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Modo's Texture Locator projections at each point, in MoonRay's vector and XPU modes: as ModoProjectionMap.cc.
#include "attributes.isph"
#include <moonray/rendering/shading/ispc/MapApi.isph>
#include <moonray/rendering/shading/ispc/Xform.isph>
struct ModoProjectionMap { const uniform Xform * uniform mXform; };
ISPC_UTIL_EXPORT_UNIFORM_STRUCT_TO_HEADER(ModoProjectionMap);

static Vec3f byAxis(const Vec3f p, const uniform int axis) {
    if (axis == 0) return Vec3f_ctor(p.y, p.z, p.x);
    if (axis == 1) return Vec3f_ctor(p.x, p.z, p.y);
    return p;
}

static Color sample(const uniform Map* uniform map, uniform ShadingTLState* uniform tls, const varying State& state) {
    const uniform ModoProjectionMap* uniform me = MAP_GET_ISPC_PTR(ModoProjectionMap, map);
    const uniform int projection = getAttrProjection(map);
    const uniform int space = getAttrObjectSpace(map) ? SHADING_SPACE_OBJECT : SHADING_SPACE_WORLD;
    float u = 0.0f, v = 0.0f, edgeOn = 0.0f;
    if (projection == 5) {
        const Vec3f w = transformPoint(me->mXform, SHADING_SPACE_RENDER, SHADING_SPACE_WORLD, state, getP(state));
        const uniform Vec4f c0 = getAttrCamera0(map), c1 = getAttrCamera1(map), c2 = getAttrCamera2(map);
        const float x = c0.x * w.x + c0.y * w.y + c0.z * w.z + c0.w;
        const float y = c1.x * w.x + c1.y * w.y + c1.z * w.z + c1.w;
        const float z = c2.x * w.x + c2.y * w.y + c2.z * w.z + c2.w;
        const uniform Vec4f lens = getAttrLens(map);
        const uniform Vec3f shift = getAttrShift(map);
        if (lens.w > 0.5f) {
            u = x / shift.z + 0.5f;
            v = y / (shift.z * lens.z / lens.y) + 0.5f;
        } else if (z < -1e-6f) {
            u = (x / -z * lens.x - shift.x) / lens.y + 0.5f;
            v = (y / -z * lens.x - shift.y) / lens.z + 0.5f;
        }
    } else {
        const Vec3f p = transformPoint(me->mXform, SHADING_SPACE_RENDER, space, state, getP(state));
        const uniform Vec4f r0 = getAttrRow0(map), r1 = getAttrRow1(map), r2 = getAttrRow2(map);
        const uniform int axis = getAttrAxis(map);
        const Vec3f q0 = Vec3f_ctor(r0.x * p.x + r0.y * p.y + r0.z * p.z + r0.w,
                                    r1.x * p.x + r1.y * p.y + r1.z * p.z + r1.w,
                                    r2.x * p.x + r2.y * p.y + r2.z * p.z + r2.w);
        const Vec3f q = byAxis(q0, axis);
        if (projection == 6) {
            const uniform int plane = getAttrPlane(map);
            if (getAttrOutput(map) == 1) {
                const Vec3f ns = transformNormal(me->mXform, SHADING_SPACE_RENDER, space, state, getN(state));
                const uniform Vec3f m0 = getAttrNormal0(map), m1 = getAttrNormal1(map), m2 = getAttrNormal2(map);
                Vec3f n = Vec3f_ctor(dot(m0, ns), dot(m1, ns), dot(m2, ns));
                const float len = sqrt(n.x * n.x + n.y * n.y + n.z * n.z);
                if (len > 0.0f) n = n / len;
                const uniform float power = 1.0f + 25.0f * max(0.0f, getAttrHardness(map));
                const float ax = abs(n.x), ay = abs(n.y), az = abs(n.z);
                float wx = pow(max(ax - 0.5f, 0.0f), power), wy = pow(max(ay - 0.5f, 0.0f), power), wz = pow(max(az - 0.5f, 0.0f), power);
                float total = wx + wy + wz;
                if (!(total > 0.0f)) {
                    const int dominant = ay > ax ? (az > ay ? 2 : 1) : (az > ax ? 2 : 0);
                    wx = dominant == 0 ? 1.0f : 0.0f; wy = dominant == 1 ? 1.0f : 0.0f; wz = dominant == 2 ? 1.0f : 0.0f;
                    total = 1.0f;
                }
                const float share = plane == 0 ? wx / total : plane == 1 ? wy / total : plane == 2 ? wz / total : 0.0f;
                return Color_ctor(share, share, share);
            }
            if (plane == 0) { u = q0.z + 0.5f; v = q0.y + 0.5f; }
            else if (plane == 1) { u = q0.x + 0.5f; v = q0.z + 0.5f; }
            else { u = q0.x + 0.5f; v = q0.y + 0.5f; }
        } else if (projection == 1) {
            u = q.x + 0.5f; v = q.y + 0.5f;
            // Edge on to the projection: the checker's average there, as Modo (the scalar code says more).
            const Vec3f ng = transformNormal(me->mXform, SHADING_SPACE_RENDER, space, state, getNg(state));
            const uniform Vec3f m0 = getAttrNormal0(map), m1 = getAttrNormal1(map), m2 = getAttrNormal2(map);
            const Vec3f n = byAxis(Vec3f_ctor(dot(m0, ng), dot(m1, ng), dot(m2, ng)), axis);
            if (abs(n.z) <= 1e-4f * sqrt(n.x * n.x + n.y * n.y + n.z * n.z)) edgeOn = 1.0f;
        } else if (projection == 2) {
            u = 0.5f + atan2(q.x, q.z) / (2.0f * sPi); v = q.y + 0.5f;
        } else if (projection == 3) {
            const float len = max(1e-12f, sqrt(q.x * q.x + q.y * q.y + q.z * q.z));
            u = 0.5f + atan2(q.x, q.z) / (2.0f * sPi);
            v = 0.5f + asin(max(-1.0f, min(1.0f, q.y / len))) / sPi;
        } else if (projection == 4) {
            const Vec3f facing = getNg(state) * (isEntering(state) ? 1.0f : -1.0f);
            const Vec3f ng = transformNormal(me->mXform, SHADING_SPACE_RENDER, space, state, facing);
            const uniform Vec3f m0 = getAttrNormal0(map), m1 = getAttrNormal1(map), m2 = getAttrNormal2(map);
            const Vec3f n = byAxis(Vec3f_ctor(dot(m0, ng), dot(m1, ng), dot(m2, ng)), axis) * (axis == 1 ? -1.0f : 1.0f);
            int dominant = 0;
            if (abs(n.y) > abs(n.x)) dominant = 1;
            if (abs(n.z) > abs(dominant == 0 ? n.x : n.y)) dominant = 2;
            const float sign = (dominant == 0 ? n.x : dominant == 1 ? n.y : n.z) >= 0.0f ? 1.0f : -1.0f;
            if (dominant == 0) { u = -sign * q.z + 0.5f; v = q.y + 0.5f; }
            else if (dominant == 1) { u = q.x + 0.5f; v = -sign * q.z + 0.5f; }
            else { u = sign * q.x + 0.5f; v = q.y + 0.5f; }
        }
    }
    const uniform Vec3f tu = getAttrUvU(map), tv = getAttrUvV(map);
    return Color_ctor(tu.x * u + tu.y * v + tu.z, tv.x * u + tv.y * v + tv.z, edgeOn);
}
DEFINE_MAP_SHADER(ModoProjectionMap, sample)

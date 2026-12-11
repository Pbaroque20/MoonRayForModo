# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Open meshes refract alike from both sides.

MoonRay tells whether a ray enters or leaves the solid a surface bounds by the side it hits (IntersectionInit.cc
initIntersectionPhase1: entering where the ray meets the geometric normal head on), and a refractive material takes the
index of refraction the other way round when leaving: from glass to air. That is right for a closed mesh. An open one
(a single plane, a wing) has no inside: hit from behind it refracted as if light left glass, its Fresnel reflection and
bending otherwise than from its front, and past about 40 degrees it reflected everything (total internal reflection).
The user, 2026-12-11: two planes, one flipped, refracted differently, and a mosquito's wing was dark from one side.

Unless MoonRay is started with MOONRAY_MODO_OPEN_MESH_REFRACTION=0 (the plugin's preference off; unset is on), a mesh
with an open edge (an edge one triangle or quad alone borders, its vertices told apart by place, so a vertex split at a
UV seam or a hard edge opens nothing) and enclosing next to nothing (a sheet: what it encloses about its vertices'
middle under 0.04 x its area^1.5, so a glass ball open at its poles or a room missing a wall stays a solid) takes its
index of refraction as thin geometry does, from whichever side it is hit
(Ior.h ShaderIor, Ior.isph ShaderIor_init: MoonRay's own comment there says thin geometry is "non-manifold, not
water-tight"). Whether a hit is entering is left as MoonRay has it: a Two Sided map, fuzz, an outer specular coat, render
booleans and subsurface still tell the back from the front. Closed meshes are as MoonRay has them. The mesh is looked at
once, as its intersection structure is made (EmbreeAccelerator.cc createPolyMeshInBVH), and each hit on it carries the
flag ModoOpenSurface (Intersection.h, bit 12, and its ISPC twin).

The first version (2026-12-11, never released) made such hits entering outright, which a Two Sided map and render
booleans read too; this tool takes that edit back out where it finds it."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering'

HEADER = LIB / 'geom/prim/ModoOpenSurface.h'
HEADER_TEXT = '''// Modo: open meshes refract alike from both sides (tools/port_open_mesh_refraction.py).
#pragma once

#include "Mesh.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <unordered_map>
#include <vector>

namespace moonray {
namespace geom {
namespace internal {

/// True unless MoonRay was started with MOONRAY_MODO_OPEN_MESH_REFRACTION=0. Read once.
inline bool modoOpenMeshRefraction()
{
    static const bool on = [] {
        const char *value = std::getenv("MOONRAY_MODO_OPEN_MESH_REFRACTION");
        return !value || value[0] != '0';
    }();
    return on;
}

/// Whether a tessellated mesh is an open sheet: an edge that one face alone borders, its vertices told apart by place
/// (the first motion step's), so that vertices split at a seam do not open it, and next to nothing enclosed.
inline bool modoOpenSurface(const Mesh::TessellatedMesh &mesh)
{
    if (!modoOpenMeshRefraction() || mesh.mVertexBufferDesc.empty() || !mesh.mIndexBufferDesc.mData ||
        mesh.mFaceCount == 0 || mesh.mVertexCount == 0) {
        return false;
    }
    struct Key {
        uint32_t x, y, z;
        bool operator==(const Key &o) const { return x == o.x && y == o.y && z == o.z; }
    };
    struct Hash {
        size_t operator()(const Key &k) const
        {
            return size_t(k.x) * 0x9E3779B97F4A7C15ull ^ size_t(k.y) * 0xC2B2AE3D27D4EB4Full ^
                   size_t(k.z) * 0x165667B19E3779F9ull;
        }
    };
    const BufferDesc &vertices = mesh.mVertexBufferDesc[0];
    const char *vertexBase = static_cast<const char *>(vertices.mData) + vertices.mOffset;
    const size_t vertexStride = vertices.mStride ? vertices.mStride : 3 * sizeof(float);
    std::unordered_map<Key, uint32_t, Hash> places;
    places.reserve(mesh.mVertexCount);
    std::vector<uint32_t> canon(mesh.mVertexCount);
    for (size_t i = 0; i < mesh.mVertexCount; ++i) {
        Key k;
        std::memcpy(&k, vertexBase + i * vertexStride, sizeof(k));
        canon[i] = places.emplace(k, uint32_t(places.size())).first->second;
    }
    const size_t corners = mesh.mIndexBufferType == MeshIndexType::QUAD ? 4 : 3;
    const char *indexBase = static_cast<const char *>(mesh.mIndexBufferDesc.mData) + mesh.mIndexBufferDesc.mOffset;
    const size_t indexStride = mesh.mIndexBufferDesc.mStride ? mesh.mIndexBufferDesc.mStride : corners * sizeof(uint32_t);
    std::unordered_map<uint64_t, uint32_t> edges;
    edges.reserve(mesh.mFaceCount * 2);
    for (size_t f = 0; f < mesh.mFaceCount; ++f) {
        uint32_t raw[4];
        std::memcpy(raw, indexBase + f * indexStride, corners * sizeof(uint32_t));
        // The face's corners by place, a corner repeated (a triangle in a quad buffer) taken once.
        uint32_t v[4];
        size_t n = 0;
        bool bad = false;
        for (size_t c = 0; c < corners; ++c) {
            if (raw[c] >= canon.size()) { bad = true; break; }
            const uint32_t p = canon[raw[c]];
            if (n == 0 || v[n - 1] != p) v[n++] = p;
        }
        if (bad) continue;
        if (n > 1 && v[n - 1] == v[0]) --n;
        if (n < 3) continue;  // degenerate: no edge of the surface
        for (size_t e = 0; e < n; ++e) {
            const uint32_t a = v[e], b = v[(e + 1) % n];
            if (a == b) continue;
            ++edges[(uint64_t(std::min(a, b)) << 32) | std::max(a, b)];
        }
    }
    bool open = false;
    for (const auto &e : edges) {
        if (e.second == 1) { open = true; break; }
    }
    if (!open) return false;
    // A sheet, not a solid with a hole (a glass ball open at its poles, a room missing a wall): what it encloses about its
    // vertices' middle, against its area^1.5, under 0.04 (a flat sheet 0, a strip curved 30 degrees 0.02, a ball 0.094).
    double c[3] = {0, 0, 0};
    for (size_t i = 0; i < mesh.mVertexCount; ++i) {
        float p[3];
        std::memcpy(p, vertexBase + i * vertexStride, sizeof(p));
        for (int k = 0; k < 3; ++k) c[k] += p[k];
    }
    for (double &x : c) x /= double(mesh.mVertexCount);
    double volume = 0, area = 0;
    for (size_t f = 0; f < mesh.mFaceCount; ++f) {
        uint32_t raw[4];
        std::memcpy(raw, indexBase + f * indexStride, corners * sizeof(uint32_t));
        bool bad = false;
        for (size_t k = 0; k < corners; ++k) bad = bad || raw[k] >= mesh.mVertexCount;
        if (bad) continue;
        double q[4][3];
        for (size_t k = 0; k < corners; ++k) {
            float p[3];
            std::memcpy(p, vertexBase + raw[k] * vertexStride, sizeof(p));
            for (int j = 0; j < 3; ++j) q[k][j] = p[j] - c[j];
        }
        for (size_t k = 1; k + 1 < corners; ++k) {
            const double *a = q[0], *b = q[k], *d = q[k + 1];
            volume += (a[0] * (b[1] * d[2] - b[2] * d[1]) + a[1] * (b[2] * d[0] - b[0] * d[2]) + a[2] * (b[0] * d[1] - b[1] * d[0])) / 6.0;
            const double e[3] = {b[0] - a[0], b[1] - a[1], b[2] - a[2]}, g[3] = {d[0] - a[0], d[1] - a[1], d[2] - a[2]};
            const double x = e[1] * g[2] - e[2] * g[1], y = e[2] * g[0] - e[0] * g[2], z = e[0] * g[1] - e[1] * g[0];
            area += 0.5 * std::sqrt(x * x + y * y + z * z);
        }
    }
    return area > 0 && std::fabs(volume) < 0.04 * area * std::sqrt(area);
}

} // namespace internal
} // namespace geom
} // namespace moonray
'''

# The first version's edit, taken back out (first: what it made; second: MoonRay's own text).
UNDO = {
    'geom/IntersectionInit.cc': [(
        '''        // Modo: an open mesh has no inside, so it is entered from this side too (tools/port_open_mesh_refraction.py).
        isect.setIsEntering(primPtr->mModoOpenSurface);
''',
        '''        isect.setIsEntering(false);
''')],
}

EDITS = {
    'geom/prim/Primitive.h': [(
        '''    // These are used later by XPU
    void* mEmbreeUserData;
    unsigned int mEmbreeGeomID;
''',
        '''    // These are used later by XPU
    void* mEmbreeUserData;
    unsigned int mEmbreeGeomID;

    // Modo: an open mesh, entered from either side (tools/port_open_mesh_refraction.py, ModoOpenSurface.h).
    bool mModoOpenSurface = false;
''')],
    'rt/EmbreeAccelerator.cc': [(
        '''#include <moonray/rendering/geom/prim/Mesh.h>
''',
        '''#include <moonray/rendering/geom/prim/Mesh.h>
#include <moonray/rendering/geom/prim/ModoOpenSurface.h>
'''), (
        '''        geom::internal::Mesh::TessellatedMesh mesh;
        geomMesh.getTessellatedMesh(mesh);

        RTCGeometry rtcGeom;
''',
        '''        geom::internal::Mesh::TessellatedMesh mesh;
        geomMesh.getTessellatedMesh(mesh);
        // Modo: whether it is open, entered from either side (tools/port_open_mesh_refraction.py).
        geomMesh.mModoOpenSurface = geom::internal::modoOpenSurface(mesh);

        RTCGeometry rtcGeom;
''')],
    'geom/IntersectionInit.cc': [(
        '''        // Flip both geometric and shading normal towards the "viewer"
        isect.setN(-isect.getN());
        isect.setNg(-isect.getNg());
        isect.setIsEntering(false);
    }
''',
        '''        // Flip both geometric and shading normal towards the "viewer"
        isect.setN(-isect.getN());
        isect.setNg(-isect.getNg());
        isect.setIsEntering(false);
    }
    // Modo: an open mesh refracts as thin geometry from either side (tools/port_open_mesh_refraction.py).
    isect.setModoOpenSurface(primPtr->mModoOpenSurface);
''')],
    'shading/Intersection.h': [(
        '''        HasExplicitAttributes   = 1 << 11
    };
''',
        '''        HasExplicitAttributes   = 1 << 11,

        // Modo: on an open mesh, whose index of refraction is thin geometry's (tools/port_open_mesh_refraction.py).
        ModoOpenSurface         = 1 << 12
    };
'''), (
        '''    finline void setIsEntering(bool entering) { mFlags.set(Entering, entering); }
''',
        '''    finline void setIsEntering(bool entering) { mFlags.set(Entering, entering); }

    /// Modo: is the hit surface an open mesh (tools/port_open_mesh_refraction.py) ?
    finline bool isModoOpenSurface() const { return mFlags.get(ModoOpenSurface); }
    finline void setModoOpenSurface(bool open) { mFlags.set(ModoOpenSurface, open); }
''')],
    'shading/ispc/Intersection.isph': [(
        '''    INTERSECTION_FLAGS_HAS_EXPLICIT_ATTRIBUTES     = 1 <<11
};
''',
        '''    INTERSECTION_FLAGS_HAS_EXPLICIT_ATTRIBUTES     = 1 <<11,

    // Modo: on an open mesh, whose index of refraction is thin geometry's (tools/port_open_mesh_refraction.py).
    INTERSECTION_FLAGS_MODO_OPEN_SURFACE           = 1 <<12
};
''')],
    'shading/State.h': [(
        '''    bool isEntering()           const;
''',
        '''    bool isEntering()           const;
    bool isModoOpenSurface()    const;  // Modo: tools/port_open_mesh_refraction.py
''')],
    'shading/State.cc': [(
        '''bool State::isEntering()          const { return mIntersection->isEntering();          }
''',
        '''bool State::isEntering()          const { return mIntersection->isEntering();          }
bool State::isModoOpenSurface()   const { return mIntersection->isModoOpenSurface();   }
''')],
    'shading/Ior.h': [(
        '''        mIncident = (state.isEntering() || isThinGeometry) ? state.getMediumIor() : materialIor;
        mTransmitted = (state.isEntering() || isThinGeometry) ? materialIor : state.getMediumIor();
''',
        '''        // Modo: an open mesh is such geometry (tools/port_open_mesh_refraction.py).
        isThinGeometry = isThinGeometry || state.isModoOpenSurface();
        mIncident = (state.isEntering() || isThinGeometry) ? state.getMediumIor() : materialIor;
        mTransmitted = (state.isEntering() || isThinGeometry) ? materialIor : state.getMediumIor();
'''), (
        '''        mIncident = state.isEntering() ? mediumIor : isThinGeometry ? mediumIor : materialIor;
        mTransmitted = state.isEntering() ? materialIor : isThinGeometry ? materialIor : mediumIor;
''',
        '''        // Modo: an open mesh is thin geometry (tools/port_open_mesh_refraction.py).
        isThinGeometry = isThinGeometry || state.isModoOpenSurface();
        mIncident = state.isEntering() ? mediumIor : isThinGeometry ? mediumIor : materialIor;
        mTransmitted = state.isEntering() ? materialIor : isThinGeometry ? materialIor : mediumIor;
''')],
    'shading/ispc/Ior.isph': [(
        '''    shaderIor->mIncident =      (isEntering(state) || isThinGeometry) ? 1.0f : materialIor;
    shaderIor->mTransmitted =   (isEntering(state) || isThinGeometry) ? materialIor : 1.0f;
''',
        '''    // Modo: an open mesh is thin geometry (tools/port_open_mesh_refraction.py).
    const varying bool thin = isThinGeometry || Flags_get(state.mFlags, INTERSECTION_FLAGS_MODO_OPEN_SURFACE);
    shaderIor->mIncident =      (isEntering(state) || thin) ? 1.0f : materialIor;
    shaderIor->mTransmitted =   (isEntering(state) || thin) ? materialIor : 1.0f;
''')],
}


def main():
    changed = []
    if not HEADER.exists() or HEADER.read_text(encoding='utf-8') != HEADER_TEXT:
        HEADER.write_text(HEADER_TEXT, encoding='utf-8', newline='\n')
        changed.append(str(HEADER.relative_to(ROOT)))
    for name in sorted(set(UNDO) | set(EDITS)):
        path = LIB / name
        raw = path.read_bytes().decode('utf-8')
        crlf = '\r\n' in raw
        text = raw.replace('\r\n', '\n')
        before = text
        for made, original in UNDO.get(name, []):
            if made in text:
                text = text.replace(made, original)
        for old, new in EDITS.get(name, []):
            if new in text:
                continue
            if text.count(old) != 1:
                raise SystemExit('%s: the text to patch is not there once' % name)
            text = text.replace(old, new)
        if text != before:
            path.write_bytes((text.replace('\n', '\r\n') if crlf else text).encode('utf-8'))
            changed.append(name)
    print('APPLIED' if changed else 'already applied', *changed)


if __name__ == '__main__':
    main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The lights a camera ray sees are looked for from where the ray starts, not from the middle of the camera.

A camera ray that meets a surface may pass a light the camera sees on its way (Visible in Camera). MoonRay's vector code
(PathIntegratorBundled.ispc, the vectorized and XPU modes) looks for it once the ray has been moved to the surface it
hit (ShadeBundleHandler.cc, Ray::transfer), and takes the origin of render space for the ray's start: the place of a
pinhole camera. A ray that starts elsewhere finds the light in the wrong place, or not at all: through a lens with
depth of field or the kit's dwVintageCamera (a point of the lens), an orthographic camera (its own place on the image
plane) and a stereo camera (the eye). An area light in the coffee maker scene stood six pixels of 280 to the left
through a Helios 44-2 at f/5.5, its edge 34 to 48 percent too bright; an orthographic camera did not show one at all.

A partly see-through surface makes two rays of one: the surface's, which takes the presence's share of the light, and
the one that goes on, which takes the rest. So a light in front of the surface is whole only if both find it. The ray
that goes on looked from render space's origin too, but no further than its own length (from the surface to the next),
and where it met nothing more (RayHandlers.cc, XPURayHandlers.cc) from the surface on. A card of presence 0.5 behind a
light 4 m away halved the light, unless the next surface stood more than 4 m behind the card; and a light behind such a
card was missed where the next surface was nearer to the card than the light to the camera.

MoonRay's scalar mode (PathIntegrator.cc, computeRadianceLightsInCamera) looks from the ray's own start, before the
light is shared out, and is right in all of these.

Unless MoonRay is started with MOONRAY_MODO_LENS_LIGHTS=0 (the plugin's preference off; unset is on), a camera's ray looks
from where its path starts, the see-through surfaces it came through counted in (PathVertex::pathDistance), as far as
what it met. A ray from render space's origin keeps exactly that origin, so the picture of a pinhole camera without
such surfaces is the same to the bit. Off, as MoonRay has it. Running it again changes nothing."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PBR = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering/pbr'

HEADER = PBR / 'core/ModoLensLights.h'
HEADER_TEXT = '''// Modo: the lights a camera ray sees, looked for from where the ray starts (tools/port_lens_lights.py).
#pragma once

#include <cstdlib>

namespace moonray {
namespace pbr {

/// True unless MoonRay was started with MOONRAY_MODO_LENS_LIGHTS=0. Read once.
inline bool modoLensLights()
{
    static const bool on = [] {
        const char *value = std::getenv("MOONRAY_MODO_LENS_LIGHTS");
        return !value || value[0] != '0';
    }();
    return on;
}

} // namespace pbr
} // namespace moonray
'''

EDITS = {
    'integrator/PathIntegrator.isph': [
        ('''// Modo: mirror and refraction bounces past Total bounces' switch (tools/port_mirror_outside_total.py)
extern "C" uniform int
CPP_modoMirrorOutsideTotal();
''', '''// Modo: mirror and refraction bounces past Total bounces' switch (tools/port_mirror_outside_total.py)
extern "C" uniform int
CPP_modoMirrorOutsideTotal();

// Modo: the lights a camera ray sees, from where it starts: the switch (tools/port_lens_lights.py)
extern "C" uniform int
CPP_modoLensLights();
'''),
    ],
    'integrator/PathIntegratorUtil.h': [
        ('''// Modo: mirror and refraction bounces past Total bounces' switch (tools/port_mirror_outside_total.py)
int CPP_modoMirrorOutsideTotal();
''', '''// Modo: mirror and refraction bounces past Total bounces' switch (tools/port_mirror_outside_total.py)
int CPP_modoMirrorOutsideTotal();

// Modo: the lights a camera ray sees, from where it starts: the switch, 1 for on (tools/port_lens_lights.py)
int CPP_modoLensLights();
'''),
    ],
    'integrator/PathIntegratorUtil.cc': [
        ('''#include <moonray/rendering/pbr/core/ModoMirrorDepth.h>
''', '''#include <moonray/rendering/pbr/core/ModoMirrorDepth.h>
#include <moonray/rendering/pbr/core/ModoLensLights.h>
'''),
        ('''int
CPP_modoMirrorOutsideTotal()
{
    return modoMirrorOutsideTotal() ? 1 : 0;
}
''', '''int
CPP_modoMirrorOutsideTotal()
{
    return modoMirrorOutsideTotal() ? 1 : 0;
}

// Modo: the lights a camera ray sees, from where it starts: the switch, 1 for on (tools/port_lens_lights.py).
int
CPP_modoLensLights()
{
    return modoLensLights() ? 1 : 0;
}
'''),
    ],
    'integrator/PathIntegratorBundled.ispc': [
        ('''            varying Vec3f origin = Vec3f_ctor(0.0f, 0.0f, 0.0f);

            // No lobe lightsets because this is a primary ray
            varying int lightIdx = LightSet_intersect(pbrTls, visibleLightSet, origin, cullingNormal,
                                                      Ray_getDirection(ray), Ray_getTime(ray), Ray_getEnd(ray), false,
''', '''            varying Vec3f origin = Vec3f_ctor(0.0f, 0.0f, 0.0f);
            // Modo: which is where a pinhole camera's rays start. Others start at a point of the lens or on the image
            // plane: the way back from the hit, the see-through surfaces the path came through counted in, for each of
            // those took its share alone of a light before it (tools/port_lens_lights.py). A path from render space's
            // origin keeps it to the last bit.
            varying float modoWay = Ray_getEnd(ray);
            if (CPP_modoLensLights() != 0) {
                modoWay = pv.pathDistance + modoWay;
                const varying Vec3f modoStart = Ray_getOrigin(ray) - Ray_getDirection(ray) * modoWay;
                if (lengthSqr(modoStart) > 1e-10f * modoWay * modoWay) {
                    origin = modoStart;
                }
            }

            // No lobe lightsets because this is a primary ray
            varying int lightIdx = LightSet_intersect(pbrTls, visibleLightSet, origin, cullingNormal,
                                                      Ray_getDirection(ray), Ray_getTime(ray), modoWay, false,
'''),
    ],
}
# The two handlers of rays that met nothing: the same lines in both.
for _name in ('handlers/RayHandlers.cc', 'handlers/XPURayHandlers.cc'):
    EDITS[_name] = [
        ("""#include <moonray/rendering/pbr/core/ModoGlassAlpha.h>
""", """#include <moonray/rendering/pbr/core/ModoGlassAlpha.h>
#include <moonray/rendering/pbr/core/ModoLensLights.h>
"""),
        ("""                    IntegratorSample1D lightChoiceSamples(sid);
                    hitLight = fs.mScene->intersectVisibleLight(rs->mRay,
""", """                    IntegratorSample1D lightChoiceSamples(sid);
                    // Modo: from where the path starts, not from the see-through surface it came through last: that
                    // took its share alone of a light before it (tools/port_lens_lights.py).
                    mcrt_common::RayDifferential modoRay = rs->mRay;
                    if (modoLensLights() && rs->mPathVertex.pathDistance > 0.f) {
                        modoRay.org = rs->mRay.org - rs->mRay.dir * rs->mPathVertex.pathDistance;
                    }
                    hitLight = fs.mScene->intersectVisibleLight(modoRay,
"""),
        ("""                            hitLight->eval(tls, rs->mRay.getDirection(), rs->mRay.getOrigin(),
""", """                            hitLight->eval(tls, modoRay.getDirection(), modoRay.getOrigin(),
"""),
    ]


def main():
    changed = []
    if not HEADER.is_file() or HEADER.read_text(encoding='utf-8') != HEADER_TEXT:
        HEADER.write_text(HEADER_TEXT, encoding='utf-8', newline='\n')
        changed.append(HEADER.name)
    for name, edits in EDITS.items():
        path = PBR / name
        raw = path.read_bytes().decode('utf-8')
        ending = '\r\n' if '\r\n' in raw else '\n'  # each file keeps its own line endings
        text = raw.replace('\r\n', '\n')
        before = text
        for old, new in edits:
            if new in text:
                continue
            if text.count(old) != 1:
                raise SystemExit('%s: expected one match for %r' % (name, old.splitlines()[0]))
            text = text.replace(old, new, 1)
        if text != before:
            path.write_bytes(text.replace('\n', ending).encode('utf-8'))
            changed.append(name)
    print('changed: ' + (', '.join(changed) if changed else 'nothing (already ported)'))


if __name__ == '__main__':
    main()

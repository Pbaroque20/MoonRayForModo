# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A light seen by the camera alone: what the camera sees, whatever its lobe visibility.

MoonRay finds what a camera ray sees of the lights (Scene::intersectVisibleLight, Scene::pickVisibleLights) among those
with Visible in Camera on, and then tests each against the ray's lobe mask, ALL_VISIBLE: a light whose every lobe
visibility (visible_diffuse_reflection ... visible_mirror_transmission) is off fails that test (light/LightUtil.cc
isLightActive: visibilityMask & light->getVisibilityMask() == 0), so the camera never sees it. Such a light is the kit's
camera background (Render Settings > Camera Background: Color or Image; kit background.py): an EnvLight seen by the
camera and lighting nothing. MoonRay rendered it black where XPU2 and MoonLightIPR show it (the soak tests,
render_settings, 2026-12-01: frames background_red, _blue, _bright and _image, the gaps between the tiles black).

Unless MoonRay is started with MOONRAY_MODO_CAMERA_ONLY_LIGHTS=0 (the plugin's preference off; unset is on), a camera
ray's mask carries a bit of its own (modoCameraRayMask) that lets a light in the visible light set through whatever its
lobe visibility; lighting rays are as before. Off, as MoonRay has it. Running it again changes nothing."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PBR = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering/pbr'

HEADER = PBR / 'core/ModoCameraLights.h'
HEADER_TEXT = '''// Modo: a light seen by the camera alone is seen, whatever its lobe visibility (tools/port_camera_only_lights.py).
#pragma once

#include <cstdlib>

namespace moonray {
namespace pbr {

/// True unless MoonRay was started with MOONRAY_MODO_CAMERA_ONLY_LIGHTS=0. Read once.
inline bool modoCameraOnlyLights()
{
    static const bool on = [] {
        const char *value = std::getenv("MOONRAY_MODO_CAMERA_ONLY_LIGHTS");
        return !value || value[0] != '0';
    }();
    return on;
}

/// A camera ray's own bit in a light visibility mask, past every lobe bit (scene_rdl2 ALL_VISIBLE is 0x7ff).
constexpr int sModoCameraRayMask = 1 << 30;

/// The mask a camera ray tests the visible lights with.
inline int modoCameraRayMask(int lobes)
{
    return modoCameraOnlyLights() ? (lobes | sModoCameraRayMask) : lobes;
}

} // namespace pbr
} // namespace moonray
'''

EDITS = {
    'core/Scene.cc': [
        ('''#include "Util.h"
#include <moonray/common/time/Timer.h>
''', '''#include "Util.h"
#include "ModoCameraLights.h"
#include <moonray/common/time/Timer.h>
'''),
        ('''    int lightIdx = mVisibleLightSet.intersect(ray.getOrigin(), nullptr, ray.getDirection(), ray.getTime(),
        maxDistance, false, samples, ray.getDepth(), rdl2::ALL_VISIBLE, lightIsect, numHits,
        /* lightset */ nullptr, Rdl2LightSetList());
''', '''    // Modo: a camera ray sees a light whatever its lobe visibility (tools/port_camera_only_lights.py).
    int lightIdx = mVisibleLightSet.intersect(ray.getOrigin(), nullptr, ray.getDirection(), ray.getTime(),
        maxDistance, false, samples, ray.getDepth(), modoCameraRayMask(rdl2::ALL_VISIBLE), lightIsect, numHits,
        /* lightset */ nullptr, Rdl2LightSetList());
'''),
        ('''        if (!(rdl2::ALL_VISIBLE & light->getVisibilityMask())) {
            // skip light if it is masked
            continue;
        }

        // test light for intersection
''', '''        // Modo: not when a camera ray sees a light whatever its lobe visibility (tools/port_camera_only_lights.py).
        if (!modoCameraOnlyLights() && !(rdl2::ALL_VISIBLE & light->getVisibilityMask())) {
            // skip light if it is masked
            continue;
        }

        // test light for intersection
'''),
    ],
    'light/LightUtil.cc': [
        ('''#include "LightUtil.h"
#include "LightSet.h"
''', '''#include "LightUtil.h"
#include "LightSet.h"
#include <moonray/rendering/pbr/core/ModoCameraLights.h>
'''),
        ('''    if ((visibilityMask & light->getVisibilityMask()) == 0) {
        // skip light if it is masked
        return false;
    }
''', '''    // Modo: a camera ray (its own bit, sModoCameraRayMask) sees a light whatever its lobe visibility
    // (tools/port_camera_only_lights.py).
    if ((visibilityMask & light->getVisibilityMask()) == 0 && !(visibilityMask & sModoCameraRayMask)) {
        // skip light if it is masked
        return false;
    }
'''),
    ],
}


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

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay's Wireframe output weighted by presence in vector and XPU modes, as in scalar mode: 0 to 1 through Dissolve.

A camera ray that meets a partly present surface (Dissolve, presence below 1) goes on through it. Scalar mode
(PathIntegrator) writes the surface's state outputs at its presence share of the pixel and what is behind at the rest,
so the Wireframe output, an edge 1 and else 0, stays 0 to 1. Vector and XPU modes (ShadeBundleHandler) write them
before the surface's presence is known, at its whole share, and what is behind adds its own: the soak's Dissolve 60%
cell read up to 1.6 (the soak tests, outputs, 2026-12-01; decided 2026-12-01: keep it 0 to 1).

Unless MoonRay is started with MOONRAY_MODO_WIREFRAME_PRESENCE=0 (the plugin's preference off; unset is on), the
vector path's Wireframe entry is weighted by the surface's presence, as scalar's is. The other state outputs are left as
MoonRay has them. Off, as MoonRay has it. Running it again changes nothing."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PBR = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering/pbr'

HEADER = PBR / 'core/ModoWireframePresence.h'
HEADER_TEXT = '''// Modo: the Wireframe output weighted by presence in vector mode (tools/port_wireframe_presence.py).
#pragma once

#include <cstdlib>

namespace moonray {
namespace pbr {

/// True unless MoonRay was started with MOONRAY_MODO_WIREFRAME_PRESENCE=0. Read once.
inline bool modoWireframePresence()
{
    static const bool on = [] {
        const char *value = std::getenv("MOONRAY_MODO_WIREFRAME_PRESENCE");
        return !value || value[0] != '0';
    }();
    return on;
}

} // namespace pbr
} // namespace moonray
'''

AOV_H_EDITS = [
    ('''// Same as above but called when we have volume position/depth AOVs
//  but no hard-surface isect.
void aovSetStateVarsVolumeOnly(''', '''// Modo: the Wireframe entries of dest (as aovSetStateVars filled it) times scale (tools/port_wireframe_presence.py).
void aovScaleWireframe(const AovSchema &aovSchema, float scale, float *dest);

// Same as above but called when we have volume position/depth AOVs
//  but no hard-surface isect.
void aovSetStateVarsVolumeOnly('''),
]
AOV_CC_EDITS = [
    ('''void
aovSetStateVarsVolumeOnly(pbr::TLState *pbrTls,''', '''// Modo: the Wireframe entries times scale (tools/port_wireframe_presence.py).
void
aovScaleWireframe(const AovSchema &aovSchema, float scale, float *dest)
{
    for (const auto &entry: aovSchema) {
        if (entry.type() == AOV_TYPE_STATE_VAR && entry.id() == AOV_SCHEMA_ID_WIREFRAME &&
            entry.filter() == AOV_FILTER_AVG) {
            *dest *= scale;
        }
        dest += entry.numChannels();
    }
}

void
aovSetStateVarsVolumeOnly(pbr::TLState *pbrTls,'''),
]
HANDLER_EDITS = [
    ('''#include <moonray/rendering/pbr/core/Aov.h>
''', '''#include <moonray/rendering/pbr/core/Aov.h>
#include <moonray/rendering/pbr/core/ModoWireframePresence.h>
'''),
    ('''                aovSetPrimAttrs(pbrTls,
                                 *fs.mAovSchema,
                                 ext->getAovFlags(),
                                 *isect,
                                 pv.pathPixelWeight,
                                 aovs);
                aovAddToBundledQueue(''', '''                aovSetPrimAttrs(pbrTls,
                                 *fs.mAovSchema,
                                 ext->getAovFlags(),
                                 *isect,
                                 pv.pathPixelWeight,
                                 aovs);
                // Modo: the Wireframe at this surface's presence share, as scalar mode writes it; what is seen
                // through it adds the rest (tools/port_wireframe_presence.py).
                if (modoWireframePresence()) {
                    const float presence = shading::presence(&material, shadingTls, shading::State(isect));
                    if (presence < 1.f) {
                        aovScaleWireframe(*fs.mAovSchema, presence > 0.f ? presence : 0.f, aovs);
                    }
                }
                aovAddToBundledQueue('''),
]


def patch(path, edits):
    raw = path.read_bytes().decode('utf-8')
    ending = '\r\n' if '\r\n' in raw else '\n'  # each file keeps its own line endings
    text = raw.replace('\r\n', '\n')
    before = text
    for old, new in edits:
        if new in text:
            continue
        if text.count(old) != 1:
            raise SystemExit('%s: expected one match for %r' % (path.name, old.splitlines()[0]))
        text = text.replace(old, new, 1)
    if text != before:
        path.write_bytes(text.replace('\n', ending).encode('utf-8'))
        return True
    return False


def main():
    changed = []
    if not HEADER.is_file() or HEADER.read_text(encoding='utf-8') != HEADER_TEXT:
        HEADER.write_text(HEADER_TEXT, encoding='utf-8', newline='\n')
        changed.append(HEADER.name)
    for path, edits in ((PBR / 'core/Aov.h', AOV_H_EDITS), (PBR / 'core/Aov.cc', AOV_CC_EDITS),
                        (PBR / 'handlers/ShadeBundleHandler.cc', HANDLER_EDITS)):
        if patch(path, edits):
            changed.append(path.name)
    print('changed: ' + (', '.join(changed) if changed else 'nothing (already ported)'))


if __name__ == '__main__':
    main()

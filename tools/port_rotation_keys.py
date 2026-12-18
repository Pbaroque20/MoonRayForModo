# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay XPU's keys along a turning instance's arc, as many as the camera's Rotation Motion Keys.

A mesh with use_rotation_motion_blur is an instance whose transform MoonRay slerps over the shutter (convertForMotionBlur,
MotionTransform). OptiX can only lerp between a motion transform's keys, so MoonRay XPU places the transform at a fixed
64 keys along the arc (OptixGPUInstance::sNumMotionKeys) and lerps between them. The kit's cameras have their own
Rotation Motion Keys (camera_motion, the user, 2026-12-17: "the user can set the number of keys"), which XPU2 takes as its
steps along the arc.

With MOONRAY_MODO_ROTATION_KEYS set to a count from 2 to 129 (the plugin's preference "Rotation motion keys" on: the
render camera's count), MoonRay XPU places that many keys; unset, 0 or out of bounds, 64, as MoonRay has it. Read once
a process. Running it again changes nothing."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OPTIX = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering/rt/gpu/optix'

HEADER_EDITS = [
    ('''    static const int sNumMotionKeys = 64;
    OptixGPUXform mXforms[sNumMotionKeys];
''', '''    static const int sNumMotionKeys = 64;
    // Modo: as many keys as MOONRAY_MODO_ROTATION_KEYS asks, 2 to 129, else sNumMotionKeys (tools/port_rotation_keys.py).
    static const int sMaxMotionKeys = 129;
    static int numMotionKeys();
    OptixGPUXform mXforms[sMaxMotionKeys];
'''),
]

INSTANCE_EDITS = [
    ('''namespace moonray {
namespace rt {
''', '''#include <cstdlib>

namespace moonray {
namespace rt {

// Modo: the keys along a turning instance's arc (tools/port_rotation_keys.py).
int
OptixGPUInstance::numMotionKeys()
{
    static const int count = [] {
        const char *value = std::getenv("MOONRAY_MODO_ROTATION_KEYS");
        const int asked = value ? std::atoi(value) : 0;
        return asked >= 2 && asked <= sMaxMotionKeys ? asked : sNumMotionKeys;
    }();
    return count;
}
'''),
    ('''                                      + (sNumMotionKeys - 2) * 12 * sizeof(float);''',
     '''                                      + (numMotionKeys() - 2) * 12 * sizeof(float);'''),
    ('''        transform->motionOptions.numKeys = sNumMotionKeys;''',
     '''        transform->motionOptions.numKeys = numMotionKeys();'''),
    ('''        for (int i = 0; i < sNumMotionKeys; i++) {
            mXforms[i].toOptixTransform(transform->transform[i]);''',
     '''        for (int i = 0; i < numMotionKeys(); i++) {
            mXforms[i].toOptixTransform(transform->transform[i]);'''),
]

ACCELERATOR_EDITS = [
    ('''    scene_rdl2::math::Xform3f xforms[OptixGPUInstance::sNumMotionKeys];''',
     '''    scene_rdl2::math::Xform3f xforms[OptixGPUInstance::sMaxMotionKeys];'''),
    ('''        for (int i = 0; i < OptixGPUInstance::sNumMotionKeys; i++) {
            float t = i / static_cast<float>(OptixGPUInstance::sNumMotionKeys - 1);''',
     '''        for (int i = 0; i < OptixGPUInstance::numMotionKeys(); i++) {
            float t = i / static_cast<float>(OptixGPUInstance::numMotionKeys() - 1);'''),
    ('''        for (int i = 0; i < OptixGPUInstance::sNumMotionKeys; i++) {
            gpuInstance->mXforms[i] = mat43ToOptixGPUXform(xforms[i]);''',
     '''        for (int i = 0; i < OptixGPUInstance::numMotionKeys(); i++) {
            gpuInstance->mXforms[i] = mat43ToOptixGPUXform(xforms[i]);'''),
]


def apply(path, edits):
    text = path.read_bytes().decode('utf-8')
    crlf = '\r\n' in text
    text = text.replace('\r\n', '\n')
    changed = False
    for old, new in edits:
        if new in text:
            continue
        if text.count(old) != 1:
            raise SystemExit('%s: expected one match for %r' % (path.name, old[:60]))
        text = text.replace(old, new)
        changed = True
    if changed:
        path.write_bytes((text.replace('\n', '\r\n') if crlf else text).encode('utf-8'))
    print(('patched ' if changed else 'already patched ') + path.name)


def main():
    apply(OPTIX / 'OptixGPUInstance.h', HEADER_EDITS)
    apply(OPTIX / 'OptixGPUInstance.cc', INSTANCE_EDITS)
    apply(OPTIX / 'OptixGPUAccelerator.cc', ACCELERATOR_EDITS)


if __name__ == '__main__':
    main()

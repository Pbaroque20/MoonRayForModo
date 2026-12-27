# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Each camera's own motion blur controls for turning parts (the user, 2026-12-17: "XPU use_rotation_motion_blur flag
should be available in the kit and the user can set the number of keys"; the sub-samples "should be in every camera"),
kept with the camera in the plugin's tag (properties.TAG) and shown on every camera's MoonRay tab.

Rotation Motion Blur: a mesh that turns while the shutter is open follows the arc (MoonRay's use_rotation_motion_blur),
not the straight line between the shutter's ends, which shrank a wheel toward its middle halfway through and smeared
its edge. Rotation Motion Keys: how many transforms along the arc the GPU engines place it at (MoonRay's
curved_motion_blur_sample_count on the mesh): natively XPU2's steps, and MoonRay XPU's keys only where its Source
Override "Rotation motion keys" is on (else MoonRay XPU's own 64, XPU_STANDARD_KEYS, shown greyed out beside it while the
override is on); MoonRay on the CPU turns it exactly and needs none. XPU2 and MoonLightIPR are given as many of a part's own
places as Modo has them, where the shutter's two ends do not tell its way (motion_steps)."""
import json

ROTATION = 'rotation_blur'
KEYS = 'rotation_keys'
DEFAULTS = {ROTATION: True, KEYS: 16}
# MoonRay XPU's own keys along an arc (OptixGPUInstance::sNumMotionKeys), used while its Source Override is off.
XPU_STANDARD_KEYS = 64
# MoonRay's own bounds on curved_motion_blur_sample_count.
LEAST_KEYS, MOST_KEYS = 2, 129


def values(held):
    """A camera's settings from what its tag holds, each within bounds, the defaults where not set."""
    held = held if isinstance(held, dict) else {}
    out = dict(DEFAULTS)
    if ROTATION in held:
        out[ROTATION] = bool(held[ROTATION])
    try:
        out[KEYS] = max(LEAST_KEYS, min(MOST_KEYS, int(held.get(KEYS, DEFAULTS[KEYS]))))
    except (TypeError, ValueError):
        pass
    return out


def read(camera):
    """A Modo camera's own settings (values)."""
    from .properties import TAG
    try:
        held = json.loads(camera.readTag(TAG)) if camera.hasTag(TAG) else {}
    except (LookupError, RuntimeError, ValueError, TypeError, AttributeError):
        held = {}
    return values(held)


def write(camera, changed):
    """The camera's settings with changed put in, kept in its tag, its other values left."""
    from .properties import TAG
    from .property_notifications import notify
    try:
        held = json.loads(camera.readTag(TAG)) if camera.hasTag(TAG) else {}
        held = held if isinstance(held, dict) else {}
    except (LookupError, RuntimeError, ValueError, TypeError):
        held = {}
    held.update(values(dict(values(held), **changed)))
    encoded = json.dumps(held, sort_keys=True, separators=(',', ':'))
    try:
        if camera.hasTag(TAG) and camera.readTag(TAG) == encoded:
            return
    except (LookupError, RuntimeError):
        pass
    camera.setTag(TAG, encoded)
    notify()


def selected_cameras():
    import modo
    return [item for item in modo.Scene().selected if item.type == 'camera']


def snapshot_values(camera_item):
    """What a scene reading keeps of the camera it renders through (host.snapshot's camera)."""
    found = read(camera_item)
    return {ROTATION: found[ROTATION], KEYS: found[KEYS]}

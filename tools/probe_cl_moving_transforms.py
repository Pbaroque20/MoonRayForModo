# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: what each moving mesh of a scene's frame is given for motion blur, as Render Animation reads the frame
(animation.capture_frame, motion on): its transform as the shutter opens (matrix), at the frame (matrix_frame) and as it
closes (matrix_close), for meshes and instancers' placements alike, with the turn between them in degrees (about the axis
it turns on) and how far its origin moves. MoonLightIPR blends between these three (transform_blend.h); MoonRay and XPU2
are given the turn at the camera's Rotation Motion Keys as well. PROBE_SCENE, PROBE_FRAME (else the scene's current).
Writes test-results/moving-transforms/<scene>.json. The user, 2026-12-20: MoonLightIPR's tyre showed two still wheels
where MoonRay and XPU2 blurred one along its arc."""
import json
import math
import os
import pathlib
import traceback

import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\moving-transforms')
out.mkdir(parents=True, exist_ok=True)
scene_path = os.environ.get('PROBE_SCENE', '')
result = {'scene': scene_path}


def turn(a, b):
    """The angle in degrees between two transforms' 3x3 parts (each row-major 4x4 as 16 numbers, normalised)."""
    def rows(m):
        r = [m[0:3], m[4:7], m[8:11]]
        return [[v / (math.sqrt(sum(x * x for x in row)) or 1.0) for v in row] for row in r]
    ra, rb = rows(a), rows(b)
    trace = sum(sum(ra[i][k] * rb[i][k] for k in range(3)) for i in range(3))
    return round(math.degrees(math.acos(max(-1.0, min(1.0, (trace - 1.0) / 2.0)))), 3)


try:
    lx.eval('scene.open {%s} normal' % scene_path)
    from moonray_modo import animation
    fps = float(modo.Scene().fps)
    frame = int(os.environ['PROBE_FRAME']) if os.environ.get('PROBE_FRAME') else int(round(lx.service.Selection().GetTime() * fps))
    result['frame'] = frame
    snap = animation.capture_frame(frame / fps, True, True, fps)
    result['shutter'] = {k: snap.get(k) for k in ('motion_blur', 'motion_steps', 'shutter', 'mb_shutter_open', 'mb_shutter_close') if k in snap}
    camera = snap.get('camera') or {}
    result['camera'] = {k: v for k, v in camera.items() if 'rotation' in k.lower() or 'blur' in k.lower() or 'shutter' in k.lower()}
    moving = []
    for mesh in snap.get('meshes', []):
        opening = mesh.get('matrix')
        closing = mesh.get('matrix_close')
        framing = mesh.get('matrix_frame')
        if opening and closing and opening != closing:
            entry = {'name': mesh.get('name'), 'identity': str(mesh.get('identity')), 'matrix': opening, 'matrix_frame': framing,
                     'matrix_close': closing, 'turn_open_to_close': turn(opening, closing),
                     'turn_open_to_frame': turn(opening, framing) if framing else None,
                     'turn_frame_to_close': turn(framing, closing) if framing else None,
                     'origin_moves': [round(closing[12 + i] - opening[12 + i], 4) for i in range(3)],
                     'rotation_keys': mesh.get('rotation_keys') or mesh.get('motion_keys'),
                     'keys': {k: (str(v)[:200]) for k, v in mesh.items() if 'key' in k.lower() or 'motion' in k.lower() or 'rotation' in k.lower()}}
            moving.append(entry)
        if 'instances' in mesh and mesh.get('instances_close') and mesh['instances'] != mesh['instances_close']:
            moving.append({'name': mesh.get('name'), 'instances': len(mesh['instances']),
                           'turns': [turn(a, b) for a, b in zip(mesh['instances'], mesh['instances_close'])][:8]})
    result['moving'] = moving
    # The first moving mesh's turn, read from Modo itself at nine moments across the shutter (as a frame's fraction),
    # against its place at the frame: what the animation does there, which the three transforms above stand for.
    from moonray_modo import host
    first = next((m for m in moving if 'identity' in m), None)
    if first:
        samples = {}
        for k in range(9):
            offset = -0.25 + 0.0625 * k
            lx.service.Selection().SetTime((frame + offset) / fps)
            snap_t = host.snapshot()
            hit = next((m for m in snap_t.get('meshes', []) if str(m.get('identity')) == first['identity']), None)
            if hit and hit.get('matrix'):
                samples['%+.4f' % offset] = turn(first['matrix_frame'] or first['matrix'], hit['matrix'])
        result['turn_from_frame_pose_by_offset'] = samples
        lx.service.Selection().SetTime(frame / fps)
    # The keyed turning channels themselves: their value at each moment of the shutter, their keys, and what Modo does
    # before the first key and after the last (an envelope's pre and post behaviour).
    channels = {}
    for item in modo.Scene().items(superType='locator'):
        for channel in item.channels():
            if not channel.name.startswith(('rot.', 'pos.')):
                continue
            try:
                if not channel.isAnimated:
                    continue
                envelope = channel.envelope
                keys = [str(k) for k in list(envelope.keyframes)[:12]]
                values = {'%+.4f' % (-0.25 + 0.0625 * k): round((math.degrees if channel.name.startswith('rot.') else float)(
                          channel.get(time=(frame - 0.25 + 0.0625 * k) / fps)), 3) for k in range(9)}
                channels['%s %s' % (item.name, channel.name)] = {
                    'keys (frame, value)': keys, 'values at shutter offsets': values,
                    'pre': str(getattr(envelope, 'preBehaviour', getattr(envelope, 'preBehavior', '?'))),
                    'post': str(getattr(envelope, 'postBehaviour', getattr(envelope, 'postBehavior', '?')))}
            except Exception as exc:
                channels['%s %s' % (item.name, channel.name)] = 'unread: %s' % exc
    result['keyed_channels'] = channels
except Exception:
    result['error'] = traceback.format_exc()
(out / (pathlib.Path(scene_path).stem or 'scene')).with_suffix('.json').write_text(json.dumps(result, indent=1, default=str),
                                                                                  encoding='utf-8')

# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: how far fast-turning parts (a propeller, a wheel) turn while the shutter is open, in the scene in
MOONRAY_PROBE_SCENE. For each mesh turning over 30 degrees a frame, or whose name says prop, blade, spinner, rotor or wheel
(or PROBE_SPIN_NAMES), its world rotation at the shutter's open and close about a frame, and over a whole frame; the scene's frame rate and shutter; and
what the kit's snapshot carries for motion (its motion_steps). Written to test-results/spin-motion.json."""
import json
import math
import os
import pathlib
import traceback
import lx
import modo

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
result = {}


def angle(a, b):
    """The angle in degrees between two rotations, each a 3x3 of rows."""
    m = [[sum(a[i][k] * b[j][k] for k in range(3)) for j in range(3)] for i in range(3)]  # a * b^T
    c = max(-1.0, min(1.0, (m[0][0] + m[1][1] + m[2][2] - 1.0) / 2.0))
    return math.degrees(math.acos(c))


def rotation(item, time):
    m = modo.Matrix4(item.channel('worldMatrix').get(time=time))
    rows = [[m[i][k] for k in range(3)] for i in range(3)]
    for r in rows:
        length = math.sqrt(sum(v * v for v in r)) or 1.0
        for k in range(3):
            r[k] /= length
    return rows


try:
    lx.eval('scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    scene = modo.Scene()
    fps = float(lx.eval('time.fpsCustom ?') or 0) or float(scene.fps)
    frame = float(lx.eval('select.time ?'))
    render = scene.renderItem
    blur = {name: render.channel(name).get() for name in ('motionBlur', 'blurLength', 'blurOffset') if render.channel(name) is not None}
    result.update(fps=fps, time=frame, render=blur)
    length = float(blur.get('blurLength', 0.5) or 0.5)  # Modo's shutter, a share of the frame
    offset = float(blur.get('blurOffset', 0.0) or 0.0)
    words = [w.strip().lower() for w in os.environ.get('PROBE_SPIN_NAMES', 'prop,blade,spinner,rotor,wheel').split(',')]
    spins = []
    for item in scene.items('mesh'):
        name = item.name.lower()
        named = any(w in name for w in words)
        # Any mesh turning fast (over 30 degrees a frame, whatever turns it: its own channels or a parent's), else by name.
        quick = sum(angle(rotation(item, frame + k / (4.0 * fps)), rotation(item, frame + (k + 1) / (4.0 * fps))) for k in range(4))
        if not named and quick < 30.0:
            continue
        t0 = frame + (offset - 0.5 * length) / fps
        t1 = frame + (offset + 0.5 * length) / fps
        shutter = angle(rotation(item, t0), rotation(item, t1))
        # Turning within the shutter, a step at a time (16 steps): the whole turn, which the ends alone can hide.
        steps = 16
        turned = sum(angle(rotation(item, t0 + (t1 - t0) * k / steps), rotation(item, t0 + (t1 - t0) * (k + 1) / steps)) for k in range(steps))
        frame_turn = sum(angle(rotation(item, frame + k / (8.0 * fps)), rotation(item, frame + (k + 1) / (8.0 * fps))) for k in range(8))
        # Over the frames of the animation: at each, the turn within the shutter, and what its two ends say of it (what a
        # blend of the two ends would show).
        per_frame = []
        first, last = int(float(os.environ.get('PROBE_FIRST', '0'))), int(float(os.environ.get('PROBE_LAST', '0')))
        for f in range(first, last + 1):
            a0 = f / fps + (offset - 0.5 * length) / fps
            a1 = f / fps + (offset + 0.5 * length) / fps
            whole = sum(angle(rotation(item, a0 + (a1 - a0) * k / steps), rotation(item, a0 + (a1 - a0) * (k + 1) / steps)) for k in range(steps))
            per_frame.append((f, round(whole, 1), round(angle(rotation(item, a0), rotation(item, a1)), 1)))
        spins.append({'name': item.name, 'parent': item.parent.name if item.parent else None, 'ends_apart_deg': round(shutter, 2), 'turned_in_shutter_deg': round(turned, 1),
                      'turned_per_frame_deg': round(frame_turn, 1), 'frames (frame, turned in shutter, ends apart)': per_frame})
    result['spins'] = spins
    from moonray_modo import host
    snapshot = host.snapshot()
    result['motion_steps'] = snapshot.get('motion_steps')
except Exception:
    result['error'] = traceback.format_exc()
(root / 'test-results/spin-motion.json').write_text(json.dumps(result, indent=1), encoding='utf-8')
lx.eval('app.quit')

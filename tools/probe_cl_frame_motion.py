# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: each frame's motion as Render Animation captures it (animation.capture_frame), for the scene in
MOONRAY_PROBE_SCENE and the frames in PROBE_FRAMES ("20-28,165-175"). For the meshes that turn fast (over 30 degrees a
frame: a propeller), whether the frame's snapshot carries their motion and how; the frame's motion steps and warnings.
Written to test-results/frame-motion.json; with PROBE_RDLA set, each frame's scene for XPU2 as frame-motion/<frame>.rdla."""
import json
import math
import os
import pathlib
import traceback
import lx
import modo

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results' / 'frame-motion'
out.mkdir(parents=True, exist_ok=True)
result = {'frames': {}}


def frames_from(text):
    found = []
    for part in text.split(','):
        a, _, b = part.partition('-')
        found += list(range(int(a), int(b or a) + 1))
    return found


def rotation(item, time):
    m = modo.Matrix4(item.channel('worldMatrix').get(time=time))
    rows = [[m[i][k] for k in range(3)] for i in range(3)]
    for r in rows:
        length = math.sqrt(sum(v * v for v in r)) or 1.0
        for k in range(3):
            r[k] /= length
    return rows


def angle(a, b):
    m = [[sum(a[i][k] * b[j][k] for k in range(3)) for j in range(3)] for i in range(3)]
    return math.degrees(math.acos(max(-1.0, min(1.0, (m[0][0] + m[1][1] + m[2][2] - 1.0) / 2.0))))


def summary(mesh):
    """What a snapshot mesh carries of motion: the keys the kit puts on it (any whose name says motion, close or steps)."""
    keys = sorted(k for k in mesh if any(w in k for w in ('motion', 'close', 'steps', 'velocit', 'matrix', 'instances')))
    held = {}
    for k in keys:
        v = mesh[k]
        if isinstance(v, (list, tuple)):
            held[k] = 'list of %d' % len(v) if len(v) > 16 else [round(x, 4) if isinstance(x, float) else x for x in v]
        else:
            held[k] = v if isinstance(v, (int, float, str, bool)) or v is None else type(v).__name__
    return held


try:
    lx.eval('scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    scene = modo.Scene()
    fps = float(scene.fps)
    first = float(lx.eval('select.time ?'))
    spinning = []
    for item in scene.items('mesh'):
        turn = sum(angle(rotation(item, first + k / (4.0 * fps)), rotation(item, first + (k + 1) / (4.0 * fps))) for k in range(4))
        if turn > 30.0:
            spinning.append((item.id, item.name, round(turn, 1)))
    result['spinning'] = spinning
    ids = [s[0] for s in spinning]
    from moonray_modo import animation, rdla
    for f in frames_from(os.environ.get('PROBE_FRAMES', '20-28')):
        try:
            snap = animation.capture_frame(f / fps, motion=True, fps=fps)
            meshes = [m for m in snap.get('meshes') or [] if any(str(m.get('identity', '')).startswith(i) for i in ids)]
            result['frames'][f] = {'motion_steps': snap.get('motion_steps'), 'warnings': snap.get('warnings'),
                                   'propeller': [summary(m) for m in meshes]}
            if os.environ.get('PROBE_RDLA'):
                (out / ('%d.rdla' % f)).write_text(rdla.scene_text(snap, 960, 540, 4, 0.0, str(out / ('%d.exr' % f))), encoding='utf-8')
        except Exception:
            result['frames'][f] = {'error': traceback.format_exc()[-1500:]}
except Exception:
    result['error'] = traceback.format_exc()
(root / 'test-results/frame-motion.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
lx.eval('app.quit')

# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: how far each moving mesh turns while the shutter is open, as the kit reads a frame with motion
blur (animation.capture_frame), and how it is carried (matrix and matrix_close, or vertices and vertices_close). The
user, 2026-12-17: "The labeling on the tires should be unreadable when downing the shutter speed". MOONRAY_PROBE_SCENE,
MOONRAY_PROBE_FRAME (else the scene's current). Writes test-results/cl-export/tire-spin.json."""
import json
import math
import os
import pathlib
import traceback
import lx
import modo
out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\cl-export')
out.mkdir(parents=True, exist_ok=True)
result = {}


def turn(a, b):
    """The angle in degrees between the rotation parts of two row-major 4x4 matrices (scale taken out)."""
    def rows(m):
        r = [m[0:3], m[4:7], m[8:11]]
        return [[v / (math.sqrt(sum(x * x for x in row)) or 1) for v in row] for row in r]
    ra, rb = rows(a), rows(b)
    trace = sum(sum(ra[i][k] * rb[i][k] for k in range(3)) for i in range(3))
    return math.degrees(math.acos(max(-1.0, min(1.0, (trace - 1) / 2))))


try:
    lx.eval('scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    from moonray_modo import animation
    scene = modo.Scene()
    fps = float(scene.fps)
    frame = int(os.environ.get('MOONRAY_PROBE_FRAME') or round(lx.service.Selection().GetTime() * fps))
    result['fps'] = fps
    result['frame'] = frame
    try:
        render = scene.renderItem
        for name in ('motionBlur', 'blurTime', 'blurOffset', 'blurType', 'blurSamples'):
            try:
                result['render.' + name] = render.channel(name).get()
            except Exception:
                pass
        camera = scene.renderCamera
        for name in ('blurLength', 'blurOffset', 'motionBlur'):
            try:
                result['camera.' + name] = camera.channel(name).get()
            except Exception:
                pass
    except Exception:
        result['channels_error'] = traceback.format_exc(limit=2)
    snap = animation.capture_frame(frame / fps, True, True, fps)
    result['motion_steps'] = snap.get('motion_steps')
    meshes = []
    for mesh in snap.get('meshes', []):
        entry = {'name': mesh.get('name'), 'identity': mesh.get('identity'), 'points': len(mesh.get('vertices') or [])}
        if 'matrix_close' in mesh:
            entry['turn_degrees'] = round(turn(mesh.get('matrix'), mesh['matrix_close']), 2)
            entry['moved'] = [round(mesh['matrix_close'][k] - mesh['matrix'][k], 4) for k in (3, 7, 11)]
        if 'vertices_close' in mesh:
            v0, v1 = mesh['vertices'], mesh['vertices_close']
            entry['deformed'] = True
            entry['largest_point_move'] = round(max(math.dist(a, b) for a, b in zip(v0, v1)) if v0 else 0, 4)
        meshes.append(entry)
    result['meshes'] = meshes
    # How the items are turned: each mesh's rotation keys and its parents.
    items = []
    for item in scene.items('mesh'):
        chain, parent = [], item.parent
        while parent is not None:
            chain.append('%s (%s)' % (parent.name, parent.type))
            parent = parent.parent
        rotation = []
        try:
            for axis in ('X', 'Y', 'Z'):
                channel = item.rotation.channel('rot' + axis)
                if channel.isAnimated:
                    rotation.append(axis)
        except Exception:
            pass
        items.append({'name': item.name, 'parents': chain, 'animated_rotation': rotation,
                      'deformers': [d.name for d in getattr(item, 'deformers', [])] if hasattr(item, 'deformers') else None})
    result['items'] = items
    # The wheel's turn per frame where the same mesh is read a whole frame later.
    after = animation.capture_frame((frame + 1) / fps, True, False, fps)
    named = {m.get('identity'): m for m in after.get('meshes', [])}
    per_frame = {}
    for mesh in snap.get('meshes', []):
        later = named.get(mesh.get('identity'))
        if later is not None and 'matrix' in mesh and 'matrix' in later:
            per_frame[str(mesh.get('name'))] = round(turn(mesh['matrix'], later['matrix']), 2)
    result['turn_per_frame_degrees'] = per_frame
except Exception:
    result['error'] = traceback.format_exc()
(out / 'tire-spin.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')

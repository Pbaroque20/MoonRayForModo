# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: a scene file's frame read with motion (animation.capture_frame), evaluated geometry and not, as
Render Animation and a blurred realtime preview read it, to see whether the shutter's readings match (a tester, 2026-11-29:
"Motion blur cannot change visibility: mesh262|evaluated_material_3|0" starting realtime after Render Animation).
MOONRAY_PROBE_SCENE, MOONRAY_PROBE_FRAME (else the scene's current). Writes test-results/cl-export/motion-capture.json."""
import json
import os
import pathlib
import traceback
import lx
import modo
out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\cl-export')
result = {}
try:
    lx.eval('scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    from moonray_modo import animation, host, motion
    fps = float(modo.Scene().fps)
    frame = int(os.environ.get('MOONRAY_PROBE_FRAME') or round(lx.service.Selection().GetTime() * fps))
    result['frame'] = frame
    for evaluated in (True, False):
        key = 'evaluated' if evaluated else 'plain'
        try:
            snap = animation.capture_frame(frame / fps, evaluated, True, fps)
            result[key] = 'ok: %d meshes, %d moving' % (len(snap.get('meshes', [])), sum(1 for m in snap.get('meshes', []) if m.get('matrix_close') and m.get('matrix') != m.get('matrix_close')))
        except Exception as exc:
            result[key] = 'ERROR: %s' % exc
            # Where the two readings differ for that mesh.
            try:
                name = str(exc).split(': ', 1)[1] if ': ' in str(exc) else ''
                lx.service.Selection().SetTime(frame / fps)
                a = host.snapshot(evaluated_geometry=evaluated)
                lx.service.Selection().SetTime((frame + 0.25) / fps)
                b = host.snapshot(evaluated_geometry=evaluated)
                va = [m.get('visibility') for m in a['meshes'] if m.get('identity') == name]
                vb = [m.get('visibility') for m in b['meshes'] if m.get('identity') == name]
                result[key + '_visibility'] = {'at_frame': va, 'quarter_frame_later': vb}
            except Exception:
                result[key + '_detail'] = traceback.format_exc(limit=3)
except Exception:
    result['error'] = traceback.format_exc()
(out / 'motion-capture.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')

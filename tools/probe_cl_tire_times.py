# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: where the tyre scene's first moving mesh stands at times around a frame, read three ways (the
kit's world_matrix, a whole snapshot, and the shutter path of capture_frame), to find why its shutter ends match.
MOONRAY_PROBE_SCENE, MOONRAY_PROBE_FRAME. Writes test-results/cl-export/tire-times.json."""
import json, math, os, pathlib, traceback
import lx, modo
out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\cl-export')
result = {}
try:
    lx.eval('scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    from moonray_modo import animation, host, incremental
    scene = modo.Scene(); fps = float(scene.fps)
    frame = float(os.environ.get('MOONRAY_PROBE_FRAME') or 10)
    sel = lx.service.Selection()
    first = host.snapshot(evaluated_geometry=True)
    mesh = first['meshes'][0]
    identity = mesh.get('source_item') or mesh['identity'].split('|')[0]
    result['mesh'] = identity
    result['rigid'] = incremental.rigid(scene, first)
    result['steady'] = incremental.steady(scene)
    rows = []
    for dt in (-0.25, 0, 0.25, 1):
        sel.SetTime((frame + dt) / fps)
        wm = host.world_matrix(scene.item(identity))
        snap = host.snapshot(evaluated_geometry=True)
        m = [x for x in snap['meshes'] if x['identity'] == mesh['identity']]
        rows.append({'dt': dt, 'world_matrix': [round(v, 3) for v in wm], 'snapshot_matrix': [round(v, 3) for v in m[0]['matrix']] if m else None,
                     'first_point': [round(v, 3) for v in m[0]['vertices'][5000]] if m else None})
    result['rows'] = rows
    snap = animation.capture_frame(frame / fps, True, True, fps)
    m = [x for x in snap['meshes'] if x['identity'] == mesh['identity']][0]
    result['capture'] = {'matrix': [round(v, 3) for v in m['matrix']], 'matrix_close': [round(v, 3) for v in m.get('matrix_close', [0])],
                         'v0': [round(v, 3) for v in m['vertices'][5000]], 'v1': [round(v, 3) for v in m.get('vertices_close', [[0, 0, 0]]*5001)[5000]]}
except Exception:
    result['error'] = traceback.format_exc()
(out / 'tire-times.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')

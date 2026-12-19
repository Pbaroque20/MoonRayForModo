# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: the tyre's turn angle about X at times around a frame, read at an explicit time and after
setting the scene's time, and the camera's shutter as the kit reads it. MOONRAY_PROBE_SCENE, MOONRAY_PROBE_FRAME.
Writes test-results/cl-export/tire-clock.json."""
import json, math, os, pathlib, traceback
import lx, modo
out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\cl-export')
result = {}
try:
    lx.eval('scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    from moonray_modo import host
    scene = modo.Scene(); fps = float(scene.fps)
    frame = float(os.environ.get('MOONRAY_PROBE_FRAME') or 10)
    item = scene.item('mesh030')
    sel = lx.service.Selection()
    angle = lambda m: round(math.degrees(math.atan2(m[6], m[5])), 1)
    rows = []
    for dt in (-0.5, -0.25, 0, 0.25, 0.5):
        t = (frame + dt) / fps
        explicit = angle(host.world_matrix(item, t))
        sel.SetTime(t)
        after = angle(host.world_matrix(item))
        again = angle(host.world_matrix(item))
        rows.append([dt, explicit, after, again])
    result['rows'] = rows
    sel.SetTime(frame / fps)
    cam = host.snapshot().get('camera', {})
    result['camera'] = {k: v for k, v in cam.items() if 'shutter' in k or 'blur' in k}
    result['frame_range'] = [scene.renderItem.channel('first').get(), scene.renderItem.channel('last').get()]
except Exception:
    result['error'] = traceback.format_exc()
(out / 'tire-clock.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')

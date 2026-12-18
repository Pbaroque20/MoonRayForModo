# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: the tyre's turn angle in a reading made whole from Modo's render cache (evaluated.capture,
kept=False), asked for the frame's time and for the moment cache_time gives, with the camera's Motion Blur on.
MOONRAY_PROBE_SCENE, MOONRAY_PROBE_FRAME. Writes test-results/cl-export/tire-direct.json."""
import json, math, os, pathlib, traceback
import lx, modo
out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\cl-export')
result = {}
try:
    lx.eval('scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    from moonray_modo import evaluated, host
    scene = modo.Scene(); fps = float(scene.fps)
    frame = float(os.environ.get('MOONRAY_PROBE_FRAME') or 10)
    camera = scene.renderCamera
    camera.channel('blurLen').set(0.5); camera.channel('blurOff').set(0.0); camera.channel('motionBlur').set(1)
    lx.service.Selection().SetTime(frame / fps)
    angle = lambda m: round(math.degrees(math.atan2(m[6], m[5])), 1)
    result['modo'] = angle(host.world_matrix(scene.item('mesh030')))
    result['cache_time_shift_frames'] = round((evaluated.cache_time(frame / fps) - frame / fps) * fps, 4)
    data = evaluated.capture(frame / fps, displaced=False, kept=False)
    found = [s for s in data['surfaces'] if str(s.get('source_item') or s.get('item') or '').startswith('mesh030')]
    result['surface_keys'] = sorted(data['surfaces'][0].keys()) if data.get('surfaces') else None
    result['read'] = [[angle(s['matrix']), angle(s.get('matrix_close', s['matrix']))] for s in found]
except Exception:
    result['error'] = traceback.format_exc()
(out / 'tire-direct.json').write_text(json.dumps(result, default=str), encoding='utf-8')

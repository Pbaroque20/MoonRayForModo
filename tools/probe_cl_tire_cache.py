# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: the tyre's turn angle about X in the kit's snapshot (evaluated geometry and not) at times around
a frame, beside Modo's own world matrix, read in order and out of order. MOONRAY_PROBE_SCENE, MOONRAY_PROBE_FRAME.
Writes test-results/cl-export/tire-cache.json."""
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
    def mesh_angle(evaluated):
        snap = host.snapshot(evaluated_geometry=evaluated)
        found = [m for m in snap['meshes'] if (m.get('source_item') or m['identity'].split('|')[0]) == 'mesh030']
        return angle(found[0]['matrix']) if found else None
    rows = []
    camera = scene.renderCamera
    result['camera'] = camera.name
    def has(item, name):
        try:
            item.channel(name).get();return True
        except Exception:
            return False
    result['channels'] = {'camera.motionBlur': has(camera, 'motionBlur'), 'render.motionBlur': has(scene.renderItem, 'motionBlur'),
                          'camera.blurOff': has(camera, 'blurOff')}
    def put(item, name, value):
        try:
            item.channel(name).set(value)
        except Exception as exc:
            result.setdefault('not_set', []).append('%s %s' % (name, exc))
    for length, offset, cam_blur, render_blur in ((0.5, 0.25, 1, 1), (0.5, -0.25, 1, 1), (0.5, 0, 0, 1), (0.5, 0, 1, 0), (1.0, 0.5, 1, 1), (2.0, 0, 1, 1)):
        put(camera, 'blurLen', length); put(camera, 'blurOff', offset)
        put(camera, 'motionBlur', cam_blur); pass
        sel.SetTime(frame / fps)
        from moonray_modo import evaluated, geometry_cache
        result.setdefault('shift_frames', []).append(round((evaluated.shutter_open(frame / fps) - frame / fps) * fps, 4))
        rows.append(['length', length, 'offset', offset, 'camera blur', cam_blur, 'render blur', render_blur, angle(host.world_matrix(item)), mesh_angle(True)])
    result['last_report'] = {k: str(v)[:80] for k, v in geometry_cache.LAST.items()}
    from moonray_modo import animation
    put(camera, 'blurLen', 0.5); put(camera, 'blurOff', 0); put(camera, 'motionBlur', 1)
    snap = animation.capture_frame(frame / fps, True, True, fps)
    m = [x for x in snap['meshes'] if (x.get('source_item') or x['identity'].split('|')[0]) == 'mesh030'][0]
    result['capture open, close (expected -25.5, 65.5)'] = [angle(m['matrix']), angle(m.get('matrix_close', m['matrix'])), angle(m.get('matrix_frame', m['matrix']))]
    for dt in ():
        sel.SetTime((frame + dt) / fps)
        rows.append([dt, angle(host.world_matrix(item)), mesh_angle(True), mesh_angle(False)])
    result['rows dt, modo, evaluated, plain'] = rows
except Exception:
    result['error'] = traceback.format_exc()
(out / 'tire-cache.json').write_text(json.dumps(result, default=str), encoding='utf-8')

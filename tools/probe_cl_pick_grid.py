# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: what Select Mesh Here picks across a scene's picture (PROBE_SCENE), on a grid of points, with focus.hit
as it is and with the ray as it was taken before 2026-12-13 (always through a perspective lens, Render Booleans not
known): each point's pick by both, to PROBE_OUT/picks.json. PROBE_SHOW_BOOLEANS=1 shows its Render Boolean items first.
A tester's scene, 2026-12-13: "when selecting mesh here, sometimes it selects the ground plane and not the mesh"."""
import json
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\pick-grid'))
out.mkdir(parents=True, exist_ok=True)
result = {'scene': os.environ.get('PROBE_SCENE')}
try:
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    from moonray_modo import focus, host, native
    native.booleans = lambda: True
    if os.environ.get('PROBE_SHOW_BOOLEANS') == '1':
        for item in modo.Scene().items('renderBool', superType=False):
            item.channel('visible').set('default')
    scene = host.snapshot()
    render = modo.Scene().renderItem
    scene['width'], scene['height'] = int(render.channel('resX').get()), int(render.channel('resY').get())
    result['camera'] = {k: scene['camera'].get(k) for k in ('projection', 'ortho_width', 'focal_mm', 'film_mm', 'film_offset', 'pixel_aspect')}
    result['size'] = [scene['width'], scene['height']]

    def before(camera, width, height, u, v):
        matrix = [float(value) for value in camera.get('matrix', focus.IDENTITY)]
        across = float(camera['film_mm']) / (2.0 * float(camera['focal_mm']))
        x, y = (2.0 * u - 1.0) * across, (1.0 - 2.0 * v) * across * height / max(1, width)
        return matrix[12:15], [x * matrix[a] + y * matrix[4 + a] - matrix[8 + a] for a in range(3)]

    def name_of(found):
        if found is None:
            return None
        mesh = found[1]
        return 'cut face of ' + str(mesh['boolean_owner']) if mesh.get('boolean_owner') else str(mesh.get('name') or mesh.get('identity'))
    picks = []
    for j in range(9):
        for i in range(13):
            u, v = (i + 0.5) / 13, (j + 0.5) / 9
            now = name_of(focus.hit(scene, u, v))
            kept, focus.ray, booleans = focus.ray, before, focus._boolean_filter
            focus._boolean_filter = lambda *a: None
            try:
                was = name_of(focus.hit(scene, u, v))
            finally:
                focus.ray, focus._boolean_filter = kept, booleans
            picks.append({'u': round(u, 3), 'v': round(v, 3), 'now': now, 'before': was})
    result['picks'] = picks
except Exception:
    result['error'] = traceback.format_exc()
(out / 'picks.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')

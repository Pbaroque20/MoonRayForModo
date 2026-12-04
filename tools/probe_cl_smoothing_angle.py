# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: a low sphere's material Smoothing Angle at 10 and at 90 degrees, read by the kit plainly and with
Modo's evaluated geometry, keyed over two frames as the soak keys it and set outright: do the mesh's normals follow?
Writes test-results/cl-export/smoothing_angle.json."""
import json
import math
import pathlib
import traceback

import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\cl-export')
out.mkdir(parents=True, exist_ok=True)
report = {}


def normals_of(snapshot, name):
    for m in snapshot.get('meshes', []):
        if name in (m.get('identity'), m.get('source_item'), m.get('name')) or m.get('name') == 'probe_sphere':
            n = m.get('normals') or []
            flat = [list(v) for v in (n.tolist() if hasattr(n, 'tolist') else n)][:2000]
            return {'count': len(flat), 'distinct': len({tuple(round(c, 3) for c in v) for v in flat}),
                    'smooth_flag': m.get('smooth'), 'angle': m.get('smoothing_angle')}
    return None


try:
    lx.eval('scene.new')
    scene = modo.Scene()
    item = scene.addMesh('probe_sphere')
    rings, around, r = 9, 6, 0.65
    with item.geometry as geo:
        top = geo.vertices.new((0.0, r, 0.0))
        rows = [[geo.vertices.new((r * math.sin(math.pi * a / rings) * math.cos(2 * math.pi * b / around), r * math.cos(math.pi * a / rings),
                                   r * math.sin(math.pi * a / rings) * math.sin(2 * math.pi * b / around))) for b in range(around)]
                for a in range(1, rings)]
        bottom = geo.vertices.new((0.0, -r, 0.0))
        for b in range(around):
            geo.polygons.new((top, rows[0][(b + 1) % around], rows[0][b]))
            geo.polygons.new((bottom, rows[-1][b], rows[-1][(b + 1) % around]))
        for a in range(len(rows) - 1):
            for b in range(around):
                geo.polygons.new((rows[a][b], rows[a][(b + 1) % around], rows[a + 1][(b + 1) % around], rows[a + 1][b]))
    lx.eval('select.item {%s} set' % item.id)
    lx.eval('poly.setMaterial probe_mat')
    material = next(i for i in scene.items('advancedMaterial') if i.parent and 'probe_mat' in (i.parent.name or ''))
    material.channel('smooth').set(1.0)
    from moonray_modo import host, scene_setup
    fps = float(scene.fps)
    for label, how in (('set', 'set'), ('keyed', 'keyed')):
        for evaluated in (False, True):
            rows = []
            for f, degrees in ((1, 10.0), (2, 90.0)):
                if how == 'set':
                    material.channel('smAngle').set(math.radians(degrees))
                else:
                    material.channel('smAngle').set(math.radians(degrees), time=f / fps, key=True)
                lx.service.Selection().SetTime(f / fps)
                s = host.snapshot(evaluated_geometry=evaluated)
                rows.append((degrees, normals_of(s, item.id) or [m.get('name') for m in s.get('meshes', [])]))
            report['%s_%s' % (label, 'evaluated' if evaluated else 'plain')] = rows
    # Keyed: the angle Modo gives at each frame, and the normals read after a nudge of the channel (its value at the frame
    # set again with a key there): whether Modo's render cache follows a keyed angle when only the time changes.
    rows = []
    for f, degrees in ((1, 10.0), (2, 90.0), (1, 10.0), (2, 90.0)):
        lx.service.Selection().SetTime(f / fps)
        held = material.channel('smAngle').get()
        first = normals_of(host.snapshot(evaluated_geometry=True), item.id)
        material.channel('smAngle').set(held, time=f / fps, key=True)
        second = normals_of(host.snapshot(evaluated_geometry=True), item.id)
        rows.append((degrees, round(math.degrees(held), 2), first and first['distinct'], second and second['distinct']))
    report['keyed_then_nudged'] = rows
    # Keyed, read without the kit's kept meshes (evaluated.capture kept=False): Modo's render cache alone.
    from moonray_modo import evaluated as ev
    rows = []
    for f, degrees in ((1, 10.0), (2, 90.0), (1, 10.0)):
        lx.service.Selection().SetTime(f / fps)
        data = ev.capture(f / fps, kept=False)
        found = None
        for m in data.get('meshes', []) if isinstance(data, dict) else []:
            n = m.get('normals') or []
            flat = [tuple(round(c, 3) for c in v) for v in (n.tolist() if hasattr(n, 'tolist') else n)]
            if flat:
                found = len(set(flat))
        rows.append((degrees, found))
    report['keyed_render_cache_alone'] = rows
except Exception:
    report['error'] = traceback.format_exc()
(out / 'smoothing_angle.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')
lx.out('smoothing angle written')

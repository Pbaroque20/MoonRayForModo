# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: a mesh of LINE polygons with its object overrides' Curves on (as the soak's curve and hair cells
make one) read by the kit as the preview reads a scene: are its curves in extra_geometry, and what did the mesh reader
note of it (mesh_reader.SURFACES_ONLY)? Writes test-results/cl-export/line_curves.json."""
import json
import pathlib
import traceback

import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\cl-export')
out.mkdir(parents=True, exist_ok=True)
report = {}
try:
    lx.eval('scene.new')
    scene = modo.Scene()
    item = scene.addMesh('probe_lines')
    with item.geometry as geo:
        polygons = geo.internalMesh.PolygonAccessor()
        for s in range(5):
            places = [(-0.8 + 1.6 * k / 9, 0.15, -0.7 + 0.35 * s) for k in range(10)]
            storage = lx.object.storage('p', len(places))
            storage.set(tuple(geo.vertices.new(p).id for p in places))
            polygons.New(lx.symbol.iPTYP_LINE, storage, len(places), 0)
    from moonray_modo import options, properties, host, mesh_reader, scene_setup
    held = options.object_values(properties.read(item))
    held.update(override=True)
    properties.write(item, options.object_values(held))
    # Modo's own Curves settings render the curves (since 2026-12-22, object overrides or not): 2 cm wide.
    item.channel('curves').set(True)
    item.channel('radius').set(.01)
    report['overrides'] = {k: v for k, v in options.object_values(properties.read(item)).items() if k.startswith(('override', 'curve'))}
    snapshot = host.snapshot()
    report['surfaces_only_before_configure'] = {k: (list(v) if v else v) for k, v in mesh_reader.SURFACES_ONLY.items()}
    scene_setup.configure(snapshot, scene_setup.values())
    report['extra_geometry'] = [(e.get('kind'), e.get('name'), len(e.get('counts') or [])) for e in snapshot.get('extra_geometry', [])]
    report['surfaces_only'] = {k: (list(v) if v else v) for k, v in mesh_reader.SURFACES_ONLY.items()}
    report['item'] = item.id
    report['warnings'] = snapshot.get('warnings', [])[:10]
    # As the soak's grid has it: Render keyed on at frame 3 and off at 1 (by number), read at each frame in turn, and
    # a surface mesh beside it as the grid's cells have.
    fps = float(scene.fps)
    for f, v in ((1, 2), (3, 1)):
        item.channel('render').set(v, time=f / fps, key=True)
    ball = scene.addMesh('probe_ball')
    with ball.geometry as geo:
        a, b, c = geo.vertices.new((0, 0, 0)), geo.vertices.new((1, 0, 0)), geo.vertices.new((0, 0, 1))
        geo.polygons.new((a, b, c))
    for f in (1, 3, 1, 3):
        lx.service.Selection().SetTime(f / fps)
        s = host.snapshot()
        scene_setup.configure(s, scene_setup.values())
        report.setdefault('keyed', []).append((f, host.render_visible(item), [(e.get('kind'), e.get('name')) for e in s.get('extra_geometry', [])]))
    # Motion blur on (the grid reads with animation.capture_current then, as Export as MoonRay Scene does).
    from moonray_modo.animation import capture_current
    lx.service.Selection().SetTime(3 / fps)
    try:
        s = capture_current(False)
        scene_setup.configure(s, scene_setup.values())
        report['motion'] = [(e.get('kind'), e.get('name')) for e in s.get('extra_geometry', [])]
    except Exception:
        report['motion'] = traceback.format_exc(limit=4)
    # Surface: Modo evaluated geometry (render setting surface 2), as the geometry soak captures.
    for label, evaluated in (('evaluated', True), ('evaluated_motion', None)):
        try:
            s = host.snapshot(evaluated_geometry=True) if evaluated else capture_current(True)
            scene_setup.configure(s, scene_setup.values())
            report[label] = [(e.get('kind'), e.get('name')) for e in s.get('extra_geometry', [])]
        except Exception:
            report[label] = traceback.format_exc(limit=4)
except Exception:
    report['error'] = traceback.format_exc()
(out / 'line_curves.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')
lx.out('line curves written')

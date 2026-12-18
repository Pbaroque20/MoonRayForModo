# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: what a click in the preview costs on a real scene (the user, 2026-12-18: "the mesh selection
left-click should be faster"; his Render Boolean scene). The scene named by MOONRAY_PROBE_SCENE is opened and read as
the preview reads it (host.snapshot); then, at a grid of points over the picture, the pick (focus.hit, as click-select
asks it: placed=True) is timed the first time and again, and the outline's carrying of the picked mesh into the picture
(selection_outline.screen_faces) is timed. The cameras the scene has are listed. Writes test-results/click-pick/
report.json, and the scene read as scene.json for timing the outline's painting with Modo's Qt."""
import json
import os
import pathlib
import time
import traceback
import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\click-pick')
out.mkdir(parents=True, exist_ok=True)
result = {}

try:
    began = time.perf_counter()
    lx.eval('!scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    result['open_s'] = round(time.perf_counter() - began, 2)
    scene_item = modo.Scene()
    result['cameras'] = [{'name': c.name, 'id': c.id, 'render': c.id == scene_item.renderCamera.id}
                         for c in scene_item.items('camera')]
    from moonray_modo import focus, host, selection_outline
    began = time.perf_counter()
    scene = host.snapshot()
    result['snapshot_s'] = round(time.perf_counter() - began, 2)
    meshes = scene.get('meshes') or []
    result['meshes'] = len(meshes)
    result['faces'] = sum(len(m.get('faces') or []) for m in meshes)
    result['heaviest'] = sorted(((len(m.get('faces') or []), len(m.get('instances') or [1]), m.get('name')) for m in meshes), reverse=True)[:8]
    result['render_booleans'] = len(scene.get('render_booleans') or [])
    result['width'], result['height'] = scene.get('width'), scene.get('height')
    picks = []
    for v in (0.1, 0.3, 0.5, 0.7, 0.9):
        for u in (0.1, 0.3, 0.5, 0.7, 0.9):
            began = time.perf_counter()
            found = focus.hit(scene, u, v, placed=True)
            first = time.perf_counter() - began
            began = time.perf_counter()
            focus.hit(scene, u, v, placed=True)
            again = time.perf_counter() - began
            # And on a new scene made around the same meshes, as realtime makes one at each step of a camera's move.
            moved = dict(scene)
            began = time.perf_counter()
            focus.hit(moved, u, v, placed=True)
            entry_new_scene = time.perf_counter() - began
            scene = moved
            entry = {'u': u, 'v': v, 'first_ms': round(1000 * first, 1), 'again_ms': round(1000 * again, 1),
                     'new_scene_ms': round(1000 * entry_new_scene, 1)}
            if found is not None:
                _, mesh, _, number = found
                entry.update(mesh=mesh.get('name'), faces=len(mesh.get('faces') or []))
                began = time.perf_counter()
                faces = selection_outline.screen_faces(scene, mesh, number, (960, 540))
                entry['outline_faces_ms'] = round(1000 * (time.perf_counter() - began), 1)
                entry['outline_faces'] = None if faces is None else len(faces)
            picks.append(entry)
    result['picks'] = picks
    # Where a warm pick's time goes, at the slowest point.
    import cProfile
    import io
    import pstats
    slowest = max(picks, key=lambda e: e['again_ms'])
    profile = cProfile.Profile()
    profile.enable()
    for _ in range(3):
        focus.hit(scene, slowest['u'], slowest['v'], placed=True)
    profile.disable()
    report = io.StringIO()
    pstats.Stats(profile, stream=report).sort_stats('tottime').print_stats(14)
    result['profile_at'] = (slowest['u'], slowest['v'])
    result['profile'] = report.getvalue().splitlines()[:40]
    began = time.perf_counter()
    # Points and faces kept as rows.Rows are saved as the lists they stand for.
    (out / 'scene.json').write_text(json.dumps(scene, default=lambda o: o.rows() if hasattr(o, 'rows') else str(o)), encoding='utf-8')
    result['saved_s'] = round(time.perf_counter() - began, 2)
except Exception:
    result['error'] = traceback.format_exc()
(out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')

# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: which materials and objects of the scene in MOONRAY_PROBE_SCENE round their edges, and by how
much (round_edges.width_of), with the meshes each rounds. Written to test-results/round-widths.json."""
import json
import os
import pathlib
import traceback
import lx

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
result = {}
try:
    lx.eval('scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    from moonray_modo import host, round_edges
    scene = host.snapshot()
    materials = scene.get('materials') or {}
    result['materials'] = {tag: round_edges.settings(m) for tag, m in materials.items() if round_edges.settings(m)}
    result['objects'] = {}
    for mesh in scene.get('meshes') or []:
        own = (mesh.get('geometry_settings') or {}).get('round_width')
        width = round_edges.width_of(mesh, materials)
        if width > 0:
            tags = sorted(set(mesh.get('face_materials') or [mesh.get('material', '')]))
            result['objects'][mesh.get('name')] = {'width': width, 'own': own, 'rounding_tags': [t for t in tags if round_edges.settings(materials.get(t))]}
except Exception:
    result['error'] = traceback.format_exc()
(root / 'test-results/round-widths.json').write_text(json.dumps(result, indent=1), encoding='utf-8')
lx.eval('app.quit')

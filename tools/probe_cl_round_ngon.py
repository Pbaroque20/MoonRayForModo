# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: rounded edges on n-gon geometry, from the user's nGon_Test_bundled.lxo. Opens the scene, reads it as a
render reads it (host.snapshot), pickled to test-results/round-edges/ngon.pkl for a renderer to draw; its meshes (polygon
sizes, bounds), materials' rounding and any failures in test-results/round-edges/ngon.json."""
import json
import pathlib
import pickle
import traceback
import lx

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
scene_file = pathlib.Path(r'C:\Users\Raphael Tobar\Downloads\nGon_Test_bundled.lxo')
out = root / 'test-results' / 'round-edges'
out.mkdir(parents=True, exist_ok=True)
result = {}
try:
    lx.eval('!!scene.open "%s" normal' % scene_file)
    from moonray_modo import host
    snapshot = host.snapshot()
    meshes = []
    for m in snapshot.get('meshes', []):
        sizes = {}
        for face in m.get('faces') or []:
            sizes[len(face)] = sizes.get(len(face), 0) + 1
        vs = m.get('vertices') or []
        bounds = [[min(v[k] for v in vs), max(v[k] for v in vs)] for k in range(3)] if vs else []
        meshes.append({'name': m.get('name'), 'material': m.get('material'), 'polygon_sizes': sizes, 'bounds': bounds,
                       'subdivision': m.get('subdivision'), 'smooth': m.get('smooth'),
                       'round': {k: v for k, v in (m.get('geometry_settings') or {}).items() if k.startswith('round')}})
    result['meshes'] = meshes
    result['materials'] = {tag: {k: v for k, v in mat.items() if k.startswith('round_edge')} for tag, mat in snapshot.get('materials', {}).items()}
    result['lights'] = [l.get('kind') for l in snapshot.get('lights', [])]
    result['camera'] = bool(snapshot.get('camera'))
    result['warnings'] = snapshot.get('warnings', [])
    (out / 'ngon.pkl').write_bytes(pickle.dumps(snapshot))
except Exception:
    result['error'] = traceback.format_exc()
(out / 'ngon.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')

# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: a scene's (PROBE_SCENE) Modo Mesh Lights as MoonLightIPR takes them (moonlightipr_scene.emitter), with
no limit on their triangles (the user, 2026-12-14: "raise the limit ... or remove it as for the other engines"), made by
the geometry adapter (rows.world_triangles) where it read the shape. For each: its prototype's polygons, triangles, area,
the time to read its shape and to make its record, and any notice; and the same record made by Python's loop, to compare.
Writes PROBE_OUT (test-results/moonlightipr-mesh-light)/result.json."""
import json
import os
import pathlib
import time
import traceback
import lx

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\moonlightipr-mesh-light'))
out.mkdir(parents=True, exist_ok=True)
result = {'scene': os.environ.get('PROBE_SCENE'), 'lights': []}
try:
    lx.eval('!!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    import modo
    from moonray_modo import host, moonlightipr_scene, rows
    for item in modo.Scene().items('meshLight'):
        warnings = []
        began = time.perf_counter()
        shape = host.mesh_light_shape(item, warnings)
        read = time.perf_counter() - began
        if shape is None:
            result['lights'].append({'name': item.name, 'warnings': warnings})
            continue
        began = time.perf_counter()
        again = host.mesh_light_shape(item, [])
        reread = time.perf_counter() - began
        mesh = {'name': item.name, 'vertices': shape['vertices'], 'faces': shape['faces'], 'matrix': shape['matrix']}
        moonlightipr_scene._emitters.clear()
        began = time.perf_counter()
        record = moonlightipr_scene.emitter(mesh, {'light_intensity': 1.0, 'light_color': [1, 1, 1], 'light_alone': True}, warnings)
        made = time.perf_counter() - began
        native = rows.world_triangles(shape['vertices'], shape['faces'], shape['matrix'])
        entry = {'name': item.name, 'polygons': len(shape['faces']), 'native_read': type(shape['vertices']).__name__,
                 'read_s': round(read, 3), 'read_again_s': round(reread, 3), 'same_lists_again': again['vertices'] is shape['vertices'],
                 'record_s': round(made, 3), 'record_bytes': len(record) if record else 0, 'warnings': warnings,
                 'triangles': native[2] if native else None, 'area': native[1] if native else None,
                 'area_world_area': host.world_area(shape)}
        result['lights'].append(entry)
except Exception:
    result['error'] = traceback.format_exc()
(out / 'result.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')

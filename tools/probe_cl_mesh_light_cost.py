# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: what a dense Modo Mesh Light costs the kit (a tester, 2026-12-14: failures with "the mesh light having
too many polygons"). Opens PROBE_SCENE (tools/probe_cl_modo_mesh_light_scene.py with PROBE_DENSE), lifts
MoonLightIPR's limit (moonlightipr_scene.MESH_LIGHT_TRIANGLES), and times the reading (and its share in
host.mesh_light_shape), the triangles (lighting.light_triangles), the scene text as the preview writes it for MoonRay
and XPU2 (PROBE_OUT/scene.rdla and .rdlb) and MoonLightIPR's pack. Results in PROBE_OUT/cost.json."""
import json
import os
import pathlib
import time
import traceback
import lx

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\mesh-light-cost'))
out.mkdir(parents=True, exist_ok=True)
width, height = (int(v) for v in os.environ.get('PROBE_SIZE', '640x360').split('x'))
result = {'scene': os.environ.get('PROBE_SCENE')}
try:
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    from moonray_modo import host, lighting, moonlightipr_scene, rdla, rdlb
    if os.environ.get('PROBE_KEEP_LIMITS') != '1':
        # MoonLightIPR's own limit lifted too (the kit's 200,000-polygon one is gone since 2026-12-14).
        moonlightipr_scene.MESH_LIGHT_TRIANGLES = 10 ** 9
    shaping = []
    real_shape = host.mesh_light_shape

    def timed_shape(*args, **kwargs):
        began = time.perf_counter()
        try:
            return real_shape(*args, **kwargs)
        finally:
            shaping.append(time.perf_counter() - began)
    host.mesh_light_shape = timed_shape
    began = time.perf_counter()
    scene = host.snapshot()
    result['reading'] = round(time.perf_counter() - began, 3)
    result['shape_reading'] = round(sum(shaping), 3)
    result['warnings'] = scene.get('warnings')
    shapes = [l['shape'] for l in scene.get('lights') or [] if l.get('shape')]
    result['shapes'] = [{'vertices': len(s['vertices']), 'faces': len(s['faces'])} for s in shapes]
    began = time.perf_counter()
    triangles = [len(lighting.light_triangles(s['vertices'], s['faces'])) for s in shapes]
    result['triangulating'] = round(time.perf_counter() - began, 3)
    result['triangles'] = triangles
    began = time.perf_counter()
    with rdlb.collecting() as sink:
        text = rdla.scene_text(scene, width, height, 4, 0.0, (out / 'main.exr').as_posix())
    binary = sink.payload() if sink.objects else b''
    result['writing'] = round(time.perf_counter() - began, 3)
    result['text_mb'] = round(len(text) / 1e6, 2)
    result['binary_mb'] = round(len(binary) / 1e6, 2)
    (out / 'scene.rdla').write_text(text, encoding='utf-8')
    if binary:
        (out / 'scene.rdlb').write_bytes(binary)
    began = time.perf_counter()
    payload, keys, warnings = moonlightipr_scene.pack(scene, width, height, 0.15, set(), 256, True, None)
    result['moonlightipr_pack'] = round(time.perf_counter() - began, 3)
    result['moonlightipr_mb'] = round(len(payload) / 1e6, 2)
    result['moonlightipr_warnings'] = warnings
except Exception:
    result['error'] = traceback.format_exc()
(out / 'cost.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')

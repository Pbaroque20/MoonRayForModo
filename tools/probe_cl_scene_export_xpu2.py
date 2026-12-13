# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: a scene (PROBE_SCENE) written as the preview hands it to MoonRay or XPU2 - its text, and its geometry
as binary (rdlb, Load geometry as binary) - to PROBE_OUT/scene.rdla and scene.rdlb, read the way the scene's own Surfaces
setting says, with Render Booleans and rounded edges on; and the preview's arguments for it, in PROBE_OUT/export.json.
For timing XPU2's start outside Modo (a tester, 2026-12-13: "1 minute until it starts rendering" in XPU2).
PROBE_SHOW_BOOLEANS=1 shows the scene's Render Boolean items first (theirs was saved hidden); PROBE_OLD_BOOLEANS, a
render_booleans.py of another version, is used in the kit's place (to time an earlier release); PROBE_BAKER, the
sdf_bake.exe to use (the test profile's kit has no runtime of its own)."""
import json
import os
import pathlib
import time
import traceback
import lx

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\scene-export-xpu2'))
out.mkdir(parents=True, exist_ok=True)
width, height = (int(v) for v in os.environ.get('PROBE_SIZE', '1280x720').split('x'))
result = {'scene': os.environ.get('PROBE_SCENE'), 'size': [width, height]}
try:
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    import sys
    import modo
    import moonray_modo
    from moonray_modo import host, native, properties, rdla, rdlb, scene_settings
    native.booleans = lambda: True
    native.round_edges = lambda: True
    if os.environ.get('PROBE_SHOW_BOOLEANS') == '1':
        for item in modo.Scene().items('renderBool', superType=False):
            item.channel('visible').set('default')
    if os.environ.get('PROBE_OLD_BOOLEANS'):
        import importlib.util
        spec = importlib.util.spec_from_loader('moonray_modo.render_booleans', loader=None)
        old = importlib.util.module_from_spec(spec)
        old.__package__ = 'moonray_modo'
        source = pathlib.Path(os.environ['PROBE_OLD_BOOLEANS']).read_text(encoding='utf-8')
        exec(compile(source, os.environ['PROBE_OLD_BOOLEANS'], 'exec'), old.__dict__)
        sys.modules['moonray_modo.render_booleans'] = old
        moonray_modo.render_booleans = old
        result['booleans_code'] = os.environ['PROBE_OLD_BOOLEANS']
    from moonray_modo import render_booleans
    if os.environ.get('PROBE_BAKER'):
        render_booleans.baker = lambda: pathlib.Path(os.environ['PROBE_BAKER'])
    settings = scene_settings.complete(properties.scene_settings())
    result['settings'] = {k: settings.get(k) for k in ('surface', 'samples', 'subdivision_level', 'mode', 'engine')}
    start = time.perf_counter()
    scene = host.snapshot(evaluated_geometry=settings['surface'] == 2)
    result['reading'] = round(time.perf_counter() - start, 3)
    if os.environ.get('PROBE_REALTIME') == '1':
        # As the preview writes it with RT on (panel.py): XPU2 RT, Rhea's frames where the scene lets them.
        scene['_realtime'] = True
        result['realtime'] = True
    start = time.perf_counter()
    with rdlb.collecting() as sink:
        text = rdla.scene_text(scene, width, height, 4, 0.0, (out / 'main.exr').as_posix())
    binary = sink.payload() if sink.objects else None
    result['writing'] = round(time.perf_counter() - start, 3)
    (out / 'scene.rdla').write_text(text, encoding='utf-8')
    if binary:
        (out / 'scene.rdlb').write_bytes(binary)
    result['text_bytes'] = len(text.encode('utf-8'))
    result['binary_bytes'] = len(binary or b'')
    result['meshes'] = len(scene.get('meshes') or [])
    result['polygons'] = sum(len(m.get('faces') or []) for m in scene.get('meshes') or [])
    result['subdivided'] = sum(1 for m in scene.get('meshes') or [] if m.get('subdivision'))
    result['booleans'] = [{'name': c.get('name'), 'shape': c.get('shape'), 'cuts': len(c.get('cuts') or []), 'faces': len(c.get('faces') or [])}
                          for c in scene.get('render_booleans') or []]
    faces = [m for m in scene.get('meshes') or [] if m.get('boolean_face')]
    result['cut_faces'] = {'meshes': len(faces), 'exact': sum(1 for m in faces if m.get('boolean_exact')),
                           'triangles': sum(len(m.get('faces') or []) for m in faces)}
    result['fields'] = text.count('.msdf')
except Exception:
    result['error'] = traceback.format_exc()
(out / 'export.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')

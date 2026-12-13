# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: what a preview's start costs the kit in a scene (PROBE_SCENE), step by step: reading it as realtime
reads it (host.snapshot, Modo's evaluated geometry), the MoonLightIPR scene (moonlightipr_scene.pack), the MoonRay and
XPU2 scene text (rdla.scene_text), each timed and profiled (the busiest calls by their own and total time), with Render
Booleans and rounded edges on, and what the scene holds of them. A tester's scene, 2026-12-13: "1 minute until it starts
rendering". Writes PROBE_OUT/report.json (default test-results/scene-startup)."""
import cProfile
import json
import os
import pathlib
import pstats
import time
import traceback
import lx

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\scene-startup'))
out.mkdir(parents=True, exist_ok=True)
result = {'scene': os.environ.get('PROBE_SCENE')}


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str))


def timed(name, call):
    profile = cProfile.Profile()
    start = time.perf_counter()
    profile.enable()
    try:
        return call()
    finally:
        profile.disable()
        result[name] = round(time.perf_counter() - start, 3)
        rows = [(path.replace(chr(92), '/').split('/')[-1], line, fn, nc, round(tt, 3), round(ct, 3))
                for (path, line, fn), (_cc, nc, tt, ct, _c) in pstats.Stats(profile).stats.items()]
        result[name + '_own'] = sorted(rows, key=lambda r: -r[4])[:20]
        result[name + '_total'] = sorted(rows, key=lambda r: -r[5])[:30]
        save()


try:
    start = time.perf_counter()
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    result['open'] = round(time.perf_counter() - start, 3)
    from moonray_modo import host, moonlightipr_scene, native, properties, rdla, round_edges, scene_settings
    native.booleans = lambda: True
    native.round_edges = lambda: True
    # Read as the scene's own Surfaces setting says (2: Modo's evaluated geometry; the preview's default 0 reads the
    # meshes through Modo's Python), then the other way.
    evaluated = scene_settings.complete(properties.scene_settings())['surface'] == 2
    result['surface_evaluated'] = evaluated
    try:
        timed('reading_other_way', lambda: host.snapshot(evaluated_geometry=not evaluated))
    except Exception:
        result['reading_other_way_error'] = traceback.format_exc()[-600:]
    scene = timed('reading', lambda: host.snapshot(evaluated_geometry=evaluated))
    meshes = scene.get('meshes') or []
    result['meshes'] = len(meshes)
    result['polygons'] = sum(len(m.get('faces') or []) for m in meshes)
    result['render_booleans'] = [{k: c.get(k) for k in ('name', 'shape', 'radius', 'height', 'hollow')} | {'cuts': len(c.get('cuts') or []), 'faces': len(c.get('faces') or [])}
                                 for c in scene.get('render_booleans') or []]
    faces = [m for m in meshes if m.get('boolean_face')]
    result['cut_faces'] = {'meshes': len(faces), 'exact': sum(1 for m in faces if m.get('boolean_exact')),
                           'triangles': sum(len(m.get('faces') or []) for m in faces)}
    rounding = [m for m in meshes if round_edges.width_of(m, scene.get('materials') or {}) > 0]
    result['rounding_meshes'] = len(rounding)
    result['rounding_polygons'] = sum(len(m.get('faces') or []) for m in rounding)
    save()
    text = timed('rounding_local', lambda: round_edges.description(scene, {}, local=True))
    packed = timed('moonlightipr_pack', lambda: moonlightipr_scene.pack(scene, 640, 360))
    result['moonlightipr_packed'] = str(type(packed))
    text = timed('scene_text', lambda: rdla.scene_text(scene, 640, 360, 4, 0.0))
    result['scene_text_chars'] = len(text)
    # A second preview update with nothing changed: what is read again and written again.
    again = timed('reading_again', lambda: host.snapshot(evaluated_geometry=evaluated))
    timed('scene_text_again', lambda: rdla.scene_text(again, 640, 360, 4, 0.0))
except Exception:
    result['error'] = traceback.format_exc()
save()

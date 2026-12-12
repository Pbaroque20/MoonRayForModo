# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: the user's n-gon scene (MOONRAY_PROBE_SCENE, nGon_Test_bundled.lxo: meshes whose caps are single
polygons of hundreds of corners) packed as MoonLightIPR is given it, rounded, rounded in its highlights only and sharp, for a render outside Modo
(scratch render_mls.py, or tools/render_snapshot_moonlightipr.py). Each mesh rounds as its MoonRay tab says; where no
mesh's tab rounds, every mesh rounds at PROBE_ROUND_WIDTH (metres, default the widest Rounded Edge Width of the scene's
Modo materials, else 1 mm), as Transfer Modo Rounded Edges Values would set it. Writes <out>/ngon-round.mls,
ngon-highlights.mls, ngon-sharp.mls and ngon-moonlightipr.json (what each mesh's tab and the materials say). MOONRAY_PROBE_OUT: the folder
(default test-results/round-edges/ngon-shading). MOONRAY_PROBE_SIZE: width,height (default 1280,720)."""
import json
import math
import os
import pathlib
import traceback
import lx

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT', str(root / 'test-results' / 'round-edges' / 'ngon-shading')))
out.mkdir(parents=True, exist_ok=True)
width, height = (int(v) for v in os.environ.get('MOONRAY_PROBE_SIZE', '1280,720').split(','))
report = {'scene': os.environ.get('MOONRAY_PROBE_SCENE')}
try:
    lx.eval('scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    import modo
    from moonray_modo import host, moonlightipr_scene, options, properties, round_edges
    scene = modo.Scene()
    # What the scene says: each mesh's MoonRay tab, and the Modo materials that round.
    report['tabs'] = {}
    for item in scene.items('mesh', superType=False):
        values = options.object_values(properties.read(item))
        report['tabs'][item.name] = {key: values[key] for key in ('round_width', 'round_angle', 'round_same_surface')}
    report['materials'] = {}
    for item in scene.items('advancedMaterial', superType=True):
        try:
            rounding = float(item.channel('rndWidth').get() or 0.0)
        except Exception:
            continue
        if rounding > 0.0:
            report['materials'][item.name] = {'width': rounding, 'angle': math.degrees(float(item.channel('rndAngle').get() or 0.0)),
                                              'same': bool(item.channel('rndSame').get())}
    round_edges.on = lambda: True
    with host.by_engine('moonlightipr'):
        seen = host.snapshot()
    tabbed = any(round_edges.width_of(mesh, seen.get('materials') or {}) > 0.0 for mesh in seen.get('meshes') or [])
    given = os.environ.get('PROBE_ROUND_WIDTH')
    width_used = float(given) if given else max([m['width'] for m in report['materials'].values()] or [0.001])
    report['tabs_round'] = tabbed
    report['width_used'] = None if tabbed else width_used
    for label in ('round', 'highlights', 'sharp'):
        snapshot = seen  # the sharp pack after the round one: the same snapshot, its widths set again
        for mesh in snapshot.get('meshes') or []:
            held = dict(mesh.get('geometry_settings') or {})
            if label == 'sharp':
                held['round_width'] = 0.0
            else:
                if not tabbed:
                    held.update(round_width=width_used, round_angle=40.0)
                held['round_highlights'] = label == 'highlights'
            mesh['geometry_settings'] = held
        payload, _, warnings = moonlightipr_scene.pack(snapshot, width, height, 0.0, set(), 256, denoise=False)
        (out / ('ngon-%s.mls' % label)).write_bytes(payload)
        report[label] = {'bytes': len(payload), 'warnings': warnings[:20],
                         'edges': sum(1 for line in round_edges.description(snapshot, {str(m.get('identity', '')): ['x'] for m in snapshot.get('meshes') or []}).splitlines()
                                      if line.startswith('e '))}
    report['meshes'] = len(seen.get('meshes') or [])
    lx.eval('!scene.close')
except Exception:
    report['error'] = traceback.format_exc()[-3000:]
(out / 'ngon-moonlightipr.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')

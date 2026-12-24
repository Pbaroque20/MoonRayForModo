# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: which engines share one whole reading of a scene (host.reading_rule, panel._read_alike). A box alone; the box
with a Displacement layer, on and switched off; the box with a dwOcean in place of it; displacement diced by MoonRay (Uniform).
For each, what the rule says for XPU2 and MoonLightIPR, and whether the two engines' readings hold the same points.
PROBE_OUT/reading-rule.json."""
import hashlib
import json
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\reading-rule'))
out.mkdir(parents=True, exist_ok=True)
report = {}


def points(data):
    held = hashlib.blake2b(digest_size=8)
    count = 0
    for mesh in data['meshes']:
        rows = [tuple(round(float(v), 5) for v in p) for p in mesh['vertices']]
        count += len(rows)
        held.update(repr(rows).encode())
    return '%d %s' % (count, held.hexdigest())


def look(name):
    from moonray_modo import geometry_cache, host
    row = report[name] = {}
    for engine in ('xpu2', 'moonlightipr'):
        with host.by_engine(engine):
            entry = {'rule': host.reading_rule(), 'displaced': host.displaced_by_modo()}
            try:
                data = host.snapshot(evaluated_geometry=True)
                entry['meshes'], entry['points'] = len(data['meshes']), points(data)
                entry['said'] = data.get('_evaluated_data', {}).get('_modo_displaced', data.get('_modo_displaced'))
            except Exception as exc:
                entry['error'] = str(exc)[:200]
            row[engine] = entry
    row['one reading'] = row['xpu2']['rule'] == row['moonlightipr']['rule']
    row['the same points'] = row['xpu2'].get('points') == row['moonlightipr'].get('points')


try:
    scene = modo.Scene()
    lx.eval('item.create mesh')
    mesh = scene.selected[-1]
    mesh.name = 'Box'
    with mesh.geometry as geometry:
        n, size = 12, 1.0
        grid = [[geometry.vertices.new((size * i / n, 0.0, size * j / n)) for i in range(n + 1)] for j in range(n + 1)]
        for j in range(n):
            for i in range(n):
                geometry.polygons.new((grid[j][i], grid[j + 1][i], grid[j + 1][i + 1], grid[j][i + 1]), reversed=False)
    render = scene.renderItem
    base = next(i for i in render.children() if i.type == 'advancedMaterial')
    base.channel('displace').set(0.1)
    look('box alone')
    shader = next(i for i in render.children() if i.type == 'defaultShader')
    layer = scene.addItem('noise', name='bumps')
    layer.setParent(render, max(0, shader.parentIndex - 1))
    layer.channel('effect').set('displace')
    look('displaced')
    layer.channel('enable').set(False)
    look('displacement switched off')
    layer.channel('enable').set(True)
    from moonray_modo import properties
    stored = properties.scene_settings()
    rendering = dict(stored.get('render') or {}, displacement_tessellation=0)
    properties.set_scene_settings(dict(stored, render=rendering)) if hasattr(properties, 'set_scene_settings') else None
    report['tessellation now'] = (properties.scene_settings().get('render') or {}).get('displacement_tessellation')
    look('displaced, diced by MoonRay')
    scene.removeItems(layer)
    look('the layer removed')
    lx.eval('moonray.entity.add OceanPlaneGeometry')
    look('with a dwOcean')
except Exception:
    report['error'] = traceback.format_exc()
(out / 'reading-rule.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')

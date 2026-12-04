# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: Modo's own renders of the RJJ procedural presets that come out black in every engine in the
materials soak (tools/soak/suite_materials.py procedural_specs: the preset as a Solid diffuse colour layer). One scene
per preset: a 2 x 2 plane facing up, a plain material (diffuse 0.8) with the preset over it, Modo's default light, a
camera straight down. Each render to test-results/rjj-presets/<label>.exr, to be read with oiiotool --stats: black in
Modo too (the preset's own look at that size) or not (the kit's conversion loses it).

MOONRAY_RJJ_PRESETS: comma-separated labels (proc_Skins_Leather...); all of procedural_specs where it is unset."""
import json
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\rjj-presets')
out.mkdir(parents=True, exist_ok=True)
report = {'cases': {}}


def specs():
    from moonray_modo import procedurals
    found = {}
    for kind in procedurals.PATTERNS:
        for t in procedurals.TYPES.get(kind, (None,)):
            found['proc_' + kind.replace('val.', '').replace('.', '_') + ('_' + t if t else '')] = (kind, t)
    for kind in procedurals.ENHANCE:
        found['proc_' + kind.replace('val.', '').replace('.RJJ', '').replace('.', '_')] = (kind, None)
    return found


def plane(scene):
    item = scene.addMesh('floor')
    with item.geometry as geo:
        pts = [geo.vertices.new(p) for p in ((-1, 0, -1), (-1, 0, 1), (1, 0, 1), (1, 0, -1))]
        geo.polygons.new(pts)
    return item


def case(label, kind, t):
    lx.eval('scene.new')
    scene = modo.Scene()
    mesh = plane(scene)
    # A material group of its own, as the soak's cells have (grid.material_for).
    lx.eval('select.item {%s} set' % mesh.id)
    lx.eval('select.typeFrom polygon')
    lx.eval('select.all')
    lx.eval('poly.setMaterial {rjj_paint} {0.5 0.5 0.5} 0.8 0.0 true false false')
    lx.eval('select.typeFrom item')
    material = [m for m in scene.items('advancedMaterial') if m.parent is not None and 'rjj_paint' in (m.parent.name or '')][-1]
    material.channel('diffAmt').set(0.8)
    group = material.parent
    lx.eval('item.create %s' % kind)
    layer = scene.selected[0]
    lx.eval('texture.parent {%s} %d item:{%s}' % (group.id, len(group.children()), layer.id))
    locator = next(i for i in layer.itemGraph('shadeLoc').forward() if i.type == 'txtrLocator')
    locator.channel('projType').set('solid')
    if t:
        layer.channel('type').set(t)
    layer.channel('effect').set('diffColor')
    camera = scene.items('camera')[0]
    camera.position.set((0.0, 6.0, 0.0))
    camera.rotation.set((-90.0, 0.0, 0.0), degrees=True)
    render = scene.renderItem
    render.channel('resX').set(128)
    render.channel('resY').set(128)
    render.channel('first').set(1)
    render.channel('last').set(1)
    report['cases'].setdefault(label, {})['layer'] = (layer.type, layer.name, layer.channel('effect').get())
    lx.eval('!render.animation {%s} openexr' % str(out / label))
    return [p.name for p in out.glob(label + '*')]


try:
    wanted = [s for s in os.environ.get('MOONRAY_RJJ_PRESETS', '').split(',') if s]
    every = specs()
    for label in wanted or sorted(every):
        try:
            kind, t = every[label]
            report['cases'].setdefault(label, {}).update(kind=kind, type=t, files=case(label, kind, t))
        except Exception:
            report['cases'][label] = {'error': traceback.format_exc(limit=3)}
except Exception:
    report['error'] = traceback.format_exc()
(out / 'report.json').write_text(json.dumps(report, indent=1, default=str))
lx.out('RJJ presets: ' + str(out / 'report.json'))

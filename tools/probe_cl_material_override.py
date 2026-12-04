# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line probe: Assign MoonRay Material (M) given a name in use, with Override chosen (materials.assign
replace=True): the new material takes the old one's place in its group and under its polygon tag, so the meshes that had
it have the new one, and so do the meshes the M was for; the group's other layers stay. Writes
test-results/material-override.json.

    python tools/launch_cl_probe.py probe_cl_material_override.py --timeout 300"""
import json
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\material-override.json')
report = {}
try:
    from moonray_modo import materials, properties
    lx.eval('scene.new')
    scene = modo.Scene()

    def cube(name, x):
        mesh = scene.addMesh(name)
        with mesh.geometry as geo:
            pts = [geo.vertices.new((x + a, b, c)) for a in (0, 1) for b in (0, 1) for c in (0, 1)]
            for face in ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)):
                geo.polygons.new([pts[i] for i in face])
        return mesh

    first, second = cube('first', 0), cube('second', 3)
    scene.select(first)
    made = materials.assign('DwaBaseMaterial', name='Brick', color=[0.8, 0.2, 0.1])
    group = made.parent
    # A layer of its own in the group, which the override is to keep.
    lx.eval('select.item {%s} set' % group.id)
    lx.eval('!item.create constant')
    layer = scene.selected[0]
    lx.eval('texture.parent {%s} %d item:{%s}' % (group.id, len(group.children()), layer.id))
    report['before'] = {'groups': [g.name for g in scene.items('mask')], 'children': [c.type for c in group.children()],
                        'shader': properties.read(made).get('native_shader'), 'item name': made.name}
    scene.select(second)
    again = materials.assign('DwaMetalMaterial', name='Brick', replace=True)
    tags = {mesh.name: sorted({p.materialTag for p in mesh.geometry.polygons}) for mesh in (first, second)}
    report['after'] = {'groups': [g.name for g in scene.items('mask')], 'same group': again.parent.id == group.id,
                       'children': [c.type for c in again.parent.children()],
                       'shader': properties.read(again).get('native_shader'), 'tags': tags,
                       'materials in group': sum(1 for c in again.parent.children() if c.type == 'advancedMaterial'),
                       'item name': again.name, 'group name': again.parent.name}
except Exception:
    report['error'] = traceback.format_exc()
out.write_text(json.dumps(report, indent=1, default=str))
lx.out('Material override: ' + str(out))

# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test of Assign MoonShine Material's Assign Material to Selected (materials.assign_existing) and the
colour it shows of an existing material (materials.existing_look): a two-polygon mesh is given a red MoonShine material
by name, one polygon a new blue one, then the red one back by Assign Material to Selected, which must make nothing and
leave red as it was. Writes test-results/cl-export/assign_existing.json."""
import json
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\cl-export\assign_existing.json')
out.parent.mkdir(parents=True, exist_ok=True)
result = {}


def tags(mesh):
    return [p.materialTag for p in mesh.geometry.polygons]


try:
    from moonray_modo import materials
    scene = modo.Scene()
    mesh = scene.addMesh('Probe')
    geometry = mesh.geometry
    v = [geometry.vertices.new(p) for p in ((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (2, 0, 0), (2, 1, 0))]
    geometry.polygons.new((v[0], v[1], v[2], v[3]))
    geometry.polygons.new((v[1], v[4], v[5], v[2]))
    geometry.setMeshEdits()
    scene.select(mesh)
    materials.assign('DwaBaseMaterial', name='Red', color=[0.8, 0.05, 0.05])
    result['after_red'] = tags(mesh)
    result['red_look'] = materials.existing_look(scene, 'Red')
    result['missing_look'] = materials.existing_look(scene, 'Nothing')
    scene.select(mesh)
    lx.eval('select.typeFrom polygon')
    lx.eval('select.drop polygon')
    mesh.geometry.polygons[0].select(True)
    materials.assign('DwaBaseMaterial', name='Blue', color=[0.05, 0.05, 0.8])
    result['after_blue'] = tags(mesh)
    masks_before = len(list(scene.items('mask')))
    items_before = len(list(scene.items()))
    scene.select(mesh)
    lx.eval('select.typeFrom polygon')
    lx.eval('select.drop polygon')
    mesh.geometry.polygons[0].select(True)
    materials.assign_existing('Red')
    result['after_assign'] = tags(mesh)
    result['new_masks'] = len(list(scene.items('mask'))) - masks_before
    result['new_items'] = len(list(scene.items())) - items_before
    result['red_look_after'] = materials.existing_look(scene, 'Red')
except Exception:
    result['error'] = traceback.format_exc()
out.write_text(json.dumps(result, indent=1, default=str))

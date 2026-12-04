# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: Shader Tree -> MoonShine, reverted, then converted again, on a plain material (Diffuse Color 0.5,
Diffuse Amount 0.4) with a constant layer on its diffuse colour's amount left out. Each conversion's colour beneath the
Shader Tree (the graph's shader_tree_transfer bases, diffCol) and its surface albedo, and the MoonShine settings left
after each revert, to test-results/convert-revert/report.json.

The materials soak (2026-11-30) found each Convert and Revert darkening a material by its Diffuse Amount again (frame 2
0.8 as bright as the form, frame 3 0.64). Expect: the same bases and albedo every round (diffCol 0.5, albedo 0.2)."""
import json
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\convert-revert')
out.mkdir(parents=True, exist_ok=True)
report = {'rounds': []}


def settings_of(material):
    from moonray_modo import properties
    return properties.read(material)


try:
    from moonray_modo import shader_tree_dialog
    lx.eval('scene.new')
    scene = modo.Scene()
    mesh = scene.addMesh('floor')
    with mesh.geometry as geo:
        pts = [geo.vertices.new(p) for p in ((-1, 0, -1), (-1, 0, 1), (1, 0, 1), (1, 0, -1))]
        geo.polygons.new(pts)
    # A material group of its own, as an artist's (tools/soak/grid.py material_for): the root Base Material is not converted.
    lx.eval('select.item {%s} set' % mesh.id)
    lx.eval('select.typeFrom polygon')
    lx.eval('select.all')
    lx.eval('poly.setMaterial {probe_paint} {0.5 0.5 0.5} 0.8 0.0 true false false')
    lx.eval('select.typeFrom item')
    material = [m for m in scene.items('advancedMaterial') if m.parent is not None and 'probe_paint' in (m.parent.name or '')][-1]
    material.channel('diffAmt').set(0.4)
    for axis in 'RGB':
        material.channel('diffCol.' + axis).set(0.5)
    # A layer, so that there is a Shader Tree to move: a constant on the roughness.
    group = material.parent
    # An image layer (the conversion moves image layers only) at half opacity on the diffuse colour.
    image = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\soak\source_overrides\soak_override_checker.png')
    lx.eval('clip.addStill {%s}' % image)
    clip = scene.items('videoStill')[-1]
    lx.eval('item.create imageMap')
    layer = scene.selected[0]
    lx.eval('texture.parent {%s} %d item:{%s}' % (group.id, len(group.children()), layer.id))
    layer.channel('effect').set('diffColor')
    locator = next(i for i in layer.itemGraph('shadeLoc').forward() if i.type == 'txtrLocator')
    locator.channel('projType').set('planar')
    layer.channel('opacity').set(0.5)
    lx.eval('select.item {%s} set' % layer.id)
    lx.eval('texture.setIMap {%s}' % clip.id)
    # A second material with no layers of its own (the soak's darkened cells had none), Diffuse Amount 0.4.
    plain_mesh = scene.addMesh('plain')
    with plain_mesh.geometry as geo:
        pts = [geo.vertices.new(p) for p in ((2, 0, -1), (2, 0, 1), (4, 0, 1), (4, 0, -1))]
        geo.polygons.new(pts)
    lx.eval('select.item {%s} set' % plain_mesh.id)
    lx.eval('select.typeFrom polygon')
    lx.eval('select.all')
    lx.eval('poly.setMaterial {probe_plain} {0.5 0.5 0.5} 0.8 0.0 true false false')
    lx.eval('select.typeFrom item')
    plain = [m for m in scene.items('advancedMaterial') if m.parent is not None and 'probe_plain' in (m.parent.name or '')][-1]
    plain.channel('diffAmt').set(0.4)
    # A third, with a MoonShine graph of its own that sets no colour (the soak's MoonShine cells: Convert wrote 0.5 into it).
    ms_mesh = scene.addMesh('graphed')
    with ms_mesh.geometry as geo:
        pts = [geo.vertices.new(p) for p in ((5, 0, -1), (5, 0, 1), (7, 0, 1), (7, 0, -1))]
        geo.polygons.new(pts)
    lx.eval('select.item {%s} set' % ms_mesh.id)
    lx.eval('select.typeFrom polygon')
    lx.eval('select.all')
    lx.eval('poly.setMaterial {probe_graphed} {0.5 0.5 0.5} 0.8 0.0 true false false')
    lx.eval('select.typeFrom item')
    graphed = [m for m in scene.items('advancedMaterial') if m.parent is not None and 'probe_graphed' in (m.parent.name or '')][-1]
    from moonray_modo import nodes, properties
    held_settings = properties.read(graphed)
    held_settings['node_graph'] = nodes.validate(nodes.new())
    lx.eval('moonray.material.applyGraph {%s} %s' % (graphed.id, properties.encode(held_settings)))
    report['graphed_start'] = settings_of(graphed)
    report['start'] = settings_of(material)
    for round_ in range(3):
        said = shader_tree_dialog.run('current', show=False)
        held = settings_of(material)
        report.setdefault('where', []).append({m.name: sorted(settings_of(m)) for m in scene.items('advancedMaterial')})
        graph = held.get('node_graph') or {}
        meta = graph.get('shader_tree_transfer') or {}
        root = (graph.get('nodes') or {}).get(graph.get('root'), {})
        entry = {'bases_diffCol': (meta.get('bases') or {}).get('diffCol'), 'bases_diffAmt': (meta.get('bases') or {}).get('diffAmt'),
                 'albedo': (root.get('parameters') or {}).get('albedo'), 'before': meta.get('before'),
                 'channels': [material.channel('diffCol.R').get(), material.channel('diffAmt').get()], 'said': said}
        g2 = settings_of(plain).get('node_graph') or {}
        entry['plain_channels_converted'] = [plain.channel('diffCol.R').get(), plain.channel('diffAmt').get()]
        entry['plain'] = {'bases_diffCol': ((g2.get('shader_tree_transfer') or {}).get('bases') or {}).get('diffCol'),
                          'albedo': ((g2.get('nodes') or {}).get(g2.get('root'), {}).get('parameters') or {}).get('albedo')}
        entry['graphed'] = settings_of(graphed)
        shader_tree_dialog.revert(show=False, ask=False)
        entry['plain_channels_reverted'] = [plain.channel('diffCol.R').get(), plain.channel('diffAmt').get()]
        entry['plain_after'] = {k: settings_of(plain).get(k) for k in ('shader', 'node_override', 'moonshine_override', 'native_shader', 'native_parameters')}
        after = settings_of(material)
        entry['after_revert'] = {k: after.get(k) for k in ('shader', 'node_override', 'moonshine_override', 'native_shader', 'native_parameters')}
        report['rounds'].append(entry)
except Exception:
    report['error'] = traceback.format_exc()
(out / 'report.json').write_text(json.dumps(report, indent=1, default=str))
lx.out('Convert and revert: ' + str(out / 'report.json'))

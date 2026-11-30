# python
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
    material = scene.items('advancedMaterial')[0]
    material.channel('diffAmt').set(0.4)
    for axis in 'RGB':
        material.channel('diffCol.' + axis).set(0.5)
    # A layer, so that there is a Shader Tree to move: a constant on the roughness.
    group = material.parent
    lx.eval('shader.create constant')
    layer = scene.selected[0]
    lx.eval('texture.parent {%s} %d item:{%s}' % (group.id, len(group.children()), layer.id))
    layer.channel('effect').set('rough')
    report['start'] = settings_of(material)
    for round_ in range(3):
        shader_tree_dialog.run('current', show=False)
        held = settings_of(material)
        graph = held.get('node_graph') or {}
        meta = graph.get('shader_tree_transfer') or {}
        root = (graph.get('nodes') or {}).get(graph.get('root'), {})
        entry = {'bases_diffCol': (meta.get('bases') or {}).get('diffCol'), 'bases_diffAmt': (meta.get('bases') or {}).get('diffAmt'),
                 'albedo': (root.get('parameters') or {}).get('albedo'), 'before': meta.get('before'),
                 'channels': [material.channel('diffCol.R').get(), material.channel('diffAmt').get()]}
        shader_tree_dialog.revert(show=False, ask=False)
        after = settings_of(material)
        entry['after_revert'] = {k: after.get(k) for k in ('shader', 'node_override', 'moonshine_override', 'native_shader', 'native_parameters')}
        report['rounds'].append(entry)
except Exception:
    report['error'] = traceback.format_exc()
(out / 'report.json').write_text(json.dumps(report, indent=1, default=str))
lx.out('Convert and revert: ' + str(out / 'report.json'))

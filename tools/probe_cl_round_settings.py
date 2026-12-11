# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test (the user, 2026-12-10: "not even the modo material properties work" for rounded edges): two cubes,
one rounded by its material's Rounded Edge Width, one by its MoonRay tab's, read by the kit as a render reads them
(host.snapshot, then scene_setup.configure with the scene's MoonRay settings), and for each mesh what decides its
rounding: its subdivision, its materials' rounding settings, the edges round_edges finds, and the description every
engine is given. Written to test-results/round-edges/settings.json."""
import json
import pathlib
import traceback
import lx
import modo

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results' / 'round-edges'
out.mkdir(parents=True, exist_ok=True)
result = {}


def cube(x):
    lx.eval('item.create mesh')
    lx.eval('tool.set prim.cube on')
    for name, value in (('cenX', x), ('cenY', 0.5), ('cenZ', 0.0), ('sizeX', 1.0), ('sizeY', 1.0), ('sizeZ', 1.0)):
        lx.eval('tool.attr prim.cube %s %s' % (name, value))
    lx.eval('tool.apply')
    lx.eval('tool.set prim.cube off')
    return modo.Scene().selected[-1]


try:
    scene = modo.Scene()
    first = cube(-1.5)
    first.name = 'MaterialRounded'
    material = next(item for item in scene.items('advancedMaterial'))
    scene.select(material)
    lx.eval('item.channel advancedMaterial$rndWidth 0.06')
    result['material'] = {'name': material.name, 'rndWidth': material.channel('rndWidth').get(), 'rndAngle': material.channel('rndAngle').get()}
    second = cube(1.5)
    second.name = 'TabRounded'
    from moonray_modo import properties
    properties.write(second, dict(properties.read(second), round_width=0.08))
    result['tab'] = {k: v for k, v in properties.read(second).items() if k.startswith('round')}
    from moonray_modo import host, round_edges, scene_setup
    snapshot = host.snapshot()
    result['captured'] = {m.get('name'): {'subdivision': m.get('subdivision'), 'instances': bool(m.get('instances')),
                                          'face_materials': sorted(set(m.get('face_materials') or [m.get('material', '')])),
                                          'geometry_settings': {k: v for k, v in (m.get('geometry_settings') or {}).items() if k.startswith('round') or k == 'override'}}
                          for m in snapshot.get('meshes', [])}
    result['materials'] = {tag: {'round': {k: v for k, v in m.items() if k.startswith('round_edge')},
                                 'stack': [{k: v for k, v in s.items() if k.startswith('round_edge')} for s in (m.get('material_stack') or [])],
                                 'settings': round_edges.settings(m)}
                           for tag, m in snapshot.get('materials', {}).items()}
    values = scene_setup.values()
    result['surface_setting'] = values.get('surface')
    scene_setup.configure(snapshot, values)
    result['after_setup'] = {m.get('name'): {'subdivision': m.get('subdivision'),
                                             'geometry_settings': {k: v for k, v in (m.get('geometry_settings') or {}).items() if k.startswith('round') or k == 'override'},
                                             'edges': len(round_edges.rounded(m, snapshot.get('materials') or {})[0])}
                             for m in snapshot.get('meshes', [])}
    from moonray_modo import native
    result['override_on'] = bool(native.round_edges())
    names = {}
    for place, m in enumerate(snapshot.get('meshes', [])):
        identity = str(m.get('identity', ''))
        for key in {identity, identity.split('|')[0]}:
            names.setdefault(key, []).append('/modo/mesh/%d' % place)
    text = round_edges.description(snapshot, names)
    result['description_lines'] = [line for line in text.splitlines() if line.startswith('mesh')]
    result['warnings'] = snapshot.get('warnings', [])
except Exception:
    result['error'] = traceback.format_exc()
(out / 'settings.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
lx.out('probe_cl_round_settings done')

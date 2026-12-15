# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: a scene's Modo Mesh Lights that carry MoonRay's MeshLight package (a MoonRay light made a Modo light)
as the kit reads them (PROBE_SCENE): each one's MoonRay settings (entities.collect), its Modo Prototype (shadeLoc) and
polygon count, its Visible to Camera and radiance, and what the reading made of it (lights, entities, notices). A tester
(2026-12-14): the Christmas Tree's mesh light gave no light in XPU2 RT, "the unbiased xpu2 from rhea does not show bulbs
or give mesh light". PROBE_OUT/mesh_light_item.json."""
import json
import os
import pathlib
import traceback
import lx

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\moonray-mesh-light-item'))
out.mkdir(parents=True, exist_ok=True)
result = {'scene': os.environ.get('PROBE_SCENE'), 'items': []}
try:
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    import modo
    from moonray_modo import entities, host
    scene = modo.Scene()
    for light in scene.items('meshLight', superType=False):
        prototypes = [i for i in light.itemGraph('shadeLoc').forward() if i.type == 'mesh']
        entry = {'name': light.name, 'id': light.id, 'class': entities.class_of(light),
                 'prototypes': [[p.name, p.id, len(p.geometry.polygons), host.render_visible(p)] for p in prototypes],
                 'visCam': host.channel(light, 'visCam', None), 'radiance': host.channel(light, 'radiance', None),
                 'render_visible': host.render_visible(light)}
        result['items'].append(entry)
    snap = host.snapshot()
    result['lights'] = [{k: v for k, v in l.items() if k != 'shape'} for l in snap.get('lights') or []]
    result['entities'] = [{'class': e.get('class'), 'name': e.get('name'), 'identity': e.get('identity'), 'parameters': e.get('parameters')}
                          for e in snap.get('entities') or [] if e.get('class') == 'MeshLight']
    result['notices'] = [w for w in snap.get('warnings') or [] if 'ight' in w]
except Exception:
    result['error'] = traceback.format_exc()
(out / 'mesh_light_item.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')

# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: why a scene's meshes are or are not read for rendering (host.render_visible): for each mesh of
PROBE_SCENE, its Render and Visible channels and those of each parent up the hierarchy, and what render_visible says.
Writes PROBE_OUT/visibility.json. (A tester's scene, 2026-12-14, read as one mesh outside the window.)"""
import json
import os
import pathlib
import traceback
import lx

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\mesh-visibility'))
out.mkdir(parents=True, exist_ok=True)
result = {'meshes': []}
try:
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    import modo
    from moonray_modo import host
    scene = modo.Scene()
    for mesh in scene.items('mesh', superType=False):
        chain = []
        item = mesh
        while item is not None:
            chain.append([item.name, item.type, host.channel(item, 'render', '?'), host.channel(item, 'visible', '?')])
            item = item.parent
        result['meshes'].append({'name': mesh.name, 'id': mesh.id, 'render_visible': host.render_visible(mesh), 'chain': chain})
    result['instances'] = len(scene.items('meshInst', superType=False))
    result['groups'] = [[g.name, g.type] for g in scene.items('groupLocator', superType=False)][:20]
except Exception:
    result['error'] = traceback.format_exc()
(out / 'visibility.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')

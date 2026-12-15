# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: whether Modo counts hiding and showing items as unsaved changes (query sceneservice scene.changed), on
which the Scene cache's kept reading is taken again (scene_reading.key). A tester (2026-12-14): hidden meshes stayed
hidden in the preview after they were shown again, until a mesh's Render was switched. Opens PROBE_SCENE, then: shows
its hidden groups (visible allOff -> default, as the item list's eye does), hides one again (default -> allOff), runs
hide.sel and unhide on an item selection, switches a mesh's Render to yes and back; scene.changed and
scene_reading.key's answer after each. PROBE_OUT/changed.json."""
import json
import os
import pathlib
import traceback
import lx

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\hide-changed'))
out.mkdir(parents=True, exist_ok=True)
result = {'steps': []}
try:
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    import modo
    from moonray_modo import scene_reading
    scene = modo.Scene()

    def note(label):
        result['steps'].append({'step': label, 'changed': int(lx.eval1('query sceneservice scene.changed ? current')),
                                'kept_reading_key': scene_reading.key(False) is not None})
    note('opened')
    groups = [g for g in scene.items('groupLocator', superType=False) if g.channel('visible').get() == 'allOff']
    result['hidden_groups'] = [g.name for g in groups]
    for g in groups:
        g.channel('visible').set('default')
    note('groups shown (channel)')
    if groups:
        groups[0].channel('visible').set('allOff')
        note('a group hidden again (channel)')
        groups[0].channel('visible').set('default')
    lx.eval('select.typeFrom item;pivot;center;edge;polygon;vertex;ptag true')
    mesh = next(iter(scene.items('mesh', superType=False)))
    lx.eval('select.item {%s} set' % mesh.id)
    lx.eval('hide.sel')
    result['mesh_after_hide'] = mesh.channel('visible').get()
    note('hide.sel on a mesh')
    lx.eval('unhide')
    result['mesh_after_unhide'] = mesh.channel('visible').get()
    note('unhide')
    mesh.channel('render').set('on')
    mesh.channel('render').set('default')
    note('a mesh Render on and back')
except Exception:
    result['error'] = traceback.format_exc()
(out / 'changed.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')

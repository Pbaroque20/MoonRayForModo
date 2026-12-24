# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: whether every edit Modo counts (query sceneservice scene.changed) is one its SceneItemListener tells of, which
the Scene cache's "still as opened" rests on (scene_watch.as_opened). Makes a scene, saves it (PROBE_OUT/edits.lxo), opens it again
and edits it one way after another: each step's count and what was told. PROBE_OUT/edits.json."""
import json
import os
import pathlib
import traceback
import lx
import lxifc
import modo

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\scene-changed'))
out.mkdir(parents=True, exist_ok=True)
result = {'steps': []}
told = []


def heard(name):
    def call(self, *args):
        told.append(name[4:])
    return call


def count():
    return int(lx.eval1('query sceneservice scene.changed ? current'))


def step(label, *commands):
    del told[:]
    before, wrong = count(), None
    try:
        for command in commands:
            command() if callable(command) else lx.eval(command)
    except Exception as exc:
        wrong = str(exc)[:120]
    kinds = {}
    for name in told:
        kinds[name] = kinds.get(name, 0) + 1
    result['steps'].append([label, before, count(), kinds] + ([wrong] if wrong else []))


Listener = type('Listener', (lxifc.SceneItemListener,), {name: heard(name) for name in dir(lxifc.SceneItemListener) if name.startswith('sil_')})
try:
    held = Listener()
    com = lx.object.Unknown(held)
    lx.service.Listener().AddListener(com)
    lx.eval('scene.new')
    box = modo.Scene().addMesh('Box')
    corners = [box.geometry.vertices.new((x, y, z)) for x, z in ((0, 0), (1, 0), (1, 1), (0, 1)) for y in (0,)]
    box.geometry.polygons.new(corners)
    box.geometry.setMeshEdits()
    step('saved', '!scene.saveAs {%s} $LXOB false' % (out / 'edits.lxo'))
    step('opened', '!scene.open {%s} normal' % (out / 'edits.lxo'))
    scene = modo.Scene()
    box = scene.item('Box')
    result['polygons'] = box.geometry.numPolygons
    select = 'select.item {%s} set' % box.id
    step('nothing', lambda: None)
    step('select the item', select)
    result['selected'] = [item.name for item in scene.selected]
    step('active layer', 'select.subItem {%s} set mesh' % box.id)
    step('polygon mode', 'select.typeFrom polygon true')
    step('select polygons', lambda: box.geometry.polygons.select(0, True))
    step('triangulate', 'poly.triple')
    step('mesh by the SDK 0', lambda: (setattr(box.geometry.vertices[0], 'position', (0, 2, 0)), box.geometry.setMeshEdits()))
    step('move polygons', 'tool.set xfrm.move on', 'tool.setAttr xfrm.move X 0.1', 'tool.doApply', 'tool.set xfrm.move off')
    step('subdivide', 'poly.subdivide flat')
    step('poly.flip', 'poly.flip')
    step('delete a polygon', lambda: box.geometry.polygons.select(0, True), 'delete')
    step('hide polygons', 'hide.unsel')
    step('a weight', 'vertMap.new Weights wght')
    step('freeze', 'poly.freeze face')
    step('assign a material', 'poly.setMaterial Paint {0.2 0.3 0.8} 0.8 0.04 true false')
    step('a new UV map', 'vertMap.new Second txuv')
    step('a part', 'poly.setPart Lid')
    step('move the item', lambda: box.position.x.set(0.5))
    step('rename it', lambda: setattr(box, 'name', 'Crate'))
    step('add a light', 'item.create pointLight')
    step('parent it', lambda: scene.items('pointLight')[0].setParent(box))
    step('a layer', 'shader.create noise')
    step('its effect', lambda: scene.items('noise')[0].channel('effect').set('displace'))
    step('its order', lambda: scene.items('noise')[0].setParent(scene.renderItem, 0))
    step('mesh by the SDK', lambda: (setattr(box.geometry.vertices[0], 'position', (2, 2, 2)), box.geometry.setMeshEdits()))
    step('a key', lambda: box.position.x.set(1.5, time=1.0, key=True))
    step('time', 'select.time 0.5')
    step('hide', 'hide.sel')
    step('unhide', 'unhide')
    step('render camera', lambda: scene.renderCamera.channel('focalLen').set(0.05))
    step('frame', lambda: scene.renderItem.channel('resX').set(640))
    step('a link', lambda: scene.items('pointLight')[0].itemGraph('shadeLoc').connectInput(box))
    step('a tag', lambda: box.setTag('CMMT', 'hello'))
    step('a group', 'group.create {Set A} std selItems')
    step('delete the light', lambda: scene.removeItems(scene.items('pointLight')[0]))
    from time import perf_counter as clock
    channel = box.position.x
    for label, listening in (('with a listener for all', True), ('without', False)):
        if not listening:
            lx.service.Listener().RemoveListener(com)
        began = clock()
        for k in range(5000):
            channel.set(k * 0.001)
        result.setdefault('costs', []).append([label, 'us a channel set', round((clock() - began) / 5000 * 1e6, 1)])
    lx.service.Listener().AddListener(com)
    result['all'] = [name for name in dir(lxifc.SceneItemListener) if name.startswith('sil_')]
    step('save', '!scene.save')
    step('after saving', lambda: None)
except Exception:
    result['error'] = traceback.format_exc()
(out / 'edits.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')

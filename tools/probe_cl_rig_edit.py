# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: meshes posed by a rig (PROBE_SCENE; PROBE_JOINT, one of its joints), as the preview takes the edits of it: an
item of no rig moved, the joint turned, the rig's root and one of its meshes moved, each by a command, judged by
incremental.classify and read as that says, then the scene read whole as realtime started anew reads it. Each reading's
meshes are set against Modo's own deformed ones at that moment: 'stale' names those that differ. A tester, 2026-12-26: a
dragon posed by its joints did not change in the preview, realtime stopped and started again or not, until the mesh's Render
was switched. PROBE_SURFACE=2: read as Modo evaluates it. Results in PROBE_OUT/rig.json."""
import json
import math
import os
import pathlib
import time as clock
import traceback
import lx

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\rig-edit'))
out.mkdir(parents=True, exist_ok=True)
result = {'scene': os.environ.get('PROBE_SCENE'), 'readings': []}


def save():
    (out / 'rig.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


try:
    began = clock.perf_counter()
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    result['opened (s)'] = round(clock.perf_counter() - began, 1)
    import modo
    from moonray_modo import geometry_cache, host, incremental, properties, scene_settings
    scene = modo.Scene()
    kinds = {}
    for item in scene.iterItems():
        kinds[item.type] = kinds.get(item.type, 0) + 1
    result['items'] = kinds
    settings = scene_settings.complete(properties.scene_settings())
    evaluated = int(os.environ.get('PROBE_SURFACE', settings['surface'])) == 2
    result['surface'] = settings['surface']
    result['deformed_meshes'] = sorted(scene.item(i).name for i in incremental.deformed_meshes(scene) or ())

    def modos(item):
        """Modo's own deformed mesh: its points' sum and box, as something to compare."""
        mesh = modo.meshgeometry.MeshProvider.meshFromMeshChannel(lx.object.Item(item), 'deformed', lx.service.Selection().GetTime())
        points = lx.object.Point(mesh.PointAccessor())
        low, high = [1e30] * 3, [-1e30] * 3
        for index in range(mesh.PointCount()):
            points.SelectByIndex(index)
            place = points.Pos()
            low, high = [min(a, b) for a, b in zip(low, place)], [max(a, b) for a, b in zip(high, place)]
        return [round(v, 4) for v in low + high]

    def boxes(reading):
        """Each mesh item's box in a reading, in its own space."""
        found = {}
        for mesh in reading['meshes']:
            identity = mesh.get('source_item') or mesh['identity'].split('|')[0]
            low, high = found.setdefault(identity, ([1e30] * 3, [-1e30] * 3))
            for place in mesh['vertices']:
                for k in range(3):
                    low[k], high[k] = min(low[k], place[k]), max(high[k], place[k])
        return {identity: [round(float(v), 4) for v in low + high] for identity, (low, high) in found.items()}
    meshes = [item for item in scene.items('mesh', superType=False) if host.render_visible(item)]

    def note(name, reading, seconds, **more):
        now, held = {item.id: modos(item) for item in meshes}, boxes(reading)
        entry = {'reading': name, 'seconds': round(seconds, 2), 'cache': {k: v for k, v in geometry_cache.LAST.items() if isinstance(v, (int, float, str, bool))}, **more}
        entry['stale'] = [scene.item(i).name for i in now if i in held and any(abs(a - b) > 1e-2 * max(1e-6, abs(now[i][3] - now[i][0])) for a, b in zip(now[i], held[i]))]
        entry['modo'], entry['read'] = {scene.item(i).name: v for i, v in now.items()}, {scene.item(i).name: v for i, v in held.items()}
        result['readings'].append(entry)
        save()

    def read(name, **more):
        said = {k: more.pop(k) for k in ('told', 'taken as', 'judged (ms)') if k in more}
        began = clock.perf_counter()
        reading = host.snapshot(evaluated_geometry=evaluated, **more)
        note(name, reading, clock.perf_counter() - began, **said)
        return reading
    try:
        from moonray_modo import shapes
    except ImportError:
        shapes = None      # a kit older than it

    def kept(reading):
        """A reading as the preview keeps it for the edits after it (panel._capture_read)."""
        if reading.get('_evaluated_data') is not None:
            reading['_item_transforms'], reading['_loose_items'] = incremental.standing(scene, reading)
        if shapes is not None:
            began = clock.perf_counter()
            reading['_shapes'] = shapes.note(scene)
            result.setdefault('noted (ms)', []).append(round((clock.perf_counter() - began) * 1000, 1))
        return reading
    names = lambda reuse: {k: (sorted(scene.item(i).name for i in v) if isinstance(v, set) else v) for k, v in reuse.items()} if isinstance(reuse, dict) else reuse
    from moonray_modo.changes import Changes
    listener = Changes()

    def edit(name, *commands):
        """Commands run, and the scene read as the preview takes them."""
        global cache
        listener.consume()
        for command in commands:
            lx.eval(command)
        full, items = listener.consume()
        began = clock.perf_counter()
        reuse = incremental.classify(scene, items, cache) if items and not full else False
        judged = round((clock.perf_counter() - began) * 1000, 1)
        said = {'told': 'whole' if full else [[scene.item(i).type, scene.item(i).name] for i in items], 'taken as': names(reuse), 'judged (ms)': judged}
        if reuse in ('transforms', True):
            began = clock.perf_counter()
            moved = dict(cache, meshes=[dict(m) for m in cache['meshes']])
            incremental.refresh_transforms(scene, moved, items, loose=cache.get('_loose_items') or ())
            note(name, moved, clock.perf_counter() - began, **said)
            cache = moved
        elif reuse:
            cache = kept(read(name, **dict(said, reuse_geometry=cache, refresh_materials=True, dirty_meshes=reuse.get('dirty_meshes'))))
            incremental.refresh_transforms(scene, cache, None, loose=cache.get('_loose_items') or ())
        else:
            cache = kept(read(name, **said))
    cache = kept(read('whole'))
    joint = scene.item(os.environ.get('PROBE_JOINT', 'Shoulder_R'))
    turn = float(os.environ.get('PROBE_TURN', '40'))
    root = joint
    while root.parent is not None:
        root = root.parent
    root = modo.LocatorSuperType(root._item)
    prop = scene.addItem('locator', 'prop')
    prop.position.set((0.0, 0.0, 1.0))
    listener.consume()
    edit('an item of no rig moved', '!item.channel pos.X 2.0 item:{%s}' % prop.position.id)
    edit('the joint turned', '!item.channel rot.Z %f item:{%s}' % (math.degrees(joint.rotation.get()[2]) + turn, joint.rotation.id))
    edit('turned again', '!item.channel rot.Z %f item:{%s}' % (math.degrees(joint.rotation.get()[2]) - 2 * turn, joint.rotation.id))
    edit('the root of the rig moved', '!item.channel pos.Y %f item:{%s}' % (root.position.get()[1] + 1.0, root.position.id))
    edit('a mesh item of the rig moved', '!item.channel pos.X 1.0 item:{%s}' % meshes[0].position.id)
    read('whole again, realtime started anew')
except Exception:
    result['error'] = traceback.format_exc()
save()

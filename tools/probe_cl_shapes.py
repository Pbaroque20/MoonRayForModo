# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: small scenes in which one item gives a mesh its shape, each item then moved by a command: the meshes Modo gives
another shape by that against those the kit reads again (incremental.classify, by shapes), and the shapes it then holds. A
mesh merged from another, one cut by another, an operation and a Push under a falloff, a Bend, a mesh skinned to a locator, a
Push driven through a channel modifier; beside each, a mesh nothing shapes. Results in PROBE_OUT/shapes.json and shapes.txt,
a line a move: 'right', 'more than needed', or 'STALE' and what was missed."""
import json
import os
import pathlib
import traceback

import lx
import modo

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\shapes'))
out.mkdir(parents=True, exist_ok=True)
report, lines = {}, []


def cube(name, at=0.0, parts=4):
    """A cube of parts by parts faces a side, from x = at on."""
    mesh = modo.Scene().addMesh(name)
    steps = [k / float(parts) for k in range(parts + 1)]
    with mesh.geometry as geo:
        known = {}

        def corner(place):
            if place not in known:
                known[place] = geo.vertices.new((place[0] + at, place[1], place[2]))
            return known[place]
        for axis in range(3):
            for side in (0.0, 1.0):
                for i in range(parts):
                    for j in range(parts):
                        square = [(steps[i], steps[j]), (steps[i + 1], steps[j]), (steps[i + 1], steps[j + 1]), (steps[i], steps[j + 1])]
                        places = [tuple(pair[:axis] + (side,) + pair[axis:]) for pair in square]
                        geo.polygons.new([corner(p) for p in (places if (side == 1.0) == (axis != 1) else places[::-1])])
    return mesh


def last(kind):
    return list(modo.Scene().items(kind))[-1]


def standing(kind):
    """The last item made of a kind, as one that can be moved."""
    return modo.LocatorSuperType(last(kind)._item)


def merged(body, other):
    modo.Scene().select(body)
    lx.eval('!item.addDeformer pmodel.meshmerge {%s}' % body.id)
    other.itemGraph('pmodel.meshmerge.graph') >> last('pmodel.meshmerge').itemGraph('pmodel.meshmerge.graph')
    return other


def cut(body, other):
    modo.Scene().select(body)
    lx.eval('!item.addDeformer boolean.meshop.item {%s}' % body.id)
    operation = last('boolean.meshop.item')
    operation.channel('mode').set('subtract')
    other.itemGraph('boolean.graph') >> operation.itemGraph('boolean.graph')
    return other


def smoothed(body, other):
    modo.Scene().select(body)
    lx.eval('!item.addDeformer smooth.meshop.item {%s}' % body.id)
    modo.Scene().select(last('smooth.meshop.item'))
    lx.eval('!falloff.deformCreate falloff.linear')
    return standing('falloff.linear')


def pushed(body, other):
    modo.Scene().select(body)
    lx.eval('!item.addDeformer deform.push {%s}' % body.id)
    push = last('deform.push')
    push.channel('distance').set(0.3)
    modo.Scene().select(push)
    lx.eval('!falloff.deformCreate falloff.linear')
    return standing('falloff.linear')


def bent(body, other):
    modo.Scene().select(body)
    lx.eval('!item.addDeformer deform.bend {%s}' % body.id)
    bend = last('deform.bend')
    bend.channel('bendAngle').set(0.7)
    return standing('deform.bend')


def skinned(body, other):
    """A General Influence of the whole mesh, driven by a locator."""
    joint = modo.Scene().addItem('locator', 'joint')
    modo.Scene().select(body)
    lx.eval('!item.addDeformer genInfluence {%s}' % body.id)
    skin = last('genInfluence')
    joint.itemGraph('deformers') >> skin.itemGraph('deformers')
    return joint


def driven(body, other):
    """A locator's Position X into a Push's distance, through a Basic Math modifier: nothing of the mesh hangs from it."""
    handle = modo.Scene().addItem('locator', 'handle')
    handle.position.set((0.0, 0.0, 0.0))
    modo.Scene().select(body)
    lx.eval('!item.addDeformer deform.push {%s}' % body.id)
    maths = modo.Scene().addItem('cmMathBasic')
    handle.position.x >> maths.channel('input1')
    maths.channel('output') >> last('deform.push').channel('distance')
    return handle


def plain(body, other):
    return other


def points(item):
    mesh = modo.meshgeometry.MeshProvider.meshFromMeshChannel(lx.object.Item(item), 'deformed', lx.service.Selection().GetTime())
    accessor, found = lx.object.Point(mesh.PointAccessor()), []
    for index in range(mesh.PointCount()):
        accessor.SelectByIndex(index)
        found.append(tuple(round(v, 5) for v in accessor.Pos()))
    return sorted(found)


def shapes_now():
    return {item.name: points(item) for item in modo.Scene().items('mesh', superType=False)}


def shapes_read(reading):
    """The places of each mesh's points in a reading."""
    found = {}
    for mesh in reading['meshes']:
        identity = mesh.get('source_item') or mesh['identity'].split('|')[0]
        found.setdefault(modo.Scene().item(identity).name, set()).update(tuple(round(float(v), 4) for v in place) for place in mesh['vertices'])
    return found


def alike(read, modos):
    """Whether the points of a reading are Modo's (those of its polygons: some of a mesh's points may be of none)."""
    return all(any(max(abs(a - b) for a, b in zip(place, other)) < 1e-3 for other in modos) for place in read)


def looked_at(name, make):
    from moonray_modo import host, incremental
    from moonray_modo.changes import Changes
    try:
        from moonray_modo import shapes
    except ImportError:
        shapes = None      # a kit older than it
    said = report[name] = {}
    try:
        lx.eval('!scene.new')
        scene = modo.Scene()
        body, other, away = cube('body'), cube('other', 0.5), cube('away', 5.0)
        moved = make(body, other)
        moved.position.set(tuple(moved.position.get()))      # its position item made, as a drag finds it
        listener = Changes()
        cache = host.snapshot()
        if shapes is not None:
            cache['_shapes'] = shapes.note(scene)
        noted = cache.get('_shapes') or {'meshes': {}, 'driven': False}
        said['noted'] = {scene.item(i).name: [sorted(scene.item(k).type for k in held.by), held.bent] for i, held in noted['meshes'].items()}
        said['driven'] = noted['driven']
        before = shapes_now()
        said['read whole, not as Modo has it'] = [n for n, held in shapes_read(cache).items() if not alike(held, before[n])]
        listener.consume()
        for axis, place in zip('XY', moved.position.get()):
            lx.eval('!item.channel pos.%s %f item:{%s}' % (axis, place + 0.37, moved.position.id))
        full, items = listener.consume()
        said['told'] = 'whole' if full else [scene.item(i).type for i in items]
        reuse = incremental.classify(scene, items, cache) if items and not full else False
        after = shapes_now()
        changed = {n for n in after if after[n] != before.get(n)}
        again = {scene.item(i).name for i in reuse['dirty_meshes']} if isinstance(reuse, dict) else (set(after) if not reuse else set())
        said['Modo changed'], said['read again'] = sorted(changed), sorted(again)
        if isinstance(reuse, dict):
            held = shapes_read(host.snapshot(reuse_geometry=cache, refresh_materials=True, dirty_meshes=reuse.get('dirty_meshes')))
            said['held, not as Modo has it'] = [n for n in held if not alike(held[n], after[n])]
        missed = sorted(changed - again) + said.get('held, not as Modo has it', [])
        lines.append('%-34s %-18s Modo changed %-12s read again %-18s %s' % (
            name, 'driven' if said['driven'] else '', sorted(changed), sorted(again),
            'STALE: %s' % missed if missed else 'more than needed' if again - changed else 'right'))
    except Exception:
        said['error'] = traceback.format_exc()
        lines.append('%-34s FAILED %s' % (name, said['error'].splitlines()[-1][:150]))
    (out / 'shapes.txt').write_text('\n'.join(lines), encoding='utf-8')
    (out / 'shapes.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')


for name, make in (('a mesh nothing shapes', plain), ('merged from another', merged), ('cut by another', cut), ('an operation under a falloff', smoothed),
                   ('a Push under a falloff', pushed), ('a Bend', bent), ('skinned to a locator', skinned), ('driven by a modifier', driven)):
    looked_at(name, make)

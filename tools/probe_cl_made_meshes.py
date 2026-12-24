# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: made-up scenes of what is hard to read straight from meshes, for probe_cl_straight.py, saved as
test-results/straight-meshes/made-<kind>.lxo. PROBE_KINDS (|), all of them without it:

polygons   folded, concave and crossed quads, n-gons, flawed faces, tags with and without masks, parts, selection sets,
           smoothing, vertex normals, UV maps on some of the corners, subdivision surfaces with creases, hidden polygons,
           an instance
walls      polygons with corners on a straight line, or nearly, or in one place: level, upright, turned, far from the middle
masks      which tags split a mesh's surfaces: masks in masks, for one mesh, for a group, switched off
pivots     small meshes with a pivot: moved, turned, scaled, mirrored, on the parent, keyed, instanced, subdivided
displaced  meshes Modo displaces, whole and on some of their polygons
adaptive   subdivision surfaces close to the camera with Adaptive Subdivision on, and a plain mesh
levels     subdivision surfaces shown at one level and rendered at another, in multiresolution too, and with their UVs left linear

What could not be made is said in made-<kind>.txt."""
import math
import os
import pathlib
import random
import traceback

import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\straight-meshes')
out.mkdir(parents=True, exist_ok=True)
FACE, SUBD, PSUB = lx.symbol.iPTYP_FACE, lx.symbol.iPTYP_SUBD, lx.symbol.iPTYP_PSUB
PART, PICK, SMGP = lx.symbol.i_POLYTAG_PART, lx.symbol.i_POLYTAG_PICK, lx.symbol.i_POLYTAG_SMOOTHING_GROUP
said = []
rnd = random.Random(7)


def attempt(work, *given, **named):
    try:
        return work(*given, **named)
    except Exception:
        said.append('%s\n%s' % (given[0] if given else work.__name__, traceback.format_exc()))


def mesh(name, points, faces, at=(0, 0, 0), kinds=None, materials=None, parts=None, picks=None, groups=None):
    item = modo.Scene().addMesh(name)
    item.position.set(at)
    with item.geometry as geo:
        held = [geo.vertices.new(tuple(float(v) for v in p)) for p in points]
        for i, face in enumerate(faces):
            polygon = geo.polygons.new(vertices=[held[k] for k in face], reversed=False, polyType=kinds[i] if kinds else FACE)
            polygon.materialTag = materials[i] if materials else 'Default'
            for tag, values in ((PART, parts), (PICK, picks), (SMGP, groups)):
                if values and values[i]:
                    polygon.setTag(tag, values[i])
    return item


def grid(n, m, height=lambda i, j: 0.0, jitter=0.0, size=0.1):
    points = [((i + rnd.uniform(-jitter, jitter)) * size, height(i, j), (j + rnd.uniform(-jitter, jitter)) * size) for j in range(m + 1) for i in range(n + 1)]
    faces = [(j * (n + 1) + i, (j + 1) * (n + 1) + i, (j + 1) * (n + 1) + i + 1, j * (n + 1) + i + 1) for j in range(m) for i in range(n)]
    return points, faces


def mask(name, tag='', kind='Material', on=1, under=None, items=()):
    """A group mask with a material in it, for the items given alone."""
    scene = modo.Scene()
    made = scene.addItem('mask', name=name)
    made.setParent(under or scene.renderItem, 1)
    if tag:
        made.channel('ptyp').set(kind)
        made.channel('ptag').set(tag)
    made.channel('enable').set(on)
    material = scene.addItem('advancedMaterial', name=name + ' material')
    material.setParent(made, 0)
    for item in items:
        lx.object.ItemGraph(scene.GraphLookup('shadeLoc')).AddLink(made, item)
    return made, material


def turned_by(k, x, y, z, a, b):
    """A place turned about Z and then X by angles of the k-th polygon's own."""
    x, y = x * math.cos(k * a) - y * math.sin(k * a), x * math.sin(k * a) + y * math.cos(k * a)
    return x, y * math.cos(k * a * b) - z * math.sin(k * a * b), y * math.sin(k * a * b) + z * math.cos(k * a * b)


def polygons():
    # Quads folded by every amount, along either diagonal; concave and crossed ones, flat and folded; a level sheet.
    for k, most in enumerate((0.01, 0.05, 0.1, 0.3)):
        attempt(mesh, 'folded %g' % most, *grid(40, 40, lambda i, j: rnd.uniform(-most, most)), at=(k * 5, 0, 0))
    attempt(mesh, 'concave flat', *grid(40, 40, jitter=0.8), at=(0, 0, 5))
    attempt(mesh, 'concave folded', *grid(40, 40, lambda i, j: rnd.uniform(-0.1, 0.1), jitter=0.8), at=(5, 0, 5))
    attempt(mesh, 'level', *grid(20, 20), at=(10, 0, 5))
    points, faces = [], []
    for k in range(400):
        n, x, z, first = rnd.randint(5, 14), (k % 20) * 0.3, (k // 20) * 0.3, len(points)
        for c in range(n):
            r, a = 0.12 * (rnd.uniform(0.3, 1.0) if k % 2 else 1.0), -2 * math.pi * c / n
            points.append((x + r * math.cos(a), rnd.uniform(-0.03, 0.03) if k % 3 == 0 else 0.0, z + r * math.sin(a)))
        faces.append(tuple(range(first, first + n)))
    attempt(mesh, 'n-gons', points, faces, at=(0, 0, 10))
    # Points in one place, and all of a face's on one line.
    points, faces = grid(6, 6)
    points[8] = points[9]
    points[20] = points[21] = points[22]
    many = len(points)
    points += [(0, 1, 0), (0.1, 1, 0), (0.2, 1, 0), (0.3, 1, 0), (0.15, 1, 0.1)]
    faces += [(many, many + 1, many + 2), (many, many + 1, many + 2, many + 3), (many, many + 1, many + 2, many + 3, many + 4)]
    attempt(mesh, 'flawed', points, faces, at=(10, 0, 10))
    points, faces = grid(12, 12, lambda i, j: 0.02 * ((i * 7 + j * 3) % 5))
    cells = range(len(faces))
    pick = lambda *names: [names[i % len(names)] for i in cells]
    attempt(mesh, 'tagged', points, faces, at=(0, 0, 20), materials=pick('red', 'blue', 'unmasked one', 'unmasked two', 'Default'))
    attempt(mesh, 'masks of every kind', points, faces, at=(2, 0, 20), materials=pick('off', 'group off', 'other item', 'outside', 'red'))
    parts = attempt(mesh, 'parts', points, faces, at=(4, 0, 20), materials=pick('red', 'blue'), parts=pick('left', 'right', ''))
    attempt(mesh, 'selection sets', points, faces, at=(6, 0, 20), materials=pick('red'), picks=pick('chosen', 'other', 'chosen;other', ''))
    attempt(mesh, 'smoothing groups', points, faces, at=(8, 0, 20), materials=pick('soft'), groups=[('1', '2')[(i // 12) % 2] for i in cells])
    attempt(mesh, 'smoothing', points, faces, at=(10, 0, 20), materials=[('soft', 'sharp', 'unsmoothed')[(i % 12) // 4] for i in cells])
    attempt(mesh, 'smoothing 2', *grid(30, 30, lambda i, j: 0.05 * math.sin(i) * math.cos(j)), at=(12, 0, 20), materials=['sharp'] * 900)
    cube = [(-.5, -.5, -.5), (.5, -.5, -.5), (.5, .5, -.5), (-.5, .5, -.5), (-.5, -.5, .5), (.5, -.5, .5), (.5, .5, .5), (-.5, .5, .5)]
    sides = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (3, 7, 6, 2), (0, 4, 7, 3), (1, 2, 6, 5)]
    attempt(mesh, 'subd', cube, sides, at=(0, 0, 30), kinds=[SUBD] * 6, materials=['red', 'blue'] * 3)
    attempt(mesh, 'psub', cube, sides, at=(2, 0, 30), kinds=[PSUB] * 6, materials=['red', 'blue'] * 3)
    creased = attempt(mesh, 'psub creased', cube, sides, at=(4, 0, 30), kinds=[PSUB] * 6)
    attempt(mesh, 'mixed', cube, sides, at=(6, 0, 30), kinds=[PSUB, SUBD, FACE, FACE, PSUB, SUBD])
    big, wide = grid(10, 10, lambda i, j: rnd.uniform(-0.05, 0.05))
    attempt(mesh, 'mixed sheet', big, wide, at=(8, 0, 30), kinds=[(FACE, SUBD, PSUB)[i % 3] for i in range(100)])
    penta = [(math.cos(a * 2 * math.pi / 5), 0, -math.sin(a * 2 * math.pi / 5)) for a in range(5)] + [(0, 1, 0)]
    attempt(mesh, 'psub n-gon', penta, [(0, 4, 3, 2, 1)] + [(k, (k + 1) % 5, 5) for k in range(5)], at=(10, 0, 30), kinds=[PSUB] * 6)

    def creases():
        with creased.geometry as geo:
            weights = geo.vmaps.addMap(lx.symbol.i_VMAP_SUBDIV, 'Subdivision')
            for v in geo.vertices[:4]:
                weights[v.index] = 0.8
    attempt(creases)

    def maps():
        item = mesh('uv maps', *grid(16, 16, lambda i, j: rnd.uniform(-0.02, 0.02)), at=(0, 0, 40), materials=['red', 'blue'] * 128)
        with item.geometry as geo:
            one, two = geo.vmaps.addUVMap('Texture'), geo.vmaps.addUVMap('Second')
            for polygon in geo.polygons:
                for vertex in polygon.vertices:
                    p = vertex.position
                    polygon.setUV((p[0] + polygon.index, p[2]), vertex, one)
                    if polygon.index % 2:
                        polygon.setUV((p[2], p[0]), vertex, two)
    attempt(maps)

    def normals():
        item = mesh('vertex normals', *grid(10, 10, lambda i, j: rnd.uniform(-0.03, 0.03)), at=(5, 0, 40))
        with item.geometry as geo:
            held = geo.vmaps.addMap(lx.symbol.i_VMAP_NORMAL, 'Vertex Normal')
            for v in geo.vertices:
                a = rnd.uniform(0, 1)
                held[v.index] = (0.5 * math.sin(a), 0.8, 0.5 * math.cos(a))
    attempt(normals)

    def hidden():
        modo.Scene().select(mesh('hidden polygons', points, faces, at=(7, 0, 40)))
        lx.eval('select.type polygon')
        layer = lx.eval('query layerservice layer.index ? selected')
        for i in range(60):
            lx.eval('select.element %s polygon %s %d' % (layer, 'set' if i == 0 else 'add', i))
        lx.eval('hide.sel')
        lx.eval('select.type item')
    attempt(hidden)

    def loose():
        with mesh('loose points', *grid(4, 4), at=(9, 0, 40)).geometry as geo:
            geo.vertices.new((0, 1, 0))
        with mesh('two corners', *grid(4, 4), at=(10, 0, 40)).geometry as geo:
            geo.polygons.new(vertices=[geo.vertices[0], geo.vertices[6]], reversed=False, polyType=FACE)
        modo.Scene().addMesh('empty')
    attempt(loose)

    def shading():
        mask('red mask', 'red')
        mask('blue mask', 'blue')
        for name, angle, on in (('soft', 89.5, 1.0), ('sharp', 10.0, 1.0), ('unsmoothed', 40.0, 0.0)):
            _, material = mask(name + ' mask', name)
            material.channel('smAngle').set(math.radians(angle))
            material.channel('smooth').set(on)
        mask('off mask', 'off', on=0)
        group, _ = mask('a group switched off', on=0)
        mask('group off mask', 'group off', under=group)
        mask('other item mask', 'other item', items=[parts])
        mask('left mask', 'left', 'Part')
        mask('chosen mask', 'chosen', 'Selection Set')
        # One that is in the scene but under no render item.
        outside = modo.Scene().addItem('mask', name='outside mask')
        outside.channel('ptyp').set('Material')
        outside.channel('ptag').set('outside')
    attempt(shading)
    attempt(lambda: modo.Scene().duplicateItem(modo.Scene().item('folded 0.3'), instance=True))


def walls():
    def outlines(count, turned, far=0.0):
        """Rectilinear outlines on a coarse grid: rows of columns of different heights, points left on their straight runs."""
        points, faces = [], []
        for k in range(count):
            n = rnd.randint(2, 6)
            heights = [rnd.randint(1, 4) for _ in range(n)]
            outline = [(0, 0)] + [(c, 0) for c in range(1, n + 1) if rnd.random() < 0.5 or c == n]
            for c in range(n - 1, -1, -1):
                stops = [heights[c]] if c != n - 1 or rnd.random() < 0.5 else sorted({rnd.randint(1, heights[c]), heights[c]})
                outline += [(c + 1, h) for h in stops] + [(c, heights[c])]
            clean = [q for i, q in enumerate(outline) if i == 0 or outline[i - 1] != q]
            clean = clean[:-1] if clean[0] == clean[-1] else clean
            at = rnd.randrange(len(clean))
            clean = clean[at:] + clean[:at]
            if rnd.random() < 0.5:
                clean.reverse()
            first = len(points)
            for u, v in clean:
                place = u * 0.05 + (k % 20) * 0.4 + far, v * 0.05, 0.0
                points.append(turned_by(k, *place, 0.37, 1.7) if turned else (place[0], place[1] + (k // 20) * 0.3, 0.0))
            faces.append(tuple(range(first, first + len(clean))))
        return points, faces

    def ties(turned):
        """Corners at random places of a coarse grid: many on one line, or in one place."""
        points, faces = [], []
        for k in range(800):
            n, first = rnd.choice((4, 4, 4, 5, 6, 7)), len(points)
            for _ in range(n):
                place = rnd.randint(0, 3) * 0.05 + (k % 20) * 0.3, 0.0, rnd.randint(0, 3) * 0.05 + (k // 20) * 0.3
                points.append(turned_by(k, *place, 0.61, 1.3) if turned else place)
            faces.append(tuple(range(first, first + n)))
        return points, faces
    attempt(mesh, 'walls', *outlines(600, 0))
    attempt(mesh, 'walls turned', *outlines(600, 1), at=(0, 0, 5))
    attempt(mesh, 'walls far away', *outlines(600, 1, far=137.0), at=(0, 0, 10))
    attempt(mesh, 'ties', *ties(0), at=(0, 0, 15))
    attempt(mesh, 'ties turned', *ties(1), at=(0, 0, 20))


def masks():
    points, faces = grid(12, 12, lambda i, j: 0.02 * ((i * 7 + j * 3) % 5))
    tags = ('inner', 'own', 'by parent', 'in red', 'red', 'in group item', 'switched off inner', 'Default')
    sets = ('a', 'b', 'a;b', 'b;a', 'c', 'c;a', '', 'own set')
    cells = range(len(faces))
    one, _, _ = [mesh(name, points, faces, at=(2 * k, 0, 0), materials=[tags[i % 8] for i in cells], parts=[('p', 'q', '')[i % 3] for i in cells],
                      picks=[sets[(i // 3) % 8] for i in cells]) for k, name in enumerate(('one', 'two', 'three'))]
    scene = modo.Scene()
    holder = scene.addItem('groupLocator', name='holder')
    one.setParent(holder)
    outer, _ = mask('for one', items=[one])
    mask('inner mask', 'inner', under=outer)
    mask('own mask', 'own', items=[one])
    held, _ = mask('for the holder', items=[holder])
    mask('by parent mask', 'by parent', under=held)
    red, _ = mask('red mask', 'red')
    mask('in red mask', 'in red', under=red)
    members = scene.addGroup('members')
    members.addItems(one)
    grouped, _ = mask('for the group', items=[members])
    mask('in group item mask', 'in group item', under=grouped)
    away, _ = mask('for one, off', items=[one], on=0)
    mask('switched off inner mask', 'switched off inner', under=away)
    mask('part p for one', 'p', 'Part', items=[one])
    mask('part q', 'q', 'Part')
    mask('set a', 'a', 'Selection Set')
    mask('set b', 'b', 'Selection Set')
    mask('own set for one', 'own set', 'Selection Set', items=[one])


def pivots():
    scene = modo.Scene()

    def wedge(name, at=(0, 0, 0), pivot=(.3, .4, .5), turn=None, scale=None, parent=None):
        """An uneven block with a slope, away from its item's own middle."""
        item = mesh(name, [(.1, .2, .3), (.5, .2, .3), (.5, .2, .8), (.1, .2, .8), (.1, .5, .3), (.5, .7, .3), (.5, .7, .8), (.1, .5, .8)],
                    ((0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)), at=at)
        return placed(item, pivot, turn, scale, parent)

    def placed(item, pivot=None, turn=None, scale=None, parent=None):
        if pivot:
            lx.eval('!select.item {%s} set' % item.id)
            lx.eval('!transform.add type:piv')
            item.pivot.set(pivot)
        if turn:
            item.rotation.set(turn, degrees=True)
        if scale:
            item.scale.set(scale)
        if parent:
            item.setParent(parent)
        return item

    def turned_pivot(item):
        held = {t.id for t in item.transforms}
        lx.eval('!select.item {%s} set' % item.id)
        lx.eval('!transform.add type:pivR')
        made = [t for t in item.transforms if t.id not in held and 'Inverse' not in t.name][0]
        for axis, v in zip('XYZ', (10, 20, 30)):
            made.channel('rot.' + axis).set(math.radians(v))

    def holder(name, x):
        item = scene.addItem('locator', name=name)
        item.position.set((x, 0, 0))
        return placed(item, (.2, .1, .3), (0, 45, 0))
    attempt(wedge, 'moved', (1, 0, 0))
    attempt(wedge, 'turned', (2, 0, 0), turn=(20, 30, 40))
    attempt(wedge, 'scaled', (3, 0, 0), turn=(20, 30, 40), scale=(1.5, .5, 2))
    attempt(wedge, 'mirrored', (4, 0, 0), scale=(-1, 1, 1))
    attempt(lambda: turned_pivot(wedge('turned pivot', (5, 0, 0), turn=(20, 30, 40))))
    attempt(lambda: turned_pivot(wedge('only a turned pivot', (6, 0, 0), pivot=None)))
    attempt(lambda: wedge('parent has one', pivot=None, parent=holder('holder', 7)))
    attempt(lambda: wedge('both have one', turn=(20, 30, 40), parent=holder('holder 2', 8)))

    def keyed():
        item = wedge('keyed', (11, 0, 0))
        for t, v in ((0.0, .3), (1.0, .9)):
            item.pivot.set((v, .4, .5), time=t, key=True)
    attempt(keyed)

    def copied():
        item = wedge('copied', (12, 0, 0), turn=(0, 30, 0))
        lx.eval('!select.item {%s} set' % item.id)
        lx.eval('!item.duplicate true locator false true')
        lx.eval('!transform.channel pos.Y 1.0')
    attempt(copied)

    def subdivided():
        lx.eval('!select.item {%s} set' % wedge('subdivided', (15, 0, 0)).id)
        lx.eval('!poly.convert face subpatch true')
    attempt(subdivided)


def displaced():
    scene = modo.Scene()
    sheet = grid(12, 12, lambda i, j: 0.02 * ((i * 7 + j * 3) % 5))
    for k, (name, kind, some) in enumerate((('displaced', FACE, 144), ('partly', FACE, 40), ('patches', PSUB, 144), ('plain', FACE, 0))):
        attempt(mesh, name, *sheet, at=(1.5 * k, 0, 0), kinds=[kind] * 144, materials=['bumpy' if i < some else 'smooth' for i in range(144)])
    bumpy, _ = mask('bumpy mask', 'bumpy')
    mask('smooth mask', 'smooth')
    layer = scene.addItem('noise', name='bumps')
    layer.setParent(bumpy, 1)
    layer.channel('effect').set('displace')
    render = scene.items('polyRender')[0]
    render.channel('dispEnable').set(1)
    render.channel('dispRate').set(4.0)


def adaptive():
    scene = modo.Scene()
    sheet = grid(12, 12, lambda i, j: 0.02 * ((i * 7 + j * 3) % 5))
    for k, (name, kind) in enumerate((('patches', PSUB), ('subdivided', SUBD), ('plain', FACE))):
        attempt(mesh, name, *sheet, at=(1.5 * k, 0, 0), kinds=[kind] * 144)
    scene.renderCamera.position.set((1.5, 1.0, 2.0))
    render = scene.renderItem
    render.channel('subdAdapt').set(1)
    render.channel('subdRate').set(1.0)


def levels():
    points, faces = grid(6, 6, lambda i, j: 0.02 * ((i * 7 + j * 3) % 5))

    def made(name, kind, x, **settings):
        item = mesh(name, points, faces, at=(x, 0, 0), kinds=[kind] * 36)
        with item.geometry as geo:
            uvs = geo.vmaps.addUVMap('Texture')
            for polygon in geo.polygons:
                for vertex in polygon.vertices:
                    polygon.setUV((vertex.position[0] ** 2, vertex.position[2] ** 2), vertex, uvs)
        lx.eval('!select.item {%s} set' % item.id)
        for setting, value in settings.items():
            lx.eval('!mesh.%s %s' % (setting, value))
    attempt(made, 'SUBD at 3', SUBD, 0, patchSubdiv=3)
    attempt(made, 'PSUB in multiresolution', PSUB, 1, multiReso=1, currSubdiv=1, renderSubdiv=3)
    attempt(made, 'PSUB shown finer', PSUB, 2, psubSubdiv=4, psubRenderSubdiv=1)
    attempt(made, 'PSUB shown coarser', PSUB, 3, psubSubdiv=1, psubRenderSubdiv=3)
    attempt(made, 'SUBD, UVs linear', SUBD, 4, linearUV=1)
    attempt(made, 'PSUB, UVs linear', PSUB, 5, linearUV=1)


KINDS = {work.__name__: work for work in (polygons, walls, masks, pivots, displaced, adaptive, levels)}
for kind in (os.environ.get('PROBE_KINDS') or '|'.join(KINDS)).split('|'):
    said[:] = []
    lx.eval('!scene.new')
    attempt(KINDS[kind])
    lx.eval('!scene.saveAs {%s} $LXOB false' % (out / ('made-%s.lxo' % kind)))
    said.append('meshes %s' % [(i.name, i.geometry.internalMesh.PolygonCount()) for i in modo.Scene().items('mesh', superType=False)])
    (out / ('made-%s.txt' % kind)).write_text('\n'.join(said), encoding='utf-8')
    lx.eval('!scene.close')

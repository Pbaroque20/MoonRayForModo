# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: a mesh edited, or an item moved, where more than that mesh changes: a replicator's copies on the mesh's points, a
texture projected from where a mesh stands, a mesh moved before another is edited. After each step, read as the preview follows it
(incremental.classify, host.snapshot with the edited meshes, refresh_transforms) or whole, as at a start (evaluated's kept
reading), every mesh's points in the world and its UVs against a whole reading by Modo's render cache alone. PROBE_PICTURE: any
picture, for the projection. Writes test-results/straight-meshes/edit-places.txt: a line a step, with what changed by it."""
import math
import os
import pathlib
import time
import traceback

import lx
import modo
from moonray_modo import evaluated, geometry_cache, host, incremental

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\straight-meshes'))
out.mkdir(parents=True, exist_ok=True)
lines = []


def grid(n, size, height=lambda x, z: 0.0):
    points = [(i * size, height(i, j), j * size) for j in range(n + 1) for i in range(n + 1)]
    return points, [(j * (n + 1) + i, (j + 1) * (n + 1) + i, (j + 1) * (n + 1) + i + 1, j * (n + 1) + i + 1) for j in range(n) for i in range(n)]


def mesh(name, points, faces, at=(0, 0, 0), material='Default'):
    item = modo.Scene().addMesh(name)
    item.position.set(at)
    with item.geometry as geo:
        held = [geo.vertices.new(p) for p in points]
        for face in faces:
            geo.polygons.new(vertices=[held[k] for k in face], reversed=False).materialTag = material
    return item


BLOCK = ([(-.1, 0, -.1), (.1, 0, -.1), (.1, 0, .1), (-.1, 0, .1), (-.1, .2, -.1), (.1, .3, -.1), (.1, .3, .1), (-.1, .2, .1)],
         [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)])


def flat(rows):
    return rows.data if hasattr(rows, 'data') else [c for row in rows or () for c in row]


def world(snapshot):
    """{item: its meshes' points in the world and their UVs, each place once: a point can stand in a surface several times}"""
    found = {}
    for held in snapshot['meshes']:
        points = flat(held['vertices'])
        maps = [held.get('uvs')] + [rows for _, rows in sorted((held.get('uv_sets') or {}).items())]
        uvs = [sorted({round(v, 3) + 0.0 for v in flat(rows)}) for rows in maps]
        for m in held.get('instances') or [held.get('matrix')]:
            if m:
                placed = [round(points[i] * m[c] + points[i + 1] * m[4 + c] + points[i + 2] * m[8 + c] + m[12 + c], 3) + 0.0 for i in range(0, len(points), 3) for c in range(3)]
                found.setdefault(held['identity'].split('|')[0], []).append([sorted(set(zip(*[iter(placed)] * 3))), uvs])
    return {name: sorted(held) for name, held in found.items()}


def whole():
    """Read anew by the render cache alone."""
    kept = evaluated._capture_kept
    evaluated._capture_kept = lambda moment, path, displaced: evaluated.capture(moment, path, displaced, kept=False)
    try:
        return host.snapshot(evaluated_geometry=True)
    finally:
        evaluated._capture_kept = kept


def follow(label, held, change, items, live=True):
    """The scene changed, followed as the preview does (live) or read whole as it is at a start: from what was kept."""
    scene = modo.Scene()
    before = world(held)
    change()
    began = time.perf_counter()
    reuse = incremental.classify(scene, {item.id for item in items}, held) if live else False
    loose, partly = held.get('_loose_items') or (), isinstance(reuse, dict)
    geometry_cache.LAST.clear()
    now = host.snapshot(evaluated_geometry=True, reuse_geometry=held if reuse else None, refresh_materials=reuse == 'materials' or partly,
                        dirty_meshes=reuse.get('dirty_meshes') if partly else None, shading_kept=partly and bool(reuse.get('shading_kept')))
    if reuse == 'transforms' or partly and reuse.get('placements'):
        incremental.refresh_transforms(scene, now, {item.id for item in items} if reuse == 'transforms' else None, loose=loose)
    took = time.perf_counter() - began
    road = 'whole%s' % (', no render cache' if geometry_cache.LAST.get('render_cache') is False else '') if not reuse else reuse if not partly else 'its mesh alone' if geometry_cache.LAST.get('read_directly') and 'not_as_read' not in geometry_cache.LAST else 'with the render cache'
    now['_item_transforms'], now['_loose_items'] = incremental.standing(scene, now)
    mine, theirs = world(now), world(whole())
    names = {item.id: item.name for item in scene.iterItems()}
    wrong = sorted(names.get(name, name) for name in set(mine) | set(theirs) if mine.get(name) != theirs.get(name))
    if wrong and os.environ.get('PROBE_SAY'):
        for name in set(mine) | set(theirs):
            if mine.get(name) != theirs.get(name):
                lines.append('    %s: %s\n    against %s' % (names.get(name, name), str(mine.get(name))[:600], str(theirs.get(name))[:600]))
    changed = sorted(names.get(name, name) for name in set(before) | set(theirs) if before.get(name) != theirs.get(name))
    lines.append('%-46s %-24s %6.3f s  %-24s changed: %s' % (label, road, took, 'OTHER: %s' % ', '.join(wrong) if wrong else 'same (%d meshes)' % len(mine), ', '.join(changed)))
    return now


def transform(item, word):
    return [t for t in item.transforms if t.name.startswith(word)][0]


def points(item, by=.2):
    def change():
        with item.geometry as geo:
            for k, vertex in enumerate(geo.vertices):
                x, y, z = vertex.position
                vertex.position = (x, y + by * (1 + k % 3), z)
    return change


def fresh():
    lx.eval('!scene.new')
    return modo.Scene()


def read():
    held = host.snapshot(evaluated_geometry=True)
    held['_item_transforms'], held['_loose_items'] = incremental.standing(modo.Scene(), held)
    return held


def copies():
    scene = fresh()
    cloud, block = mesh('cloud', *grid(3, .5)), mesh('block', *BLOCK, at=(0, 0, 3))
    other = mesh('other', *BLOCK, at=(3, 0, 3))
    made = scene.addItem('replicator', name='copies')
    lx.eval('!select.item {%s} set' % made.id)
    lx.eval('!replicator.source {%s}' % block.id)
    cloud.itemGraph('particle') >> made.itemGraph('particle')
    held = read()
    held = follow('copies: the mesh they stand on edited', held, points(cloud), [cloud])
    held = follow('copies: the mesh copied edited', held, points(block, .1), [block])
    held = follow('copies: another mesh edited', held, points(other), [other])
    held = follow('copies: the mesh they stand on moved', held, lambda: cloud.position.set((0, 1, 0)), [transform(cloud, 'Position')])
    follow('copies: another mesh moved', held, lambda: other.position.set((3, 1, 3)), [transform(other, 'Position')])


def kept_copies():
    """The same in a saved scene, read whole each time, from what was kept of the reading before."""
    scene = fresh()
    cloud, block, empty = mesh('cloud', *grid(3, .5)), mesh('block', *BLOCK, at=(0, 0, 3)), mesh('points to come', [], [], at=(0, 2, 0))
    for points_of in (cloud, empty):
        made = scene.addItem('replicator', name='copies on ' + points_of.name)
        lx.eval('!select.item {%s} set' % made.id)
        lx.eval('!replicator.source {%s}' % block.id)
        points_of.itemGraph('particle') >> made.itemGraph('particle')
    lx.eval('!scene.saveAs {%s} $LXOB false' % (out / 'edit-places.lxo'))
    held = follow('kept copies: read twice', read(), lambda: None, [], live=False)
    held = follow('kept copies: the mesh they stand on edited', held, points(cloud), [cloud], live=False)
    held = follow('kept copies: the mesh copied edited', held, points(block, .1), [block], live=False)

    def grown():
        with empty.geometry as geo:
            for k in range(3):
                geo.vertices.new((k * .5, 0, 0))
            geo.polygons.new(vertices=[geo.vertices[k] for k in range(3)], reversed=False)
    follow('kept copies: points for one that had none', held, grown, [empty], live=False)
    lx.eval('!scene.save')


def projected():
    scene = fresh()
    wall, other = mesh('wall', *grid(3, .5), material='paint'), mesh('other', *BLOCK, at=(3, 0, 3))
    mask = scene.addItem('mask', name='paint mask')
    mask.setParent(scene.renderItem, 1)
    mask.channel('ptyp').set('Material')
    mask.channel('ptag').set('paint')
    material = scene.addItem('advancedMaterial', name='paint material')
    material.setParent(mask, 0)
    lx.eval('!clip.addStill {%s}' % os.environ['PROBE_PICTURE'].replace('\\', '/'))
    clip = [c for c in scene.items('videoStill', superType=False)][-1]
    lx.eval('!select.subItem {%s} set textureLayer' % mask.id)
    lx.eval('!texture.new clip:{%s}' % clip.id)
    layer = scene.items('imageMap')[0]
    layer.setParent(mask, 1)
    locator = layer.itemGraph('shadeLoc').forward()[0]
    locator.channel('projType').set('planar')
    locator.channel('projAxis').set(1)
    held = read()
    lines.append('projected: %d values of UVs' % sum(len(rows) for copy in world(held)[wall.id] for rows in copy[1]))
    held = follow('projected: its mesh moved', held, lambda: wall.position.set((.4, 0, .2)), [transform(wall, 'Position')])
    held = follow('projected: its mesh edited', held, points(wall), [wall])
    follow('projected: another mesh moved', held, lambda: other.position.set((3, 1, 3)), [transform(other, 'Position')])


for work in (copies, kept_copies, projected):
    try:
        work()
    except Exception:
        lines.append('%s FAILED\n%s' % (work.__name__, traceback.format_exc()))
    (out / 'edit-places.txt').write_text('\n'.join(lines), encoding='utf-8')

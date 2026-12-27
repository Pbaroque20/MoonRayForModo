# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: meshes read straight from themselves (scene_meshes) against the same scenes read by Modo's render cache alone: the
same surfaces listed in the same places, and each one's triangles with their corners' normals and UVs. Run it twice, in two
Modos: with PROBE_PLAIN=1 the render cache's readings are made and kept, without it the kit's are made and compared with them.
(In one Modo the second reading would have the normals the first one had it work out, and wrong ones would not show.)

PROBE_SCENES (|): scene files; with PROBE_POSE (<a joint>|<degrees>) read once more with that joint turned, the meshes it bends
(shapes) read again alone. Without it, those of probe_cl_made_meshes.py, and the edits: meshes changed after a first reading
and read again alone, as a live edit reads them, against the render cache in a Modo that had the change alone. What Modo
displaces is read displaced, as MoonRay and XPU2 read it, where the file is made-displaced.lxo, or PROBE_DISPLACED=1 is set. A
surface of more than PROBE_MOST triangles (300,000) is compared by their number and by the corners of some of them. Triangles
Modo lists with one point at all three corners (what is left of a polygon with
corners in one place) are not counted: the kit leaves them out. Writes test-results/straight-meshes/straight.json, and a line for each scene and edit to straight.txt:
'same', or what differs."""
import collections
import json
import os
import pathlib
import pickle
import time
import traceback

import lx
import modo

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\straight-meshes'))
plain = os.environ.get('PROBE_PLAIN') == '1'
most = int(os.environ.get('PROBE_MOST', 300000))
report, lines = {}, []


def moment():
    return float(lx.service.Selection().GetTime())


def mesh(name):
    return [m for m in modo.Scene().items('mesh', superType=False) if m.name == name][0]


# ---- The edits ----

def point(name):
    with mesh(name).geometry as geo:
        geo.vertices[2].position = tuple(v + .07 for v in geo.vertices[2].position)


def tagged(tag, some):
    def change(name):
        with mesh(name).geometry as geo:
            for k, polygon in enumerate(geo.polygons):
                if k < some:
                    polygon.materialTag = tag
    return change


def fewer(name):
    with mesh(name).geometry as geo:
        geo.polygons.remove(geo.polygons[1])


def on_all(command):
    def change(name):
        mesh(name).select(replace=True)
        lx.eval('select.typeFrom polygon')
        lx.eval('select.all')
        lx.eval(command)
        lx.eval('select.typeFrom item')
    return change


def mapped(name):
    with mesh(name).geometry as geo:
        added = geo.vmaps.addMap(lx.symbol.i_VMAP_TEXTUREUV, 'another')
        for polygon in geo.polygons:
            for vertex in polygon.vertices:
                polygon.setUV((vertex.position[0], vertex.position[1]), vertex, added)


def pivoted(name):
    x, y, z = mesh(name).pivot.get()
    mesh(name).pivot.set((x + .2, y, z))


EDITS = {
    'made-adaptive': [('a point moved, cut by the view', 'patches', point), ('a point moved', 'plain', point)],
    'made-pivots': [('a point moved', 'turned', point), ('a point moved, subdivided', 'subdivided', point), ('a tag no mask names', 'moved', tagged('nobody', 2)),
                    ('a polygon taken out', 'scaled', fewer), ('made subdivided', 'mirrored', on_all('poly.convert face subpatch true')),
                    ('a UV map more', 'keyed', mapped), ('flipped', 'moved', on_all('poly.flip')), ('its pivot moved', 'turned', pivoted)],
    'made-displaced': [('a point moved', 'plain', point), ('displaced, a point moved', 'displaced', point), ('a displaced material on some', 'plain', tagged('bumpy', 40)),
                       ('the displaced material off', 'partly', tagged('smooth', 1000)), ('a tag no mask names', 'plain', tagged('nobody', 30)),
                       ('made subdivided', 'plain', on_all('poly.convert face subpatch true')), ('a polygon taken out', 'plain', fewer)]}


def posed(name):
    """PROBE_POSE's joint turned, about its own Z."""
    joint = modo.Scene().item(name)
    x, y, z = joint.rotation.get(degrees=True)
    joint.rotation.set((x, y, z + float(os.environ['PROBE_POSE'].split('|')[1])), degrees=True)


def bends(name):
    """The meshes read again where that joint is turned."""
    from moonray_modo import shapes
    return shapes.reshaped(modo.Scene(), shapes.note(modo.Scene()), [modo.Scene().item(name).rotation.id])


# ---- The comparison ----

def counted(data):
    seen, found = collections.Counter(), {}
    for p in data['prototypes'].values():
        key = (p['item'], p['material'], p['part'], p.get('pick', ''))
        found[key + (seen[key],)] = p
        seen[key] += 1
    return found


def triangles(segment):
    """{the places of a triangle's corners, from the least on: [the normals and UVs at them]}; those with two corners at one
    place left out. Places to a millionth: a surface with a pivot goes about it and back in the render cache."""
    points, corners, normals = segment['vertices'].data, segment['faces'].data, segment['normals'].data
    grid = [tuple(round(v * 1048576) for v in points[i:i + 3]) for i in range(0, len(points), 3)]
    maps, found = [uv.data for uv in segment['uv_sets']], collections.defaultdict(list)
    for t in range(0, len(corners), 3):
        places = [grid[corners[t + c]] for c in range(3)]
        if len(set(places)) == 3:
            turn = places.index(min(places))
            order = [(turn + c) % 3 for c in range(3)]
            found[tuple(places[c] for c in order)].append([v for c in order for v in list(normals[3 * (t + c):3 * (t + c) + 3]) +
                                                           [n for uv in maps for n in uv[2 * (t + c):2 * (t + c) + 2]]])
    return found


def drawn(segment):
    """How many of its triangles have three corners in three places."""
    corners, points, known, count = segment['faces'].data, segment['vertices'].data, {}, 0
    where = [known.setdefault((points[i], points[i + 1], points[i + 2]), i) for i in range(0, len(points), 3)]
    for t in range(0, len(corners), 3):
        a, b, c = where[corners[t]], where[corners[t + 1]], where[corners[t + 2]]
        count += a != b and b != c and c != a
    return count


def sampled(one, two, looked=20000):
    """What differs between two heavy surfaces by the corners of so many triangles of the first, '' for nothing: each against
    those the second has at that place, to a thousandth of a unit, by its normal and UVs. One with nothing like it there is
    looked for in the places around it too: the two may round apart."""
    mine, corners_mine, theirs, corners_theirs = one['vertices'].data, one['faces'].data, two['vertices'].data, two['faces'].data
    grid = lambda points, n: tuple(round(v * 1000) for v in points[3 * n:3 * n + 3])
    held = lambda segment, corner: list(segment['normals'].data[3 * corner:3 * corner + 3]) + [v for uv in segment['uv_sets'] for v in uv.data[2 * corner:2 * corner + 2]]

    def without(corners, reach):
        steps = range(-reach, reach + 1)
        around = {corner: [(x + i, y + j, z + k) for i in steps for j in steps for k in steps]
                  for corner in corners for x, y, z in (grid(mine, corners_mine[corner]),)}
        there = {place: [] for places in around.values() for place in places}
        where = {n: place for n, place in ((n, grid(theirs, n)) for n in range(len(theirs) // 3)) if place in there}
        for corner, n in enumerate(corners_theirs):
            if n in where:
                there[where[n]].append(corner)
        like = lambda corner, values: any(max(abs(x - y) for x, y in zip(values, held(two, k))) < 2e-3 for place in around[corner] for k in there[place])
        return [corner for corner in corners if not like(corner, held(one, corner))]
    step = 3 * max(1, len(corners_mine) // (3 * looked))
    corners = [t + c for t in range(0, len(corners_mine) - 2, step) for c in range(3)]
    left = without(corners, 0)
    left = left and without(left, 1)
    return '%d corners of %d looked at elsewhere, or with other normals or UVs' % (len(left), len(corners)) if left else ''


def differs(a, b):
    """What differs between two surfaces, '' where nothing does; '?' where only some of its triangles were looked at."""
    names = lambda p: [f['name'] for f in p['features']]
    if names(a) != names(b):
        return 'features %s, %s' % (names(a), names(b))
    if len(a['segments']) != len(b['segments']):
        return '%d segments, %d' % (len(a['segments']), len(b['segments']))
    doubt = ''
    for one, two in zip(a['segments'], b['segments']):
        if len(one['uv_sets']) != len(two['uv_sets']) or bool(one['radii']) != bool(two['radii']):
            return '%d UV maps, %d' % (len(one['uv_sets']), len(two['uv_sets']))
        if one['radii']:
            if len(one['faces']) != len(two['faces']):
                return '%d strands, %d' % (len(one['faces']), len(two['faces']))
            continue
        if max(len(one['faces']), len(two['faces'])) > most:
            said = '%d triangles, %d' % (drawn(one), drawn(two)) if drawn(one) != drawn(two) else sampled(one, two)
            if said:
                return said
            doubt = '?'
            continue
        mine, theirs = triangles(one), triangles(two)
        elsewhere = sum(abs(len(mine.get(k, ())) - len(theirs.get(k, ()))) for k in set(mine) | set(theirs))
        if elsewhere:
            return '%d triangles of %d elsewhere' % (elsewhere, len(one['faces']))
        # Several polygons on top of one another: each with the nearest one still free.
        other, worst = 0, 0.0
        for places, held in mine.items():
            free = list(theirs[places])
            for values in held:
                far = [max(abs(x - y) for x, y in zip(values, again)) for again in free]
                least = min(far)
                free.pop(far.index(least))
                other += least > 2e-3
                worst = max(worst, least)
        if other:
            return '%d triangles of %d with other normals or UVs, by up to %.3g' % (other, len(one['faces']), worst)
    return doubt


def judged(then, whole):
    """(a word, {surface: what differs})"""
    told = lambda data: sorted(([s['source_item'], s['instance_index'], s['material'], s['part'], [round(v, 5) for v in s['matrix']], s['visibility'], s['layers']]
                                for s in data['surfaces']), key=str)
    mine, theirs, found = counted(then), counted(whole), {}
    if told(then) != told(whole):
        found['listed'] = 'otherwise: %s against %s' % ([v for v in told(then) if v not in told(whole)][:2], [v for v in told(whole) if v not in told(then)][:2])
    for key in sorted(set(mine) | set(theirs)):
        why = differs(mine[key], theirs[key]) if key in mine and key in theirs else 'only in %s' % ('the kit\'s' if key in mine else 'Modo\'s')
        if why:
            found[str(key)] = why
    wrong = {key: why for key, why in found.items() if why != '?'}
    return ('OTHER: %s' % list(wrong.items())[:3] if wrong else 'same%s' % (', %d of them by some of their triangles' % len(found) if found else '')), found


def looked_at(label, path, change=None, name=None):
    """A scene, or an edit of one mesh in it: read by the render cache alone and kept, or read as the kit does and compared."""
    from moonray_modo import evaluated, geometry_cache
    displaced = pathlib.Path(path).stem == 'made-displaced' or os.environ.get('PROBE_DISPLACED') == '1'
    said = report[label] = {}
    kept = out / ('plain %s.pickle' % ''.join(c if c.isalnum() else ' ' for c in label))
    try:
        lx.eval('!scene.open {%s} normal' % path)
        if plain:
            if change:
                change(name)
            with open(kept, 'wb') as stream:
                pickle.dump(evaluated.capture(moment(), displaced=displaced, kept=False), stream, protocol=pickle.HIGHEST_PROTOCOL)
            lines.append('%-60s kept' % label)
            return
        geometry_cache.LAST.clear()
        began = time.perf_counter()
        then = evaluated.capture(moment(), displaced=displaced, kept=False, read=geometry_cache.straight(None, moment(), displaced))
        if change:
            change(name)
            geometry_cache.LAST.clear()
            began = time.perf_counter()
            only = bends(name) if change is posed else {mesh(name).id}
            then = evaluated.capture(moment(), displaced=displaced, only=only, before=then, stands=True)
            said['road'] = ('its mesh alone' if len(only) == 1 else '%d meshes alone' % len(only)) if geometry_cache.LAST.get('read_directly') and 'not_as_read' not in geometry_cache.LAST else 'with the render cache'
        else:
            said['road'] = '%d of %d meshes straight' % (len(then[geometry_cache.DIRECT]), len({p['item'] for p in then['prototypes'].values()}))
        said['seconds'] = round(time.perf_counter() - began, 3)
        said['refused'], said['sent back'] = geometry_cache.LAST.get('straight_refused'), geometry_cache.LAST.get('not_as_read')
        with open(kept, 'rb') as stream:
            whole = pickle.load(stream)
        said['judged'], said['differ'] = judged(then, whole)
        lines.append('%-60s %-30s %7.2f s  %s' % (label, said['road'], said['seconds'], said['judged']))
    except Exception:
        said['error'] = traceback.format_exc()
        lines.append('%-60s FAILED %s' % (label, said['error'].splitlines()[-1]))
    finally:
        try:
            lx.eval('!scene.close')
        except RuntimeError:
            pass


given = [path for path in os.environ.get('PROBE_SCENES', '').split('|') if path]
for path in given or [str(path) for path in sorted(out.glob('made-*.lxo'))]:
    stem = pathlib.Path(path).stem
    looked_at(stem, path)
    pose = os.environ.get('PROBE_POSE', '').split('|')[0]
    for label, name, change in ([('turned', pose, posed)] if pose else []) if given else EDITS.get(stem, ()):
        looked_at('%s, %s: %s' % (stem, name, label), path, change, name)
    (out / 'straight.txt').write_text('\n'.join(lines), encoding='utf-8')
(out / 'straight.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')

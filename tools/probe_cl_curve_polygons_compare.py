# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: Render Curve as Polygons as the kit reads it against Modo's own (extra_geometry.tube_meshes, read as
written, against Modo's render cache, read evaluated): a zigzag line (Sides 6, a Twist Gradient, a Radius Gradient) and a
spline (CURV, Sides 4, its Curve Refinement Angle 5 and 15 degrees). For each: the kit's tube meshes and Modo's mesh of
the same item, their points' count and the farthest any of the kit's is from Modo's nearest; and, read evaluated, any
curve entries left of the item (none: Modo's mesh stands for them). MOONRAY_PROBE_OUT/report.json."""
import json
import math
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\curve-polygons-compare')
out.mkdir(parents=True, exist_ok=True)
report = {'cases': {}}


def save():
    (out / 'report.json').write_text(json.dumps(report, indent=1, default=str))


def polygon(scene, name, kind, points):
    item = scene.addMesh(name)
    with item.geometry as geo:
        accessor = geo.internalMesh.PolygonAccessor()
        ids = tuple(geo.vertices.new(p).id for p in points)
        storage = lx.object.storage('p', len(ids))
        storage.set(ids)
        accessor.New(kind, storage, len(ids), 0)
    item.channel('curves').set(1)
    item.channel('polygons').set(1)
    return item


def keyed(item, name, pairs):
    keys = item.channel(name).envelope.keyframes
    for value, at in pairs:
        keys.add(value, at)


def world(points, matrix):
    return [[sum(p[j] * matrix[j * 4 + i] for j in range(3)) + matrix[12 + i] for i in range(3)] for p in points]


def compare(name, item):
    from moonray_modo import host
    direct = host.snapshot(evaluated_geometry=False)
    evaluated = host.snapshot(evaluated_geometry=True)
    kit = [m for m in direct.get('meshes', []) if '|tube|' in str(m.get('identity', '')) and m.get('source_item') == item.id]
    theirs = [m for m in evaluated.get('meshes', []) if m.get('name') == item.id and '|tube|' not in str(m.get('identity', ''))]
    left = [e.get('identity') for e in evaluated.get('extra_geometry', []) if e.get('kind') == 'curves' and e.get('source_item') == item.id]
    held = {'kit_meshes': len(kit), 'modo_meshes': len(theirs), 'curves_left_evaluated': left,
            'kit_points': sum(len(m['vertices']) for m in kit), 'modo_points': sum(len(m['vertices']) for m in theirs),
            'kit_faces': sum(len(m['faces']) for m in kit), 'modo_faces': sum(len(m['faces']) for m in theirs)}
    if kit and theirs:
        mine = [p for m in kit for p in world(m['vertices'], m['matrix'])]
        other = [p for m in theirs for p in world(m['vertices'], m['matrix'])]
        held['farthest'] = max(min(math.dist(p, q) for q in other) for p in mine)
        held['farthest_back'] = max(min(math.dist(q, p) for p in mine) for q in other)
        held['kit_uvs'] = len(kit[0].get('uvs') or []); held['kit_normals'] = len(kit[0].get('normals') or [])
        if len(mine) == len(other):
            held['by_index'] = [round(math.dist(a, b), 4) for a, b in zip(mine, other)]
            held['modo_vertices'] = [[round(c, 6) for c in p] for p in other]
            held['kit_vertices'] = [[round(c, 6) for c in p] for p in mine]
        sides = item.channel('sides').get() + 1
        def centres(points):
            rings = (len(points) - 2) // sides
            found, at = [], 0
            for k in range(rings):
                ring = points[at:at + sides]
                found.append([round(sum(c[i] for c in ring) / sides, 3) for i in range(3)])
                at += sides + (1 if k == 0 else 0)
            return found
        held['kit_centres'] = centres(mine)[:200]
        held['modo_centres'] = centres(other)[:200]
    report['cases'][name] = held
    save()


try:
    lx.eval('scene.new')
    scene = modo.Scene()
    zigzag = [(0, 0, 0), (0.5, 0.4, 0.1), (1.0, 0.0, 0.3), (1.5, 0.5, 0.2), (2.0, 0.1, 0.6)]
    for name, twist, taper in (('zigzag_plain', False, False), ('zigzag_twist', True, False), ('zigzag_taper', False, True),
                               ('zigzag_6_twist_taper', True, True)):
        zig = polygon(scene, 'Zig', lx.symbol.iPTYP_LINE, zigzag)
        zig.channel('sides').set(6)
        zig.channel('radius').set(0.06)
        if twist:
            keyed(zig, 'rotGrad', [(0.0, 0.0), (1.5, 1.0)])
        if taper:
            keyed(zig, 'radGrad', [(1.0, 0.0), (0.3, 1.0)])
        compare(name, zig)
        scene.removeItems(zig)
    spline = polygon(scene, 'Spline', lx.symbol.iPTYP_CURVE, [(0, 0, 0), (0.5, 1.0, 0), (1.0, -0.5, 0.3), (1.5, 0.8, 0), (2.0, 0, 0)])
    spline.channel('sides').set(4)
    spline.channel('radius').set(0.05)
    compare('spline_4_angle_5', spline)
    lx.eval('select.item {%s} set' % spline.id)
    lx.eval('mesh.curveAngle 15.0 mode:freeze')
    lx.eval('select.drop item')
    compare('spline_4_angle_15', spline)
except Exception:
    report['error'] = traceback.format_exc()
save()

# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: how Modo's Curve Refinement Angle cuts a spline (CURV) into the pieces its polygon tube is made along
(Render Curve as Polygons, its render cache): for a five-point zigzag spline and a three-point arch, at angles from 2 to
90 degrees, the number of rings and the pieces in each span (the rings nearest each control point). For the kit to cut
splines the same (extra_geometry). MOONRAY_PROBE_OUT/report.json."""
import json
import math
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\curve-refinement')
out.mkdir(parents=True, exist_ok=True)
report = {'curves': {}}


def save():
    (out / 'report.json').write_text(json.dumps(report, indent=1, default=str))


def spline(scene, name, points):
    item = scene.addMesh(name)
    with item.geometry as geo:
        accessor = geo.internalMesh.PolygonAccessor()
        ids = tuple(geo.vertices.new(p).id for p in points)
        storage = lx.object.storage('p', len(ids))
        storage.set(ids)
        accessor.New(lx.symbol.iPTYP_CURVE, storage, len(ids), 0)
    item.channel('curves').set(1)
    item.channel('polygons').set(1)
    item.channel('sides').set(4)
    item.channel('radius').set(0.01)
    return item


def rings(item):
    from moonray_modo import host
    snapshot = host.snapshot(evaluated_geometry=True)
    mesh = next(m for m in snapshot.get('meshes', []) if m.get('name') == item.id)
    vertices = mesh['vertices']
    centres, at, count = [], 0, (len(vertices) - 2) // 5
    for k in range(count):
        ring = vertices[at:at + 5]
        centres.append([sum(c[i] for c in ring[:4]) / 4.0 for i in range(3)])
        at += 5 + (1 if k == 0 else 0)
    return centres


try:
    lx.eval('scene.new')
    scene = modo.Scene()
    shapes = {'zigzag': [(0, 0, 0), (0.5, 1.0, 0), (1.0, -0.5, 0.3), (1.5, 0.8, 0), (2.0, 0, 0)],
              'arch': [(0, 0, 0), (1.0, 1.0, 0), (2.0, 0, 0)],
              'gentle': [(0, 0, 0), (1.0, 0.2, 0), (2.0, 0, 0), (3.0, 0.2, 0)]}
    for name, points in shapes.items():
        item = spline(scene, name, points)
        found = report['curves'][name] = {}
        centres = rings(item)
        marks = [min(range(len(centres)), key=lambda i: math.dist(centres[i], c)) for c in points]
        index = lx.eval('query layerservice layer.index ? {%s}' % item.id)
        found['default'] = {'rings': len(centres), 'per_span': [b - a for a, b in zip(marks, marks[1:])],
                            'read': lx.eval('query layerservice layer.curveAngle ? %s' % index)}
        for degrees in (7, 40, 4.99999985, 5.0, 25, 50, 100):
            lx.eval('select.item {%s} set' % item.id)
            lx.eval('mesh.curveAngle %s mode:freeze' % float(degrees))
            lx.eval('select.drop item')
            centres = rings(item)
            marks = [min(range(len(centres)), key=lambda i: math.dist(centres[i], c)) for c in points]
            index = lx.eval('query layerservice layer.index ? {%s}' % item.id)
            found[str(degrees)] = {'rings': len(centres), 'per_span': [b - a for a, b in zip(marks, marks[1:])],
                                   'read': lx.eval('query layerservice layer.curveAngle ? %s' % index)}
            save()
        scene.removeItems(item)
except Exception:
    report['error'] = traceback.format_exc()
save()

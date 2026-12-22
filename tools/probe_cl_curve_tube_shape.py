# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: Modo's own polygon tube of a curve (Render Curve as Polygons), dumped whole from its render cache
(host.snapshot(evaluated_geometry=True)), for the kit to build the same (extra_geometry): its rings (how many vertices,
the seam), its ends, its normals and UVs, how Twist Gradient turns it and in what unit, how its rings turn at a bend.
Lines along X: straight (3 points, length 2), Sides 3 and 4; the straight one with a Twist Gradient of 0 at its start
and 0.25 at its end; an L (a bend of 90 degrees). Curve Radius 0.1 m. Also mesh.curveAngle queried in its forms.
MOONRAY_PROBE_OUT/report.json."""
import json
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\curve-tube-shape')
out.mkdir(parents=True, exist_ok=True)
report = {'cases': {}, 'queries': {}}


def save():
    (out / 'report.json').write_text(json.dumps(report, indent=1, default=str))


def line(scene, name, points):
    item = scene.addMesh(name)
    with item.geometry as geo:
        accessor = geo.internalMesh.PolygonAccessor()
        ids = tuple(geo.vertices.new(p).id for p in points)
        storage = lx.object.storage('p', len(ids))
        storage.set(ids)
        accessor.New(lx.symbol.iPTYP_LINE, storage, len(ids), 0)
    item.channel('curves').set(1)
    item.channel('radius').set(0.1)
    item.channel('polygons').set(1)
    return item


def dump(name, item):
    from moonray_modo import host
    snapshot = host.snapshot(evaluated_geometry=True)
    found = [m for m in snapshot.get('meshes', []) if m.get('name') == item.id]
    report['cases'][name] = [{'vertices': [[round(c, 5) for c in v] for v in m.get('vertices')],
                              'faces': [[int(i) for i in face] for face in m.get('faces')],
                              'normals': [[round(c, 4) for c in n] for n in (m.get('normals') or [])],
                              'uvs': [[round(c, 4) for c in uv] for uv in (m.get('uvs') or [])],
                              'matrix': m.get('matrix')} for m in found]
    save()


try:
    lx.eval('scene.new')
    scene = modo.Scene()
    straight = line(scene, 'Straight', [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (2.0, 0.0, 0.0)])
    lx.eval('select.item {%s} set' % straight.id)
    for query in ('mesh.curveAngle ?', 'mesh.curveAngle angle:?', 'mesh.curveAngle ? mode:freeze', 'mesh.curveSubdiv level:?',
                  'mesh.curveSubdiv ?'):
        try:
            report['queries'][query] = lx.eval(query)
        except Exception as exc:
            report['queries'][query] = 'failed: %r' % exc
    save()
    straight.channel('sides').set(3)
    dump('straight_3', straight)
    straight.channel('sides').set(4)
    dump('straight_4', straight)
    straight.channel('sides').set(4)
    keys = straight.channel('rotGrad').envelope.keyframes
    keys.add(0.0, 0.0)
    keys.add(0.25, 1.0)
    dump('straight_4_twist_quarter', straight)
    scene.removeItems(straight)
    bent = line(scene, 'Bent', [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0)])
    bent.channel('sides').set(4)
    dump('bent_4', bent)
    scene.removeItems(bent)
    for name, points in (('along_y', [(0.0, 0.0, 0.0), (0.0, 1.0, 0.0)]), ('along_z', [(0.0, 0.0, 0.0), (0.0, 0.0, 1.0)]),
                         ('along_minus_x', [(0.0, 0.0, 0.0), (-1.0, 0.0, 0.0)]), ('diagonal', [(0.0, 0.0, 0.0), (1.0, 1.0, 1.0)]),
                         ('along_x_8', [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0)]),
                         ('uneven_r03', [(0.0, 0.0, 0.0), (0.5, 0.0, 0.0), (2.0, 0.0, 0.0)]),
                         ('slanted', [(0.0, 0.0, 0.0), (1.0, 0.3, 0.2)])):
        held = line(scene, name, points)
        held.channel('sides').set(8 if name.endswith('_8') else 4)
        if name == 'uneven_r03':
            held.channel('radius').set(0.3)
        dump(name, held)
        scene.removeItems(held)
except Exception:
    report['error'] = traceback.format_exc()
save()

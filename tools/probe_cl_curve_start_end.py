# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: what part of a curve Modo keeps for its Curve Start and Curve End. Rendered side by side
(tools/probe_gui_curves_rendered.py, 2026-12-22), Modo kept another part of a zigzag line than the kit did, and nothing of
a straight two-point line, where the kit kept its middle half; a spline matched. With Render Curve as Polygons on (Sides 4),
Modo's render cache holds its tubes: each tube's ring centres, the kit's and Modo's, for zigzag lines, straight lines of
two and three points, and a spline, at several Start and End. MOONRAY_PROBE_OUT/report.json."""
import json
import os
import pathlib
import traceback

import lx
import modo

out = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\curve-start-end')
out.mkdir(parents=True, exist_ok=True)
report = {'cases': {}}

ZIGZAG = [(0.0, 0.0, 0.0), (0.5, 1.0, 0.0), (1.0, 0.0, 0.0), (1.5, 1.0, 0.0), (2.0, 0.0, 0.0)]
LINE2 = [(0.0, 0.0, 0.0), (2.0, 0.0, 0.0)]
LINE3 = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (2.0, 0.0, 0.0)]
UNEVEN = [(0.0, 0.0, 0.0), (0.2, 0.0, 0.0), (2.0, 0.0, 0.0)]
SPLINE = [(0.0, 0.0, 0.0), (0.5, 1.0, 0.0), (1.0, 0.0, 0.0), (1.5, 1.0, 0.0), (2.0, 0.0, 0.0)]


def save():
    (out / 'report.json').write_text(json.dumps(report, indent=1, default=str))


def polygon(scene, kind, points):
    item = scene.addMesh('Strand')
    with item.geometry as geo:
        accessor = geo.internalMesh.PolygonAccessor()
        ids = tuple(geo.vertices.new(p).id for p in points)
        storage = lx.object.storage('p', len(ids))
        storage.set(ids)
        accessor.New(kind, storage, len(ids), 0)
    item.channel('curves').set(1)
    item.channel('polygons').set(1)
    item.channel('sides').set(4)
    item.channel('radius').set(0.05)
    return item


def world(points, matrix):
    return [[sum(p[j] * matrix[j * 4 + i] for j in range(3)) + matrix[12 + i] for i in range(3)] for p in points]


def centres(points, sides):
    """The ring centres of a tube made as Modo makes them: rings of sides + 1 (a seam copy), a cap's centre vertex after
    the first ring and after the last."""
    ring = sides + 1
    rings = (len(points) - 2) // ring
    found, at = [], 0
    for k in range(rings):
        cut = points[at:at + ring - 1]
        found.append([round(sum(c[i] for c in cut) / len(cut), 3) for i in range(3)])
        at += ring + (1 if k == 0 else 0)
    return found


def case(name, kind, points, start, end):
    from moonray_modo import host
    scene = modo.Scene()
    item = polygon(scene, kind, points)
    item.channel('start').set(start)
    item.channel('end').set(end)
    held = {'start': start, 'end': end, 'points': points}
    try:
        direct = host.snapshot(evaluated_geometry=False)
        evaluated = host.snapshot(evaluated_geometry=True)
        kit = [m for m in direct.get('meshes', []) if '|tube|' in str(m.get('identity', '')) and m.get('source_item') == item.id]
        theirs = [m for m in evaluated.get('meshes', []) if m.get('name') == item.id and '|tube|' not in str(m.get('identity', ''))]
        held['kit_meshes'], held['modo_meshes'] = len(kit), len(theirs)
        if kit:
            held['kit_centres'] = centres([p for m in kit for p in world(m['vertices'], m['matrix'])], 4)
        if theirs:
            held['modo_centres'] = centres([p for m in theirs for p in world(m['vertices'], m['matrix'])], 4)
            held['modo_points'] = sum(len(m['vertices']) for m in theirs)
    except Exception:
        held['error'] = traceback.format_exc()[-1500:]
    report['cases'][name] = held
    save()
    scene.removeItems(item)


try:
    line, curve = lx.symbol.iPTYP_LINE, lx.symbol.iPTYP_CURVE
    for start, end in ((0.25, 0.75), (0.25, 1.0), (0.0, 0.75), (0.5, 1.0), (0.0, 0.5), (0.1, 0.9)):
        tag = '%g_%g' % (start, end)
        case('zigzag_' + tag, line, ZIGZAG, start, end)
        case('line2_' + tag, line, LINE2, start, end)
        case('line3_' + tag, line, LINE3, start, end)
        case('uneven_' + tag, line, UNEVEN, start, end)
        case('spline_' + tag, curve, SPLINE, start, end)
except Exception:
    report['error'] = traceback.format_exc()
save()

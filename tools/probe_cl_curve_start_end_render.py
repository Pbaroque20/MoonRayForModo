# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: where Modo's renderer ends a line polygon cut by Curve Start and Curve End, round (Render Curve as
Polygons off) and as polygons. tools/probe_cl_curve_start_end.py read the polygon tubes of Modo's render cache: whole
segments kept, by the vertices whose fraction of the line's length lies within Start..End. The rendered picture
(tools/probe_gui_curves_rendered.py) hinted that round curves are cut otherwise. Each case one picture of rows of lines
along X from 0 to 2: a whole line (the ruler), then the line cut, round and as polygons, for an even line (vertices at
0, 0.5, 1, 1.5, 2), an uneven one (0, 0.2, 2) and one as the picture had it (0, 0.492, 0.984, 1.492, 2).
MOONRAY_PROBE_OUT/<case>0001.png and report.json; tools/measure_curve_start_end.py reads the pictures (rows 0.2 apart)."""
import json
import os
import pathlib
import traceback

import lx
import modo

out = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\curve-start-end-render')
out.mkdir(parents=True, exist_ok=True)
report = {'cases': [], 'rows': []}

LINES = {'even': [0.0, 0.5, 1.0, 1.5, 2.0], 'uneven': [0.0, 0.2, 2.0], 'picture': [0.0, 0.492, 0.984, 1.492, 2.0]}
ROWS = [('ruler', 'even', False, False)] + [(name + ('_poly' if poly else '_round'), name, True, poly)
                                            for name in ('even', 'uneven', 'picture') for poly in (False, True)]
# One cut a run (MOONRAY_PROBE_CASE "start,end"): a run of several crashed modo_cl at its fourth render.
CASES = [tuple(float(v) for v in os.environ.get('MOONRAY_PROBE_CASE', '0.1,0.9').split(','))]


def save():
    (out / ('report-%g_%g.json' % CASES[0])).write_text(json.dumps(report, indent=1, default=str))


def line(scene, name, xs, y):
    item = scene.addMesh(name)
    with item.geometry as geo:
        accessor = geo.internalMesh.PolygonAccessor()
        ids = tuple(geo.vertices.new((x, y, 0.0)).id for x in xs)
        storage = lx.object.storage('p', len(ids))
        storage.set(ids)
        accessor.New(lx.symbol.iPTYP_LINE, storage, len(ids), 0)
    item.channel('curves').set(1)
    item.channel('radius').set(0.025)
    return item


try:
    scene = modo.Scene()
    render = scene.renderItem
    render.channel('resX').set(1600)
    render.channel('resY').set(900)
    render.channel('first').set(1)
    render.channel('last').set(1)
    camera = scene.renderCamera
    camera.position.set((1.0, 0.0, 5.0))
    camera.rotation.set((0.0, 0.0, 0.0), degrees=True)
    items = []
    for k, (row, kind, cut, poly) in enumerate(ROWS):
        y = 0.6 - k * 0.2
        item = line(scene, row, LINES[kind], y)
        if poly:
            item.channel('polygons').set(1)
            item.channel('sides').set(6)
        items.append((item, cut))
        report['rows'].append({'row': row, 'line': kind, 'y': y, 'xs': LINES[kind], 'polygons': poly})
    for start, end in CASES:
        name = 'cut_%g_%g' % (start, end)
        for item, cut in items:
            item.channel('start').set(start if cut else 0.0)
            item.channel('end').set(end if cut else 1.0)
        try:
            lx.eval('!render.animation {%s} PNG' % (out / name))
            report['cases'].append({'name': name, 'start': start, 'end': end})
        except Exception:
            report['cases'].append({'name': name, 'error': traceback.format_exc()[-600:]})
        save()
except Exception:
    report['error'] = traceback.format_exc()
save()

# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test: what Modo's own transform tools do to three items under the action centers that go by the selection, and with a
work plane that is moved and turned. Each trial from Modo's event loop, taken back by Undo. MOONRAY_PROBE_OUT/report.json, then
Modo quits."""
import json
import math
import os
import pathlib
import traceback
import lx
import modo
from PySide2 import QtCore

out = pathlib.Path(os.environ['MOONRAY_PROBE_OUT']); out.mkdir(parents=True, exist_ok=True)
result = {'modes': {}, 'keys': [], 'errors': []}
held = {}


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=0, default=str), encoding='utf-8')


def quit_now():
    save()
    lx.eval('!app.quit')


QtCore.QTimer.singleShot(180000, quit_now)

OPS = {'TX': ('TransformMove', 'TX', 1.0), 'TY': ('TransformMove', 'TY', 1.0), 'TZ': ('TransformMove', 'TZ', 1.0), 'RX': ('TransformRotate', 'RX', 30.0), 'SX': ('TransformScale', 'SX', 2.0), 'SY': ('TransformScale', 'SY', 2.0), 'SZ': ('TransformScale', 'SZ', 2.0)}
TRIALS = [(mode, op, chosen, plane) for plane in ('', 'plane') for mode in (('none', 'actr.auto', 'actr.select', 'actr.selectauto', 'actr.border', 'actr.screen', 'actr.pivot', 'actr.parent') if not plane else
          ('none', 'actr.auto', 'actr.selectauto', 'actr.origin', 'actr.worldAxis', 'actr.screen')) for chosen in (('ABC', 'AC') if not plane else ('ABC',)) for op in ('TX', 'TY', 'TZ', 'SX', 'SY', 'SZ', 'RX')]


def world(item):
    from moonray_modo.host import world_matrix
    return [round(float(v), 7) for v in world_matrix(item)]


def places():
    return [world(held[n]) for n in 'ABC']


def run(command, said):
    try:
        return lx.eval('!' + command)
    except Exception as exc:
        said.append('%s: %s' % (command, str(exc)[:70]))


def trial(k=0, stage=0):
    try:
        if k >= len(TRIALS):
            save()
            QtCore.QTimer.singleShot(200, quit_now)
            return
        mode, op, chosen, plane = TRIALS[k]
        name, (tool, attr, value) = op, OPS[op]
        if stage == 0:
            said = held['said'] = []
            if bool(plane) != held.get('plane', False):
                held['plane'] = bool(plane)
                run('workPlane.edit 0.1 0.2 0.3 30 20 10' if plane else 'workPlane.reset', said)
                result['plane'] = [run('workPlane.edit cenX:?', said), run('workPlane.edit cenY:?', said), run('workPlane.edit cenZ:?', said), run('workPlane.edit rotX:?', said), run('workPlane.edit rotY:?', said),
                                   run('workPlane.edit rotZ:?', said), run('workPlane.state ?', said), list(said)]
            for i, one in enumerate(chosen):
                run('select.item %s %s' % (held[one].id, 'add' if i else 'set'), said)
            for task in ('axis', 'center'):
                run('tool.clearTask %s' % task, said)
            if mode != 'none':
                run('tool.set %s on' % mode, said)
            run('tool.set %s on' % tool, said)
            QtCore.QTimer.singleShot(30, lambda: trial(k, 1))
        elif stage == 1:
            said = held['said']
            run('tool.attr xfrm.transform %s %s' % (attr, value), said)
            run('tool.doApply', said)
            QtCore.QTimer.singleShot(30, lambda: trial(k, 2))
        else:
            said = held['said']
            after = places()
            centre = []
            for part, attrs in (('center.auto', ('cenX', 'cenY', 'cenZ')), ('axis.auto', ('axisX', 'axisY', 'axisZ', 'axis'))):
                for a in attrs:
                    try:
                        centre.append(lx.eval('!tool.attr %s %s ?' % (part, a)))
                    except Exception:
                        centre.append(None)
            run('tool.drop', said)
            undone = 0
            while places() != held['start'] and undone < 8:
                run('app.undo', said)
                undone += 1
            result['modes']['%s %s %s%s' % (mode, name, chosen, ' plane' if plane else '')] = {'after': after, 'said': said, 'undone': undone, 'back': places() == held['start'], 'auto': centre}
            QtCore.QTimer.singleShot(10, lambda: trial(k + 1, 0))
    except Exception:
        result['errors'].append(traceback.format_exc())
        quit_now()


def begin():
    held['start'] = places()
    result['start'], result['parent'] = held['start'], world(held['P'])
    result['view'] = []
    for ask in ('viewport.number ?', 'view3d.projection ?'):
        try:
            result['view'].append([ask, lx.eval('!' + ask)])
        except Exception as exc:
            result['view'].append([ask, str(exc)[:60]])
    save()
    trial()


try:
    scene = modo.Scene()
    parent = held['P'] = scene.addItem('groupLocator', name='P')
    parent.position.set((0.3, 0.1, -0.2)); parent.rotation.set((0.0, math.radians(30), 0.0))
    for name, place, turn, pivot in (('A', (0.5, 0.2, 0.1), (40, 15, 0), None), ('B', (-0.4, 0.6, 0.7), (0, 0, 25), None), ('C', (0.9, -0.35, 0.25), (10, -50, 5), None)):
        item = held[name] = scene.addMesh(name)
        with item.geometry as geo:
            geo.polygons.new([geo.vertices.new(p) for p in ((0, 0, 0), (0.2, 0, 0), (0.2, 0.1, 0), (0, 0.1, 0.3))])
        item.position.set(place); item.rotation.set(tuple(math.radians(t) for t in turn)); item.scale.set((1, 1, 1))
        if pivot:
            item.pivot.set(pivot)
        if name != 'C':
            item.setParent(parent)
    lx.eval('!select.typeFrom item;pivot;center;edge;polygon;vertex;ptag true')
    lx.eval('!moonray.open')
except Exception:
    result['errors'].append(traceback.format_exc())
save()
QtCore.QTimer.singleShot(5000, begin)

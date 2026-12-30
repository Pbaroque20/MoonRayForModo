# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test: Modo's transform tools in the preview's picture (transform_tool), in Draft: the handles of the tool that is on
drawn over it, pulled with the mouse; where the items went, that one Undo takes a pull back and that the tool stays on.
MOONRAY_PROBE_OUT/report.json and pictures, then Modo quits."""
import json
import math
import os
import pathlib
import time
import traceback
import lx
import modo
from PySide2 import QtCore, QtGui, QtWidgets

out = pathlib.Path(os.environ['MOONRAY_PROBE_OUT']); out.mkdir(parents=True, exist_ok=True)
result = {'pulls': [], 'errors': [], 'notes': []}
held = {}


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=0, default=str), encoding='utf-8')


def quit_now():
    save()
    lx.eval('!app.quit')


QtCore.QTimer.singleShot(170000, quit_now)


def world(name):
    from moonray_modo.host import world_matrix
    return [round(float(v), 5) for v in world_matrix(held[name])]


def places():
    return {n: world(n) for n in 'ABC'}


def tool_on():
    return [n for n in ('TransformMove', 'TransformRotate', 'TransformScale', 'Transform') if str(lx.eval('!tool.set {%s} ?' % n)) == 'on']


def mouse(kind, x, y, buttons=QtCore.Qt.LeftButton, button=QtCore.Qt.LeftButton, mods=QtCore.Qt.NoModifier):
    view = held['panel'].preview
    at = QtCore.QPointF(x, y)
    QtWidgets.QApplication.sendEvent(view, QtGui.QMouseEvent(kind, at, view.mapToGlobal(at.toPoint()), button, buttons, mods))


# (name, selected, tool, action center, which handle, how far in pixels, how it ends, keys held)
PULLS = [('move X', 'A', 'TransformMove', None, ('move', (0,), False), (60, 0), 'let go', 0), ('move XZ', 'A', 'TransformMove', 'actr.auto', ('move', (2, 0), True), (40, 25), 'let go', 0),
         ('move Y two', 'AB', 'TransformMove', 'actr.auto', ('move', (1,), False), (0, -50), 'let go', 0), ('move X local two', 'AB', 'TransformMove', 'actr.local', ('move', (0,), False), (50, 10), 'let go', 0),
         ('move free, Esc', 'B', 'TransformMove', 'actr.auto', ('move', (), True), (70, 30), 'esc', 0), ('move X steps', 'A', 'TransformMove', 'actr.auto', ('move', (0,), False), (61, 0), 'let go', 1),
         ('rotate Y', 'A', 'TransformRotate', None, ('rotate', (1,), False), (50, 0), 'let go', 0), ('rotate Y two', 'AB', 'TransformRotate', 'actr.auto', ('rotate', (1,), False), (50, 0), 'let go', 0),
         ('scale X', 'A', 'TransformScale', None, ('scale', (0,), False), (30, 0), 'let go', 0), ('scale all two', 'AB', 'TransformScale', 'actr.auto', ('scale', (), True), (40, 0), 'let go', 0),
         ('all three', 'C', 'Transform', 'actr.pivot', ('move', (1,), False), (0, -40), 'let go', 0)]


def picture(name):
    held['panel'].preview.grab().toImage().save(str(out / (name.replace(' ', '-').replace(',', '') + '.png')))


def pull(k=0, stage=0):
    try:
        if k >= len(PULLS):
            QtCore.QTimer.singleShot(200, dropped)
            return
        name, chosen, tool, centre, (kind, axes, square), (dx, dy), ends, steps = PULLS[k]
        widget = held['panel'].transform_tool
        if stage == 0:
            for i, one in enumerate(chosen):
                lx.eval('!select.item %s %s' % (held[one].id, 'add' if i else 'set'))
            for task in ('axis', 'center'):
                lx.eval('!tool.clearTask %s' % task)
            if centre:
                lx.eval('!tool.set %s on' % centre)
            lx.eval('!tool.set %s on' % tool)
            held['before'] = places()
            QtCore.QTimer.singleShot(400, lambda: pull(k, 1))
            return
        if stage == 1:
            handle = next((h for h in widget.found if h.kind == kind and h.axes == axes and bool(h.square) == square), None)
            if handle is None:
                result['pulls'].append([name, 'no such handle', [[h.kind, h.axes, bool(h.square)] for h in widget.found], str(widget.stood)[:300]])
                pull(k + 1)
                return
            if square:
                x, y = [sum(p[i] for p in handle.square) / 4 for i in (0, 1)]
            elif handle.tip:
                x, y = handle.tip
            else:
                x, y = handle.line[len(handle.line) // 2]
            mods = QtCore.Qt.ControlModifier if steps else QtCore.Qt.NoModifier
            mouse(QtCore.QEvent.MouseMove, x, y, QtCore.Qt.NoButton, QtCore.Qt.NoButton)
            over = [widget.over.kind, widget.over.axes] if widget.over else None
            picture(name + ' 1 before')
            mouse(QtCore.QEvent.MouseButtonPress, x, y, mods=mods)
            taken, times = widget.pull is not None, []
            for step in range(1, 7):
                begun = time.perf_counter()
                mouse(QtCore.QEvent.MouseMove, x + dx * step / 6.0, y + dy * step / 6.0, button=QtCore.Qt.NoButton, mods=mods)
                times.append(round(1000 * (time.perf_counter() - begun), 1))
                time.sleep(0.035)
            said = QtWidgets.QToolTip.text()
            during = places()
            picture(name + ' 2 pulled')
            if ends == 'esc':
                for event in (QtCore.QEvent.ShortcutOverride, QtCore.QEvent.KeyPress):
                    QtWidgets.QApplication.sendEvent(held['panel'].preview, QtGui.QKeyEvent(event, QtCore.Qt.Key_Escape, QtCore.Qt.NoModifier))
            mouse(QtCore.QEvent.MouseButtonRelease, x + dx, y + dy, QtCore.Qt.NoButton, mods=mods)
            held['one'] = [name, {'over': over, 'taken': taken, 'said': said, 'ms a step': times, 'before': held['before'], 'during': during, 'after': places(), 'tool after': tool_on(),
                                  'status': held['panel'].status.text()[:120]}]
            QtCore.QTimer.singleShot(300, lambda: pull(k, 2))
            return
        one = held['one'][1]
        one['settled'] = places()
        undone = 0
        while places() != held['before'] and undone < 6:
            lx.eval('!app.undo')
            undone += 1
        one['undone'], one['back'], one['tool after undo'] = undone, places() == held['before'], tool_on()
        result['pulls'].append(held['one'])
        save()
        QtCore.QTimer.singleShot(50, lambda: pull(k + 1))
    except Exception:
        result['errors'].append(traceback.format_exc())
        quit_now()


def dropped():
    """The drop tool: no handles; and the cost of looking."""
    try:
        widget = held['panel'].transform_tool
        begun = time.perf_counter()
        for _ in range(20):
            widget.look()
        result['a look, ms'] = round(1000 * (time.perf_counter() - begun) / 20, 3)
        lx.eval('!tool.drop')
        QtCore.QTimer.singleShot(400, last)
    except Exception:
        result['errors'].append(traceback.format_exc())
        quit_now()


def last():
    widget = held['panel'].transform_tool
    result['handles after the drop tool'] = len(widget.found)
    begun = time.perf_counter()
    for _ in range(20):
        widget.look()
    result['a look without a tool, ms'] = round(1000 * (time.perf_counter() - begun) / 20, 3)
    picture('dropped')
    quit_now()


def begin(tries=0):
    try:
        from moonray_modo.panel import live_panels
        panel = held['panel'] = next(iter(live_panels()), None)
        if panel is None or panel.preview.looked().isNull():
            if panel is not None and not held.get('asked'):
                held['asked'] = True
                panel.window().resize(900, 760)
                panel.draft.setChecked(True)
            if tries < 80:
                QtCore.QTimer.singleShot(500, lambda: begin(tries + 1))
            else:
                result['errors'].append('no picture: %s' % (panel.status.text() if panel else 'no panel'))
                quit_now()
            return
        result['notes'].append(['shown after', tries, panel.preview.width(), panel.preview.height(), panel.draft.isChecked()])
        QtCore.QTimer.singleShot(1500, pull)
    except Exception:
        result['errors'].append(traceback.format_exc())
        quit_now()


def cube(name, size):
    item = modo.Scene().addMesh(name)
    with item.geometry as geo:
        v = [geo.vertices.new((x * size, y * size, z * size)) for x in (-.5, .5) for y in (-.5, .5) for z in (-.5, .5)]
        for face in ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)):
            geo.polygons.new([v[i] for i in face])
    return item


try:
    scene = modo.Scene()
    parent = held['P'] = scene.addItem('groupLocator', name='P')
    parent.position.set((0.1, 0.0, 0.0)); parent.rotation.set((0.0, math.radians(30), 0.0))
    for name, size, place, turn in (('A', 0.5, (-0.5, 0.3, 0.2), (0, 20, 0)), ('B', 0.4, (0.6, 0.2, -0.3), (0, 0, 25)), ('C', 0.3, (0.1, 1.0, 0.3), (10, -30, 5))):
        item = held[name] = cube(name, size)
        item.position.set(place); item.rotation.set(tuple(math.radians(t) for t in turn))
        if name != 'C':
            item.setParent(parent)
    camera = scene.renderCamera
    camera.position.set((1.6, 1.7, 3.2)); camera.rotation.set((math.radians(-22), math.radians(26), 0.0))
    lx.eval('!select.typeFrom item;pivot;center;edge;polygon;vertex;ptag true')
    lx.eval('!moonray.open')
except Exception:
    result['errors'].append(traceback.format_exc())
save()
QtCore.QTimer.singleShot(4000, begin)

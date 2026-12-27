# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: the compositor's settings dragged on by hand, in Modo itself, over a real render (check_compositor_scrub.py is the same
offscreen, over a stand-in). PROBE_SCENE (never saved) is rendered once by MoonRay; a Grade and a Glow over the beauty and a
Colour node are made in the editor and the Composite looked at. Then, with real mouse events over PROBE_SECONDS each and a
second held still at the end: a number, a slider, a colour's number, its swatch and its chip on the canvas with Shift held. At
each: the pictures that came while the button was down, when the last came after the last step, how often the scene was
written before and after the release, the steps to undo, and how long Modo's thread was held. MOONRAY_PROBE_OUT/report.json,
summary.txt, and the editor and the picture after each. Modo then quits."""
import hashlib
import json
import os
import pathlib
import time
import traceback

import lx
import modo
from PySide2 import QtCore, QtGui, QtWidgets

OUT = pathlib.Path(os.environ['MOONRAY_PROBE_OUT'])
OUT.mkdir(parents=True, exist_ok=True)
SECONDS = float(os.environ.get('PROBE_SECONDS', '2'))
result = {'errors': [], 'steps': []}
held = {'pictures': [], 'writes': [], 'held': [], 'beat': None, 'began': time.perf_counter()}
SHIFT, NONE = QtCore.Qt.ShiftModifier, QtCore.Qt.NoModifier


def now():
    return round(time.perf_counter() - held['began'], 3)


def save():
    (OUT / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def later(ms, step, *arguments):
    def run():
        try:
            step(*arguments)
        except Exception:
            result['errors'].append(getattr(step, '__name__', 'step') + ': ' + traceback.format_exc())
            finish()
    QtCore.QTimer.singleShot(int(ms), run)


def beat():
    t = time.perf_counter()
    if held['beat'] is not None:
        held['held'].append(round((t - held['beat']) * 1000))
    held['beat'] = t


def picture(*_):
    p = held['panel']
    small = p.preview.image.convertToFormat(QtGui.QImage.Format_RGB888)
    held['pictures'].append((now(), (p.renderer.buffers.displayed or {}).get('key'), hashlib.md5(bytes(small.constBits())).hexdigest()[:10]))


def first():
    from moonray_modo.panel import live_panels
    p = held['panel'] = next(iter(live_panels()))
    p.renderer.image_object.connect(picture)
    p.renderer.image_ready.connect(picture)
    values = p._settings_values()
    p._store(display=dict(values['display'], view='aces', exposure=0.0), denoising=dict(values['denoising'], engine='off'), compositor={},
             samples=int(os.environ.get('PROBE_SAMPLES', '3')))
    p.preview_engine.setCurrentIndex(p.preview_engine.findData('moonray'))
    camera = next((c for c in modo.Scene().items('camera') if os.environ.get('PROBE_CAMERA', '') in (c.id, c.name)), None)
    if camera is not None:
        p.preferences.set('preview_camera', camera.id)
        p._sync_cameras()
    held['heart'] = QtCore.QTimer()
    held['heart'].timeout.connect(beat)
    held['heart'].start(10)
    p.start_render()
    later(1000, rendered)


def rendered(tries=90):
    p = held['panel']
    frame = p.renderer.buffers.frame
    result['waiting'] = [now(), bool(p._rendering), p.status.text(), p.image_info.text()]
    save()
    if (p._rendering or frame is None or frame.get('partial')) and tries:
        later(1000, rendered, tries - 1)
        return
    p.open_compositor()
    from moonray_modo import compositor, compositor_editor
    editor = held['editor'] = compositor_editor._open['editor']
    was = p._store

    def store(*arguments, **named):
        if 'compositor' in named:
            held['writes'].append(now())
        return was(*arguments, **named)
    p._store = store

    def node(kind, parameters, inputs, x, y=0):
        return {'type': kind, 'parameters': parameters, 'inputs': inputs, 'position': [x, y]}
    before = editor.graph
    editor.graph = compositor.validate({'nodes': {
        'in': node('input', {'buffer': 'beauty'}, {}, 0), 'grade': node('grade', {'exposure': 0.5, 'tint': [1.4, 0.9, 0.6]}, {'image': 'in'}, 220),
        'colour': node('constant', {'color': [0.02, 0.05, 0.1]}, {}, 0, 160),
        'add': node('sum', {}, dict(zip(compositor.SUM_INPUTS, ('grade', 'colour'))), 440),
        'vignette': node('vignette', {'amount': 0.2, 'falloff': 1.0}, {'image': 'add'}, 660), 'out': node('output', {}, {'image': 'vignette'}, 880)}, 'root': 'out'})
    editor.rebuild()
    editor.remember(before)
    later(1500, look_at_composite)


def look_at_composite():
    p = held['panel']
    row = p.buffer.findData('composite')
    if row < 0:
        raise RuntimeError('there is no Composite in the list: ' + held['editor'].info.text())
    p.buffer.setCurrentIndex(row)
    p.buffer.activated.emit(row)
    p._buffer_picked = 'composite'
    later(2500, begin, 0)


def fields(chosen='grade'):
    from moonray_modo import compositor
    editor = held['editor']
    for identity, item in editor.items.items():
        item.setSelected(identity == chosen)
    QtWidgets.QApplication.processEvents()
    return dict(zip(compositor.NODES[editor.graph['nodes'][chosen]['type']]['parameters'], editor.fields))


def send(widget, kind, point, down, modifiers):
    button = QtCore.Qt.NoButton if kind == QtCore.QEvent.MouseMove else QtCore.Qt.LeftButton
    QtWidgets.QApplication.sendEvent(widget, QtGui.QMouseEvent(kind, QtCore.QPointF(point), QtCore.QPointF(widget.mapToGlobal(point)), button,
                                                               QtCore.Qt.LeftButton if down else QtCore.Qt.NoButton, modifiers))


def place(index):
    """(what, the widget pressed on, where, how far, the keys held, what the graph has of it)"""
    editor, form = held['editor'], fields('vignette' if index == 1 else 'grade')

    def value(identity, key):
        return lambda: editor.graph['nodes'][identity]['parameters'].get(key)
    middle = lambda w: w.rect().center()
    if index == 1:
        slider = form['amount'].slider
        style = QtWidgets.QStyleOptionSlider()
        slider.initStyleOption(style)
        handle = slider.style().subControlRect(QtWidgets.QStyle.CC_Slider, style, QtWidgets.QStyle.SC_SliderHandle, slider).center()
        return 'a slider', slider, handle, 40, NONE, value('vignette', 'amount')
    row, chip = form['tint'], editor.items['colour'].chip
    return {0: ('a number', form['saturation'].lineEdit(), middle(form['saturation'].lineEdit()), -200, NONE, value('grade', 'saturation')),
            2: ("a colour's number", row.spins[2].lineEdit(), middle(row.spins[2].lineEdit()), 200, NONE, value('grade', 'tint')),
            3: ("a colour's swatch, Shift", row.swatch, middle(row.swatch), -60, SHIFT, value('grade', 'tint')),
            4: ("a Colour node's chip, Shift", editor.view.viewport(), editor.view.mapFromScene(chip.sceneBoundingRect().center()), 60, SHIFT, value('colour', 'color'))}[index]


STEPS = 5


def begin(index):
    what, widget, at, far, keys, value = place(index)
    editor = held['editor']
    held.update(what=what, pictures=[], writes=[], held=[], undo=len(editor.undo_states), was=value(), value=value, last=None)
    send(widget, QtCore.QEvent.MouseButtonPress, at, True, keys)
    held['down'] = time.perf_counter()
    moved = {'x': 0}

    def move():
        t = (time.perf_counter() - held['down']) / SECONDS
        x = round(far * min(1.0, t))
        if x != moved['x']:
            moved['x'] = x
            t0 = time.perf_counter()
            send(widget, QtCore.QEvent.MouseMove, at + QtCore.QPoint(x, 0), True, keys)
            held['held'].append(('step', round((time.perf_counter() - t0) * 1000, 1)))
            held['last'] = now()
        if t >= 1.0:
            held['mover'].stop()
            later(1000, let_go, index, widget, at + QtCore.QPoint(far, 0), keys)
    held['mover'] = QtCore.QTimer()
    held['mover'].timeout.connect(move)
    held['mover'].start(16)


def let_go(index, widget, at, keys):
    held['during'] = (list(held['pictures']), len(held['writes']), len(held['editor'].undo_states) - held['undo'])
    held['let_go'] = now()
    send(widget, QtCore.QEvent.MouseButtonRelease, at, False, keys)
    later(1500, look, index)


def look(index):
    p, editor = held['panel'], held['editor']
    pictures, writes, undo = held['during']
    steps = [ms for ms in held['held'] if isinstance(ms, tuple)]
    entry = {'step': held['what'], 'from': held['was'], 'to': held['value'](),
             'pictures while held': len({d for *_, d in pictures}), 'of': sorted({k for _, k, _ in pictures if k}),
             'the last after the last step (s)': round(pictures[-1][0] - held['last'], 3) if pictures and held['last'] else None,
             'steps': len(steps), 'a step (ms, most)': max([ms for _, ms in steps] or [0]),
             'written while held': writes, 'written after': len(held['writes']) - writes, 'steps to undo while held': undo,
             'steps to undo': len(editor.undo_states) - held['undo'],
             "Modo's thread (ms between beats, most)": sorted([ms for ms in held['held'] if not isinstance(ms, tuple)])[-3:],
             'info': p.image_info.text(), 'editor': editor.info.text()[:160]}
    editor.grab().save(str(OUT / ('%d editor.png' % index)))
    p.preview.image.convertToFormat(QtGui.QImage.Format_RGB888).save(str(OUT / ('%d picture.png' % index)))
    # The keyboard is where the press left it: Ctrl+Z there takes the whole drag back.
    if index == 0:
        field = fields()['saturation']
        key = QtGui.QKeyEvent(QtCore.QEvent.KeyPress, QtCore.Qt.Key_Z, QtCore.Qt.ControlModifier, '\x1a')
        QtWidgets.QApplication.sendEvent(field, key)
        QtWidgets.QApplication.processEvents()
        entry['after Ctrl+Z in the field'] = held['value']()
        editor.redo()
    result['steps'].append(entry)
    save()
    if index + 1 < STEPS:
        later(700, begin, index + 1)
    else:
        finish()


def finish():
    if held.get('finished'):
        return
    held['finished'] = True
    try:
        held['panel'].preferences.set('preview_camera', '')
    except Exception:
        result['errors'].append('put back: ' + traceback.format_exc())
    save()
    (OUT / 'summary.txt').write_text('\n'.join(['; '.join('%s: %s' % pair for pair in s.items()) for s in result['steps']] + result['errors']) + '\n', encoding='utf-8')
    QtCore.QTimer.singleShot(1000, lambda: lx.eval('!app.quit'))


try:
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    lx.eval('moonray.page preview')
    later(7000, first)
except Exception:
    result['errors'].append('build: ' + traceback.format_exc())
    save()
    lx.eval('!app.quit')

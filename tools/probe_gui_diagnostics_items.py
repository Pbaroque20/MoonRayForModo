# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The names of a scene's items in the preview window's Diagnostics, clicked in Modo: what is selected then, whether a mesh shows its
outline in the picture, and what is said of one that is gone. Renders PROBE_SCENE once with XPU2, small and with few samples; the
scene is not saved. tools/launch_gui_probe.py runs it; MOONRAY_PROBE_OUT: the folder of its report and pictures."""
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
result = {'errors': [], 'clicks': []}
held = {'began': time.monotonic()}
KEPT = ('xpu2/renderer', 'preview_fraction', 'takes/open', 'takes/settings', 'takes/pane', 'takes/folded')


def save():
    (OUT / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def later(ms, step, *arguments):
    def run():
        try:
            step(*arguments)
        except Exception:
            result['errors'].append(getattr(step, '__name__', 'step') + ': ' + traceback.format_exc())
            over()
        save()
    QtCore.QTimer.singleShot(int(ms), run)


def over():
    if held.get('over'):
        return
    held['over'] = True
    p = held.get('panel')
    if p is not None:
        try:
            p.stop()
            for key, value in held['kept'].items():
                p.preferences.store.remove(key) if value is None else p.preferences.store.setValue(key, value)
        except Exception:
            result['errors'].append(traceback.format_exc())
    save()
    QtCore.QTimer.singleShot(1500, lambda: lx.eval('!app.quit'))


def until(test, seconds, then, what, since=None):
    since = since or time.monotonic()
    if test():
        later(300, then)
    elif time.monotonic() - since > seconds:
        result['errors'].append('timed out: ' + what)
        over()
    else:
        QtCore.QTimer.singleShot(100, lambda: until(test, seconds, then, what, since))


def ready():
    from moonray_modo import native, panel, takes
    p = held['panel'] = panel.live_panels()[0]
    held['kept'] = {key: p.preferences.store.value(key) for key in KEPT}
    p.window().resize(1560, 1000)
    for key, value in (('preview_fraction', 1), ('xpu2/renderer', 'xpu2')):
        p.preferences.set(key, value)
    native.settings_forget()
    p._sync_engines()
    p._store(xpu2_generations=dict(p._settings_values_stored().get('xpu2_generations') or {}, on=True, samples=16, noise=40.0, most=0))
    p.takes_button.setChecked(True)
    p.takes.settings_button.setChecked(True)
    p.takes.turn_to('scene')
    count = len(takes.STORE.of(p.takes.scene))
    p.start_render()
    until(lambda: len(takes.STORE.of(p.takes.scene)) > count and not p._rendering and not p.takes.measured and not p.takes.later.isActive()
          and p.takes.differences.scene is not None, 200, rendered, 'the render')


def names():
    """The names that can be clicked, by what they say."""
    from moonray_modo import facts_view
    return {name.words: name for name in held['panel'].takes.differences.scene.findChildren(facts_view.Name) if name.pick is not None}


def rendered():
    p = held['panel']
    result['can be clicked'] = list(names())
    result['cannot'] = [name.words for name in p.takes.differences.scene.findChildren(type(next(iter(names().values())))) if name.pick is None]
    meshes = [words for words, name in names().items() if name.pick.args[0].startswith('mesh')]
    others = [words for words in names() if words not in meshes]
    nothing, shift, control = QtCore.Qt.NoModifier, QtCore.Qt.ShiftModifier, QtCore.Qt.ControlModifier
    held['clicks'] = [(meshes[0], nothing), (meshes[1], shift), (meshes[0], control), (others[0], nothing), (others[-1], nothing)]
    held['last'] = others[-1]
    p.window().grab().save(str(OUT / 'before.png'))
    click()


def click():
    if not held['clicks']:
        return gone()
    words, keys = held['clicks'].pop(0)
    name = names()[words]
    name.setAttribute(QtCore.Qt.WA_UnderMouse, True)
    name.grab().save(str(OUT / ('pointed at %d.png' % len(result['clicks']))))
    at = QtCore.QPointF(6, name.height() / 2)
    for kind, down in ((QtCore.QEvent.MouseButtonPress, QtCore.Qt.LeftButton), (QtCore.QEvent.MouseButtonRelease, QtCore.Qt.NoButton)):
        QtWidgets.QApplication.sendEvent(name, QtGui.QMouseEvent(kind, at, name.mapToGlobal(at.toPoint()), QtCore.Qt.LeftButton, down, keys))
    name.setAttribute(QtCore.Qt.WA_UnderMouse, False)
    later(350, clicked, words, int(keys))


def clicked(words, keys):
    p = held['panel']
    outline = getattr(p, '_outline', None)
    result['clicks'].append({'name': words, 'keys': keys, 'selected': [(item.type, item.name) for item in modo.Scene().selected], 'said': p.status.text(),
                             'outlined': bool(outline and outline.isVisible() and outline.image is not None)})
    p.window().grab().save(str(OUT / ('clicked %d.png' % len(result['clicks']))))
    later(1800, click)


def gone():
    """An item taken out of the scene: its line stays with the render, and says so."""
    name = names()[held['last']]
    lx.eval('!select.item {%s} set' % name.pick.args[0])
    lx.eval('!item.delete')
    held['clicks'] = []
    later(1500, press_last)


def press_last():
    name = names().get(held['last'])
    result['still listed'] = name is not None
    if name is not None:
        name.pick('set')
        result['said of one that is gone'] = held['panel'].status.text()
    over()


QtCore.QTimer.singleShot(int(os.environ.get('PROBE_LIMIT', '240')) * 1000, over)
try:
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    render = modo.Scene().renderItem.id
    for key, value in (('resX', 400), ('resY', 500)):
        lx.eval('!item.channel polyRender$%s %d item:{%s}' % (key, value, render))
    lx.eval('!moonray.page preview')
except Exception:
    result['errors'].append(traceback.format_exc())
save()
later(6000, ready)

# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test of the user's reports (2026-12-18), on the scene MOONRAY_PROBE_SCENE (his Render Boolean scene, two
cameras): "the mesh selection selects the active camera, not the camera that the user is on" and "the camera gets
stuck on the active camera and not on the other camera as well". With RT on (engine MOONRAY_PROBE_ENGINE, MoonLightIPR
by default) and Camera Navigation in RT ticked, the preview's camera list set to the camera that is not the render
camera; then a click in the picture (real mouse events), an Alt-drag tumble, and another click. At each step: the
camera list's choice, the camera of the scene last read and of the scene last sent to the renderer, where both cameras
stand, what is selected, the status line, and a picture of the window. Writes test-results/camera-click/."""
import json
import os
import pathlib
import shutil
import time
import traceback
import lx
import modo
from PySide2 import QtCore, QtGui, QtWidgets

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results/camera-click'
shutil.rmtree(out, ignore_errors=True)
out.mkdir(parents=True, exist_ok=True)
result = {'steps': [], 'clicks': []}
ENGINE = os.environ.get('MOONRAY_PROBE_ENGINE', 'moonlightipr')


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def later(ms, step):
    def run():
        try:
            step()
        except Exception:
            result.setdefault('errors', []).append(step.__name__ + ': ' + traceback.format_exc())
            save()
            QtCore.QTimer.singleShot(500, lambda: lx.eval('!app.quit'))
            return
        save()
    QtCore.QTimer.singleShot(ms, run)


def panel():
    from moonray_modo.panel import live_panels
    return live_panels()[0]


def where(identity):
    from moonray_modo.host import world_matrix
    try:
        return [round(v, 3) for v in world_matrix(modo.Scene().item(identity))[12:15]]
    except Exception as exc:
        return str(exc)


def state(label):
    p = panel()
    scene = modo.Scene()

    def camera_of(held):
        camera = (held or {}).get('camera') or {}
        return {'identity': camera.get('identity'), 'at': [round(v, 3) for v in (camera.get('matrix') or [0] * 16)[12:15]]}
    cameras = {c.id: c.name for c in scene.items('camera')}
    entry = {'label': label, 't': round(time.monotonic() - result['began'], 1),
             'list': [p.camera.currentData(), p.camera.currentText()], 'preference': p.preferences.get('preview_camera'),
             'preview_camera': p._preview_camera(), 'render_camera': scene.renderCamera.id,
             'scene_read': camera_of(p._asset_scene), 'scene_sent': camera_of(getattr(p, '_kept_capture', None)),
             'picked_from': camera_of(p._picked_scene()), 'cameras_at': {name: where(i) for i, name in cameras.items()},
             'selected': [item.name for item in scene.selected][:4], 'status': p.status.text(),
             'following': bool(getattr(p, '_following', False)), 'navigating': p._navigating()}
    result['steps'].append(entry)
    p.grab().save(str(out / ('%02d %s.png' % (len(result['steps']), label))))


def mouse(kind, point, buttons, modifiers=QtCore.Qt.NoModifier):
    p = panel()
    button = QtCore.Qt.LeftButton
    event = QtGui.QMouseEvent(kind, QtCore.QPointF(point), button, buttons, modifiers)
    QtWidgets.QApplication.sendEvent(p.preview, event)


def click(at=(0.5, 0.5)):
    p = panel()
    rect = p.preview.image_rect()
    point = QtCore.QPoint(int(rect.left() + at[0] * rect.width()), int(rect.top() + at[1] * rect.height()))
    began = time.perf_counter()
    mouse(QtCore.QEvent.MouseButtonPress, point, QtCore.Qt.LeftButton)
    mouse(QtCore.QEvent.MouseButtonRelease, point, QtCore.Qt.NoButton)
    result['clicks'].append({'at': at, 'point': [point.x(), point.y()], 'ms': round(1000 * (time.perf_counter() - began), 1),
                             'selected': [item.name for item in modo.Scene().selected][:4], 'status': p.status.text()})


def setup():
    result['began'] = time.monotonic()
    lx.eval('!scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    result['cameras'] = [(c.id, c.name) for c in modo.Scene().items('camera')]
    lx.eval('moonray.page preview')
    later(5000, configure)


def configure():
    p = panel()
    p.preferences.set('rt_camera_navigation', True)
    p.preview_engine.setCurrentIndex(p.preview_engine.findData(ENGINE))
    if not p.ipr_mode.isChecked():
        p.ipr_mode.setChecked(True)
    later(25000, render_camera)


def render_camera():
    state('RT on, render camera')
    p = panel()
    other = next(identity for identity, _ in result['cameras'] if identity != modo.Scene().renderCamera.id)
    index = p.camera.findData(other)
    result['other_camera'] = [other, index]
    p.camera.setCurrentIndex(index)
    p._camera_chosen(index)
    later(20000, other_camera)


def other_camera():
    state('other camera chosen')
    click((0.5, 0.5))
    later(1500, after_click)


def after_click():
    state('just after the click')
    later(15000, settled)


def settled():
    state('15 s after the click')
    # An Alt-drag tumble from the middle of the picture to the right.
    p = panel()
    rect = p.preview.image_rect()
    start = rect.center().toPoint()
    mouse(QtCore.QEvent.MouseButtonPress, start, QtCore.Qt.LeftButton, QtCore.Qt.AltModifier)
    held = {'n': 0}

    def step():
        held['n'] += 1
        point = start + QtCore.QPoint(8 * held['n'], 2 * held['n'])
        mouse(QtCore.QEvent.MouseMove, point, QtCore.Qt.LeftButton, QtCore.Qt.AltModifier)
        if held['n'] < 15:
            QtCore.QTimer.singleShot(60, step)
        else:
            mouse(QtCore.QEvent.MouseButtonRelease, point, QtCore.Qt.NoButton, QtCore.Qt.AltModifier)
            later(15000, after_drag)
    QtCore.QTimer.singleShot(60, step)


def after_drag():
    state('15 s after an Alt-drag')
    click((0.4, 0.55))
    later(1500, after_second_click)


def after_second_click():
    state('just after a second click')
    later(15000, finish)


def finish():
    state('15 s after the second click')
    result['done'] = True
    save()
    QtCore.QTimer.singleShot(500, lambda: lx.eval('!app.quit'))


try:
    setup()
except Exception:
    result['setup_error'] = traceback.format_exc()
    save()

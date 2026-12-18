# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test of camera navigation in the preview (the user, 2026-12-18: "Rhea cam nav is very sluggish.
especially with render booleans - it should follow moonlightIPR cam nav handling"; "the camera gets stuck on the active
camera"), on MOONRAY_PROBE_SCENE: realtime with MOONRAY_PROBE_ENGINE ('moonray': XPU2 RT, Rhea; or 'moonlightipr'),
Follow drags on as he has it, the preview's camera list on the camera that is not the render camera; then an Alt-drag
tumble in the picture as Camera Navigation makes it, with the mouse held as the kit sees it (interaction.dragging()
answers held for the drag's length: the probe moves no real mouse). What it came to: the pictures shown during the drag
and after, the drag report's lines, the time from the release to the last picture, where the cameras stand, and the
picture every half second. MOONRAY_PROBE_BOOLEANS=0 turns the scene's Render Booleans off first. Writes
test-results/rhea-navigation/<engine>[-nobool]/."""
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
ENGINE = os.environ.get('MOONRAY_PROBE_ENGINE', 'moonray')
BOOLEANS = os.environ.get('MOONRAY_PROBE_BOOLEANS', '1') != '0'
out = root / 'test-results/rhea-navigation' / (ENGINE + ('' if BOOLEANS else '-nobool'))
shutil.rmtree(out, ignore_errors=True)
out.mkdir(parents=True, exist_ok=True)
report_log = root / 'test-results/drag-report.log'
result = {'engine': ENGINE, 'booleans': BOOLEANS, 'states': [], 'pictures': []}
held = {}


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


def frames():
    return getattr(panel().renderer, 'frames_shown', 0)


def where(identity):
    from moonray_modo.host import world_matrix
    try:
        return [round(v, 3) for v in world_matrix(modo.Scene().item(identity))[12:15]]
    except Exception as exc:
        return str(exc)


def state(label):
    p = panel()
    camera = (getattr(p, '_kept_capture', None) or {}).get('camera') or {}
    result['states'].append({'label': label, 't': round(time.monotonic() - held['began'], 2), 'frames': frames(),
                             'list': p.camera.currentData(), 'sent_camera': camera.get('identity'),
                             'sent_at': [round(v, 3) for v in (camera.get('matrix') or [0] * 16)[12:15]],
                             'cameras_at': {c.name: where(c.id) for c in modo.Scene().items('camera')},
                             'status': p.status.text()})


def picture(label):
    name = '%03d %s.png' % (len(result['pictures']), label)
    panel().preview.grab().save(str(out / name))
    result['pictures'].append([round(time.monotonic() - held['began'], 2), frames(), name])


def mouse(kind, point, buttons, modifiers):
    event = QtGui.QMouseEvent(kind, QtCore.QPointF(point), QtCore.Qt.LeftButton, buttons, modifiers)
    QtWidgets.QApplication.sendEvent(panel().preview, event)


def setup():
    held['began'] = time.monotonic()
    lx.eval('!scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    scene = modo.Scene()
    result['cameras'] = [(c.id, c.name) for c in scene.items('camera')]
    if not BOOLEANS:
        # Render: No, as the kit reads it (host.render_visible).
        for item in scene.items('renderBool'):
            item.channel('render').set('off')
        result['booleans_off'] = [item.name for item in scene.items('renderBool')]
    lx.eval('moonray.page preview')
    later(5000, configure)


def configure():
    p = panel()
    for key, value in (('rt_camera_navigation', True), ('moonlightipr/follow_drags', True), ('xpu2/follow_drags', True),
                       ('xpu2/rt_engine', 'rhea'), ('xpu2/renderer', 'xpu2')):
        p.preferences.set(key, value)
    other = next(identity for identity, _ in result['cameras'] if identity != modo.Scene().renderCamera.id)
    index = p.camera.findData(other)
    p.camera.setCurrentIndex(index)
    p._camera_chosen(index)
    p.preview_engine.setCurrentIndex(p.preview_engine.findData(ENGINE))
    if not p.ipr_mode.isChecked():
        p.ipr_mode.setChecked(True)
    # The RT switch, as the user turns realtime on (ipr_mode only says how the preview renders).
    if not p.rt.isChecked():
        p.rt.setChecked(True)
    held['waited'] = 0
    later(2000, first_picture)


def first_picture():
    # Up to three minutes for realtime's first pictures, then ten seconds more to settle.
    held['waited'] += 2
    if frames() < 3 and held['waited'] < 180:
        later(2000, first_picture)
        return
    result['first_pictures_after'] = held['waited']
    later(10000, drag)


def drag():
    state('before the drag')
    picture('before')
    held['log_before'] = report_log.read_text(encoding='utf-8', errors='replace') if report_log.is_file() else ''
    from moonray_modo import interaction
    held['dragging'] = interaction.dragging
    interaction.dragging = lambda: True
    if os.environ.get('MOONRAY_PROBE_PROFILE') == '1':
        # Where the steps' time on Modo's thread goes: the preview's _submit and _live_tick, profiled through the drag.
        import cProfile
        held['profile'] = cProfile.Profile()
        p0 = panel()
        for name in ('_submit', '_live_tick'):
            original = getattr(p0, name)
            def wrapped(*args, _original=original, **kwargs):
                held['profile'].enable()
                try:
                    return _original(*args, **kwargs)
                finally:
                    held['profile'].disable()
            setattr(p0, name, wrapped)
    p = panel()
    rect = p.preview.image_rect()
    held['start'] = rect.center().toPoint()
    held['frames_at_press'] = frames()
    held['pressed'] = time.monotonic()
    mouse(QtCore.QEvent.MouseButtonPress, held['start'], QtCore.Qt.LeftButton, QtCore.Qt.AltModifier)
    held['n'] = 0
    QtCore.QTimer.singleShot(60, step)


def step():
    held['n'] += 1
    point = held['start'] + QtCore.QPoint(6 * held['n'], held['n'])
    mouse(QtCore.QEvent.MouseMove, point, QtCore.Qt.LeftButton, QtCore.Qt.AltModifier)
    if held['n'] % 8 == 0:
        picture('during %d' % held['n'])
    if held['n'] < 48:
        QtCore.QTimer.singleShot(60, step)
        return
    mouse(QtCore.QEvent.MouseButtonRelease, point, QtCore.Qt.NoButton, QtCore.Qt.AltModifier)
    held['released'] = time.monotonic()
    result['drag'] = {'seconds': round(held['released'] - held['pressed'], 2), 'steps': held['n'],
                      'frames_during': frames() - held['frames_at_press']}
    from moonray_modo import interaction
    QtCore.QTimer.singleShot(150, lambda: setattr(interaction, 'dragging', held['dragging']))
    held['last_frames'], held['last_change'] = frames(), time.monotonic()
    held['watch'] = 0
    later(250, after_release)


def after_release():
    # Pictures after the release, until none comes for five seconds (or thirty seconds pass).
    held['watch'] += 1
    now = frames()
    if now != held['last_frames']:
        held['last_frames'], held['last_change'] = now, time.monotonic()
    if held['watch'] % 4 == 0:
        picture('after %.1f s' % (time.monotonic() - held['released']))
    if time.monotonic() - held['last_change'] < 5 and time.monotonic() - held['released'] < 30:
        later(250, after_release)
        return
    result['after'] = {'last_picture_s': round(held['last_change'] - held['released'], 2), 'frames_after': now - held['frames_at_press'] - result['drag']['frames_during']}
    state('after the drag')
    log = report_log.read_text(encoding='utf-8', errors='replace') if report_log.is_file() else ''
    result['drag_report'] = log[len(held['log_before']):].strip().splitlines()[-12:]
    if held.get('profile') is not None:
        import io
        import pstats
        text = io.StringIO()
        pstats.Stats(held['profile'], stream=text).sort_stats('cumulative').print_stats(30)
        result['profile'] = text.getvalue().splitlines()[:60]
    result['done'] = True
    save()
    QtCore.QTimer.singleShot(500, lambda: lx.eval('!app.quit'))


try:
    setup()
except Exception:
    result['setup_error'] = traceback.format_exc()
    save()
    QtCore.QTimer.singleShot(500, lambda: lx.eval('!app.quit'))

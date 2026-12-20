# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test (tools/launch_gui_probe.py): Render Animation's progress window (animation_progress; the user,
2026-12-20: "we need to add a dialogue while rendering animations, where the user could cancel mid-way"). A cube at
320 x 180, six frames each way:
  A, MoonLightIPR (playblast.MoonLightIPRAnimation): two frames done, Stop After This Frame pressed; the sequence is to
     stop once the frame being rendered is written, the window to close;
  B, MoonRay with XPU2 (animation.Sequence): one frame done, Cancel pressed and the question answered Cancel Animation
     (its own button, clicked as it opens); the sequence stopped at once, its record 'canceled', the window closed.
The window and the question are saved as pictures (window-a.png, window-b.png, question.png); the frames written, the
statuses and the record in test-results/animation-progress/report.json, then Modo quits."""
import json
import os
import pathlib
import time
import traceback
import lx
import modo
from PySide2 import QtCore, QtWidgets

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\animation-progress')
out.mkdir(parents=True, exist_ok=True)
T0 = time.perf_counter()
result = {'errors': [], 'a': {}, 'b': {}}


def now():
    return round(time.perf_counter() - T0, 1)


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def panel():
    from moonray_modo.panel import live_panels
    return next(iter(live_panels()), None)


def later(ms, call):
    QtCore.QTimer.singleShot(int(ms), call)


def window_of(sequence):
    from moonray_modo import animation_progress
    return animation_progress._WINDOWS.get(id(sequence))


def wait_for(test, then, limit=240, every=500):
    began = time.perf_counter()

    def tick():
        try:
            if test():
                then()
                return
        except Exception:
            result['errors'].append(traceback.format_exc())
        if time.perf_counter() - began > limit:
            result['errors'].append('timed out waiting at %s' % now())
            finish()
            return
        later(every, tick)
    tick()


def start(sequence):
    p = panel()
    p.stop()
    p._output_view()
    p.sequence = sequence
    sequence.start()


# ---- A: MoonLightIPR, Stop After This Frame ----
def case_a():
    try:
        from moonray_modo.playblast import MoonLightIPRAnimation
        held = MoonLightIPRAnimation(panel(), str(out / 'a'), 1, 6, 24.0, step=1, prefix='frame', width=320, samples=16,
                                     motion=None, digits=4, export_as=None, missing=False, denoise=False,
                                     keep_environment=False, through=None, premultiplied=None)
        result['a']['started'] = now()
        start(held)
        result['a']['window_on_start'] = window_of(held) is not None
        wait_for(lambda: len(held.completed) >= 2, lambda: press_after(held))
    except Exception:
        result['errors'].append('a: ' + traceback.format_exc())
        finish()


def press_after(held):
    window = window_of(held)
    result['a']['done_when_pressed'] = len(held.completed)
    if window is not None:
        window.grab().save(str(out / 'window-a.png'))
        result['a']['heading'] = window.heading.text()
        result['a']['times'] = window.times.text()
        window.after.click()
        result['a']['after_label'] = window.after.text()
    save()
    wait_for(lambda: not held.running, lambda: after_a(held))


def after_a(held):
    result['a'].update(stopped=now(), completed=len(held.completed), window_left=window_of(held) is not None,
                       status=panel().status.text(), files=sorted(p.name for p in (out / 'a').glob('*.exr')))
    save()
    later(3000, case_b)


# ---- B: MoonRay with XPU2, Cancel ----
def case_b():
    try:
        from moonray_modo.animation import Sequence
        held = Sequence(panel(), str(out / 'b'), 1, 6, 24.0, None, step=1, prefix='frame', missing=False, export_as=None,
                        digits=4, engine='xpu2', keep_environment=False, through=None, premultiplied=None)
        result['b']['started'] = now()
        start(held)
        result['b']['window_on_start'] = window_of(held) is not None
        wait_for(lambda: len(held.completed) >= 1, lambda: press_cancel(held), limit=600)
    except Exception:
        result['errors'].append('b: ' + traceback.format_exc())
        finish()


def press_cancel(held):
    window = window_of(held)
    result['b']['done_when_pressed'] = len(held.completed)
    if window is None:
        result['errors'].append('b: no window')
        finish()
        return

    def answer():
        asked = QtWidgets.QApplication.activeModalWidget()
        if isinstance(asked, QtWidgets.QMessageBox):
            asked.grab().save(str(out / 'question.png'))
            result['b']['question'] = asked.informativeText()
            for button in asked.buttons():
                if button.text() == 'Cancel Animation':
                    button.click()
                    return
        result['errors'].append('b: no question to answer')
    window.grab().save(str(out / 'window-b.png'))
    result['b']['heading'] = window.heading.text()
    later(800, answer)
    window.cancel.click()
    result['b'].update(stopped=now(), running=held.running, completed=len(held.completed), window_left=window_of(held) is not None,
                       status=panel().status.text(), files=sorted(p.name for p in (out / 'b').glob('*.exr')))
    try:
        record = next((out / 'b').glob('*.json'))
        result['b']['record_status'] = json.loads(record.read_text(encoding='utf-8')).get('status')
    except Exception:
        result['errors'].append('b record: ' + traceback.format_exc())
    save()
    later(2000, finish)


def finish():
    save()
    later(1000, lambda: lx.eval('!app.quit'))


def begin(tries=0):
    p = panel()
    if p is None:
        if tries < 60:
            later(1000, lambda: begin(tries + 1))
        return
    try:
        p.preferences.set('xpu2/renderer', 'xpu2')
    except Exception:
        result['errors'].append('prefs: ' + traceback.format_exc())
    case_a()


try:
    scene = modo.Scene()
    scene.renderItem.channel('resX').set(320)
    scene.renderItem.channel('resY').set(180)
    mesh = scene.addMesh('Cube')
    lx.eval('select.item {%s} set' % mesh.id)
    lx.eval('tool.set prim.cube on')
    lx.eval('tool.reset')
    lx.eval('tool.doApply')
    lx.eval('tool.set prim.cube off')
    camera = scene.renderCamera
    lx.eval('select.item {%s} set' % camera.id)
    for channel, v in (('pos.X', 1.5), ('pos.Y', 1.2), ('pos.Z', 2.5), ('rot.X', -20.0), ('rot.Y', 30.0)):
        lx.eval('transform.channel %s %s' % (channel, v))
    from moonray_modo import properties
    stored = dict(properties.scene_settings())
    stored['samples'] = 2
    properties.write(scene.renderItem, stored)
    lx.eval('moonray.open')
except Exception:
    result['errors'].append('setup: ' + traceback.format_exc())
save()
later(6000, begin)

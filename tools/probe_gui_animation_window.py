# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: the Render Animation window once the animation is over (the user, 2026-12-21: "when animation completes there's
no way for the dialogue to close. it stays open even if you press cancel. so there should be a button which changes
Cancel to OK"). A cube; a 2-frame Render Animation with each engine (MoonRay XPU2, MoonLightIPR, PROBE_ENGINES), the
window answered as the user would. After each: every Render Animation window still shown, with its heading, its button's
words and whether it is enabled; then its button pressed, and whether the window is gone. Writes
test-results/animation-window/report.json; Modo then quits."""
import json
import os
import pathlib
import shutil
import traceback

import lx
import modo
from PySide2 import QtCore, QtWidgets

OUT = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\animation-window')
shutil.rmtree(str(OUT), ignore_errors=True)
OUT.mkdir(parents=True, exist_ok=True)
# (engine, what is done): a fresh sequence; the same prefix again, overwritten when asked; a 3-frame one canceled after
# its first frame (as the window's Cancel, confirmed, does).
RUNS = [('xpu2', 'fresh'), ('moonlightipr', 'fresh'), ('xpu2', 'overwrite'), ('xpu2', 'cancel')]
if os.environ.get('PROBE_ENGINES'):
    RUNS = [(engine, 'fresh') for engine in os.environ['PROBE_ENGINES'].split(',')]
result = {'runs': [], 'errors': []}
held = {}


def save():
    (OUT / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def later(ms, step):
    def run():
        try:
            step()
        except Exception:
            result['errors'].append(getattr(step, '__name__', 'step') + ': ' + traceback.format_exc())
            finish()
        save()
    QtCore.QTimer.singleShot(int(ms), run)


def build():
    scene = modo.Scene()
    mesh = scene.addMesh('Box')
    lx.eval('select.item {%s} set' % mesh.id)
    lx.eval('tool.set prim.cube on')
    lx.eval('tool.reset')
    lx.eval('tool.doApply')
    lx.eval('tool.set prim.cube off')
    scene.renderCamera.position.set((0.0, 0.0, 4.0))
    render = scene.renderItem
    for name, value in (('resX', 160), ('resY', 120), ('first', 1), ('last', 2)):
        render.channel(name).set(value)
    lx.eval('moonray.page preview')
    later(5000, next_engine)


def panel():
    from moonray_modo.panel import live_panels
    return next(iter(live_panels()))


def windows():
    return [w for w in QtWidgets.QApplication.topLevelWidgets() if isinstance(w, QtWidgets.QDialog)
            and w.windowTitle() == 'Render Animation' and w.isVisible()]


def next_engine():
    p = held['panel'] = panel()
    if not RUNS:
        finish()
        return
    engine, kind = RUNS.pop(0)
    held['engine'], held['kind'] = engine, kind
    prefix = engine + ('cancel' if kind == 'cancel' else '')
    last = 3 if kind == 'cancel' else 2
    from moonray_modo import output_dialog
    real = output_dialog.AnimationDialog

    class Answered(real):
        def exec_(self):
            self.folder.setText(str(OUT / engine))
            self.prefix.setText(prefix)
            self.first.setValue(1)
            self.last.setValue(last)
            self.missing.setChecked(False)
            self.engine.setCurrentIndex(self.engine.findData(engine))
            self.type.setCurrentIndex(max(0, self.type.findData(None)))
            return True
    output_dialog.AnimationDialog = Answered
    if kind == 'overwrite':
        held['asked'] = None
        QtCore.QTimer.singleShot(1500, answer_overwrite)
    try:
        p.render_animation()
    finally:
        output_dialog.AnimationDialog = real
    held['tries'] = 0
    later(2000, wait_done)


def answer_overwrite():
    """The overwrite question, read and answered Overwrite, as the user would."""
    for box in QtWidgets.QApplication.topLevelWidgets():
        if isinstance(box, QtWidgets.QMessageBox) and box.isVisible() and box.text().startswith('A sequence named'):
            held['asked'] = {'text': box.text(), 'detail': box.informativeText(), 'buttons': [b.text() for b in box.buttons()]}
            next(b for b in box.buttons() if b.text() == 'Overwrite').click()
            return
    held['asked'] = 'no question shown'


def wait_done():
    p = held['panel']
    held['tries'] += 1
    sequence = getattr(p, 'sequence', None)
    if held.get('kind') == 'cancel' and sequence is not None and getattr(sequence, 'running', False):
        from moonray_modo import animation_progress
        watch = getattr(sequence, '_progress_watch', None)
        if watch is not None and watch.done >= 1 and not held.get('canceled'):
            # Cancel pressed and confirmed in the window (animation_progress.Window.ask_cancel).
            held['canceled'] = True
            animation_progress.cancel(sequence)
    if sequence is not None and getattr(sequence, 'running', False) and held['tries'] < 600:
        later(500, wait_done)
        return
    later(1500, look)


def look():
    p = held['panel']
    shown = windows()
    run = {'engine': held['engine'], 'kind': held['kind'], 'asked': held.get('asked'), 'status': p.status.text(),
           'files': sorted(f.name for f in (OUT / held['engine']).iterdir()) if (OUT / held['engine']).is_dir() else [],
           'windows': [{'heading': w.heading.text(), 'button': w.cancel.text(), 'enabled': w.cancel.isEnabled(),
                        'line': w.now.text(), 'times': w.times.text(), 'over': getattr(w, 'over', None)} for w in shown]}
    result['runs'].append(run)
    for w in shown:
        w.cancel.click()
    later(1500, lambda: (run.update(after_press=len(windows())), later(500, next_engine)))


def finish():
    if held.get('finished'):
        return
    held['finished'] = True
    result['done'] = True
    save()
    QtCore.QTimer.singleShot(1500, lambda: lx.eval('!app.quit'))


try:
    build()
except Exception:
    result['errors'].append('build: ' + traceback.format_exc())
    finish()
save()

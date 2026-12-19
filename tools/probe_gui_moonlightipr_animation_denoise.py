# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test (a 0.6.3.4.1 report, 2026-12-19: "Animation stopped (MoonLightIPR) frame 1: MoonLightIPR sent no
denoised picture"): Render Animation with MoonLightIPR as its engine and the Denoiser on (OptiX), frames 1-2 of a new
scene with a moving cube, once for each preview engine in MOONRAY_PROBE_PREVIEW_ENGINES (comma separated, else
'moonlightipr,moonray,moonray_ls'): the preview window set to it first, then Render Animation asked for MoonLightIPR.
Records for each the status the animation ended with, the frames written, what the buffer list showed and the session's
view. Writes test-results/moonlightipr-animation-denoise/report.json."""
import json
import os
import pathlib
import shutil
import traceback
import lx
import modo
from PySide2 import QtCore, QtWidgets

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results/moonlightipr-animation-denoise'
shutil.rmtree(out, ignore_errors=True)
(out / 'frames').mkdir(parents=True, exist_ok=True)
result = {'runs': {}}
held = {'to do': [e for e in (os.environ.get('MOONRAY_PROBE_PREVIEW_ENGINES') or 'moonlightipr,moonray,moonray_ls').split(',') if e]}


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str))


def guarded(step):
    def run():
        try:
            step()
        except Exception:
            result.setdefault('errors', []).append(step.__name__ + ': ' + traceback.format_exc())
            result['done'] = True
        save()
    return run


def later(ms, step):
    QtCore.QTimer.singleShot(ms, guarded(step))


def setup():
    scene = modo.Scene()
    mesh = scene.addMesh('Mover')
    lx.eval('select.item {%s} set' % mesh.id)
    lx.eval('tool.set prim.cube on')
    lx.eval('tool.reset')
    for axis, value in (('cenX', 0), ('cenY', 0), ('cenZ', 0), ('sizeX', .5), ('sizeY', .5), ('sizeZ', .5)):
        lx.eval('tool.attr prim.cube %s %s' % (axis, value))
    lx.eval('tool.doApply')
    lx.eval('tool.set prim.cube off')
    fps = float(scene.fps)
    position = modo.LocatorSuperType(mesh).position
    position.x.set(-1.0, time=1 / fps, key=True)
    position.x.set(1.0, time=2 / fps, key=True)
    render = scene.renderItem
    for name, value in (('first', 1), ('last', 2), ('step', 1), ('resX', 320), ('resY', 180)):
        render.channel(name).set(value)
    modo.LocatorSuperType(scene.renderCamera).position.set((0, 0, 4))
    modo.LocatorSuperType(scene.renderCamera).rotation.set((0, 0, 0))
    scene.addItem('sunLight')
    lx.eval('moonray.page preview')
    later(3000, begin)


def begin():
    from moonray_modo.panel import Panel
    panel = next(widget for widget in QtWidgets.QApplication.allWidgets() if isinstance(widget, Panel))
    held['panel'] = panel
    panel._store(denoising=dict(panel._settings_values()['denoising'], engine='optix', final=True))
    result['denoiser_on'] = panel._denoiser_on()
    next_run()


def next_run():
    if not held['to do']:
        held['panel']._store(denoising=dict(held['panel']._settings_values()['denoising'], engine='off'))
        result['done'] = True
        save()
        return
    engine = held['to do'].pop(0)
    panel = held['panel']
    held['engine'] = engine
    index = panel.preview_engine.findData(engine)
    entry = result['runs'][engine] = {'offered': index >= 0}
    if index < 0:
        later(100, next_run)
        return
    panel.preview_engine.setCurrentIndex(index)
    entry['preview_engine'] = panel.preview_engine.currentData()
    later(1500, ask)


def ask():
    panel = held['panel']
    engine = held['engine']
    from moonray_modo import output_dialog
    real = output_dialog.AnimationDialog

    class Answered(real):
        def exec_(self):
            self.folder.setText(str(out / 'frames'))
            self.prefix.setText(engine)
            self.digits.setValue(3)
            self.first.setValue(1)
            self.last.setValue(2)
            self.engine.setCurrentIndex(self.engine.findData('moonlightipr'))
            result['runs'][engine]['dialog_engine'] = self.engine.currentData()
            return True
    output_dialog.AnimationDialog = Answered
    try:
        panel.render_animation()
    finally:
        output_dialog.AnimationDialog = real
    result['runs'][engine]['sequence'] = type(panel.sequence).__name__ if panel.sequence is not None else None
    watch(240 * 4)


def watch(tries):
    panel = held['panel']
    entry = result['runs'][held['engine']]
    session = getattr(panel.renderer, 'moonlightipr', None)
    entry.setdefault('buffers seen', [])
    shown = panel.buffer.currentData()
    if not entry['buffers seen'] or entry['buffers seen'][-1] != shown:
        entry['buffers seen'].append(shown)
    entry['renderer moonlightipr_denoises'] = getattr(panel.renderer, 'moonlightipr_denoises', None)
    entry['session denoised_view'] = getattr(session, 'denoised_view', None)
    if panel.sequence is not None and getattr(panel.sequence, 'running', False) and tries > 0:
        later(250, lambda: watch(tries - 1))
        return
    entry['status'] = panel.status.text()
    entry['files'] = sorted(p.name for p in (out / 'frames').iterdir() if p.name.startswith(held['engine'] + '.'))
    (out / ('render-log-%s.txt' % held['engine'])).write_text(panel.renderer.log[-20000:], encoding='utf-8', errors='replace')
    later(1000, next_run)


# Here, in the script's own command: Modo refuses a scene's edits from a timer.
guarded(setup)()

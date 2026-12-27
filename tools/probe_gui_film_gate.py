# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test of dwVintageCamera's Lock film gate: Modo's viewport looking through the camera with the lock off and
on (36 x 24 mm, 56 x 56 mm), its gate drawn as the frame around what renders (test-results/film-gate-gui/<n>.png), and what
the preview window says it renders and rendered: its label, and the picture's size."""
import json
import pathlib
import traceback
import lx
import modo
from PySide2 import QtCore, QtWidgets

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\film-gate-gui')
out.mkdir(parents=True, exist_ok=True)
result = {'steps': {}}


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def panel():
    for widget in QtWidgets.QApplication.allWidgets():
        if type(widget).__name__ == 'PreviewPanel' or hasattr(widget, '_planned_size'):
            return widget


def picture(label):
    def grab():
        QtWidgets.QApplication.processEvents()
        shown = sorted((w for w in QtWidgets.QApplication.topLevelWidgets() if w.isVisible()), key=lambda w: -w.width() * w.height())
        if shown:
            shown[0].grab().save(str(out / (label + '.png')))
        held = panel()
        result['steps'][label] = {'camera': {c: camera.channel(c).get() for c in ('resOverride', 'resX', 'resY', 'apertureY')},
                                  'planned': held and list(held._planned_size()), 'words': [w.text() for w in held.findChildren(QtWidgets.QLabel) if ' x ' in w.text()] if held else None}
        save()
    return grab


def through():
    lx.eval('select.drop item')
    lx.eval('view3d.projection cam')
    lx.eval('view3d.cameraItem {%s}' % camera.id)


def given(item, **values):
    """Channels set as a hand sets them: by command (from a timer Modo takes no other way)."""
    def step():
        for key, value in values.items():
            lx.eval('!item.channel %s %s item:{%s}' % (key, value, item.id))
    return step


def film(**values):
    return given(camera, **{'mr_' + key: value for key, value in values.items()})


def run(steps, index=0):
    if index >= len(steps):
        save()
        lx.eval('!app.quit')
        return
    function, wait = steps[index]
    try:
        function()
    except Exception:
        result.setdefault('errors', []).append(traceback.format_exc())
    save()
    QtCore.QTimer.singleShot(wait, lambda: run(steps, index + 1))


try:
    scene = modo.Scene()
    scene.renderItem.channel('resX').set(1920), scene.renderItem.channel('resY').set(1080)
    lx.eval('item.create mesh')
    lx.eval('tool.set prim.cube on')
    lx.eval('tool.apply')
    lx.eval('tool.set prim.cube off')
    lx.eval('moonray.entity.add VintageCamera')
    camera = scene.selected[-1]
    lx.eval('transform.channel pos.Z 4.0')
    camera.channel('mr_modo_render_camera').set(1)
    lx.eval('render.camera {%s}' % camera.id)
except Exception:
    result['error'] = traceback.format_exc()
save()
QtCore.QTimer.singleShot(6000, lambda: run([
    (through, 3000), (picture('1-off'), 1500), (film(modo_lock_gate=1), 3000), (picture('2-36x24'), 1500),
    (film(film_width_aperture=56.0, modo_film_height=56.0), 3000), (picture('3-56x56'), 1500),
    (given(scene.renderItem, resX=1280), 3000), (picture('4-width-1280'), 1500),
    (film(modo_lock_gate=0), 3000), (picture('5-off-again'), 1500)]))

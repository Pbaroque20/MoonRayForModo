# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: an environment picture turned by dragging its Texture Locator's Rotation Y under XPU2 RT (a tester, 2026-12-21:
"It doesn't pick up the changes when dragging, but when entering values they are used ... Same goes for when using
the transform tool of the texture locator"). A shiny ball before an HDRI laid Spherical on Modo's environment
(PROBE_HDRI); the preview on MoonRay (XPU2) with RT on and Follow drags on (on this panel alone). The rotation dragged
from 0 to 120 degrees with the mouse button held (interaction.dragging), let go, the picture let settle; then typed 0
and typed 120. The picture after the drag should be the typed 120's, not 0's (tools/check_env_rotate_drag.py does the
sums from report.json). PROBE_ENGINE: moonray (default) or moonlightipr. Writes test-results/env-rotate-drag/; Modo
then quits."""
import json
import math
import os
import pathlib
import shutil
import time
import traceback

import lx
import modo
from PySide2 import QtCore

OUT = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\env-rotate-drag')
shutil.rmtree(str(OUT), ignore_errors=True)
OUT.mkdir(parents=True, exist_ok=True)
HDRI = os.environ.get('PROBE_HDRI') or r'C:\Users\Raphael Tobar\MoonRayForModo\downloads\user-scenes\raspberry\Raspberry_Scene\imported_images\Studio_Setup_5_REAL2.hdr'
ENGINE = os.environ.get('PROBE_ENGINE') or 'moonray'
SETTLE = float(os.environ.get('PROBE_SETTLE') or 20)
result = {'steps': [], 'errors': [], 'engine': ENGINE}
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
    mesh = scene.addMesh('Ball')
    lx.eval('select.item {%s} set' % mesh.id)
    lx.eval('tool.set prim.sphere on')
    lx.eval('tool.reset')
    for axis in ('sizeX', 'sizeY', 'sizeZ'):
        lx.eval('!tool.attr prim.sphere %s 0.6' % axis)
    lx.eval('tool.doApply')
    lx.eval('tool.set prim.sphere off')
    lx.eval('select.item {%s} set' % mesh.id)
    before = {m.id for m in scene.items('advancedMaterial')}
    lx.eval('poly.setMaterial {ball}')
    for material in [m for m in scene.items('advancedMaterial') if m.id not in before]:
        for axis in 'RGB':
            material.channel('diffCol.' + axis).set(0.05)
        material.channel('reflAmt').set(0.9)
        material.channel('specAmt').set(0.9)
        material.channel('rough').set(0.05)
    # The HDRI on Modo's environment, Environment Color, laid Spherical, as the tester's carpentry shop.
    lx.eval('clip.addStill {%s}' % HDRI)
    clip = next(iter(scene.items('videoStill')))
    environment = next(iter(scene.items('environment')))
    lx.eval('select.item {%s} set' % environment.id)
    lx.eval('!!texture.new clip:{%s}' % clip.id)
    made = next(iter(scene.items('imageMap')))
    lx.eval('!!texture.parent {%s} 1 item:{%s}' % (environment.id, made.id))
    lx.eval('item.channel effect envColor item:{%s}' % made.id)
    locator = next(i for i in made.itemGraph('shadeLoc').forward() if i.type == 'txtrLocator')
    lx.eval('item.channel projType spherical item:{%s}' % locator.id)
    held['locator'] = locator
    # Its rotation item made now (at load: Modo refuses channel writes from a timer), as one turned before would have it.
    rotation = modo.LocatorSuperType(locator).rotation
    rotation.set((0.0, 0.0, 0.0))
    held['rotation_item'] = rotation.id
    camera = scene.renderCamera
    camera.position.set((0.0, 0.0, 3.0))
    camera.rotation.set((0.0, 0.0, 0.0), degrees=True)
    scene.renderItem.channel('resX').set(320)
    scene.renderItem.channel('resY').set(240)
    lx.eval('moonray.page preview')
    later(6000, start)


def panel():
    from moonray_modo.panel import live_panels
    return next(iter(live_panels()))


def start():
    p = held['panel'] = panel()
    # Follow drags on for this panel alone (the preference is in the registry the user's Modo reads).
    p._xpu2_drags = lambda: True
    p._ipr_drags = lambda: True
    p.preview_engine.setCurrentIndex(p.preview_engine.findData(ENGINE))
    if not p.rt.isChecked():
        p.rt.click()
    held['began'] = time.monotonic()
    later(SETTLE * 1000, lambda: (observe('start 0'), later(200, drag)))


def turn(degrees):
    """Rotation Y set by Modo's own command, as the Properties slider sets it (a channel written directly from a timer
    is refused). The command reads the value in degrees, as the slider shows it."""
    lx.eval('item.channel rot.Y %r item:{%s}' % (float(degrees), held['rotation_item']))


def drag():
    """Rotation Y dragged 0 to 120 with the mouse button held, as the Properties slider or the Transform tool does."""
    from moonray_modo import interaction
    p = held['panel']
    p._drag_steps = {}
    original = interaction.dragging
    interaction.dragging = lambda: True
    values = [20, 40, 60, 80, 100, 120]
    for n, value in enumerate(values):
        QtCore.QTimer.singleShot(200 * n, lambda v=value: turn(v))

    def release():
        interaction.dragging = original
        result['drag_counts'] = dict(getattr(p, '_drag_steps', None) or {})
    QtCore.QTimer.singleShot(200 * len(values) + 300, release)
    later(200 * len(values) + 300 + SETTLE * 1000, lambda: (observe('after drag to 120'), later(200, typed_zero)))


def typed_zero():
    turn(0)
    later(SETTLE * 1000, lambda: (observe('typed 0'), later(200, typed_120)))


def typed_120():
    turn(120)
    later(SETTLE * 1000, lambda: (observe('typed 120'), finish()))


def signature(image):
    w, h = image.width(), image.height()
    cells = []
    for j in range(16):
        for i in range(16):
            total, n = 0.0, 0
            for y in range(int(j * h / 16), int((j + 1) * h / 16), 2):
                for x in range(int(i * w / 16), int((i + 1) * w / 16), 2):
                    c = image.pixelColor(x, y)
                    total += (c.red() + c.green() + c.blue()) / 3.0
                    n += 1
            cells.append(round(total / max(n, 1), 1))
    return cells


def observe(label):
    p = held['panel']
    image = p.preview.image
    image.save(str(OUT / ('%d-%s.png' % (len(result['steps']), label.replace(' ', '_')))))
    rotation = modo.LocatorSuperType(held['locator']).rotation
    result['steps'].append({'step': label, 'seconds': round(time.monotonic() - held['began'], 1), 'status': p.status.text(),
                            'rotation_y': round(math.degrees(rotation.y.get()), 2), 'signature': signature(image)})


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

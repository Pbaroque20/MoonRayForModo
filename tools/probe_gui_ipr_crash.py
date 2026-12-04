# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Reproduces the crashes reported 2026-11-29: with realtime on (MoonRay, XPU2 or MoonLightIPR) Modo crashed on a light
converted to a MoonRay light (right click, moonray.light.convert), a Shader Tree layer's effect switched (roughness to
bump), the render camera switched, and items selected and hidden as the Scene Outliner does. With no realtime running
it did not crash.

    $env:MOONRAY_CRASH_ENGINE = 'moonlightipr'   # moonray, xpu2 or moonlightipr
    python tools/launch_gui_probe.py probe_gui_ipr_crash.py --timeout 600

Each step is written to test-results/ipr-crash/steps-<engine>.txt (flushed) before it is taken: after a crash, the last
line is the step Modo crashed in. Steps repeat ROUNDS times, STEP_MS apart, after realtime has drawn its first picture."""
import os
import pathlib
import time
import traceback

import lx
import modo
from PySide2 import QtCore

ENGINE = os.environ.get('MOONRAY_CRASH_ENGINE', 'moonlightipr')
ROUNDS = int(os.environ.get('MOONRAY_CRASH_ROUNDS', '4'))
STEP_MS = int(os.environ.get('MOONRAY_CRASH_STEP_MS', '1500'))
OUT = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\ipr-crash')
OUT.mkdir(parents=True, exist_ok=True)
LOG = open(OUT / ('steps-%s.txt' % ENGINE), 'w', encoding='utf-8')
SETUP = {'moonray': ('moonray', 'xpu'), 'xpu2': ('moonray', 'xpu2'), 'moonlightipr': ('moonlightipr', None)}
held = {}


def note(text):
    LOG.write('%s %s\n' % (time.strftime('%H:%M:%S'), text))
    LOG.flush()
    os.fsync(LOG.fileno())


def panel():
    from moonray_modo.panel import live_panels
    panels = live_panels()
    return panels[0] if panels else None


def later(ms, call):
    def run():
        try:
            call()
        except Exception:
            note('EXCEPTION ' + traceback.format_exc().replace('\n', ' | ')[-1200:])
    QtCore.QTimer.singleShot(int(ms), run)


def setup():
    if os.environ.get('MOONRAY_CRASH_SCENE'):
        # A real scene (the tester's): its own items edited, a box, layer, lights and camera added where it has none.
        lx.eval('scene.open {%s} normal' % os.environ['MOONRAY_CRASH_SCENE'])
        note('opened %s' % os.environ['MOONRAY_CRASH_SCENE'])
    scene = modo.Scene()
    cube = scene.addMesh('Box')
    lx.eval('select.item {%s} set' % cube.id)
    with cube.geometry as g:
        v = [g.vertices.new((x, y, z)) for x in (-0.5, 0.5) for y in (0.0, 1.0) for z in (-0.5, 0.5)]
        for f in ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)):
            g.polygons.new([v[i] for i in f])
    # A Shader Tree layer whose effect is switched: a Noise on the material's roughness.
    shader_root = next(iter(scene.items('polyRender')))
    lx.eval('item.create noise')
    held['layer'] = scene.selected[0].id
    lx.eval('texture.parent {%s} %d item:{%s}' % (shader_root.id, len(shader_root.children()), held['layer']))
    scene.item(held['layer']).channel('effect').set('rough')
    # Lights: an area light (converted) and a point light; a second camera.
    lx.eval('item.create areaLight')
    held['area'] = scene.selected[0].id
    lx.eval('item.create pointLight')
    held['point'] = scene.selected[0].id
    held['cam1'] = scene.renderCamera.id
    lx.eval('item.create camera')
    held['cam2'] = scene.selected[0].id
    scene.item(held['cam2']).position.set((2.0, 2.0, 4.0))
    held['box'] = cube.id
    note('setup done')
    lx.eval('moonray.page preview')
    later(4000, start)


def start():
    p = panel()
    if p is None:
        note('no preview panel yet')
        later(2000, start)
        return
    engine, renderer = SETUP[ENGINE]
    if renderer is not None:
        p.preferences.set('xpu2/renderer', renderer)
    p.preview_engine.setCurrentIndex(p.preview_engine.findData(engine))
    if not p.rt.isChecked():
        p.rt.click()
    note('realtime on, engine %s' % ENGINE)
    held['round'] = 0
    later(10000, step)


def steps():
    scene = modo.Scene()
    out = [
        ('select the box (Outliner)', lambda: lx.eval('select.item {%s} set' % held['box'])),
        ('switch the layer effect roughness -> bump', lambda: lx.eval('item.channel effect bump item:{%s}' % held['layer'])),
        ('switch the layer effect bump -> roughness', lambda: lx.eval('item.channel effect rough item:{%s}' % held['layer'])),
        ('render camera -> second camera', lambda: lx.eval('render.camera {%s}' % held['cam2'])),
        ('render camera -> first camera', lambda: lx.eval('render.camera {%s}' % held['cam1'])),
        ('hide the box (Outliner eye)', lambda: lx.eval('item.channel visible off item:{%s}' % held['box'])),
        ('show the box (Outliner eye)', lambda: lx.eval('item.channel visible default item:{%s}' % held['box'])),
    ]
    if held['round'] == 0:
        # Converted once: the area light becomes a MoonRay Rect Light (a new item).
        out.insert(1, ('convert the area light to a MoonRay light', convert))
    return out


def convert():
    lx.eval('select.item {%s} set' % held['area'])
    lx.eval('moonray.light.convert')


def step():
    queue = held.setdefault('queue', [])
    if not queue:
        if held['round'] >= ROUNDS:
            note('all steps done without a crash')
            LOG.close()
            QtCore.QTimer.singleShot(1500, lambda: lx.eval('!app.quit'))
            return
        queue.extend(steps())
        held['round'] += 1
    name, call = queue.pop(0)
    p = panel()
    # The preview's own line: realtime really rendering (a status of "Render unavailable" is a failure of its own).
    note('round %d: %s   [preview: %s]' % (held['round'], name, p.status.text()[:120] if p is not None else 'no panel'))
    try:
        call()
        note('  done')
    except Exception:
        note('  EXCEPTION ' + traceback.format_exc().replace('\n', ' | ')[-800:])
    later(STEP_MS, step)


try:
    setup()
except Exception:
    note('setup EXCEPTION ' + traceback.format_exc().replace('\n', ' | '))

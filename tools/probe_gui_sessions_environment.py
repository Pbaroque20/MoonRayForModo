# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test: does having every kind of MoonRay session loaded at once lose a new scene's environment (a tester,
2026-12-15: after a larger scene, every later scene rendered without its environment until Modo restarted)? The kit's
session safeguard (panel._fresh_engines_for_scene) is switched off, as in 0.6.3.4. MOONRAY_PROBE_SCENE (the tester's
kitchen) opened and rendered in XPU2, then in MoonLightIPR (both sessions left loaded); the material editor opened on
one of its materials, its live preview running; then a new scene, a sphere in it, rendered in XPU2 and in MoonLightIPR.
Each step: the picture and its brightness, what the reading found of the environment, the sessions running, the Render
Log's Safeguard lines. test-results/sessions-environment/<MOONRAY_PROBE_TAG>/report.json, then Modo quits."""
import json
import os
import pathlib
import time
import traceback
import lx
import modo
from PySide2 import QtCore, QtGui

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\sessions-environment') / os.environ.get('MOONRAY_PROBE_TAG', 'run')
out.mkdir(parents=True, exist_ok=True)
WAIT = float(os.environ.get('MOONRAY_PROBE_WAIT', '30'))
T0 = time.perf_counter()
result = {'phase': 'start', 'readings': [], 'steps': [], 'errors': []}
held = {}


def now():
    return round(time.perf_counter() - T0, 1)


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def panel_widget():
    from moonray_modo.panel import live_panels
    return next(iter(live_panels()), None)


def sessions():
    """The MoonRay processes running now, by what they are."""
    found = {}
    try:
        import subprocess
        listing = subprocess.run(['tasklist', '/fo', 'csv', '/nh'], stdout=subprocess.PIPE, text=True, timeout=30,
                                 creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout
        for line in listing.splitlines():
            name = line.split(',')[0].strip('"').lower()
            if name in ('moonray.exe', 'moonray_xpu2.exe', 'moonlightipr_session.exe'):
                found[name] = found.get(name, 0) + 1
    except Exception as exc:
        found['error'] = str(exc)
    return found


def hook(panel):
    from moonray_modo import host
    snapshot = host.snapshot

    def watched(*a, **k):
        scene = snapshot(*a, **k)
        result['readings'].append({'at': now(), 'phase': result['phase'],
                                   'environments': [(e.get('kind'), e.get('name'), e.get('intensity')) for e in scene.get('environments') or []],
                                   'warnings': list(scene.get('warnings') or [])[:6]})
        save()
        return scene
    host.snapshot = watched
    # As 0.6.3.4: the loaded sessions kept across scenes (the safeguard off).
    panel._fresh_engines_for_scene = lambda: None


def picture(name):
    panel = panel_widget()
    entry = {'at': now(), 'phase': result['phase'], 'sessions': sessions()}
    try:
        image = panel.preview.image
        if image is not None and not image.isNull():
            image.save(str(out / (name + '.png')))
            small = image.scaled(64, 36)
            values = [QtGui.qGray(small.pixel(x, y)) for x in range(small.width()) for y in range(small.height())]
            entry['brightness'] = round(sum(values) / len(values), 1)
            # The picture's top row: the background, what the camera sees of the environment.
            entry['background'] = round(sum(QtGui.qGray(small.pixel(x, 0)) for x in range(small.width())) / small.width(), 1)
        log = getattr(panel.renderer, 'log', '') or ''
        entry['safeguards'] = [line[:200] for line in log.splitlines() if 'Safeguard' in line]
    except Exception:
        entry['error'] = traceback.format_exc()
    result['steps'].append(dict(entry, name=name))
    save()


def render(phase, engine, then):
    def go():
        result['phase'] = phase
        try:
            panel = panel_widget()
            panel.preview_engine.setCurrentIndex(panel.preview_engine.findData(engine))
            if panel.rt.isChecked():
                panel.rt.click()
            panel.start_render()
        except Exception:
            result['errors'].append(phase + ': ' + traceback.format_exc())
        save()

        def done():
            picture(phase.replace(' ', '-'))
            try:
                panel_widget().stop()
            except Exception:
                pass
            QtCore.QTimer.singleShot(3000, then)
        QtCore.QTimer.singleShot(int(WAIT * 1000), done)
    return go


def material_editor(then):
    def go():
        result['phase'] = 'material editor'
        try:
            from moonray_modo.node_editor import Editor
            scene = modo.Scene()
            material = next(iter(scene.items('advancedMaterial')), None)
            held['editor'] = Editor(material)
            held['editor'].show()
            result['editor'] = {'material': material.name if material else None,
                                'live': bool(getattr(getattr(held['editor'], 'material_preview', None), 'live', None)
                                             and held['editor'].material_preview.live.isChecked())}
        except Exception:
            result['errors'].append('material editor: ' + traceback.format_exc())
        save()

        def after():
            result['editor_sessions'] = sessions()
            save()
            then()
        QtCore.QTimer.singleShot(int(WAIT * 1000), after)
    return go


def new_scene(then):
    def go():
        result['phase'] = 'new scene'
        try:
            lx.eval('!!scene.new')
            lx.eval('item.create mesh')
            lx.eval('tool.set prim.sphere on')
            lx.eval('tool.reset')
            lx.eval('tool.doApply')
            lx.eval('tool.set prim.sphere off 0')
        except Exception:
            result['errors'].append('new scene: ' + traceback.format_exc())
        save()
        QtCore.QTimer.singleShot(3000, then)
    return go


def finish():
    result['phase'] = 'end'
    result['end_sessions'] = sessions()
    save()
    QtCore.QTimer.singleShot(1000, lambda: lx.eval('!app.quit'))


def begin(tries=0):
    panel = panel_widget()
    if panel is None:
        if tries < 60:
            QtCore.QTimer.singleShot(1000, lambda: begin(tries + 1))
        return
    try:
        hook(panel)
        panel.preferences.set('xpu2/renderer', 'xpu2')
    except Exception:
        result['errors'].append('hook: ' + traceback.format_exc())
    chain = finish
    chain = render('new scene MoonLightIPR', 'moonlightipr', chain)
    chain = render('new scene XPU2', 'moonray', chain)
    chain = new_scene(chain)
    chain = material_editor(chain)
    chain = render('kitchen MoonLightIPR', 'moonlightipr', chain)
    chain = render('kitchen XPU2', 'moonray', chain)
    chain()


try:
    lx.eval('!!scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    lx.eval('moonray.open')
except Exception:
    result['error_open'] = traceback.format_exc()
save()
QtCore.QTimer.singleShot(8000, begin)

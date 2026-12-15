# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test (tools/launch_gui_probe.py): realtime switched on again, and the Texture Manager opened, keep the
reading realtime holds (panel._followed_reading, _scene_now; the user, 2026-12-15: "it should read it once").
MOONRAY_PROBE_SCENE is opened and MoonLightIPR's RT switched on; once its picture is up: the Texture Manager opened
(closed at once), RT off, the render camera moved, RT on again, and RT off and on with nothing changed. Each reading of
Modo's scene (host.snapshot) is written down with whether the meshes were kept, how long it took and the phase it fell
in. test-results/rt-on-again/<MOONRAY_PROBE_TAG>/report.json, then Modo quits."""
import json
import os
import pathlib
import time
import traceback
import lx
import modo
from PySide2 import QtCore, QtWidgets

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\rt-on-again') / os.environ.get('MOONRAY_PROBE_TAG', 'run')
out.mkdir(parents=True, exist_ok=True)
GAP = float(os.environ.get('MOONRAY_PROBE_GAP', '10'))
T0 = time.perf_counter()
result = {'readings': [], 'statuses': [], 'phase': 'open'}


def now():
    return round(time.perf_counter() - T0, 3)


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def panel_widget():
    from moonray_modo.panel import live_panels
    return next(iter(live_panels()), None)


def hook(panel):
    from moonray_modo import host
    snapshot = host.snapshot

    def watched(*a, **k):
        began = time.perf_counter()
        try:
            return snapshot(*a, **k)
        finally:
            result['readings'].append({'at': now(), 'phase': result['phase'], 'meshes_kept': k.get('reuse_geometry') is not None,
                                       'seconds': round(time.perf_counter() - began, 3)})
            save()
    host.snapshot = watched
    said = panel.status.setText

    def setText(text, said=said):
        if 'Reading' in str(text):
            result['statuses'].append([now(), result['phase'], str(text)[:80]])
        return said(text)
    panel.status.setText = setText
    from moonray_modo import texture_manager_dialog
    texture_manager_dialog.TextureManager.exec_ = lambda self: QtWidgets.QDialog.Rejected
    # Each time the session says the camera read an On demand texture finer than it was given (take_demand: True).
    from moonray_modo import moonlightipr_textures
    take = moonlightipr_textures.take_demand

    def taken(values):
        grown = take(values)
        if grown:
            result.setdefault('demands', []).append([now(), result['phase']])
        return grown
    moonlightipr_textures.take_demand = taken

    def looked():
        # Right after the panel took the demand up (_texture_demand, connected first): why it was or was not sent again.
        try:
            from moonray_modo.interaction import dragging
            kept = getattr(panel, '_kept_capture', None)
            result.setdefault('demand_state', []).append({
                'at': now(), 'following': panel._following, 'engine': panel._engine(), 'dragging': dragging(),
                'unchanged': panel._unchanged_scene() is not None, 'kept': kept is not None,
                'full': panel.changes.full, 'items': sorted(panel.changes.items)[:4],
                'key_same': panel._capture_key() == getattr(panel, '_kept_key', None),
                'motion_steps': bool((kept or {}).get('motion_steps')), 'blurred': panel._preview_blurred(),
                'grown': getattr(panel, '_texture_grown', 0)})
        except Exception:
            result.setdefault('errors', []).append('looked: ' + traceback.format_exc())
        save()
    panel.renderer.texture_demand.connect(looked)
    submit = panel.renderer.submit

    def sent(scene, *a, **k):
        result.setdefault('sent', []).append([now(), result['phase'], (scene or {}).get('_texture_grown')])
        return submit(scene, *a, **k)
    panel.renderer.submit = sent


def step(name, action, then):
    def run():
        result['phase'] = name
        try:
            action()
        except Exception:
            result.setdefault('errors', []).append(name + ': ' + traceback.format_exc())
        save()
        QtCore.QTimer.singleShot(int(GAP * 1000), then)
    return run


def rt(on):
    panel = panel_widget()
    if panel.rt.isChecked() != on:
        panel.rt.click()


def move_camera():
    camera = modo.Scene().renderCamera
    lx.eval('select.item {%s} set' % camera.id)
    lx.eval('transform.channel pos.X %s' % (float(lx.eval('transform.channel pos.X ?')) + 0.05))


def finish():
    result['phase'] = 'end'
    try:
        rt(False)
    except Exception:
        pass
    save()
    lx.eval('!app.quit')


def begin(tries=0):
    panel = panel_widget()
    if panel is None:
        if tries < 60:
            QtCore.QTimer.singleShot(1000, lambda: begin(tries + 1))
        return
    try:
        hook(panel)
        panel.preview_engine.setCurrentIndex(panel.preview_engine.findData('moonlightipr'))
        QtWidgets.QApplication.processEvents()
        # tools/watch_readings.py as well, where asked: why each reading was made (FULL, WHY, TOLD).
        if os.environ.get('MOONRAY_PROBE_WATCH'):
            folder = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\readings')
            before = set(folder.glob('live-*.log')) if folder.exists() else set()
            lx.eval('@"%s"' % os.environ['MOONRAY_PROBE_WATCH'])
            made = sorted(set(folder.glob('live-*.log')) - before)
            result['watch_log'] = str(made[-1]) if made else None
    except Exception:
        result['error'] = traceback.format_exc()
    chain = finish
    chain = step('rt on, nothing changed', lambda: rt(True), chain)
    chain = step('rt off again', lambda: rt(False), chain)
    chain = step('rt on after the move', lambda: rt(True), chain)
    chain = step('camera moved, rt off', move_camera, chain)
    chain = step('rt off', lambda: rt(False), chain)
    chain = step('texture manager', lambda: panel_widget()._texture_manager(), chain)
    first = step('rt on first', lambda: rt(True), chain)
    QtCore.QTimer.singleShot(0, first)
    # The first picture of a heavy scene takes a while: the next steps wait for it.
    global GAP
    GAP = max(GAP, 5.0)


try:
    lx.eval('!!scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    lx.eval('moonray.open')
except Exception:
    result['error_open'] = traceback.format_exc()
save()
QtCore.QTimer.singleShot(8000, begin)

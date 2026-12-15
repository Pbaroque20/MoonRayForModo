# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test (tools/launch_gui_probe.py, a test profile): every reading of Modo's scene the preview makes, and
why (the user, 2026-12-15: "in moonlightIPR, why does it read modo's scene graph several times? it should read it once").
MOONRAY_PROBE_SCENE is opened (its dialogs answered as Modo's defaults would), the preview's engine MOONRAY_PROBE_ENGINE
(moonlightipr) with RT on; then, each MOONRAY_PROBE_GAP seconds apart: an edit of a light's colour, and a move of the
render camera. Every host.snapshot (whole, or with meshes kept) and every "Reading Modo's scene graph" status is written
down with its time, how long it took, what it was asked (evaluated geometry, meshes kept) and the panel's functions that
asked for it. test-results/readings/<MOONRAY_PROBE_TAG>/report.json, then Modo quits."""
import json
import os
import pathlib
import time
import traceback
import lx
import modo
from PySide2 import QtCore, QtWidgets

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\readings') / os.environ.get('MOONRAY_PROBE_TAG', 'run')
out.mkdir(parents=True, exist_ok=True)
GAP = float(os.environ.get('MOONRAY_PROBE_GAP', '12'))
T0 = time.perf_counter()
result = {'readings': [], 'status': [], 'phases': {}, 'submits': []}


def now():
    return round(time.perf_counter() - T0, 3)


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def panel_widget():
    from moonray_modo.panel import live_panels
    return next(iter(live_panels()), None)


def callers():
    import inspect
    names = []
    for frame in inspect.stack()[2:30]:
        if 'moonray_modo' in frame.filename.replace('\\', '/'):
            names.append('%s.%s' % (pathlib.Path(frame.filename).stem, frame.function))
    return names[:10]


def hook():
    from moonray_modo import host
    snapshot = host.snapshot

    def watched(*a, **k):
        began = time.perf_counter()
        entry = {'at': now(), 'evaluated': k.get('evaluated_geometry'), 'meshes_kept': k.get('reuse_geometry') is not None,
                 'callers': callers()}
        try:
            return snapshot(*a, **k)
        finally:
            entry['seconds'] = round(time.perf_counter() - began, 3)
            result['readings'].append(entry)
            save()
    host.snapshot = watched


def begin(tries=0):
    panel = panel_widget()
    if panel is None:
        if tries < 60:
            QtCore.QTimer.singleShot(1000, lambda: begin(tries + 1))
        return
    try:
        hook()
        original = panel.status.setText

        def said(text, original=original):
            if 'Reading' in str(text) or 'reading' in str(text):
                result['status'].append([now(), str(text)[:120]])
            return original(text)
        panel.status.setText = said
        submit = panel.renderer.submit

        def counted(*a, **k):
            result['submits'].append([now(), callers()[:4]])
            return submit(*a, **k)
        panel.renderer.submit = counted
        engine = os.environ.get('MOONRAY_PROBE_ENGINE', 'moonlightipr')
        panel.preview_engine.setCurrentIndex(panel.preview_engine.findData(engine))
        QtWidgets.QApplication.processEvents()
        result['phases']['rt_on'] = now()
        if not panel.rt.isChecked():
            panel.rt.click()
    except Exception:
        result['error'] = traceback.format_exc()
    save()
    QtCore.QTimer.singleShot(int(GAP * 2000), edit)


def edit():
    try:
        result['phases']['edit'] = now()
        light = next(iter(modo.Scene().items('sunLight') or modo.Scene().items('areaLight') or modo.Scene().items('light', superType=True)), None)
        if light is not None:
            lx.eval('select.item {%s} set' % light.id)
            lx.eval('item.channel radiance %s' % (float(light.channel('radiance').get()) * 1.01))
            result['edited'] = light.name
    except Exception:
        result.setdefault('errors', []).append(traceback.format_exc())
    save()
    QtCore.QTimer.singleShot(int(GAP * 1000), move)


def move():
    try:
        result['phases']['move'] = now()
        camera = modo.Scene().renderCamera
        lx.eval('select.item {%s} set' % camera.id)
        lx.eval('transform.channel pos.X %s' % (float(lx.eval('transform.channel pos.X ?')) + 0.05))
    except Exception:
        result.setdefault('errors', []).append(traceback.format_exc())
    save()
    QtCore.QTimer.singleShot(int(GAP * 1000), finish)


def finish():
    result['phases']['end'] = now()
    try:
        panel_widget().stop()
    except Exception:
        pass
    save()
    lx.eval('!app.quit')


try:
    lx.eval('!!scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    lx.eval('moonray.open')
except Exception:
    result['error_open'] = traceback.format_exc()
save()
QtCore.QTimer.singleShot(8000, begin)

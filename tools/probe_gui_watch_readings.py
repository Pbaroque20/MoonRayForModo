# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test (tools/launch_gui_probe.py): tools/watch_readings.py started as the artist starts it, from Modo's
command line (@"<file>"), with the preview open and MoonLightIPR's RT on in an empty scene; a light added and the
camera moved; then run again to stop. Writes test-results/readings/watch-probe.json (the log it made, and any error)."""
import json
import pathlib
import traceback
import lx
from PySide2 import QtCore

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\readings')
out.mkdir(parents=True, exist_ok=True)
WATCH = r'C:\Users\Raphael Tobar\MoonRayForModo\tools\watch_readings.py'
result = {}


def save():
    (out / 'watch-probe.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def panel_widget():
    from moonray_modo.panel import live_panels
    return next(iter(live_panels()), None)


def begin():
    try:
        panel = panel_widget()
        panel.preview_engine.setCurrentIndex(panel.preview_engine.findData('moonlightipr'))
        if not panel.rt.isChecked():
            panel.rt.click()
        before = set(out.glob('live-*.log'))
        lx.eval('@"%s"' % WATCH)
        made = sorted(set(out.glob('live-*.log')) - before)
        result['log'] = str(made[-1]) if made else None
    except Exception:
        result['error_start'] = traceback.format_exc()
    save()
    QtCore.QTimer.singleShot(8000, edit)


def edit():
    try:
        lx.eval('item.create sunLight')
        QtCore.QTimer.singleShot(6000, move)
    except Exception:
        result['error_edit'] = traceback.format_exc()
        save()


def move():
    try:
        import modo
        camera = modo.Scene().renderCamera
        lx.eval('select.item {%s} set' % camera.id)
        lx.eval('transform.channel pos.X 0.3')
    except Exception:
        result['error_move'] = traceback.format_exc()
    QtCore.QTimer.singleShot(6000, stop)


def stop():
    try:
        lx.eval('@"%s"' % WATCH)
        if result.get('log'):
            result['lines'] = pathlib.Path(result['log']).read_text(encoding='utf-8').splitlines()
    except Exception:
        result['error_stop'] = traceback.format_exc()
    save()
    lx.eval('!app.quit')


try:
    lx.eval('moonray.open')
except Exception:
    result['error_open'] = traceback.format_exc()
save()
QtCore.QTimer.singleShot(8000, begin)

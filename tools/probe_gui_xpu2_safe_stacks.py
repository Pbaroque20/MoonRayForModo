# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: XPU2 started again with safe GPU stacks after one of its GPU programs failed (a tester's RTX 4090: CUDA error 719
in two scenes, 2026-12-21). Launched with XPU2_TEST_STACK_BYTES=1024 in the environment, the first XPU2 has a
continuation stack too small, and its first launch fails for real (CUDA error 700 or 719); the kit should start XPU2 again
with XPU2_SAFE_STACKS=1 (with which the test stack gives way) rather than leave the preview to MoonRay XPU. A shiny ball,
the preview on MoonRay (XPU2) with RT on. After PROBE_SETTLE seconds (default 90): whether safe stacks are on, whether
XPU2 kept the preview (the session's xpu2_refused), the notices, and the report Report a Problem would make (its setup,
and XPU2's own last lines). Writes test-results/xpu2-safe-stacks-gui/report.json; Modo then quits."""
import json
import os
import pathlib
import shutil
import time
import traceback

import lx
import modo
from PySide2 import QtCore

OUT = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\xpu2-safe-stacks-gui')
shutil.rmtree(str(OUT), ignore_errors=True)
OUT.mkdir(parents=True, exist_ok=True)
SETTLE = float(os.environ.get('PROBE_SETTLE') or 90)
result = {'errors': [], 'test_stack': os.environ.get('XPU2_TEST_STACK_BYTES'), 'looks': []}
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
    p.preview_engine.setCurrentIndex(p.preview_engine.findData('moonray'))
    if not p.rt.isChecked():
        p.rt.click()
    held['began'] = time.monotonic()
    for k in range(1, 7):
        later(SETTLE * 1000 * k / 6, look)
    later(SETTLE * 1000 + 500, finish)


def look():
    from moonray_modo import native
    p = held['panel']
    session = getattr(p.renderer, 'session', None)
    result['looks'].append({'at': round(time.monotonic() - held['began'], 1), 'safe_stacks': native.xpu2_safe_stacks(),
                            'xpu2_active': getattr(session, 'xpu2_active', None), 'xpu2_refused': getattr(session, 'xpu2_refused', None),
                            'notices': p.warnings.toPlainText()[-600:] if hasattr(p, 'warnings') else None})


def finish():
    if held.get('finished'):
        return
    held['finished'] = True
    try:
        from moonray_modo import engine_report, terminal
        p = held.get('panel')
        reason, rows, render_log, terminal_text = engine_report.gather(p)
        result['report_reason'] = reason
        result['report_setup'] = rows
        result['xpu2_lines'] = engine_report.xpu2_text(terminal.entries())
    except Exception:
        result['errors'].append('report: ' + traceback.format_exc())
    save()
    QtCore.QTimer.singleShot(1500, lambda: lx.eval('!app.quit'))


try:
    build()
except Exception:
    result['errors'].append('build: ' + traceback.format_exc())
    save()
    lx.eval('!app.quit')

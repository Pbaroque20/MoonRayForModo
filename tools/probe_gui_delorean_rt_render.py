# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test (tools/launch_gui_probe.py): RT, then the Render button, on a heavy scene. A 0.6.3.4 tester's
DeLorean (2026-12-20): "rendered fine in RT but broke several times when using the render button, complaining about too
big textures"; "XPU2 left this scene to MoonRay XPU: CUDA error 719"; "Prepared geometry budget: 275 MB ... of 256 MB".
MOONRAY_PROBE_SCENE is opened and the preview set to MoonRay with XPU2 rendering it; RT is switched on for
MOONRAY_PROBE_RT_SECONDS (60), switched off, and the Render button pressed, the render followed for
MOONRAY_PROBE_RENDER_SECONDS (240). MOONRAY_PROBE_HOG (a program holding MOONRAY_PROBE_HOG_GB of RAM until a file is
gone) is started as RT is switched off, so the Render button finds the machine as short of RAM as the tester's was
(12.4 GB free), and let go at the end. Every 5 s: the machine's free RAM and the status line. At the end the MoonRay
Terminal whole: test-results/delorean-rt-render/<MOONRAY_PROBE_TAG>/report.json and terminal.txt, then Modo quits."""
import ctypes
import json
import os
import pathlib
import time
import traceback
import lx
from PySide2 import QtCore

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\delorean-rt-render') / os.environ.get('MOONRAY_PROBE_TAG', 'run')
out.mkdir(parents=True, exist_ok=True)
RT_SECONDS = float(os.environ.get('MOONRAY_PROBE_RT_SECONDS', '60'))
RENDER_SECONDS = float(os.environ.get('MOONRAY_PROBE_RENDER_SECONDS', '240'))
T0 = time.perf_counter()
result = {'phase': 'open', 'samples': [], 'errors': []}
held = {}


class MemoryStatus(ctypes.Structure):
    _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong), ('ullTotalPhys', ctypes.c_ulonglong),
                ('ullAvailPhys', ctypes.c_ulonglong), ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong),
                ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong), ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]


def free_gb():
    status = MemoryStatus()
    status.dwLength = ctypes.sizeof(MemoryStatus)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return round(status.ullAvailPhys / (1 << 30), 2)


def now():
    return round(time.perf_counter() - T0, 1)


def panel():
    from moonray_modo.panel import live_panels
    return next(iter(live_panels()), None)


def save():
    try:
        from moonray_modo import engine_report, terminal
        (out / 'terminal.txt').write_text(engine_report.terminal_text(terminal.entries(), most=100000), encoding='utf-8')
        p = panel()
        if p is not None:
            renderer = getattr(p, 'renderer', None)
            result['render_log_tail'] = ((getattr(renderer, 'log', '') or '') + (getattr(renderer, 'backend_log', '') or ''))[-4000:]
            result['failure'] = str(getattr(p, '_failure', None))
    except Exception:
        result['errors'].append('save: ' + traceback.format_exc())
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def sample():
    p = panel()
    result['samples'].append([now(), result['phase'], free_gb(), p.status.text()[:160] if p is not None else None])


def later(ms, call):
    QtCore.QTimer.singleShot(int(ms), call)


def follow(seconds, then):
    """Samples every 5 s for seconds, then then()."""
    held['until'] = time.perf_counter() + seconds

    def tick():
        try:
            sample()
            save()
        except Exception:
            result['errors'].append('tick: ' + traceback.format_exc())
        if time.perf_counter() < held['until']:
            later(5000, tick)
        else:
            then()
    tick()


def finish():
    result['phase'] = 'end'
    try:
        if held.get('flag') and os.path.exists(held['flag']):
            os.remove(held['flag'])
    except Exception:
        result['errors'].append('hog: ' + traceback.format_exc())
    try:
        p = panel()
        if p is not None and p.rt.isChecked():
            p.rt.setChecked(False)
    except Exception:
        pass
    sample()
    save()
    later(3000, lambda: lx.eval('!app.quit'))


def render():
    result['phase'] = 'render'
    try:
        p = panel()
        result['render_pressed'] = now()
        p.start.click()
    except Exception:
        result['errors'].append('render: ' + traceback.format_exc())
    follow(RENDER_SECONDS, finish)


def rt_off():
    result['phase'] = 'rt off'
    try:
        p = panel()
        if p.rt.isChecked():
            p.rt.setChecked(False)
        hog = os.environ.get('MOONRAY_PROBE_HOG')
        if hog:
            import subprocess
            held['flag'] = str(out / 'hog.flag')
            open(held['flag'], 'w').close()
            subprocess.Popen([hog, os.environ.get('MOONRAY_PROBE_HOG_GB', '20'), held['flag']], creationflags=0x08000000)
            result['hog_started'] = now()
    except Exception:
        result['errors'].append('rt off: ' + traceback.format_exc())
    follow(20 if os.environ.get('MOONRAY_PROBE_HOG') else 8, render)


def configure(tries=0):
    p = panel()
    if p is None:
        if tries < 90:
            later(1000, lambda: configure(tries + 1))
        else:
            result['errors'].append('no preview window')
            finish()
        return
    try:
        p.preferences.set('xpu2/renderer', 'xpu2')
        p.preview_engine.setCurrentIndex(p.preview_engine.findData('moonray'))
        result['phase'] = 'rt'
        result['rt_on'] = now()
        if not p.rt.isChecked():
            p.rt.setChecked(True)
    except Exception:
        result['errors'].append('configure: ' + traceback.format_exc())
    follow(RT_SECONDS, rt_off)


try:
    result['free_before_open'] = free_gb()
    lx.eval('!!scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    result['free_after_open'] = free_gb()
    result['opened'] = now()
    lx.eval('moonray.open')
except Exception:
    result['errors'].append('open: ' + traceback.format_exc())
save()
later(8000, configure)

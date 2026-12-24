# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test: Rhea's first picture after XPU2 RT (the user, 2026-12-15, on the P-51 with clouds: "Rhea seems to
hang where the radiance cache doesn't solve or switch to phase two", "the learning percentage accumulates but there's no
visible change"). MOONRAY_PROBE_SCENE opened; XPU2 RT on with XPU2's own engine for MOONRAY_PROBE_FIRST seconds (as
the video, 0 to start with Rhea at once); RT off, the RT engine set to Rhea, RT on again, watched MOONRAY_PROBE_WATCH
seconds; then the render camera turned (MOONRAY_PROBE_TURN degrees about Y) and watched as long again. Every 2 s the
preview's picture is saved (pic-<seconds>.png) with the status line; the session's lines about Rhea, its frames and
anything that went wrong are kept. test-results/rhea/learning/<MOONRAY_PROBE_TAG>/report.json, then Modo quits (the
probe's test preferences put back)."""
import json
import os
import pathlib
import time
import traceback
import lx
import modo
from PySide2 import QtCore, QtWidgets

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\rhea\learning') / os.environ.get('MOONRAY_PROBE_TAG', 'run')
out.mkdir(parents=True, exist_ok=True)
FIRST = float(os.environ.get('MOONRAY_PROBE_FIRST', '20'))
WATCH = float(os.environ.get('MOONRAY_PROBE_WATCH', '30'))
TURN = float(os.environ.get('MOONRAY_PROBE_TURN', '25'))
T0 = time.perf_counter()
result = {'phase': 'open', 'session': [], 'shots': [], 'phases': {}}
held = {'kept': {}, 'hooked': set()}


def now():
    return round(time.perf_counter() - T0, 2)


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def panel_widget():
    from moonray_modo.panel import live_panels
    return next(iter(live_panels()), None)


def phase(name):
    result['phase'] = name
    result['phases'][name] = now()
    save()


def hook_session():
    # Each session the renderer makes (a new one for Rhea's engine): its lines heard.
    panel = panel_widget()
    session = getattr(panel.renderer, 'session', None) if panel else None
    if session is not None and id(session) not in held['hooked']:
        held['hooked'].add(id(session))
        words = ('Rhea', 'rhea', 'radiance cache', 'realtime by', 'frames by', 'APPLIED', 'DONE', 'FALLBACK', 'exception', 'failed')

        def heard(text, label=len(held['hooked'])):
            for line in str(text).splitlines():
                if any(w in line for w in words):
                    result['session'].append([now(), result['phase'], label, line.strip()[:260]])
        session.output.connect(heard)
    QtCore.QTimer.singleShot(250, hook_session)


def shoot():
    panel = panel_widget()
    if panel is not None and result['phase'] not in ('open', 'end'):
        try:
            image = panel.preview.image
            name = 'pic-%06.1f.png' % now()
            if image is not None and not image.isNull():
                image.save(str(out / name))
            else:
                name = None
            result['shots'].append([now(), result['phase'], name, panel.status.text()[:120], panel.image_info.text()[:80] if hasattr(panel, 'image_info') else ''])
        except Exception:
            result.setdefault('errors', []).append('shoot: ' + traceback.format_exc())
        save()
    if result['phase'] != 'end':
        QtCore.QTimer.singleShot(2000, shoot)


def rt(on):
    panel = panel_widget()
    if panel.rt.isChecked() != on:
        panel.rt.click()


def add_cloud():
    """MOONRAY_PROBE_VDB: a MoonRay VdbGeometry of that file, put behind the meshes as the camera sees them (a cloud behind
    the plane, as in the tester's scene, whose clouds are not on this computer), MOONRAY_PROBE_VDB_SCALE its size."""
    path = os.environ.get('MOONRAY_PROBE_VDB')
    if not path:
        return
    scene = modo.Scene()
    camera = scene.renderCamera
    where = lambda item: [float(v) for v in lx.eval('query sceneservice item.worldPos ? {%s}' % item.id)]
    eye = where(camera)
    meshes = [where(m) for m in scene.items('mesh')]
    target = [sum(p[k] for p in meshes) / len(meshes) for k in range(3)] if meshes else [0.0, 0.0, 0.0]
    away = [target[k] + 0.8 * (target[k] - eye[k]) for k in range(3)]
    lx.eval('moonray.entity.add VdbGeometry')
    cloud = scene.selected[-1]
    lx.eval('item.channel mr_model {%s} item:%s' % (path, cloud.id))
    for axis, value in zip('XYZ', away):
        lx.eval('transform.channel pos.%s %s' % (axis, value))
    size = os.environ.get('MOONRAY_PROBE_VDB_SCALE')
    if size:
        for axis in 'XYZ':
            lx.eval('transform.channel scl.%s %s' % (axis, size))
    result['cloud'] = {'item': cloud.name, 'type': cloud.type, 'at': away, 'eye': eye, 'target': target}


def begin(tries=0):
    panel = panel_widget()
    if panel is None:
        if tries < 60:
            QtCore.QTimer.singleShot(1000, lambda: begin(tries + 1))
        return
    try:
        add_cloud()
    except Exception:
        result['error_cloud'] = traceback.format_exc()
    try:
        store = panel.preferences.store
        for key in ('xpu2/rt_engine', 'xpu2/renderer', 'xpu2/follow_drags', 'xpu2/rhea_style'):
            held['kept'][key] = store.value(key)
        panel.preferences.set('xpu2/renderer', 'xpu2')
        # MOONRAY_PROBE_RHEA_STYLE (live, blend = Hybrid, vanilla = Radiance projection, vector) and MOONRAY_PROBE_FOLLOW_DRAGS=1, as a
        # tester had them (the video of 2026-12-15).
        if os.environ.get('MOONRAY_PROBE_RHEA_STYLE'):
            panel.preferences.set('xpu2/rhea_style', os.environ['MOONRAY_PROBE_RHEA_STYLE'])
        panel.preferences.set('xpu2/follow_drags', os.environ.get('MOONRAY_PROBE_FOLLOW_DRAGS') == '1')
        # MOONRAY_PROBE_XPU2_RUNTIME: an XPU2 build to test (xpu2/interactive/build_session.py's runtime-xpu2), in place
        # of the kit's own, in this Modo alone.
        if os.environ.get('MOONRAY_PROBE_XPU2_RUNTIME'):
            from moonray_modo import native
            native.xpu2_runtime = lambda: pathlib.Path(os.environ['MOONRAY_PROBE_XPU2_RUNTIME'])
            result['xpu2_runtime'] = os.environ['MOONRAY_PROBE_XPU2_RUNTIME']
        # MOONRAY_PROBE_DEVICES (gpu, cpu, both): XPU2's devices as Device Management would leave them, in this Modo alone.
        if os.environ.get('MOONRAY_PROBE_DEVICES'):
            from moonray_modo import devices
            devices.mode = lambda: os.environ['MOONRAY_PROBE_DEVICES']
            result['devices'] = os.environ['MOONRAY_PROBE_DEVICES']
        result['preferences'] = {key: panel.preferences.get(key) for key in held['kept']}
        panel.preview_engine.setCurrentIndex(panel.preview_engine.findData('moonray'))
        QtWidgets.QApplication.processEvents()
        hook_session()
        shoot()
        if FIRST > 0:
            panel.preferences.set('xpu2/rt_engine', 'xpu2')
            phase('xpu2 rt')
            rt(True)
            QtCore.QTimer.singleShot(int(FIRST * 1000), to_rhea)
        else:
            panel.preferences.set('xpu2/rt_engine', 'rhea')
            phase('rhea')
            rt(True)
            QtCore.QTimer.singleShot(int(WATCH * 1000), turn)
    except Exception:
        result['error'] = traceback.format_exc()
        finish()


def to_rhea():
    try:
        phase('rt off')
        rt(False)
        panel = panel_widget()
        panel.preferences.set('xpu2/rt_engine', 'rhea')
        panel._preferences_changed()
    except Exception:
        result.setdefault('errors', []).append('to_rhea: ' + traceback.format_exc())

    def on():
        phase('rhea')
        try:
            rt(True)
        except Exception:
            result.setdefault('errors', []).append('rt on: ' + traceback.format_exc())
        QtCore.QTimer.singleShot(int(WATCH * 1000), turn)
    QtCore.QTimer.singleShot(3000, on)


def turn():
    try:
        phase('camera turned')
        camera = modo.Scene().renderCamera
        lx.eval('select.item {%s} set' % camera.id)
        lx.eval('transform.channel rot.Y %s' % (float(lx.eval('transform.channel rot.Y ?')) + TURN))
    except Exception:
        result.setdefault('errors', []).append('turn: ' + traceback.format_exc())
    QtCore.QTimer.singleShot(int(WATCH * 1000), finish)


def finish():
    phase('end')
    try:
        panel = panel_widget()
        rt(False)
        for key, value in held['kept'].items():
            if value is None:
                panel.preferences.store.remove(key)
            else:
                panel.preferences.store.setValue(key, value)
    except Exception:
        result.setdefault('errors', []).append('finish: ' + traceback.format_exc())
    save()
    QtCore.QTimer.singleShot(2000, lambda: lx.eval('!app.quit'))


try:
    lx.eval('!!scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    lx.eval('moonray.open')
except Exception:
    result['error_open'] = traceback.format_exc()
save()
QtCore.QTimer.singleShot(8000, begin)

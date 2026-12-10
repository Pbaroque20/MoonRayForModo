# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test: does an XPU2 preview by sampling generations end (status Done, the button back to Render) once
no cell samples any more?

PROBE_RDL_DOCUMENT names a document made by tools/check_rdl_import.py --documents (a MoonRay scene as MoonRay's
reader gave it, e.g. the asset library's contemporary_bathroom). It is imported into a new scene as the Asset Library's
import does, the preview window renders it with MoonRay XPU2, and every two seconds the window's status, button,
progress and rendering state are noted, until the render has ended or PROBE_MINUTES (8) have gone by; then it is
stopped if it still runs. Writes test-results/generations-end/report.json and terminal.txt (the MoonRay Terminal)."""
import json
import os
import pathlib
import time
import traceback
import lx
from PySide2 import QtCore, QtWidgets

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results/generations-end'
out.mkdir(parents=True, exist_ok=True)
document_path = os.environ.get('PROBE_RDL_DOCUMENT', '')
minutes = float(os.environ.get('PROBE_MINUTES', '8'))
result = {'document': document_path, 'steps': []}
held = {}


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str))
    try:
        from moonray_modo import terminal
        lines = []
        for serial, when, kind, source, text in terminal.entries():
            if text.startswith(('@@MODO_TILES', '@@MODO_WORKERS', '@@MODO_GPU_WORKERS', '@@MODO_PROGRESS')):
                continue
            lines.append('%8.3f %-7s %s: %s' % (when - held.get('wall', when), kind, source, text))
        (out / 'terminal.txt').write_text('\n'.join(lines), encoding='utf-8')
    except Exception:
        result.setdefault('errors', []).append('terminal: ' + traceback.format_exc())


def later(ms, step):
    def run():
        try:
            step()
        except Exception:
            result.setdefault('errors', []).append(step.__name__ + ': ' + traceback.format_exc())
            finish()
        save()
    QtCore.QTimer.singleShot(ms, run)


def state():
    panel = held['panel']
    session = panel.renderer.session
    bar = getattr(panel, 'render_progress', None)
    return {'t': round(time.monotonic() - held['began'], 1), 'rendering': panel._rendering, 'status': panel.status.text(),
            'button': panel.start.text(), 'progress': bar.value() if bar is not None else None,
            'progress_shown': bar.isVisible() if bar is not None else None, 'phase': getattr(panel.renderer, 'phase', None),
            'xpu2': getattr(session, 'xpu2_active', None), 'running': session.running() if session else None}


def import_scene():
    from moonray_modo import rdl_import
    lx.eval('!scene.new')
    began = time.monotonic()
    document = json.loads(pathlib.Path(document_path).read_text(encoding='utf-8'))
    data = rdl_import.plan(document, document['_path'])
    # As the import dialog applies it: in Modo's command, where items may be added.
    rdl_import.pending = dict(data, alone=False, progress=None)
    try:
        lx.eval('moonray.rdl.apply')
    finally:
        rdl_import.pending = None
    said = rdl_import.result or ''
    result['import'] = {'seconds': round(time.monotonic() - began, 1), 'said': said.splitlines()[:6]}
    # PROBE_XPU2_SAMPLING: the scene's XPU2 Sampling as JSON, e.g. {"samples": 256, "noise": 10} (scene_settings's
    # xpu2_generations), written as the Render Settings form writes it.
    wanted = json.loads(os.environ.get('PROBE_XPU2_SAMPLING') or '{}')
    if wanted:
        from moonray_modo import properties
        values = properties.scene_settings()
        values['xpu2_generations'] = dict(values.get('xpu2_generations') or {}, **wanted)
        lx.eval('moonray.sceneSettings {%s}' % properties.encode(values))
        result['xpu2_sampling'] = properties.scene_settings().get('xpu2_generations')
    lx.eval('moonray.page preview')
    later(5000, start)


def keep_scene():
    """The first whole scene the session hands its renderer, kept in out/scene (text, binary geometry, the renderer's
    environment and arguments), for running it again outside Modo (xpu2/interactive/session_harness.py)."""
    from moonray_modo import native, persistent
    kept = out / 'scene'
    kept.mkdir(exist_ok=True)
    write_scene, write_binary, launch = persistent.Session._write_scene, persistent.Session._write_binary, persistent.Session._launch

    def _write_scene(self, request, suffix, text, payload=None):
        if suffix == 'full' and not (kept / 'scene.rdla').exists():
            (kept / 'scene.rdla').write_bytes(payload if payload is not None else text.encode('utf-8'))
        return write_scene(self, request, suffix, text, payload)

    def _write_binary(self, request, payload, memory):
        if payload and not (kept / 'scene.rdlb').exists():
            (kept / 'scene.rdlb').write_bytes(payload)
        return write_binary(self, request, payload, memory)

    def _launch(self):
        launch(self)
        try:
            env = self.process.processEnvironment()
            (kept / 'launch.json').write_text(json.dumps({'program': self.process.program(), 'arguments': self.process.arguments(),
                                                          'environment': {k: env.value(k) for k in env.keys()}}, indent=1))
        except Exception:
            result.setdefault('errors', []).append('launch: ' + traceback.format_exc())

    persistent.Session._write_scene, persistent.Session._write_binary, persistent.Session._launch = _write_scene, _write_binary, _launch


def start():
    from moonray_modo.panel import Panel
    if os.environ.get('PROBE_SAVE_SCENE'):
        keep_scene()
    panel = held['panel'] = next(w for w in QtWidgets.QApplication.allWidgets() if isinstance(w, Panel))
    panel.preferences.set('xpu2/renderer', 'xpu2')
    panel.preferences.set('idle_release_minutes', 0)
    panel.preview_engine.setCurrentIndex(panel.preview_engine.findData('moonray'))
    result['steps'].append(dict(state(), step='before start'))
    held['started'] = time.monotonic()
    panel.start.click()
    later(2000, poll)


def poll():
    s = state()
    result['steps'].append(s)
    # Ended: not rendering, the button back to Render, twice running (a pass between two frames is not an end).
    ended = not s['rendering'] and s['button'] == 'Render'
    held['ended'] = held.get('ended', 0) + 1 if ended else 0
    if held['ended'] >= 2:
        result['outcome'] = 'ended'
        result['seconds'] = round(time.monotonic() - held['started'], 1)
        held['panel'].preview.image.save(str(out / 'ended.png'))
        finish()
        return
    if time.monotonic() - held['started'] > minutes * 60:
        result['outcome'] = 'still rendering after %g minutes' % minutes
        held['panel'].preview.image.save(str(out / 'still-rendering.png'))
        held['panel'].start.click()   # Stop
        later(20000, finish)
        return
    later(2000, poll)


def finish():
    if result.get('finished'):
        return
    result['finished'] = True
    if 'panel' in held:
        result['steps'].append(dict(state(), step='at the end'))
    save()
    QtCore.QTimer.singleShot(2000, lambda: lx.eval('!app.quit'))


try:
    held['began'] = time.monotonic()
    held['wall'] = time.time()
    later(3000, import_scene)
except Exception:
    result['errors'] = [traceback.format_exc()]
    finish()
save()

# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI test (the user, 2026-12-10: "on an animated scene on xpu2: rendered further for another 20 frames and stuck while
denoising"): the scene MOONRAY_PROBE_SCENE rendered by Render Animation with XPU2 at a small resolution (the user's ask),
denoised, as many frames as MOONRAY_PROBE_FRAMES (60). Every frame's time, status, GPU memory and the denoiser's
processes are recorded; where no frame finishes for MOONRAY_PROBE_STALL seconds (240), what was running then: the
renderer's post jobs, the session's last words, the processes. Writes test-results/anim-stall/."""
import json
import os
import pathlib
import shutil
import subprocess
import time
import traceback
import lx
import modo
from PySide2 import QtCore, QtWidgets

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results/anim-stall'
shutil.rmtree(out / 'frames', ignore_errors=True)
(out / 'frames').mkdir(parents=True, exist_ok=True)
for name in ('renderer-said.txt', 'report.json'):
    if (out / name).exists():
        (out / name).unlink()
result = {'frames': []}
held = {'last_count': 0, 'last_change': time.time(), 'start': time.time()}
FRAMES = int(os.environ.get('MOONRAY_PROBE_FRAMES', '60'))
STALL = float(os.environ.get('MOONRAY_PROBE_STALL', '240'))
# Small first (the user's ask); MOONRAY_PROBE_RES=1920x1080 for HD once the small run passes.
WIDTH, HEIGHT = (int(v) for v in os.environ.get('MOONRAY_PROBE_RES', '320x180').split('x'))


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str))


def guarded(step):
    def run():
        try:
            step()
        except Exception:
            result.setdefault('errors', []).append(step.__name__ + ': ' + traceback.format_exc())
            result['done'] = True
        save()
    return run


def later(ms, step):
    QtCore.QTimer.singleShot(ms, guarded(step))


def gpu_memory():
    try:
        r = subprocess.run(['nvidia-smi', '--query-gpu=memory.used,memory.total', '--format=csv,noheader,nounits'], capture_output=True, text=True,
                           timeout=10, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return r.stdout.strip()
    except Exception as exc:
        return str(exc)


def processes():
    try:
        r = subprocess.run(['tasklist', '/fo', 'csv', '/nh'], capture_output=True, text=True, timeout=20, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        wanted = ('denoise', 'moonray', 'oidn', 'optix', 'oiiotool', 'maketx')
        return [line for line in r.stdout.splitlines() if any(w in line.lower() for w in wanted)]
    except Exception as exc:
        return [str(exc)]


def setup():
    scene_path = os.environ['MOONRAY_PROBE_SCENE']
    lx.eval('scene.open {%s}' % scene_path)
    later(3000, configure)


def configure():
    scene = modo.Scene()
    render = scene.renderItem
    first, last = int(render.channel('first').get()), int(render.channel('last').get())
    result['scene range'] = (first, last, float(scene.fps))
    # The size the kit renders at (host.picture_size, which every reading asks), small: this scene's channels refuse
    # being set from a script, and the scene itself is left as it is.
    from moonray_modo import host
    result['scene picture size'] = host.picture_size(scene)
    host.picture_size = lambda scene, camera=None: (WIDTH, HEIGHT)
    result['rendered at'] = (WIDTH, HEIGHT)
    held['first'], held['last'] = first, min(last, first + FRAMES - 1)
    lx.eval('moonray.page preview')
    later(4000, open_window)


def find_panel():
    from moonray_modo.panel import Panel
    for widget in QtWidgets.QApplication.allWidgets():
        if isinstance(widget, Panel):
            return widget
    raise LookupError('no preview window')


def open_window():
    panel = held['panel'] = find_panel()
    from moonray_modo import native
    result['xpu2 chosen'] = native.xpu2()
    values = panel._settings_values()
    denoising = dict(values.get('denoising') or {})
    result['denoising as the scene had it'] = denoising
    if denoising.get('engine', 'off') == 'off':
        denoising['engine'] = os.environ.get('MOONRAY_PROBE_DENOISER', 'optix')
    denoising['final'] = True
    panel._store(denoising=denoising)
    result['denoising used'] = panel._settings_values().get('denoising')
    panel.preview_engine.setCurrentIndex(panel.preview_engine.findData('moonray'))
    later(3000, start_sequence)


def start_sequence():
    panel = held['panel']
    from moonray_modo import output_dialog
    real = output_dialog.AnimationDialog

    class Answered(real):
        def exec_(self):
            self.folder.setText(str(out / 'frames'))
            self.prefix.setText('frame')
            self.digits.setValue(4)
            self.first.setValue(held['first'])
            self.last.setValue(held['last'])
            # The window has no motion blur switch since 2026-12-16: the scene's Motion Blur decides.
            # XPU2, as the user rendered it (the window opens with what the scene last asked for).
            self.engine.setCurrentIndex(max(0, self.engine.findData('xpu2')))
            held['engine'] = self.engine.currentData()
            held['opened with'] = self.kept()
            return True
    output_dialog.AnimationDialog = Answered
    try:
        panel.render_animation()
    finally:
        output_dialog.AnimationDialog = real
    result['range'] = (held['first'], held['last'])
    result['engine'] = held.get('engine')
    panel.renderer.session.output.connect(said)
    held['start'] = held['last_change'] = time.time()
    later(2000, watch)


def said(text):
    with (out / 'renderer-said.txt').open('a', encoding='utf-8', errors='replace') as stream:
        for line in text.splitlines():
            if line.strip() and not line.startswith(('@@MODO_TILES', '@@MODO_WORKERS', '@@MODO_GPU_WORKERS', '@@MODO_SHARED', '@@MODO_PROGRESS', '@@MODO_BUCKET')):
                stream.write('%.1f %s\n' % (time.time() - held['start'], line[:300]))


def watch():
    panel = held['panel']
    sequence = panel.sequence
    now = time.time()
    count = len(sequence.completed) if sequence is not None else 0
    if count != held['last_count']:
        result['frames'].append({'done': count, 'seconds': round(now - held['start'], 1), 'status': panel.status.text(),
                                 'gpu memory (MiB used,total)': gpu_memory(), 'processes': processes()})
        held['last_count'], held['last_change'] = count, now
    result['status now'] = panel.status.text()
    running = sequence is not None and sequence.running
    if not running:
        result['ended'] = {'frames done': count, 'seconds': round(now - held['start'], 1), 'status': panel.status.text()}
        (out / 'render-log.txt').write_text(panel.renderer.log, encoding='utf-8', errors='replace')
        result['done'] = True
        return
    if now - held['last_change'] > STALL:
        renderer = panel.renderer
        result['stalled'] = {
            'frames done': count, 'seconds since last frame': round(now - held['last_change'], 1), 'status': panel.status.text(),
            'frame': getattr(sequence, 'frame', None), 'expected output': str(getattr(sequence, 'expected_output', None)),
            'post jobs left': [str(j)[:300] for j in (getattr(renderer, 'post_jobs', None) or [])],
            'process state': int(renderer.process.state()) if getattr(renderer, 'process', None) is not None else None,
            'process program': renderer.process.program() if getattr(renderer, 'process', None) is not None else None,
            'process arguments': list(renderer.process.arguments()) if getattr(renderer, 'process', None) is not None else None,
            'using session': getattr(renderer, 'using_session', None), 'active': {k: str(v)[:200] for k, v in (renderer.active or {}).items()} if getattr(renderer, 'active', None) else None,
            'gpu memory (MiB used,total)': gpu_memory(), 'processes': processes()}
        (out / 'render-log.txt').write_text(renderer.log, encoding='utf-8', errors='replace')
        result['done'] = True
        return
    save()
    later(2000, watch)


later(2000, setup)

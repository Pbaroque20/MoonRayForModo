# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A dwVintageFilter with the denoiser on, through the kit's Renderer outside Modo: the film over the denoised beauty
(denoised_filters; the user, 2026-12-22: "the denoiser shouldn't denoise that grain").

- A preview by MoonRay (one-shot, then MoonRay kept loaded): once the pass and its denoised beauty are kept, the Film
  buffer is made again over the denoised beauty (cached_filters): the same picture as modo_display_filters.exe run over
  that beauty here, and not the render's own (over the noise).
- A render to a file: the denoised file has the Film channels too, made over the denoised beauty.

Run with Modo's Python (PySide2):
  "C:\\Program Files\\Modo16.1v9\\modo\\resrc\\python3kit\\extra64\\python.exe" -S tools/check_denoised_filters_renderer.py <runtime>
with PYTHONHOME/PYTHONPATH as moonlight-dev-environment says; the runtime must have modo_display_filters.exe and
dwVintageFilter. Writes test-results/denoised-filters-renderer/."""
import os
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODO = pathlib.Path(r'C:\Program Files\Modo16.1v9\modo')
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QPA_PLATFORM_PLUGIN_PATH', str(MODO / 'qtplugins/platforms'))
for folder in (MODO, MODO / 'resrc/python3kit/extra64'):
    if folder.is_dir() and hasattr(os, 'add_dll_directory'):
        os.add_dll_directory(str(folder))
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))

from PySide2 import QtCore, QtGui  # noqa: E402

app = QtGui.QGuiApplication.instance() or QtGui.QGuiApplication([])
# Outside Modo there is no scene open: the renderer's look at which scene is current (scene_watch, which needs lx) finds none.
import types  # noqa: E402
watch = types.ModuleType('moonray_modo.scene_watch')
watch.current = lambda: (None, '')
watch.identity = lambda scene=None: None
sys.modules['moonray_modo.scene_watch'] = watch
import moonray_modo  # noqa: E402
moonray_modo.scene_watch = watch
from moonray_modo import denoised_filters, entities, native, rdla  # noqa: E402
# XPU2 as the kit beside the runtime holds it (the personal kit's runtime-xpu2), its GPU programs compiled already.
XPU2 = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else None
if XPU2 is not None:
    native.xpu2_runtime = lambda: XPU2
    native._XPU2_AVAILABLE[:] = []
from moonray_modo.display import values as display_values  # noqa: E402
from moonray_modo.render import Renderer  # noqa: E402

RUNTIME = pathlib.Path(sys.argv[1])
OUT = ROOT / 'test-results/denoised-filters-renderer'
shutil.rmtree(OUT, ignore_errors=True)
OUT.mkdir(parents=True)
FILM = {'identity': 'film1', 'name': 'Film', 'class': 'VintageFilter',
        'parameters': {'input': 'Beauty', 'grain': 0.12, 'halation': 1.0, 'stock': 1, 'grain_motion': 1, 'grain_period': 2}}
KEY = entities.filter_key(FILM)
W, H = 160, 90


def snapshot():
    return {'camera': {'matrix': rdla.IDENTITY, 'focal_mm': 35, 'film_mm': 24.0},
            'meshes': [{'name': 'tri', 'identity': 'tri', 'vertices': [[-1, -1, -3], [1, -1, -3], [0, 1, -3]], 'faces': [[0, 1, 2]], 'material': ''}],
            'frame': 7, 'entities': [dict(FILM)], 'denoising': {'engine': 'oidn_cpu'}, 'warnings': [],
            'display': display_values({}), 'preview_buffer': KEY, 'execution_mode': 'scalar'}


def run(args):
    done = subprocess.run([str(a) for a in args], env=native.environment(RUNTIME), capture_output=True, text=True, timeout=600,
                          creationflags=subprocess.CREATE_NO_WINDOW)
    if done.returncode:
        raise RuntimeError('%s failed: %s %s' % (args[0], done.stdout[-500:], done.stderr[-500:]))


def pixels(path, channels, name):
    target = OUT / (name + '.pfm')
    run([RUNTIME / 'oiiotool.exe', path, '--ch', channels, '-d', 'float', '-o', target])
    return target.read_bytes()


renderer = Renderer()
state = {'stage': 'preview', 'results': {}, 'failures': [], 'statuses': [], 'notices': [], 'polls': 0}
renderer.failed.connect(lambda message: (state['failures'].append(message), app.quit()))
renderer.status.connect(state['statuses'].append)
renderer.buffers.notice.connect(state['notices'].append)


def preview(persistent, mode='scalar'):
    state['stage'] = ('preview-xpu2' if mode == 'xpu' else 'preview-session') if persistent else 'preview'
    renderer.submit(dict(snapshot(), execution_mode=mode), str(RUNTIME), W, H, 4, 0.15, 0, persistent_preview=persistent)


def check_preview():
    """Waits for the frame's Film to be made over its denoised beauty, then compares."""
    frame = renderer.buffers.frame
    state['polls'] += 1
    if frame is None or 'denoised_filters' not in frame or renderer.buffers.films.job is not None:
        if state['polls'] > 300:
            state['failures'].append(state['stage'] + ': the Film was not made over the denoised beauty: ' + '; '.join(state['notices'][-3:]))
            app.quit()
            return
        QtCore.QTimer.singleShot(200, check_preview)
        return
    state['polls'] = 0
    name = state['stage']
    try:
        made = pixels(frame['files'][KEY], 'R,G,B', name + '-film')
        rendered = pixels(frame['rendered_filters'][KEY], 'R,G,B', name + '-rendered')
        jobs, targets = denoised_filters.steps(RUNTIME, snapshot(), W, H, frame['files']['denoised_beauty'], None, OUT, [KEY], None, name + '-again')
        for tool, args, _ in jobs:
            run([tool, *args])
        again = pixels(targets[KEY], 'R,G,B', name + '-again-film')
        state['results'][name] = {'film_is_over_denoised': made == again, 'differs_from_render': made != rendered,
                                  'notices': list(state['notices'][-3:])}
    except Exception as exc:
        state['failures'].append('%s: %s' % (name, exc))
        app.quit()
        return
    if name == 'preview':
        preview(True)
    elif name == 'preview-session' and XPU2 is not None and native.xpu2() and native.xpu2_shaders_compiled():
        state['xpu2_session'] = True
        preview(True, 'xpu')
    else:
        if name == 'preview-xpu2':
            # Rendered by XPU2 itself: chosen, and it did not leave the scene to MoonRay XPU. Being chosen alone was
            # taken for it at first, and XPU2, which had no dwVintageFilter, had never rendered one (2026-12-22).
            refused = getattr(renderer.session, 'xpu2_refused', None)
            state['results'][name]['xpu2_ran'] = bool(getattr(renderer.session, 'xpu2_active', False)) and not refused
            state['results'][name]['xpu2_refused'] = refused
        state['stage'] = 'saved'
        renderer.submit(snapshot(), str(RUNTIME), W, H, 4, 0.15, 0, output=str(OUT / 'shot.exr'))


def broken_steps(*args, **kwargs):
    """saved_steps whose filter scene is not there: the program fails, and the denoised file is kept without the film."""
    made = original_steps(*args, **kwargs)
    tool, arguments, result, fallback = made[0]
    return [(tool, [str(OUT / 'missing.rdla')] + list(arguments[1:]), result, fallback)] + made[1:]


original_steps = denoised_filters.saved_steps


def finished(output):
    if state['stage'].startswith('preview'):
        QtCore.QTimer.singleShot(200, check_preview)
        return
    if state['stage'] == 'saved-failing':
        sidecar = OUT / 'failing.denoised.exr'
        info = subprocess.run([str(RUNTIME / 'oiiotool.exe'), '--info', '-v', str(sidecar)], env=native.environment(RUNTIME),
                              capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW).stdout
        state['results']['saved-failing'] = {'channels': next((line.split(':', 1)[1].strip() for line in info.splitlines() if 'channel list' in line), ''),
                                             'said': any('not made over the denoised beauty' in line for line in state['statuses'])}
        denoised_filters.saved_steps = original_steps
        QtCore.QTimer.singleShot(500, app.quit)
        return
    try:
        sidecar = OUT / 'shot.denoised.exr'
        info = subprocess.run([str(RUNTIME / 'oiiotool.exe'), '--info', '-v', str(sidecar)], env=native.environment(RUNTIME),
                              capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW).stdout
        channels = next((line.split(':', 1)[1].strip() for line in info.splitlines() if 'channel list' in line), '')
        film = pixels(sidecar, 'Film.R,Film.G,Film.B', 'saved-film')
        rendered = pixels(OUT / 'shot.exr', 'Film.R,Film.G,Film.B', 'saved-rendered')
        state['results']['saved'] = {'channels': channels, 'differs_from_render': film != rendered}
    except Exception as exc:
        state['failures'].append('saved: %s' % exc)
        QtCore.QTimer.singleShot(500, app.quit)
        return
    state['stage'] = 'saved-failing'
    denoised_filters.saved_steps = broken_steps
    renderer.submit(snapshot(), str(RUNTIME), W, H, 4, 0.15, 0, output=str(OUT / 'failing.exr'))


renderer.finished.connect(finished)
QtCore.QTimer.singleShot(300000, lambda: (state['failures'].append('timed out in ' + state['stage']), app.quit()))
preview(False)
app.exec_()
renderer.close()
print('results:', state['results'])
if state['failures']:
    raise SystemExit('failed: ' + '; '.join(state['failures']) + '\n' + '\n'.join(state['statuses'][-6:]) + '\n' + renderer.log[-1500:])
bad = [name for name, held in state['results'].items() if name.startswith('preview') and not (held['film_is_over_denoised'] and held['differs_from_render'])]
saved = state['results'].get('saved', {})
failing = state['results'].get('saved-failing', {})
if (bad or not state['results'].get('preview-xpu2', {'xpu2_ran': XPU2 is None}).get('xpu2_ran') or 'Film.R' not in saved.get('channels', '') or not saved.get('differs_from_render')
        or failing.get('channels') != 'R, G, B' or not failing.get('said')):
    raise SystemExit('the film over the denoised beauty is wrong: %s' % state['results'])
print('Display filters over the denoised beauty: previews (MoonRay, kept loaded, XPU2), saved render and its fallback passed')

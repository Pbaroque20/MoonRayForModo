# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test: a render to a file with Save Checkpoints on, cut short and finished in another session of Modo.

Run it three times (PROBE_PHASE), each a session of Modo of its own, with the same MOONRAY_PROBE_OUT:
  cut    a scene with a cube is made; with the preview running the cube, the light, the material and the camera are edited, and the
         scene is saved; rendered to shot.exr with a checkpoint every six seconds, its renderer is killed PROBE_CUT seconds on, once
         a checkpoint is saved, as a crash or a power cut leaves it
  again  the scene opened from its file (which holds in four bytes what the session before held in eight) and rendered to the same
         file: it must go on from the checkpoint and leave nothing of it; then, the camera edited, a render to the same file begins
  whole  the same scene rendered to whole.exr in one go, to compare the two by (oiiotool shot.exr whole.exr --diff)
"again" with PROBE_CACHE=0 has the scene read from Modo anew, not as the Scene cache kept it, and with PROBE_FOCAL=35 on a copy of
what "cut" left it must be refused, naming the camera.
Writes <phase>.json: what the preview window said, how long it took and the renderer's words on what it took up. PROBE_SAMPLES (the
square root of the samples a pixel) and PROBE_SIZE make the render long enough to be cut."""
import json
import os
import pathlib
import time
import traceback
import lx
import modo
from PySide2 import QtCore

out = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\checkpoint')
out.mkdir(parents=True, exist_ok=True)
PHASE = os.environ.get('PROBE_PHASE', 'cut')
SAMPLES = int(os.environ.get('PROBE_SAMPLES', '24'))
WIDE = int(os.environ.get('PROBE_SIZE', '400'))
CUT = float(os.environ.get('PROBE_CUT', '30'))
result = {'phase': PHASE, 'errors': [], 'said': [], 'failed': []}
held = {'began': time.monotonic()}
FILE = out / 'checkpoint.lxo'


def save():
    (out / (PHASE + '.json')).write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def later(ms, step, *arguments):
    def run():
        try:
            step(*arguments)
        except Exception:
            result['errors'].append(getattr(step, '__name__', 'step') + ': ' + traceback.format_exc()[-1500:])
            finish()
        save()
    QtCore.QTimer.singleShot(ms, run)


def finish():
    if held.get('finished'):
        return
    held['finished'] = True
    result['done'] = True
    if held.get('panel') is not None:
        log = held['panel'].renderer.log
        result['words'] = [line[:240] for line in log.splitlines() if any(word in line.lower() for word in ('resum', 'recovery'))][:12]
        (out / (PHASE + ' log.txt')).write_text(log, encoding='utf-8')
    save()
    QtCore.QTimer.singleShot(500, lambda: lx.eval('!app.quit'))


def setup():
    if PHASE == 'cut':
        lx.eval('!scene.new')
        held['mesh'] = mesh = modo.Scene().addMesh('Box').id
        lx.eval('select.item {%s} set' % mesh)
        lx.eval('tool.set prim.cube on')
        lx.eval('tool.reset')
        lx.eval('tool.doApply')
        lx.eval('tool.set prim.cube off')
        render = modo.Scene().renderItem
        render.channel('resX').set(WIDE)
        render.channel('resY').set(WIDE * 3 // 4)
    else:
        lx.eval('!scene.open {%s} normal' % FILE)
    if os.environ.get('PROBE_FOCAL'):
        modo.Scene().renderCamera.channel('focalLen').set(float(os.environ['PROBE_FOCAL']) / 1000.0)
    lx.eval('moonray.page preview')
    later(6000, start)


def start():
    if os.environ.get('PROBE_CACHE') == '0':
        from moonray_modo import cache_folder
        cache_folder.scene_cache = lambda: False
    from moonray_modo.panel import live_panels
    p = held['panel'] = next(iter(live_panels()))
    p.renderer.failed.connect(lambda words: result['failed'].append(str(words)[:600]))
    p.renderer.status.connect(lambda words: result['said'].append([round(time.monotonic() - held['began'], 1), str(words)[:160]]))
    p.renderer.finished.connect(lambda *_: held.__setitem__('ended', time.monotonic()))
    if PHASE == 'cut':
        p.start_render()
        later(6000, edit)
    else:
        later(1000, render_)


def edit():
    """While the preview follows: from a timer Modo takes edits as commands only."""
    lx.eval('select.item {%s} set' % held['mesh'])
    lx.eval('!transform.channel rot.Y 33.3')
    lx.eval('!transform.channel pos.X 0.123')
    scene = modo.Scene()
    for item, channel, value in ((next(iter(scene.iterItems('light'))), 'radiance', 3.3), (next(iter(scene.iterItems('advancedMaterial'))), 'diffAmt', .77),
                                 (scene.renderCamera, 'focalLen', .0471)):
        lx.eval('!item.channel %s %s item:{%s}' % (channel, value, item.id))
    later(4000, keep)


def keep():
    p = held['panel']
    p._store(samples=SAMPLES, recovery={'enabled': True, 'resume': True, 'minutes': 0.1})
    lx.eval('!scene.saveAs {%s} $LXOB false' % FILE)
    later(1500, render_)


def render_():
    """As Render to a File does once its file is chosen (panel_tools.render_final)."""
    p = held['panel']
    held['file'] = out / ('whole.exr' if PHASE == 'whole' else 'shot.exr')
    p.stop()
    p._output_view()
    p._stereo_after = {}
    held.pop('ended', None)
    del result['said'][:]
    held['began'] = time.monotonic()
    scene = p._capture_output()
    result['read'] = {'smoothing': [value.get('modo_smoothing_angle') for value in scene['materials'].values()],
                      'cube': scene['meshes'][0]['matrix'], 'focal': scene['camera']['focal_mm']}
    p._submit(dict(scene, _xpu2_output=True), str(held['file']))
    held['folder'] = held['file'].with_name(held['file'].name + '.recovery')
    later(200, watch)


def kept():
    return {path.name: path.stat().st_size for path in held['folder'].iterdir()} if held['folder'].is_dir() else None


def watch():
    p, took = held['panel'], time.monotonic() - held['began']
    if result['failed'] or took > 200:
        result['status'] = p.status.text()
        finish()
    elif held.get('ended'):
        result.update(seconds=round(held['ended'] - held['began'], 1), status=p.status.text(), folder=kept(),
                      written=held['file'].is_file() and held['file'].stat().st_size)
        if PHASE != 'again':
            finish()
            return
        camera = modo.Scene().renderCamera
        lx.eval('!item.channel focalLen 0.035 item:{%s}' % camera.id)
        later(1000, once_more)
    elif PHASE == 'cut' and took > CUT and saved():
        process = p.renderer.process
        result['cut after'] = round(took, 1)
        result['the renderer'] = [process.program(), int(process.processId())]
        process.kill()
        later(2500, was_cut)
    else:
        later(200, watch)


def saved():
    """Whether a checkpoint is there and not being written."""
    files = list(held['folder'].glob('*.exr')) if held['folder'].is_dir() else []
    return files and all(path.stat().st_size > 1000 and time.time() - path.stat().st_mtime > .7 for path in files)


def was_cut():
    result.update(folder=kept(), written=held['file'].is_file(), status=held['panel'].status.text())
    finish()


def once_more():
    """The edited scene to the same file: nothing of the finished render holds it up."""
    p = held['panel']
    held.pop('ended', None)
    p._submit(dict(p._capture_output(), _xpu2_output=True), str(held['file']))
    later(5000, once_more_said)


def once_more_said():
    p = held['panel']
    result['the edited scene'] = {'status': p.status.text(), 'folder': kept(), 'failed': list(result['failed'])}
    p.stop()
    later(1500, finish)


save()
# Scene edits at the probe's top level: from a Qt timer Modo refuses them (addMesh: bad result).
try:
    setup()
except Exception:
    result['errors'].append('setup: ' + traceback.format_exc()[-1500:])
    finish()

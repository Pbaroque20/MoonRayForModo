# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: a light rim round what depth of field blurs, in pictures saved with alpha (the user, 2026-12-21: a coffee
maker's soft edges light over red, "we need to fix this ... for both straight and premult ... this is in moonlightIPR").
A yellow ball (no blue in its colour) far out of focus, before a plain light grey sky, nothing behind it: in a picture
with the sky taken out, a soft edge's colour has no blue; any blue there is the sky left in. Rendered in MoonLightIPR
and, as the reference, in MoonRay (XPU2 by default), each Rendered to its end; then its beauty, denoised beauty, alpha
and Environment background kept as EXRs (MoonLightIPR's asked of its session as Export AOVs does, MoonRay's the
render's own files) and Save Image's PNG written straight and premultiplied. Measured outside Modo
(tools/check_dof_halo.py). Writes test-results/dof-halo/<engine>/; Modo then quits."""
import json
import os
import pathlib
import shutil
import time
import traceback

import lx
import modo
from PySide2 import QtCore

OUT = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\dof-halo')
shutil.rmtree(str(OUT), ignore_errors=True)
OUT.mkdir(parents=True, exist_ok=True)
ENGINES = (os.environ.get('PROBE_ENGINES') or 'moonlightipr,moonray').split(',')
SKY = (0.7, 0.7, 0.7)
# PROBE_SCENE: a scene of the user's opened as it is (never saved) in place of the ball (the coffee maker, its own lights
# and depth of field: "no, use the LXO version").
SCENE = os.environ.get('PROBE_SCENE')
result = {'engines': {}, 'errors': []}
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
    if SCENE:
        lx.eval('!scene.open {%s} normal' % SCENE)
        camera = modo.Scene().renderCamera
        result['camera'] = {name: camera.channel(name).get() for name in ('dof', 'fStop', 'focusDist')}
        result['lights'] = sorted('%s (%s)' % (i.name, i.type) for i in modo.Scene().items('light', superType=True))
        lx.eval('moonray.page preview')
        later(8000, next_engine)
        return
    scene = modo.Scene()
    mesh = scene.addMesh('Ball')
    lx.eval('select.item {%s} set' % mesh.id)
    lx.eval('tool.set prim.sphere on')
    lx.eval('tool.reset')
    for axis, value in (('sizeX', 0.5), ('sizeY', 0.5), ('sizeZ', 0.5)):
        lx.eval('!tool.attr prim.sphere %s %s' % (axis, value))
    lx.eval('tool.doApply')
    lx.eval('tool.set prim.sphere off')
    lx.eval('select.item {%s} set' % mesh.id)
    before = {m.id for m in scene.items('advancedMaterial')}
    lx.eval('poly.setMaterial {ball}')
    for material in [m for m in scene.items('advancedMaterial') if m.id not in before]:
        for axis, value in zip('RGB', (0.8, 0.6, 0.0)):
            material.channel('diffCol.' + axis).set(value)
        # No highlight: a white one would put blue in the ball's own colour.
        material.channel('specAmt').set(0.0)
        material.channel('reflAmt').set(0.0)
    # A plain sky: every colour of the environment the same light grey.
    environment = scene.items('envMaterial')[0]
    found = {}
    for name in ('zenColor', 'skyColor', 'gndColor', 'nadColor'):
        for axis, value in zip('RGB', SKY):
            try:
                environment.channel('%s.%s' % (name, axis)).set(value)
                found[name] = True
            except Exception:
                found[name] = False
    result['sky_channels'] = found
    camera = scene.renderCamera
    modo.LocatorSuperType(camera).position.set((0, 0, 4))
    modo.LocatorSuperType(camera).rotation.set((0, 0, 0))
    for name, value in (('dof', True), ('fStop', 0.5), ('focusDist', 1.0)):
        camera.channel(name).set(value)
    render = scene.renderItem
    render.channel('resX').set(320)
    render.channel('resY').set(240)
    lx.eval('moonray.page preview')
    later(5000, next_engine)


def panel():
    from moonray_modo.panel import live_panels
    return next(iter(live_panels()))


def next_engine():
    p = held['panel'] = panel()
    if p._rendering:
        p.start.click()
    if not ENGINES:
        finish()
        return
    engine = held['engine'] = ENGINES.pop(0)
    (OUT / engine).mkdir(exist_ok=True)
    if p.ipr_mode.isChecked():
        p.ipr_mode.setChecked(False)
    # 'moonray-xpu': MoonRay on the standard XPU, XPU2 off in this Modo alone.
    from moonray_modo import native
    if engine == 'moonray-xpu':
        held.setdefault('xpu2', native.xpu2)
        native.xpu2 = lambda: False
    elif 'xpu2' in held:
        native.xpu2 = held['xpu2']
    p._sync_engines()
    p.preview_engine.setCurrentIndex(p.preview_engine.findData('moonray' if engine.startswith('moonray') else engine))
    p.buffer.setCurrentIndex(max(0, p.buffer.findData('beauty')))
    result['engines'][engine] = {}
    held['began'] = time.monotonic()
    later(1500, lambda: (p.start.click(), later(3000, wait_done)))


def wait_done():
    p, engine = held['panel'], held['engine']
    took = time.monotonic() - held['began']
    if engine == 'moonlightipr':
        ready = p._moonlightipr_linear('beauty') is not None and not p._rendering
    else:
        frame = p.renderer.buffers.frame or {}
        ready = not p._rendering and 'beauty' in (frame.get('files') or {})
    if not ready and took < 300:
        later(1000, wait_done)
        return
    entry = result['engines'][engine]
    entry.update(ready=ready, seconds=round(took, 1), status=p.status.text(), label=p.image_info.text())
    keep_buffers()
    later(500, saves)


def keep_buffers():
    """The render's own numbers: beauty, denoised beauty, alpha and Environment background, as EXRs."""
    p, engine = held['panel'], held['engine']
    folder = OUT / engine
    kept = {}
    if engine == 'moonlightipr':
        frame, temporary = p._moonlightipr_fetch(['beauty', 'denoised_beauty', 'alpha', 'environment_background'])
        try:
            for key, path in frame['files'].items():
                shutil.copyfile(str(path), str(folder / (key + '.exr')))
                kept[key] = key + '.exr'
        finally:
            shutil.rmtree(str(temporary), ignore_errors=True)
        result['engines'][engine]['skipped'] = list(getattr(p, '_moonlightipr_skipped', []))
    else:
        frame = p.renderer.buffers.frame
        for key in ('beauty', 'denoised_beauty', 'alpha', 'environment_background'):
            path = (frame.get('files') or {}).get(key)
            if path and pathlib.Path(path).is_file():
                shutil.copyfile(str(path), str(folder / (key + pathlib.Path(path).suffix)))
                kept[key] = key + pathlib.Path(path).suffix
    result['engines'][engine]['kept'] = kept


def saves():
    p, engine = held['panel'], held['engine']
    for key in ('beauty', 'denoised_beauty'):
        if p.buffer.findData(key) < 0:
            continue
        p.buffer.setCurrentIndex(p.buffer.findData(key))
        QtCore.QCoreApplication.processEvents()
        for alpha in ('straight', 'premultiplied'):
            path = OUT / engine / ('%s-%s.png' % (key, alpha))
            p._save_preview_path = lambda path=path: (str(path), 'png8')
            p._ask_png_alpha = lambda alpha=alpha: alpha
            p.save_preview()
            result['engines'][engine]['%s-%s' % (key, alpha)] = {'written': path.is_file(), 'status': p.status.text()}
    p.buffer.setCurrentIndex(p.buffer.findData('beauty'))
    later(500, next_engine)


def finish():
    result['done'] = True
    save()
    QtCore.QTimer.singleShot(1500, lambda: lx.eval('!app.quit'))


try:
    build()
except Exception:
    result['errors'].append('build: ' + traceback.format_exc())
    finish()
save()

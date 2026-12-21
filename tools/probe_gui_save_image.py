# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: the preview window's Save Image as a JPEG, and as a PNG with no alpha, straight alpha and premultiplied alpha
(the user, 2026-12-21: "have the "save image" in right-click context in preview window be able to save jpg, and when
saving in png having it ask if the user wants an alpha embedded, if so straight/premult"), in MoonLightIPR and in the
MoonRay preview (XPU2 where it is there). A new scene: a red ball over Modo's own environment, nothing behind it, so
its edges are soft against the sky. The two questions Save Image asks (the file, the alpha) are answered here
(panel._save_preview_path, panel._ask_png_alpha); the rest is the kit's own code.

For each file: whether it was written, the status line, and from the picture read back (as stored): whether it has an
alpha channel, the alpha in a corner (sky) and in the middle (ball), and over its soft edges (0 < alpha < 255) how far
its colour goes above its alpha (above it only where straight: premultiplied colour is never more than its alpha).
Writes test-results/save-image/ (report.json and the files); Modo then quits."""
import json
import os
import pathlib
import shutil
import time
import traceback

import lx
import modo
from PySide2 import QtCore, QtGui

OUT = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\save-image')
shutil.rmtree(str(OUT), ignore_errors=True)
OUT.mkdir(parents=True, exist_ok=True)
ENGINES = (os.environ.get('PROBE_ENGINES') or 'moonlightipr,moonray').split(',')
# PROBE_SCENE: a scene of the user's opened as it is (never saved) in place of the ball. PROBE_STOP_AFTER: seconds
# after which a MoonRay render is stopped part way, as Stop does (the user, 2026-12-21: "xpu moonray didn't save alpha
# but switched to xpu2 and the dialogue popped up", the dragon test scene). Engine 'moonray-xpu': MoonRay on the
# standard XPU, XPU2 switched off in this Modo alone.
SCENE = os.environ.get('PROBE_SCENE')
STOP_AFTER = float(os.environ.get('PROBE_STOP_AFTER') or 0)
SAVES = [('jpg', 'jpg', None), ('png-none', 'png8', 'none'), ('png-straight', 'png8', 'straight'),
         ('png-premultiplied', 'png8', 'premultiplied')]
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
        lx.eval('moonray.page preview')
        later(8000, next_engine)
        return
    scene = modo.Scene()
    mesh = scene.addMesh('Ball')
    lx.eval('select.item {%s} set' % mesh.id)
    lx.eval('tool.set prim.sphere on')
    lx.eval('tool.reset')
    # Its size by its three radii (the sphere tool has no single radius: asked for one, Modo stopped the probe with an
    # "Invalid argument" dialog); '!' keeps any refusal from becoming a dialog.
    for axis, value in (('sizeX', 0.6), ('sizeY', 0.6), ('sizeZ', 0.6), ('cenX', 0.0), ('cenY', 0.0), ('cenZ', 0.0)):
        try:
            lx.eval('!tool.attr prim.sphere %s %s' % (axis, value))
        except Exception:
            pass
    lx.eval('tool.doApply')
    lx.eval('tool.set prim.sphere off')
    lx.eval('select.item {%s} set' % mesh.id)
    before = {m.id for m in scene.items('advancedMaterial')}
    lx.eval('poly.setMaterial {ball}')
    made = [m for m in scene.items('advancedMaterial') if m.id not in before]
    if made:
        for axis, value in zip('RGB', (0.8, 0.1, 0.1)):
            made[0].channel('diffCol.' + axis).set(value)
    camera = scene.renderCamera
    camera.position.set((0.0, 0.0, 3.0))
    camera.rotation.set((0.0, 0.0, 0.0), degrees=True)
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
    from moonray_modo import native
    if engine == 'moonray-xpu':
        held.setdefault('xpu2', native.xpu2)
        native.xpu2 = lambda: False
    elif 'xpu2' in held:
        native.xpu2 = held['xpu2']
    p._sync_engines()
    p.preview_engine.setCurrentIndex(p.preview_engine.findData('moonray' if engine.startswith('moonray') else engine))
    p.buffer.setCurrentIndex(max(0, p.buffer.findData('beauty')))
    result['engines'][engine] = {'saves': {}, 'xpu2': bool(native.xpu2())}
    held['began'] = time.monotonic()
    held.pop('stopped', None)
    later(1500, lambda: (p.start.click(), later(3000, wait_done)))


def wait_done():
    p, engine = held['panel'], held['engine']
    took = time.monotonic() - held['began']
    if STOP_AFTER and engine != 'moonlightipr' and p._rendering and 'stopped' not in held and took >= STOP_AFTER:
        # Stopped part way, as Stop does: the picture as it stands is kept (render.keep_progress).
        held['stopped'] = round(took, 1)
        result['engines'][engine]['stopped_after'] = held['stopped']
        p.start.click()
        later(1000, wait_done)
        return
    if engine == 'moonlightipr':
        ready = p._moonlightipr_linear('beauty') is not None and not p._rendering
    else:
        frame = p.renderer.buffers.frame or {}
        ready = not p._rendering and 'beauty' in (frame.get('files') or {})
    if not ready and took < 180:
        later(1000, wait_done)
        return
    entry = result['engines'][engine]
    entry.update(ready=ready, seconds=round(took, 1), status=p.status.text(), has_alpha=p._preview_has_alpha('beauty'))
    p.preview.image.save(str(OUT / ('%s-shown.png' % engine)))
    held['saves'] = list(SAVES)
    later(500, next_save)


def next_save():
    p, engine = held['panel'], held['engine']
    if not held['saves']:
        later(500, next_engine)
        return
    name, kind, alpha = held['saves'].pop(0)
    path = OUT / ('%s-%s.%s' % (engine, name, 'jpg' if kind == 'jpg' else 'png'))
    asked = []
    p._save_preview_path = lambda: (str(path), kind)

    def answer():
        asked.append(alpha)
        return alpha
    p._ask_png_alpha = answer
    began = time.monotonic()
    p.save_preview()
    record = {'file': path.name, 'written': path.is_file(), 'status': p.status.text(), 'asked': bool(asked),
              'seconds': round(time.monotonic() - began, 2)}
    if path.is_file():
        record.update(look(path))
    result['engines'][engine]['saves'][name] = record
    later(300, next_save)


def look(path):
    image = QtGui.QImage(str(path))
    w, h = image.width(), image.height()
    found = {'size': [w, h], 'alpha_channel': image.hasAlphaChannel()}
    if not w:
        return found
    found['corner'] = list(image.pixelColor(2, 2).getRgb())
    found['middle'] = list(image.pixelColor(w // 2, h // 2).getRgb())
    edges, above, most = 0, 0, 0
    for y in range(0, h, 1):
        for x in range(0, w, 1):
            c = image.pixelColor(x, y)
            a = c.alpha()
            if 0 < a < 255:
                edges += 1
                over = max(c.red(), c.green(), c.blue()) - a
                if over > 2:
                    above += 1
                most = max(most, over)
    found.update(soft_edge_pixels=edges, colour_above_alpha=above, most_above=most)
    return found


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

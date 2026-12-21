# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: motion blur with each OpenEXR alpha, in every engine. The parameter soak's motion blur cells (tools/soak/
suite_animation.py: a ball moving across, a plank turning, keyed linearly at frames 8..12), here with no floor beneath
them, so their blur trails lie over the environment the camera sees (the soak grid's constant grey), rendered at frame
10 with Motion Blur on (Blur Length 0.5) by Render Animation, its window answered as an artist would: each engine
(MoonRay XPU, MoonRay XPU2, MoonLightIPR) with each OpenEXR alpha (Straight, Premultiplied). tools/check_motion_alpha.py
judges the six EXRs. The user, 2026-12-20: "make sure motion blur with alpha handling for straight/premult works in all
engines ... you can use one of the cells for motion blur that was used during the parameter soak test".

    python tools/launch_gui_probe.py probe_gui_motion_alpha.py --timeout 3600

Writes test-results/motion-alpha/ (frames/<engine>_<alpha>.0010.exr, layout.json, report.json); Modo then quits.

PROBE_SCENE: a scene of one's own in place of the soak's cells (the user, 2026-12-20: "test the motion blur with alpha
using the tire scene in all engines. not all the shutters"), opened and rendered at PROBE_FRAME (else its current frame)
with its own shutter, its camera's Motion Blur switched on where it was off; the whole picture is the one cell. Writes
test-results/motion-alpha-<PROBE_TAG> (default: the scene's name). PROBE_RELINK: 'clip name=file;...', each image clip
of the scene whose file is not on this machine (Modo keeps it as a blank clip) given that file instead, for every Image
Map that used it."""
import json
import math
import os
import pathlib
import shutil
import sys
import time
import traceback

sys.path.insert(0, r'C:\Users\Raphael Tobar\MoonRayForModo\tools\soak')
import lx  # noqa: E402
import modo  # noqa: E402
from PySide2 import QtCore  # noqa: E402

ROOT = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
SCENE = os.environ.get('PROBE_SCENE')
OUT = ROOT / ('test-results/motion-alpha' + ('-' + (os.environ.get('PROBE_TAG') or pathlib.Path(SCENE).stem.lower()) if SCENE else ''))
FRAME = int(os.environ['PROBE_FRAME']) if os.environ.get('PROBE_FRAME') else (None if SCENE else 10)
RUNS = [(engine, alpha) for engine in ('xpu', 'xpu2', 'moonlightipr') for alpha in ('straight', 'premultiplied')]
shutil.rmtree(str(OUT / 'frames'), ignore_errors=True)
(OUT / 'frames').mkdir(parents=True, exist_ok=True)
result = {'runs': {}, 'errors': []}
held = {}


def save():
    (OUT / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def guarded(step):
    def run():
        try:
            step()
        except Exception:
            result['errors'].append(step.__name__ + ': ' + traceback.format_exc())
            finish()
        save()
    run.__name__ = step.__name__
    return run


def later(ms, step):
    QtCore.QTimer.singleShot(ms, guarded(step))


# suite_animation's own helpers, as it has them (importing it would run its whole suite: it builds its grid at import).
BASE = {'diffAmt': 0.8, 'diffCol.R': 0.5, 'diffCol.G': 0.5, 'diffCol.B': 0.5, 'specAmt': 0.0, 'reflAmt': 0.0, 'rough': 0.4}


def box(cx, cy, cz, sx, sy, sz):
    def p(i, j, k):
        return (cx + (i - .5) * sx, cy + (j - .5) * sy, cz + (k - .5) * sz)
    faces = [((0, 0, 0), (0, 1, 0), (1, 1, 0), (1, 0, 0)), ((0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)),
             ((0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)), ((0, 1, 0), (0, 1, 1), (1, 1, 1), (1, 1, 0)),
             ((0, 0, 0), (0, 0, 1), (0, 1, 1), (0, 1, 0)), ((1, 0, 0), (1, 1, 0), (1, 1, 1), (1, 0, 1))]
    uv = [(0, 0), (0, 1), (1, 1), (1, 0)]
    return [[(p(*corner), uv[n]) for n, corner in enumerate(face)] for face in faces]


def part(g, cell, name, quads, colour=(0.8, 0.15, 0.1)):
    import grid
    item = g.mesh('soak_%s_%s' % (cell.name, name), quads)
    cx, cz = cell.centre
    item.position.set((cx, 0.0, cz))
    cell.items.append(item)
    material = g.material_for(item, 'soak_%s_%s' % (cell.name, name))
    if material is not None:
        for k, v in dict(BASE, **{'diffCol.R': colour[0], 'diffCol.G': colour[1], 'diffCol.B': colour[2]}).items():
            grid.set_channel(material, k, v, cell.errors)
    else:
        cell.errors.append('%s: no material' % name)
    return item


def line_keys(g, channel, frame, at_frame, per_frame, errors, label):
    try:
        for k in range(-2, 3):
            channel.set(at_frame + per_frame * k, time=g.seconds(frame + k), key=True)
    except Exception as e:  # noqa: BLE001
        errors.append('%s keys: %s' % (label, e))


def set_blur(g, on, length=0.5):
    g.camera.channel('motionBlur').set(1 if on else 0)
    g.camera.channel('blurLen').set(float(length))
    g.camera.channel('blurOff').set(0.0)


def relink(scene):
    """PROBE_RELINK's clips given their files: a still clip added for each, and set on every Image Map whose clip it was."""
    done = {}
    for pair in filter(None, (os.environ.get('PROBE_RELINK') or '').split(';')):
        name, path = pair.split('=', 1)
        lx.eval('!clip.addStill {%s}' % path)
        still = next((c for c in scene.items('videoStill', superType=False)
                      if os.path.normcase(str(c.channel('filename').get() or '')) == os.path.normcase(path)), None)
        layers = []
        for layer in scene.items('imageMap', superType=False):
            if any(i.name == name for i in layer.itemGraph('shadeLoc').forward()) and still is not None:
                lx.eval('select.item {%s} set' % layer.id)
                lx.eval('texture.setIMap {%s}' % still.id)
                layers.append(layer.name)
        done[name] = {'file': path, 'clip': still.name if still else None, 'image maps': layers}
    return done


def open_scene():
    """PROBE_SCENE opened as it is, at PROBE_FRAME or its own current frame, its camera blurring."""
    global FRAME
    lx.eval('!scene.open {%s} normal' % SCENE)
    scene = modo.Scene()
    result['relinked'] = relink(scene)
    fps = float(scene.fps)
    if FRAME is None:
        FRAME = int(round(float(lx.eval('select.time ?')) * fps))
    lx.eval('select.time %g' % (FRAME / fps))
    camera = scene.renderCamera
    blur = {name: camera.channel(name).get() for name in ('motionBlur', 'blurLen', 'blurOff')}
    if not blur['motionBlur']:
        camera.channel('motionBlur').set(1)
    render = scene.renderItem
    width, height = int(render.channel('resX').get()), int(render.channel('resY').get())
    try:
        scale = float(render.channel('resMult').get())
    except Exception:
        scale = 1.0
    size = (int(round(width * scale)), int(round(height * scale)))
    moving = []
    for item in scene.items(superType='locator'):
        try:
            if any(channel.isAnimated for channel in item.channels() if channel.name.startswith(('pos.', 'rot.', 'scl.'))):
                moving.append(item.name)
        except Exception:
            pass
    result.update(scene=SCENE, frame=FRAME, fps=fps, camera=camera.name, shutter_before=blur,
                  resolution=size, moving=moving[:40])
    (OUT / 'layout.json').write_text(json.dumps({'resolution': size, 'frame': FRAME, 'cells': {'scene': [0, 0, size[0], size[1]]},
                                                 'scene': SCENE}, indent=1), encoding='utf-8')
    lx.eval('moonray.page preview')
    later(6000, open_panel)


def setup():
    if SCENE:
        open_scene()
        return
    import grid
    g = held['grid'] = grid.Grid('motion-alpha', columns=2, cell_pixels=240, out=OUT / 'grid')
    # The soak's move_translate and move_rotate cells, as suite_animation.blur_cells makes them, without their floor tile.
    c = g.cell('move_translate', frames=(FRAME,), check='blur', group='motion', meta={'motion': 'item translation'}, ball=False,
               floor=False)
    ball = part(g, c, 'ball', g.ball(0.0, 0.0))
    line_keys(g, ball.position.x, FRAME, c.centre[0], 0.8, c.errors, 'pos.X')
    c = g.cell('move_rotate', frames=(FRAME,), check='blur', group='motion', meta={'motion': 'item rotation'}, ball=False,
               floor=False)
    plank = part(g, c, 'plank', box(0.0, 0.15, 0.0, 1.8, 0.3, 0.3))
    line_keys(g, plank.rotation.y, FRAME, 0.0, math.radians(40.0), c.errors, 'rot.Y')
    g.hide_outside_frames()
    g.frame_camera()
    set_blur(g, True, 0.5)
    fps = float(g.scene.fps)
    lx.eval('select.time %g' % (FRAME / fps))
    result['cells'] = [{'name': cell.name, 'rect': g.rect(cell), 'errors': cell.errors} for cell in g.cells]
    result['resolution'] = g.resolution
    (OUT / 'layout.json').write_text(json.dumps({'resolution': g.resolution, 'frame': FRAME,
                                                 'cells': {cell.name: g.rect(cell) for cell in g.cells},
                                                 'environment': 0.25}, indent=1), encoding='utf-8')
    lx.eval('moonray.page preview')
    later(4000, open_panel)


def open_panel():
    from moonray_modo.panel import live_panels
    panels = list(live_panels())
    if not panels:
        raise LookupError('no preview window')
    held['panel'] = panels[0]
    held['runs'] = list(RUNS)
    later(1000, next_run)


def next_run():
    if not held['runs']:
        finish()
        return
    engine, alpha = held['run'] = held['runs'].pop(0)
    panel = held['panel']
    from moonray_modo import output_dialog
    real = output_dialog.AnimationDialog
    name = '%s_%s' % (engine, alpha)

    class Answered(real):
        def exec_(self):
            self.folder.setText(str(OUT / 'frames'))
            self.prefix.setText(name)
            self.digits.setValue(4)
            self.first.setValue(FRAME)
            self.last.setValue(FRAME)
            # No motion blur switch of its own (since 2026-12-16): the camera's Motion Blur, set above, blurs each frame.
            self.environment.setChecked(False)
            self.alpha.setCurrentIndex(self.alpha.findData(alpha == 'premultiplied'))
            index = self.engine.findData(engine)
            enabled = index >= 0 and self.engine.model().item(index).isEnabled()
            result['runs'][name] = {'engine offered': enabled}
            if not enabled:
                return False
            self.engine.setCurrentIndex(index)
            self.type.setCurrentIndex(max(0, self.type.findData(None)))
            result['runs'][name]['window'] = self.kept()
            return True
    output_dialog.AnimationDialog = Answered
    try:
        panel.render_animation()
    finally:
        output_dialog.AnimationDialog = real
    held['started'] = time.time()
    later(3000, wait_run)


def wait_run():
    engine, alpha = held['run']
    name = '%s_%s' % (engine, alpha)
    run = result['runs'].setdefault(name, {})
    panel = held['panel']
    frames = sorted(p.name for p in (OUT / 'frames').glob(name + '*.exr'))
    # Render Animation's run, any engine's, is animation.active until it stops (panel.sequence stays set afterwards).
    from moonray_modo import animation
    busy = animation.active is not None
    run.update(files=frames, busy=busy, seconds=round(time.time() - held['started']), status=panel.status.text())
    if run.get('engine offered') is False:
        later(500, next_run)
        return
    if (frames and not busy) or time.time() - held['started'] > 900:
        run['done'] = bool(frames)
        later(3000, next_run)
        return
    later(2000, wait_run)


def finish():
    result['done'] = True
    save()
    # !app.quit, as the other probes quit: without the ! Modo asked to save the new scene and stayed open.
    QtCore.QTimer.singleShot(2000, lambda: lx.eval('!app.quit'))


# The scene built as the probe loads, as the soak's suites build theirs (probe_gui_soak.py): from a timer, Modo refused
# the grid's first channel write (the sun's rotation, "bad result"). Only the window and the renders wait on timers.
guarded(setup)()

# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test: an animation through cameras of different shapes, each frame of its own camera's size.

A new scene with a cube, its Render item 160 x 90, and a Camera Sequence over four frames: a dwVintageCamera with Lock
film gate on 56 x 56 mm (160 x 160), a Modo camera with a resolution of its own wider than the Render item's (240 x 100),
no key, so the render camera (160 x 90), and the dwVintageCamera again. Rendered by Render Animation with each engine, then
as a MoonLightIPR Playblast 200 wide (160 x 160, 200 x 83, 160 x 90, 160 x 160). Writes report.json to MOONRAY_PROBE_OUT, or
test-results/sequence-sizes: each file's size as the kit's own image tool tells it, what the preview window said, and in
"wrong" what is not of its camera's size, which must be empty. PROBE_ENGINES: some of xpu2,xpu,moonlightipr,playblast.
MOONRAY_PROBE_XPU2_RUNTIME: XPU2 from there."""
import json
import os
import pathlib
import re
import shutil
import subprocess
import traceback
import lx
import modo
from PySide2 import QtCore, QtWidgets

out = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\sequence-sizes')
ENGINES = (os.environ.get('PROBE_ENGINES') or 'xpu2,xpu,moonlightipr,playblast').split(',')
WANTED = {'frames': [(160, 160), (240, 100), (160, 90), (160, 160)], 'playblast': [(160, 160), (200, 83), (160, 90), (160, 160)]}
out.mkdir(parents=True, exist_ok=True)
shutil.rmtree(str(out / 'frames'), ignore_errors=True)
result = {'runs': {}, 'wrong': [], 'errors': []}
held = {'kept': {}}


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def guarded(step):
    def run():
        try:
            step()
        except Exception:
            result['errors'].append(traceback.format_exc()[-1500:])
            finish()
        save()
    return run


def later(ms, step):
    QtCore.QTimer.singleShot(ms, guarded(step))


def setup():
    scene = modo.Scene()
    for name, value in (('first', 1), ('last', 4), ('step', 1), ('resX', 160), ('resY', 90)):
        scene.renderItem.channel(name).set(value)
    mesh = scene.addMesh('Box')
    lx.eval('select.item {%s} set' % mesh.id)
    lx.eval('tool.set prim.cube on')
    lx.eval('tool.reset')
    lx.eval('tool.doApply')
    lx.eval('tool.set prim.cube off')
    scene.addItem('sunLight')
    modo.LocatorSuperType(scene.renderCamera).position.set((0, 0, 5))
    wide = scene.addItem('camera', 'Wide')
    modo.LocatorSuperType(wide._item).position.set((0, 0, 5))
    for name, value in (('resOverride', 1), ('resX', 240), ('resY', 100)):
        wide.channel(name).set(value)
    lx.eval('moonray.entity.add VintageCamera')
    square = scene.selected[-1]
    lx.eval('transform.channel pos.Z 5.0')
    for name, value in (('modo_lock_gate', 1), ('film_width_aperture', 56.0), ('modo_film_height', 56.0)):
        square.channel('mr_' + name).set(value)
    held['cameras'] = square.id, wide.id
    lx.eval('moonray.page preview')
    later(4000, start)


def panel():
    from moonray_modo.panel import Panel
    return next(w for w in QtWidgets.QApplication.allWidgets() if isinstance(w, Panel))


def start():
    p = held['panel'] = panel()
    from moonray_modo import native
    if os.environ.get('MOONRAY_PROBE_XPU2_RUNTIME'):
        native.xpu2_runtime = lambda: pathlib.Path(os.environ['MOONRAY_PROBE_XPU2_RUNTIME'])
        native._XPU2_AVAILABLE[:] = []
    square, wide = held['cameras']
    p._store(camera_sequence={'enabled': True, 'keys': [{'camera': square, 'first': 1, 'last': 1}, {'camera': wide, 'first': 2, 'last': 2},
                                                        {'camera': square, 'first': 4, 'last': 4}]})
    result['shaders'] = native.xpu2_shaders_state()[0]
    held['left'] = list(ENGINES)
    following()


def following():
    if not held['left']:
        finish()
        return
    engine = held['left'].pop(0)
    (playblast if engine == 'playblast' else lambda: animation(engine))()
    later(400, lambda: watch(engine, 900))


def animation(engine):
    from moonray_modo import output_dialog
    real = output_dialog.AnimationDialog

    class Answered(real):
        def exec_(self):
            self.folder.setText(str(out / 'frames'))
            self.prefix.setText(engine)
            self.first.setValue(1)
            self.last.setValue(4)
            self.engine.setCurrentIndex(self.engine.findData(engine))
            return True
    output_dialog.AnimationDialog = Answered
    try:
        held['panel'].render_animation()
    finally:
        output_dialog.AnimationDialog = real


def playblast():
    from moonray_modo.playblast import Playblast
    p = held['panel']
    p.stop()
    p.sequence = Playblast(p, str(out / 'frames'), 1, 4, 24.0, prefix='playblast', width=200, samples=8)
    p.sequence.start()


def watch(engine, tries):
    p = held['panel']
    if p.sequence is not None and p.sequence.running and tries > 0:
        later(300, lambda: watch(engine, tries - 1))
        return
    sizes = {}
    from moonray_modo import native
    tool = str(pathlib.Path(p.runtime_path()) / 'oiiotool.exe')
    for path in sorted((out / 'frames').glob(engine + '.*')):
        if path.suffix not in ('.exr', '.png') or '.denoised.' in path.name:
            continue
        said = subprocess.run([tool, '--info', str(path)], env=native.environment(pathlib.Path(p.runtime_path())), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, creationflags=0x08000000).stdout.decode(errors='replace')
        found = re.search(r'(\d+) x\s+(\d+)', said)
        sizes[path.name] = [int(found.group(1)), int(found.group(2))] if found else said[-200:]
    wanted = [list(size) for size in WANTED['playblast' if engine == 'playblast' else 'frames']]
    result['runs'][engine] = {'sizes': sizes, 'status': p.status.text()[:200], 'timed out': tries <= 0}
    if list(sizes.values()) != wanted:
        result['wrong'].append('%s: %s, not %s' % (engine, list(sizes.values()), wanted))
    save()
    later(1200, following)


def finish():
    if held.get('finished'):
        return
    held['finished'] = True
    result['done'] = True
    save()
    QtCore.QTimer.singleShot(500, lambda: lx.eval('!app.quit'))


save()
# Scene edits at the probe's top level: from a Qt timer Modo refuses them (addMesh: bad result).
guarded(setup)()

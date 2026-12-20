# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI, driven by hand (launch_gui_probe.py --show): three cubes side by side and a camera on them, the preview open
on MOONRAY_PROBE_ENGINE (moonlightipr) with RT on, then left open MOONRAY_PROBE_MINUTES (15) for hiding and showing by
hand (Shift+H, U, the Item List's eyes). Every reading of Modo's scene and every scene handed to the renderer is written
down with its meshes, and each cube's Visible and Render channels every 2 s:
test-results/hide-by-hand/report.json. A 0.6.3.4 tester (2026-12-20): unhidden meshes stayed out of the preview."""
import json
import os
import pathlib
import time
import traceback
import lx
import modo
from PySide2 import QtCore

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\hide-by-hand')
out.mkdir(parents=True, exist_ok=True)
MINUTES = float(os.environ.get('MOONRAY_PROBE_MINUTES', '15'))
ENGINE = os.environ.get('MOONRAY_PROBE_ENGINE', 'moonlightipr')
T0 = time.perf_counter()
result = {'readings': [], 'sent': [], 'channels': [], 'statuses': [], 'errors': []}
cubes = []


def now():
    return round(time.perf_counter() - T0, 1)


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def panel():
    from moonray_modo.panel import live_panels
    return next(iter(live_panels()), None)


def later(ms, call):
    QtCore.QTimer.singleShot(int(ms), call)


def mesh_names(scene):
    names = []
    for mesh in (scene or {}).get('meshes') or ():
        names.append(str(mesh.get('name') or mesh.get('identity') or '?'))
    return names


def hook(p):
    from moonray_modo import host
    snapshot = host.snapshot

    def watched(*a, **k):
        made = snapshot(*a, **k)
        try:
            result['readings'].append({'at': now(), 'kept': k.get('reuse_geometry') is not None, 'meshes': mesh_names(made)})
            save()
        except Exception:
            result['errors'].append('reading: ' + traceback.format_exc())
        return made
    host.snapshot = watched
    submit = p.renderer.submit

    def sent(scene, *a, **k):
        try:
            result['sent'].append({'at': now(), 'meshes': mesh_names(scene)})
            save()
        except Exception:
            result['errors'].append('sent: ' + traceback.format_exc())
        return submit(scene, *a, **k)
    p.renderer.submit = sent


def commands():
    """Commands written to do.txt beside the report (one a line; 'py: ...' runs Python here), run once and the file
    taken away: for driving the open Modo from outside when its window cannot be clicked."""
    asked = out / 'do.txt'
    if not asked.exists():
        return
    lines = [line.strip() for line in asked.read_text(encoding='utf-8').splitlines() if line.strip()]
    asked.unlink()
    for line in lines:
        try:
            if line.startswith('py:'):
                exec(line[3:].strip(), globals())
            else:
                lx.eval(line)
            result.setdefault('done', []).append([now(), line, 'ok'])
        except Exception as e:
            result.setdefault('done', []).append([now(), line, str(e)])
    save()


def watch():
    try:
        commands()
        row = {'at': now()}
        for cube in cubes:
            row[cube.name] = [str(cube.channel('visible').get()), str(cube.channel('render').get())]
        p = panel()
        row['status'] = p.status.text()[:80] if p is not None else None
        if not result['channels'] or {k: v for k, v in row.items() if k != 'at'} != {k: v for k, v in result['channels'][-1].items() if k != 'at'}:
            result['channels'].append(row)
            save()
    except Exception:
        result['errors'].append('watch: ' + traceback.format_exc())
    if now() < MINUTES * 60:
        later(2000, watch)
    else:
        save()
        lx.eval('!app.quit')


def begin(tries=0):
    p = panel()
    if p is None:
        if tries < 60:
            later(1000, lambda: begin(tries + 1))
        return
    try:
        hook(p)
        p.preview_engine.setCurrentIndex(p.preview_engine.findData(ENGINE))
        if not p.rt.isChecked():
            p.rt.setChecked(True)
    except Exception:
        result['errors'].append('begin: ' + traceback.format_exc())
    save()
    watch()
    if os.environ.get('MOONRAY_PROBE_AUTO') == '1':
        auto()


def auto():
    """MOONRAY_PROBE_AUTO=1: hidden but Cube 2 (Hide Unselected, item mode), shown again (Unhide), RT off and on, 15 s
    after each, then Modo quits. Each step's time in result['steps']."""
    def act(name, lines, then, gap=15):
        def run():
            result.setdefault('steps', []).append([now(), name])
            (out / 'do.txt').write_text('\n'.join(lines), encoding='utf-8')
            later(gap * 1000, then)
        return run
    chain = lambda: (save(), lx.eval('!app.quit'))
    chain = act('rt on again', ['py: panel().rt.setChecked(True)'], chain)
    chain = act('rt off', ['py: panel().rt.setChecked(False)'], chain, gap=5)
    chain = act('unhidden', ['unhide'], chain)
    chain = act('hidden but cube 2', ['select.typeFrom item;pivot;center;edge;polygon;vertex;ptag true',
                                      "py: lx.eval('select.item {%s} set' % cubes[1].id)", 'hide.unsel'], chain)
    later(15000, chain)


try:
    scene = modo.Scene()
    for i, x in enumerate((-1.5, 0.0, 1.5)):
        mesh = scene.addMesh('Cube %d' % (i + 1))
        lx.eval('select.item {%s} set' % mesh.id)
        lx.eval('tool.set prim.cube on')
        lx.eval('tool.reset')
        lx.eval('tool.attr prim.cube cenX %s' % x)
        lx.eval('tool.attr prim.cube sizeX 1.0')
        lx.eval('tool.attr prim.cube sizeY 1.0')
        lx.eval('tool.attr prim.cube sizeZ 1.0')
        lx.eval('tool.doApply')
        lx.eval('tool.set prim.cube off')
        cubes.append(mesh)
    camera = scene.renderCamera
    lx.eval('select.item {%s} set' % camera.id)
    for channel, v in (('pos.X', 0.0), ('pos.Y', 1.0), ('pos.Z', 6.0), ('rot.X', -8.0), ('rot.Y', 0.0)):
        lx.eval('transform.channel %s %s' % (channel, v))
    lx.eval('select.typeFrom item;pivot;center;edge;polygon;vertex;ptag true')
    lx.eval('select.drop item')
    # MOONRAY_PROBE_SURFACE: the scene's Surfaces (2: Modo evaluated geometry, read from Modo's render cache).
    if os.environ.get('MOONRAY_PROBE_SURFACE'):
        from moonray_modo import properties
        stored = dict(properties.scene_settings())
        stored['surface'] = int(os.environ['MOONRAY_PROBE_SURFACE'])
        properties.write(scene.renderItem, stored)
    lx.eval('moonray.open')
except Exception:
    result['errors'].append('setup: ' + traceback.format_exc())
save()
later(6000, begin)

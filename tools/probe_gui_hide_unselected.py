# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test (tools/launch_gui_probe.py): meshes hidden and shown again while the preview follows. A 0.6.3.4
tester (2026-12-20, the DeLorean): "hiding everything except the selection and tweak on that. Once you unhide the rest
it sometimes still require you to pick a mesh and set the mesh option from render to do yes and back to default until
MoonRay makes everything visible again ... even after stopping RT and restarting it with the whole mesh visible again,
it just renders the selected meshes from before". MOONRAY_PROBE_SCENE is opened, the preview set to MOONRAY_PROBE_ENGINE
(moonray: XPU2 renders it) with RT on; one mesh (MOONRAY_PROBE_MESH, else the first) selected and the rest hidden
(hide.unsel), then everything shown again (unhide), then RT off and on. Each scene handed to the renderer is written
down with how many meshes it has, and each reading of Modo's scene with whether its meshes were kept:
test-results/hide-unhide/<MOONRAY_PROBE_TAG>/report.json, then Modo quits."""
import json
import os
import pathlib
import time
import traceback
import lx
import modo
from PySide2 import QtCore

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\hide-unselected') / os.environ.get('MOONRAY_PROBE_TAG', 'run')
out.mkdir(parents=True, exist_ok=True)
GAP = float(os.environ.get('MOONRAY_PROBE_GAP', '40'))
ENGINE = os.environ.get('MOONRAY_PROBE_ENGINE', 'moonray')
T0 = time.perf_counter()
result = {'phase': 'open', 'sent': [], 'readings': [], 'statuses': [], 'errors': []}


def now():
    return round(time.perf_counter() - T0, 1)


def save():
    (out / 'report.json').write_text(json.dumps({k: v for k, v in result.items() if k != 'picked_item'}, indent=1, default=str), encoding='utf-8')


def panel():
    from moonray_modo.panel import live_panels
    return next(iter(live_panels()), None)


def later(ms, call):
    QtCore.QTimer.singleShot(int(ms), call)


def hook(p):
    from moonray_modo import host
    snapshot = host.snapshot

    def watched(*a, **k):
        began = time.perf_counter()
        made = snapshot(*a, **k)
        try:
            result['readings'].append({'at': now(), 'phase': result['phase'], 'meshes_kept': k.get('reuse_geometry') is not None,
                                       'meshes': len((made or {}).get('meshes') or ()), 'seconds': round(time.perf_counter() - began, 1)})
            save()
        except Exception:
            result['errors'].append('reading: ' + traceback.format_exc())
        return made
    host.snapshot = watched
    submit = p.renderer.submit

    def sent(scene, *a, **k):
        try:
            result['sent'].append({'at': now(), 'phase': result['phase'], 'meshes': len((scene or {}).get('meshes') or ()),
                                   'mesh_instances': len((scene or {}).get('mesh_instances') or ())})
            save()
        except Exception:
            result['errors'].append('sent: ' + traceback.format_exc())
        return submit(scene, *a, **k)
    p.renderer.submit = sent
    said = p.status.setText

    def setText(text, said=said):
        result['statuses'].append([now(), result['phase'], str(text)[:100]])
        return said(text)
    p.status.setText = setText


def noticed(name):
    """What the kit's change listener holds a few seconds after a step (panel.changes: full, items)."""
    try:
        p = panel()
        changes = getattr(p, 'changes', None)
        result.setdefault('noticed', []).append({'at': now(), 'step': name, 'full': getattr(changes, 'full', None),
                                                 'items': len(getattr(changes, 'items', ()) or ()),
                                                 'following': getattr(p, '_following', None), 'visible': visibility()})
        save()
    except Exception:
        result['errors'].append('noticed: ' + traceback.format_exc())


def visibility():
    """The Visible channel of the picked mesh and of the first few others."""
    held = {}
    for item in [i for i in modo.Scene().items('mesh')][:6] + ([result['picked_item']] if result.get('picked_item') else []):
        try:
            held[item.name] = str(item.channel('visible').get())
        except Exception:
            held[item.name] = '?'
    return held


def step(name, action, then, gap=None):
    def run():
        result['phase'] = name
        result.setdefault('phases', []).append([now(), name])
        try:
            action()
        except Exception:
            result['errors'].append(name + ': ' + traceback.format_exc())
        save()
        later(3000, lambda: noticed(name))
        later((GAP if gap is None else gap) * 1000, then)
    return run


def rt(on):
    p = panel()
    if p.rt.isChecked() != on:
        p.rt.setChecked(on)


def hide_unselected():
    scene = modo.Scene()
    meshes = [item for item in scene.items('mesh')]
    solid = [m for m in meshes if m.geometry.numPolygons > 0]
    wanted = os.environ.get('MOONRAY_PROBE_MESH')
    pick = (next((m for m in solid if wanted and wanted.lower() in m.name.lower()), None)
            or next((m for m in solid if any(w in m.name.lower() for w in ('light', 'lamp', 'head'))), None) or solid[0])
    result['picked'] = pick.name
    result['picked_item'] = pick
    result['visible_before'] = visibility()
    result['scene_meshes'] = len(meshes)
    # Items, as the tester works: in a component mode hide.unsel hides the unselected components instead.
    lx.eval('select.typeFrom item;pivot;center;edge;polygon;vertex;ptag true')
    lx.eval('select.item {%s} set' % pick.id)
    lx.eval('hide.unsel')
    result['visible_after_hide'] = visibility()


def unhide():
    lx.eval('unhide')


def reread():
    """A full reading forced as the tester's workaround does: the kept mesh's Render set to Yes and back to Default."""
    item = result['picked_item']
    lx.eval('select.item {%s} set' % item.id)
    lx.eval('item.channel render on')
    lx.eval('item.channel render default')


def tweak():
    """An edit on the mesh kept shown ("tweak on that"): its position nudged, so the preview reads the scene."""
    item = result['picked_item']
    lx.eval('select.item {%s} set' % item.id)
    lx.eval('transform.channel pos.X %s' % (float(lx.eval('transform.channel pos.X ?')) + 0.001))


def finish():
    result['phase'] = 'end'
    try:
        rt(False)
    except Exception:
        pass
    save()
    later(3000, lambda: lx.eval('!app.quit'))


def begin(tries=0):
    p = panel()
    if p is None:
        if tries < 90:
            later(1000, lambda: begin(tries + 1))
        return
    try:
        hook(p)
        p.preferences.set('xpu2/renderer', 'xpu2')
        p.preview_engine.setCurrentIndex(p.preview_engine.findData(ENGINE))
    except Exception:
        result['errors'].append('begin: ' + traceback.format_exc())
    chain = finish
    chain = step('rt on again', lambda: rt(True), chain)
    chain = step('rt off', lambda: rt(False), chain, gap=8)
    chain = step('tweaked after unhiding', tweak, chain)
    chain = step('unhidden', unhide, chain)
    chain = step('read whole while hidden', reread, chain)
    chain = step('hidden but one', hide_unselected, chain)
    first = step('rt on', lambda: rt(True), chain, gap=max(GAP, 60))
    later(0, first)


try:
    lx.eval('!!scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    lx.eval('moonray.open')
except Exception:
    result['errors'].append('open: ' + traceback.format_exc())
save()
later(8000, begin)

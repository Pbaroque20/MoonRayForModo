# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI (tools/launch_gui_probe.py): a character posed by its joints with realtime on, as a tester's dragon was on 2026-12-26
("changes in geometry still need to be triggered"). PROBE_SCENE is opened and, for each of PROBE_ENGINES (xpu2, rhea,
moonlightipr), RT switched on; then PROBE_JOINT turned by PROBE_TURN degrees by a command, RT switched off and on again, the
joint dragged back with the mouse button held (interaction.dragging) and let go, and at last its meshes' Render switched to
Yes, which has the scene read whole: the picture the drag should have left. Written after each: the meshes whose shape in the
preview's reading is not Modo's own (stale), the picture, and how long after the edit (the release, for the drag) the
preview first showed it. PROBE_OUT/report.json, summary.txt and the pictures; Modo then quits."""
import json
import math
import os
import pathlib
import time
import traceback

import lx
import modo
from PySide2 import QtCore, QtWidgets

OUT = pathlib.Path(os.environ.get('PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\rig-pose')
OUT.mkdir(parents=True, exist_ok=True)
ENGINES = (os.environ.get('PROBE_ENGINES') or 'xpu2').split(',')
TURN = float(os.environ.get('PROBE_TURN') or 40)
SETTLE = float(os.environ.get('PROBE_SETTLE') or 8)
FIRST = float(os.environ.get('PROBE_FIRST') or 20)
result = {'steps': [], 'readings': [], 'errors': [], 'seen': 0}
held = {'phase': 'opening', 'pictures': [], 'key': None, 'edited': 0.0}


def now():
    return time.perf_counter()


def save():
    (OUT / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def panel():
    from moonray_modo.panel import live_panels
    return next(iter(live_panels()), None)


def small(image):
    """A picture as 48 by 27 greys."""
    from PySide2 import QtCore as core
    low = image.scaled(48, 27, core.Qt.IgnoreAspectRatio, core.Qt.SmoothTransformation)
    return [sum(low.pixelColor(x, y).getRgb()[:3]) / 3.0 for y in range(27) for x in range(48)]


def apart(one, other, where=None):
    """How far two small pictures are from one another, in grey levels a cell; where: these cells alone."""
    if not one or not other:
        return None
    where = range(len(one)) if where is None else where
    return sum(abs(one[k] - other[k]) for k in where) / max(1, len(where))


def moved(before, last):
    """The cells the two differ most in, a tenth of the picture: where the pose is seen, whatever the noise around it."""
    return sorted(range(len(last)), key=lambda k: -abs(last[k] - before[k]))[:len(last) // 10]


def beat():
    """Each new picture of the preview, small, with when it came."""
    try:
        image = panel().preview.image
        if image is None or image.isNull() or image.cacheKey() == held['key']:
            return
        held['key'] = image.cacheKey()
        held['pictures'].append((now(), held['phase'], small(image)))
        result['seen'] += 1
    except Exception:
        if len(result['errors']) < 5:
            result['errors'].append('beat: ' + traceback.format_exc()[-300:])


def modos(item):
    """Modo's own deformed mesh: its box."""
    mesh = modo.meshgeometry.MeshProvider.meshFromMeshChannel(lx.object.Item(item), 'deformed', lx.service.Selection().GetTime())
    points = lx.object.Point(mesh.PointAccessor())
    low, high = [1e30] * 3, [-1e30] * 3
    for index in range(0, mesh.PointCount()):
        points.SelectByIndex(index)
        place = points.Pos()
        low, high = [min(a, b) for a, b in zip(low, place)], [max(a, b) for a, b in zip(high, place)]
    return low + high


def stale():
    """The meshes whose shape in the preview's kept reading is not what Modo has now."""
    found, kept = [], {}
    for mesh in (panel()._geometry_cache or {}).get('meshes') or ():
        identity = mesh.get('source_item') or mesh['identity'].split('|')[0]
        low, high = kept.setdefault(identity, ([1e30] * 3, [-1e30] * 3))
        for place in mesh['vertices']:
            for k in range(3):
                low[k], high[k] = min(low[k], place[k]), max(high[k], place[k])
    scene = modo.Scene()
    for identity, (low, high) in kept.items():
        mine = modos(scene.item(identity))
        if any(abs(a - b) > 1e-2 * max(1e-6, abs(mine[3] - mine[0])) for a, b in zip(mine, list(low) + list(high))):
            found.append(scene.item(identity).name)
    return {'meshes kept': len(kept), 'stale': found}


def pose():
    """Every joint's angles: what somebody turns by hand in this window is not taken for the probe's or the kit's doing."""
    return {item.id: tuple(round(item.channel(name).get(), 5) for name in ('rot.X', 'rot.Y', 'rot.Z')) for item in modo.Scene().items('rotation')}


def observe(engine, name):
    """The state of the preview, held['edited'] after what was done."""
    entry = {'engine': engine, 'step': name, 'status': panel().status.text()}
    entry.update(stale())
    now_, first = pose(), held['pose']
    entry['joint at'] = round(math.degrees(now_[held['rotation']][2]), 1)
    entry['turned by others'] = [modo.Scene().item(identity).itemGraph('xfrmCore').forward()[0].name for identity in now_
                                 if identity != held['rotation'] and now_[identity] != first.get(identity)]
    image = panel().preview.image
    file = '%s-%d-%s.png' % (engine, len(result['steps']), name.replace(' ', '-').replace("'", ''))
    if image is not None and not image.isNull():
        image.save(str(OUT / file))
        last, before = small(image), held.get('last')
        entry['picture'] = [file, image.width(), image.height()]
        entry['apart from the step before'] = round(apart(before, last), 2) if before else None
        if before and entry['apart from the step before'] > 0.5:
            # The first picture nearer to how the step ended than to how it began, there where the two differ most.
            where = moved(before, last)
            since = [(at - held['edited'], apart(seen, last, where), apart(seen, before, where)) for at, _, seen in held['pictures'] if at >= held['edited']]
            entry['shown after (s)'] = next((round(at, 2) for at, now_, then in since if now_ < then), None)
            entry['pictures (s, from the last, from the step before)'] = [[round(v, 2) for v in each] for each in since[:40]]
        held.setdefault('looks', {})[engine, name] = last
        held['last'] = last
    held['pictures'] = []
    result['steps'].append(entry)
    save()


def turn(degrees):
    """As a value typed or a handle pulled sets it (a channel written by Modo's Python from a timer is refused)."""
    lx.eval('!item.channel rot.Z %f item:{%s}' % (degrees, held['rotation']))


def edit(action):
    def run():
        held['edited'] = now()
        action()
    return run


def rt(on):
    if panel().rt.isChecked() != on:
        panel().rt.click()


def choose(engine):
    p = panel()
    held['last'] = None
    for key in ('xpu2/follow_drags', 'moonlightipr/follow_drags'):
        p.preferences.set(key, True)
    if engine == 'moonlightipr':
        p.preview_engine.setCurrentIndex(p.preview_engine.findData('moonlightipr'))
    else:
        p.preferences.set('xpu2/renderer', 'xpu2')
        p.preferences.set('xpu2/rt_engine', engine)
        p._preferences_changed()
        p.preview_engine.setCurrentIndex(p.preview_engine.findData('moonray'))


def press():
    from moonray_modo import interaction
    held['dragging'] = interaction.dragging
    interaction.dragging = lambda: True
    panel()._drag_steps = {}
    for n in range(8):
        QtCore.QTimer.singleShot(150 * n, lambda n=n: turn(held['angle'] + TURN * (7 - n) / 8.0))


def release():
    from moonray_modo import interaction
    interaction.dragging = held['dragging']
    result.setdefault('drags', []).append(dict(getattr(panel(), '_drag_steps', None) or {}))


def shown():
    scene = modo.Scene()
    for name in held['meshes']:
        lx.eval('!item.channel render on item:{%s}' % name)


def steps():
    todo = []
    for engine in ENGINES:
        look = lambda name, engine=engine: (lambda: observe(engine, name))
        todo += [(engine + ': chosen', lambda engine=engine: choose(engine), 2.0),
                 (engine + ': RT on', edit(lambda: rt(True)), FIRST), ('', look('as opened'), 0.1),
                 (engine + ': joint turned', edit(lambda: turn(held['angle'] + TURN)), SETTLE), ('', look('joint turned'), 0.1),
                 (engine + ': RT off', lambda: rt(False), 1.5),
                 (engine + ': RT on again', edit(lambda: rt(True)), SETTLE + 2), ('', look('realtime started again'), 0.1),
                 (engine + ': dragged back', press, 1.6),
                 (engine + ': let go', edit(release), SETTLE), ('', look('dragged back'), 0.1),
                 (engine + ': Render switched', edit(shown), SETTLE), ('', look('Render switched to Yes'), 0.1),
                 (engine + ': RT off at the end', lambda: rt(False), 2.0)]
    return todo


def run(todo):
    if not todo:
        finish()
        return
    name, action, rest = todo[0]
    held['phase'] = name or held['phase']
    try:
        action()
    except Exception:
        result['errors'].append('%s: %s' % (name, traceback.format_exc()))
    save()
    QtCore.QTimer.singleShot(int(rest * 1000), lambda: run(todo[1:]))


def finish():
    looks = held.get('looks', {})
    for engine in ENGINES:
        pair = [looks.get((engine, name)) for name in ('dragged back', 'Render switched to Yes', 'as opened')]
        result.setdefault('dragged back, against', {})[engine] = {
            'the scene read whole': apart(pair[0], pair[1]), 'as opened': apart(pair[0], pair[2])}
    save()
    lines = ['errors: %d' % len(result['errors'])] + result['errors'][:3]
    for e in result['steps']:
        came = [each[0] for each in e.get('pictures (s, from the last, from the step before)', [])]
        lines.append('%-13s %-26s joint at %5.1f%s stale %-18s of %s | apart from the step before %s | shown after %s s, pictures at %s | %s' % (
            e['engine'], e['step'], e['joint at'], ', turned by others: %s' % e['turned by others'] if e['turned by others'] else '', e['stale'], e['meshes kept'], e.get('apart from the step before'), e.get('shown after (s)'), came[:5], e['status'][:70]))
    lines.append('dragged back, against: %s' % json.dumps(result.get('dragged back, against')))
    lines.append('drags: %s' % json.dumps(result.get('drags')))
    lines += ['reading %-30s %6.2f s, %s' % (r['phase'], r['seconds'], r['of']) for r in result['readings']]
    (OUT / 'summary.txt').write_text('\n'.join(lines), encoding='utf-8')
    QtCore.QTimer.singleShot(1000, lambda: lx.eval('!app.quit'))


def hook():
    from moonray_modo import host
    snapshot = host.snapshot

    def watched(*a, **k):
        began = now()
        try:
            return snapshot(*a, **k)
        finally:
            dirty = k.get('dirty_meshes')
            result['readings'].append({'phase': held['phase'], 'seconds': round(now() - began, 2),
                                       'of': 'the whole scene' if k.get('reuse_geometry') is None else ('%d meshes' % len(dirty) if dirty else 'no mesh')})
    host.snapshot = watched


def begin(tries=0):
    p = panel()
    if p is None:
        if tries < 40:
            QtCore.QTimer.singleShot(500, lambda: begin(tries + 1))
        return
    try:
        if os.environ.get('MOONRAY_PROBE_XPU2_RUNTIME'):
            # Not the test profile's kit, whose runtimes no launch refreshes; the devices asked again of this one.
            from moonray_modo import devices, native
            native.xpu2_runtime = lambda: pathlib.Path(os.environ['MOONRAY_PROBE_XPU2_RUNTIME'])
            native._XPU2_AVAILABLE[:] = []
            result['devices'] = [devices.listed(again=True), devices.mode()]
        hook()
        timer = held['timer'] = QtCore.QTimer(p)
        timer.timeout.connect(beat)
        timer.start(60)
        run(steps())
    except Exception:
        result['errors'].append('begin: ' + traceback.format_exc())
        finish()


try:
    lx.eval('!!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    scene = modo.Scene()
    joint = scene.item(os.environ.get('PROBE_JOINT') or 'Shoulder_R')
    held['rotation'], held['angle'], held['pose'] = joint.rotation.id, math.degrees(joint.rotation.get()[2]), pose()
    held['meshes'] = [item.id for item in scene.items('mesh', superType=False)]
    wide, high = (int(v) for v in (os.environ.get('PROBE_SIZE') or '640x360').split('x'))
    scene.renderItem.channel('resX').set(wide)
    scene.renderItem.channel('resY').set(high)
    lx.eval('moonray.open')
except Exception:
    result['errors'].append('open: ' + traceback.format_exc())
save()
QtCore.QTimer.singleShot(5000, begin)

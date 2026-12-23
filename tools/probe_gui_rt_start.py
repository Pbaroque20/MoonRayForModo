# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test (tools/launch_gui_probe.py): how long realtime takes to answer, engine by engine, and how often the
scene is read or loaded on the way (the user, 2026-12-23: "there should only be one scene load and near immediate
feedback like MoonLightIPR"). MOONRAY_PROBE_SCENE is opened; for each of MOONRAY_PROBE_ENGINES (moonlightipr, rhea, xpu2):
RT on, MOONRAY_PROBE_GAP seconds; the render camera moved once, as long again; a material's diffuse colour changed, as
long again; RT off and on again with nothing changed, as long again; RT off. Written down with their times: each reading
of Modo's scene, each scene handed over, each process started or ended, the session's lines, each picture shown, and each
time Modo's own thread was held up more than 100 ms. test-results/rt-start/<MOONRAY_PROBE_TAG>/report.json and a summary
(summary.txt), then Modo quits (the probe's test preferences put back)."""
import json
import os
import pathlib
import pickle
import sys
import threading
import time
import traceback
import lx
import modo
from PySide2 import QtCore, QtWidgets

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\rt-start') / os.environ.get('MOONRAY_PROBE_TAG', 'run')
out.mkdir(parents=True, exist_ok=True)
GAP = float(os.environ.get('MOONRAY_PROBE_GAP', '15'))
ENGINES = os.environ.get('MOONRAY_PROBE_ENGINES', 'moonlightipr,rhea').split(',')
T0 = time.perf_counter()
events = []       # [seconds, phase, kind, text]
result = {'phase': 'open', 'phases': [], 'events': events, 'errors': []}
held = {'kept': {}, 'hooked': set(), 'beat': None, 'pictures': 0, 'first_of': None}
written = []      # MOONRAY_PROBE_KEEP=1: [phase, the scene writer's arguments, the text it was compared with]
stacks = {}       # (phase, which thread) -> {function: samples it was in}, up to the phase's first picture
line = []         # [from, to, phase, what Modo's own thread was in], in turn


def now():
    return round(time.perf_counter() - T0, 3)


def note(kind, text=''):
    events.append([now(), result['phase'], kind, str(text)[:260]])


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=0, default=str), encoding='utf-8')


def panel_widget():
    from moonray_modo.panel import live_panels
    return next(iter(live_panels()), None)


def phase(name):
    loaded = set(sys.modules)
    if held.get('modules') is not None:
        fresh = sorted(loaded - held['modules'])
        note('modules', '%d new, the kit\'s: %s' % (len(fresh), ' '.join(n.split('.')[-1] for n in fresh if n.startswith('moonray_modo.'))))
        result.setdefault('modules', {})[result['phase']] = fresh
    held['modules'] = loaded
    result['phase'] = name
    result['phases'].append([now(), name])


def beat():
    # Modo's own thread: how late this timer is, is how long it was held up.
    t = time.perf_counter()
    if held['beat'] is not None and t - held['beat'] > 0.12:
        note('modo held', '%.0f ms' % ((t - held['beat']) * 1000))
    held['beat'] = t


def sample_stacks():
    # MOONRAY_PROBE_STACKS=1: every Python thread's stack each 5 ms, up to each phase's first picture: where the time goes.
    me, main = threading.get_ident(), threading.main_thread().ident
    while result['phase'] != 'end':
        name = result['phase']
        if name != 'open' and held.get('first_of') != name:
            frames = dict(sys._current_frames())
            path, frame = [], frames.get(main)
            while frame is not None and len(path) < 7:
                path.append('%s:%d %s' % (os.path.basename(frame.f_code.co_filename), frame.f_lineno, frame.f_code.co_name))
                frame = frame.f_back
            path, at = ' < '.join(path) or "Modo's own", now()
            if line and line[-1][3] == path and line[-1][2] == name:
                line[-1][1] = at
            else:
                line.append([at, at, name, path])
            for ident, frame in list(frames.items()):
                if ident == me:
                    continue
                seen, last = {}, None
                while frame is not None:
                    code = frame.f_code
                    seen['%s %s' % (os.path.basename(code.co_filename), code.co_name)] = True
                    if last is None:
                        last = '  at %s:%d %s' % (os.path.basename(code.co_filename), frame.f_lineno, code.co_name)
                    frame = frame.f_back
                into = stacks.setdefault((name, 'main' if ident == main else 'thread'), {})
                into['(samples)'] = into.get('(samples)', 0) + 1
                for key in list(seen) + [last]:
                    into[key] = into.get(key, 0) + 1
        time.sleep(0.005)


def hook_session():
    panel = panel_widget()
    for name in ('session', 'moonlightipr'):
        session = getattr(panel.renderer, name, None) if panel else None
        if session is None or id(session) in held['hooked'] or not hasattr(session, 'output'):
            continue
        held['hooked'].add(id(session))
        note('session made', name)

        def heard(text, label=name):
            for line in str(text).splitlines():
                if line.strip():
                    note('line ' + label, line.strip())
        session.output.connect(heard)
        process = getattr(session, 'process', None)
        if process is not None:
            process.started.connect(lambda label=name: note('process started', label))
            process.finished.connect(lambda *a, label=name: note('process ended', label))
    if result['phase'] != 'end':
        QtCore.QTimer.singleShot(20, hook_session)


def hook(panel):
    from moonray_modo import host
    snapshot = host.snapshot

    def watched(*a, **k):
        began = time.perf_counter()
        note('reading begins', 'meshes kept' if k.get('reuse_geometry') is not None else 'whole')
        try:
            return snapshot(*a, **k)
        finally:
            note('reading ends', '%.0f ms' % ((time.perf_counter() - began) * 1000))
    host.snapshot = watched
    from moonray_modo import scene_reading
    asked = scene_reading.key

    def key(*a, **k):
        found = asked(*a, **k)
        note('scene cache', 'may serve' if found else 'left out: scene changed %s, on %s' % (
            lx.eval1('query sceneservice scene.changed ? current'), __import__('moonray_modo.cache_folder', fromlist=['x']).scene_cache()))
        return found
    scene_reading.key = key
    submit = panel.renderer.submit

    def sent(scene, *a, **k):
        note('handed over')
        return submit(scene, *a, **k)
    panel.renderer.submit = sent
    from moonray_modo import render
    writes = render.SceneWriter.run

    def wrote(writer):
        name, began = result['phase'], time.perf_counter()
        note('writing begins')
        try:
            return writes(writer)
        finally:
            kind = 'checked' if getattr(writer, 'check', False) else 'camera alone' if (writer.prepared or {}).get('moved') else 'whole'
            note('writing ends', '%.0f ms, %s' % ((time.perf_counter() - began) * 1000, kind))
            if os.environ.get('MOONRAY_PROBE_KEEP') == '1':
                written.append([name, writer.arguments, (writer.applied or {}).get('text')])
    render.SceneWriter.run = wrote
    set_image = panel.preview.set_image

    def shown(image):
        set_image(image)
        held['pictures'] += 1
        note('picture', '%dx%d' % (image.width(), image.height()))
        if held.get('first_of') != result['phase']:
            held['first_of'] = result['phase']
            image.save(str(out / ('%s-first.png' % result['phase'].replace(' ', '-').replace(':', ''))))
    panel.preview.set_image = shown
    said = panel.status.setText

    def setText(text, said=said):
        if held.get('said') != str(text):
            held['said'] = str(text)
            note('status', text)
        return said(text)
    panel.status.setText = setText


def rt(on):
    panel = panel_widget()
    if panel.rt.isChecked() != on:
        panel.rt.click()


def keep_last():
    panel = panel_widget()
    image = panel.preview.image
    if image is not None and not image.isNull():
        image.save(str(out / ('%s-last.png' % result['phase'].replace(' ', '-').replace(':', ''))))


def move_camera():
    camera = modo.Scene().renderCamera
    lx.eval('select.item {%s} set' % camera.id)
    lx.eval('transform.channel rot.Y %s' % (float(lx.eval('transform.channel rot.Y ?')) + 3.0))


def one_material():
    """A material only some parts wear (in a mask that names them), the middle one: the first of the list is usually the
    scene's own, under every other."""
    found = [m for m in modo.Scene().items('advancedMaterial') if m.parent is not None and m.parent.type == 'mask'
             and m.parent.channel('ptag') is not None and m.parent.channel('ptag').get()]
    return found[len(found) // 2] if found else None


def change_material(material=None):
    material = material or modo.Scene().items('advancedMaterial')[0]
    note('material', material.name)
    lx.eval('select.item {%s} set' % material.id)
    amount = float(lx.eval('item.channel advancedMaterial$diffAmt ?'))
    lx.eval('item.channel advancedMaterial$diffAmt %s' % (amount * 0.5 if amount > 0.3 else 0.8))


def steps():
    todo = []
    for engine in ENGINES:
        def choose(engine=engine):
            panel = panel_widget()
            if engine == 'moonlightipr':
                panel.preview_engine.setCurrentIndex(panel.preview_engine.findData('moonlightipr'))
            else:
                panel.preferences.set('xpu2/rt_engine', engine)
                panel._preferences_changed()
                panel.preview_engine.setCurrentIndex(panel.preview_engine.findData('moonray'))
        todo += [(engine + ': chosen', choose, 4.0), (engine + ': rt on', lambda: rt(True), GAP), (engine + ': camera moved', move_camera, GAP),
                 (engine + ': camera moved again', move_camera, GAP), (engine + ': material changed', change_material, GAP),
                 (engine + ': material changed again', change_material, GAP),
                 (engine + ': one material changed', lambda: change_material(one_material()), GAP),
                 (engine + ': one material changed again', lambda: change_material(one_material()), GAP), (engine + ': rt off', lambda: rt(False), 4.0),
                 (engine + ': rt on again', lambda: rt(True), GAP), (engine + ': rt off again', lambda: rt(False), 4.0)]
    return todo


def run(todo):
    if not todo:
        finish()
        return
    name, action, wait = todo[0]
    if result['phase'] != 'open':
        try:
            keep_last()
        except Exception:
            result['errors'].append('keep: ' + traceback.format_exc())
    phase(name)
    try:
        action()
    except Exception:
        result['errors'].append(name + ': ' + traceback.format_exc())
    note('asked')
    save()
    QtCore.QTimer.singleShot(int(wait * 1000), lambda: run(todo[1:]))


def summary():
    lines = []
    for k, (began, name) in enumerate(result['phases']):
        if ': rt off' in name or ': chosen' in name or name == 'end':
            continue
        ended = result['phases'][k + 1][0] if k + 1 < len(result['phases']) else now()
        mine = [e for e in events if began <= e[0] < ended]
        pictures = [e[0] - began for e in mine if e[2] == 'picture']
        count = lambda kind: sum(e[2] == kind for e in mine)
        held_up = sum(float(e[3].split()[0]) for e in mine if e[2] == 'modo held')
        lines.append('%-32s first picture %s s, 2nd %s, 5th %s, %d in all | %d readings (%s), %d handed over, %d processes started | Modo held up %.0f ms'
                     % (name, '%.2f' % pictures[0] if pictures else 'none', '%.2f' % pictures[1] if len(pictures) > 1 else '-',
                        '%.2f' % pictures[4] if len(pictures) > 4 else '-', len(pictures), count('reading begins'),
                        ', '.join(e[3] for e in mine if e[2] == 'reading ends'), count('handed over'), count('process started'), held_up))
    (out / 'summary.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    lines = []
    for (name, which), found in stacks.items():
        lines.append('===== %s, %s: %d samples' % (name, which, found.get('(samples)', 0)))
        lines += ['%6d  %s' % (n, key) for key, n in sorted(found.items(), key=lambda kv: -kv[1])[:70]]
    (out / 'stacks.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    began = {n: t for t, n in result['phases']}
    (out / 'thread.txt').write_text('\n'.join('%s %8.3f %6.0f ms  %s' % (n, a - began.get(n, 0), (b - a) * 1000, what)
                                              for a, b, n, what in line) + '\n', encoding='utf-8')


def finish():
    phase('end')
    try:
        panel = panel_widget()
        rt(False)
        for key, value in held['kept'].items():
            if value is None:
                panel.preferences.store.remove(key)
            else:
                panel.preferences.store.setValue(key, value)
        summary()
        if written:
            with open(str(out / 'written.pkl'), 'wb') as target:
                pickle.dump(written, target, protocol=4)
    except Exception:
        result['errors'].append('finish: ' + traceback.format_exc())
    save()
    QtCore.QTimer.singleShot(2000, lambda: lx.eval('!app.quit'))


def begin(tries=0):
    panel = panel_widget()
    if panel is None:
        if tries < 60:
            QtCore.QTimer.singleShot(1000, lambda: begin(tries + 1))
        return
    try:
        store = panel.preferences.store
        for key in ('xpu2/rt_engine', 'xpu2/renderer', 'xpu2/follow_drags', 'xpu2/rhea_style'):
            held['kept'][key] = store.value(key)
        panel.preferences.set('xpu2/renderer', 'xpu2')
        if os.environ.get('MOONRAY_PROBE_XPU2_RUNTIME'):
            from moonray_modo import native
            native.xpu2_runtime = lambda: pathlib.Path(os.environ['MOONRAY_PROBE_XPU2_RUNTIME'])
            native._XPU2_AVAILABLE[:] = []
            result['xpu2_runtime'] = os.environ['MOONRAY_PROBE_XPU2_RUNTIME']
        result['preferences'] = {key: panel.preferences.get(key) for key in held['kept']}
        hook(panel)
        hook_session()
        timer = QtCore.QTimer(panel)
        timer.timeout.connect(beat)
        timer.start(20)
        if os.environ.get('MOONRAY_PROBE_STACKS') == '1':
            threading.Thread(target=sample_stacks, daemon=True).start()
        run(steps())
    except Exception:
        result['errors'].append('begin: ' + traceback.format_exc())
        finish()


try:
    lx.eval('!!scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    note('scene open')
    lx.eval('moonray.open')
except Exception:
    result['errors'].append('open: ' + traceback.format_exc())
save()
QtCore.QTimer.singleShot(8000, begin)

# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test (tools/launch_gui_probe.py): how long realtime takes to answer, engine by engine, and how often the
scene is read or loaded on the way (the user, 2026-12-23: "there should only be one scene load and near immediate
feedback like MoonLightIPR"). MOONRAY_PROBE_SCENE is opened; for each of MOONRAY_PROBE_ENGINES (moonlightipr, rhea, xpu2):
RT on, MOONRAY_PROBE_GAP seconds; the render camera moved once, as long again; a material's diffuse colour changed, as
long again; RT off and on again with nothing changed, as long again; RT off. Written down with their times: each reading
of Modo's scene, each scene handed over, each process started or ended, the session's lines, each picture shown, and each
time Modo's own thread was held up more than 100 ms, with what it was in. test-results/rt-start/<MOONRAY_PROBE_TAG>/report.json
and a summary (summary.txt), then Modo quits (the probe's test preferences put back).

MOONRAY_PROBE_STEPS=on: RT on alone, engine after engine (rhea,moonlightipr,rhea: what a switch from one to another costs),
MOONRAY_PROBE_GAP seconds each. MOONRAY_PROBE_READINGS: a folder of the test's own for the scene readings the Scene cache keeps
(emptied, a first start; left, the next one); the textures come from the usual folder.

MOONRAY_PROBE_STEPS=drag: in place of the edits the preview is turned with the mouse, as Camera Navigation does (Alt and the
left button, MOONRAY_PROBE_DRAG seconds, a move each 16 ms, the mouse held as the kit sees it: no real mouse moves), twice,
MOONRAY_PROBE_GAP seconds at rest after each; MOONRAY_PROBE_CAMERA names the camera looked through, MOONRAY_PROBE_ON the
seconds of rest before the first drag, MOONRAY_PROBE_EYE where it is put first (x,y,z,rx,ry,rz and how far its target is),
MOONRAY_PROBE_TURN the points a second the mouse moves (110). MOONRAY_PROBE_SIZE (1240x827): the preview fitted to a picture
area that large, as Fit to window makes it. Written down: the pictures a second, the longest wait for one, how many of them
differ from the one before, and eight of them as files."""
import gc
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
from PySide2 import QtCore, QtGui, QtWidgets

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\rt-start') / os.environ.get('MOONRAY_PROBE_TAG', 'run')
out.mkdir(parents=True, exist_ok=True)
GAP = float(os.environ.get('MOONRAY_PROBE_GAP', '15'))
ENGINES = os.environ.get('MOONRAY_PROBE_ENGINES', 'moonlightipr,rhea').split(',')
DRAGS = os.environ.get('MOONRAY_PROBE_STEPS', 'edits') == 'drag'
ON_ALONE = os.environ.get('MOONRAY_PROBE_STEPS') == 'on'
DRAG = float(os.environ.get('MOONRAY_PROBE_DRAG', '4'))
ON = float(os.environ.get('MOONRAY_PROBE_ON', '20'))
TURN = float(os.environ.get('MOONRAY_PROBE_TURN', '110'))
T0 = time.perf_counter()
events = []       # [seconds, phase, kind, text]
result = {'phase': 'open', 'phases': [], 'events': events, 'errors': []}
held = {'kept': {}, 'hooked': set(), 'beat': None, 'in': {}, 'pictures': 0, 'first_of': None}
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


def collected(when, info):
    # Python's garbage collection (the kit's on Modo's own thread, main_thread_gc), where it takes long enough to be seen.
    if when == 'start':
        held['collecting'] = time.perf_counter()
    elif held.get('collecting') is not None:
        took = (time.perf_counter() - held['collecting']) * 1000
        if took > 15:
            note('garbage', 'generation %s collected in %.0f ms (%d found)' % (info.get('generation'), took, info.get('collected', 0)))


gc.callbacks.append(collected)


def beat():
    # Modo's own thread: how late this timer is, is how long it was held up.
    t = time.perf_counter()
    if held['beat'] is not None and t - held['beat'] > 0.12:
        note('modo held', '%.0f ms' % ((t - held['beat']) * 1000))
        for path, times in sorted(held['in'].items(), key=lambda kv: -kv[1])[:4]:
            note('held in', '%d ms: %s' % (times * 10, path))
    held['beat'], held['in'] = t, {}


def watch_beat():
    """While Modo's own thread is held up (beat): what it is in, each 10 ms; no Python in it: Modo's own work."""
    main = threading.main_thread().ident
    while result['phase'] != 'end':
        if held['beat'] is not None and time.perf_counter() - held['beat'] > 0.06:
            path, frame = [], sys._current_frames().get(main)
            while frame is not None and len(path) < 6:
                path.append('%s:%d %s' % (os.path.basename(frame.f_code.co_filename), frame.f_lineno, frame.f_code.co_name))
                frame = frame.f_back
            path = ' < '.join(path) or "Modo's own"
            held['in'][path] = held['in'].get(path, 0) + 1
        time.sleep(0.01)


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

    given = held.setdefault('given', {})    # a render's number -> when it was handed over: how long until its picture is seen

    def number():
        return ('m', panel.renderer.moonlightipr_serial) if getattr(panel.renderer, 'using_moonlightipr', False) else ('x', panel.renderer.session_serial)

    def sent(scene, *a, **k):
        before = held.get('sent') or {}
        camera = scene.get('camera') or {}
        note('handed over', '%s; not as the one before: %s; the camera at %s' % (
            ' '.join(sorted(key for key in scene if key in ('_drag', '_xpu2_drag', '_camera_delta', '_moved_alone', '_realtime'))) or 'unmarked',
            ' '.join(sorted(key for key in set(scene) | set(before) if scene.get(key) is not before.get(key) and scene.get(key) != before.get(key)))[:200] or 'nothing',
            ' '.join('%.7g' % v for v in (camera.get('matrix') or ())[:16])))
        held['sent'] = scene
        began = now()
        try:
            return submit(scene, *a, **k)
        finally:
            given[number()] = began
    panel.renderer.submit = sent
    step = getattr(panel.renderer, 'step', None)
    if step is not None:
        def stepped(*a, **k):
            began = now()
            went = step(*a, **k)
            if went:
                held['sent'] = a[0]
                note('handed over', 'a step on')
                given[number()] = began
            return went
        panel.renderer.step = stepped
    if os.environ.get('MOONRAY_PROBE_PROFILE') == '1':
        # What a drag's looks cost Modo's own thread, function by function (profile.txt).
        import cProfile
        held['profile'] = cProfile.Profile()
        give = panel._submit

        def profiled(*a, **k):
            if 'drag' not in result['phase']:
                return give(*a, **k)
            held['profile'].enable()
            try:
                return give(*a, **k)
            finally:
                held['profile'].disable()
        panel._submit = profiled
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
        if 'drag' in result['phase']:
            held.setdefault('drag', {}).setdefault(result['phase'], []).append((now(), image.copy()))
            seen = ('m', getattr(panel.renderer, 'moonlightipr_newest', None)) if getattr(panel.renderer, 'using_moonlightipr', False) else ('x', getattr(panel.renderer, 'shown_serial', None))
            if seen in given:
                held.setdefault('behind', {}).setdefault(result['phase'], []).append(now() - given[seen])
        if held.get('first_of') != result['phase']:
            held['first_of'] = result['phase']
            keep('first', image)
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


def keep(which, image):
    # Written once everything is measured (finish): a picture's PNG took Modo's own thread .3 to .4 s, in the middle of a drag.
    held.setdefault('files', []).append(('%s-%s.png' % (result['phase'].replace(' ', '-').replace(':', ''), which), image.copy()))


def keep_last():
    panel = panel_widget()
    image = panel.preview.image
    if image is not None and not image.isNull():
        keep('last', image)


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


def mouse(kind, point, buttons):
    preview = panel_widget().preview
    QtWidgets.QApplication.sendEvent(preview, QtGui.QMouseEvent(kind, QtCore.QPointF(point), QtCore.Qt.LeftButton, buttons, QtCore.Qt.AltModifier))


def press():
    """The left button goes down on the picture's middle with Alt held, then a move each 16 ms: right for half the time, and back
    to where it began, or (MOONRAY_PROBE_PATH=there) right all the time at half the speed."""
    from moonray_modo import interaction
    held['dragging'] = interaction.dragging
    interaction.dragging = lambda: True
    held['start'], held['began'], held['moves'] = panel_widget().preview.image_rect().center().toPoint(), time.perf_counter(), 0
    mouse(QtCore.QEvent.MouseButtonPress, held['start'], QtCore.Qt.LeftButton)

    def move():
        t = time.perf_counter() - held['began']
        x = TURN * (min(t, DRAG) / 2 if os.environ.get('MOONRAY_PROBE_PATH') == 'there' else min(t, DRAG - min(t, DRAG)))      # TURN points a second
        held['at'] = held['start'] + QtCore.QPoint(int(x), int(x * 0.15))
        held['moves'] += 1
        mouse(QtCore.QEvent.MouseMove, held['at'], QtCore.Qt.LeftButton)
    held['mover'] = QtCore.QTimer()
    held['mover'].timeout.connect(move)
    held['mover'].start(16)


def let_go():
    from moonray_modo import interaction
    held['mover'].stop()
    mouse(QtCore.QEvent.MouseButtonRelease, held['at'], QtCore.Qt.NoButton)
    note('let go', '%d moves' % held['moves'])
    QtCore.QTimer.singleShot(150, lambda: setattr(interaction, 'dragging', held['dragging']))


def look_through():
    """The camera MOONRAY_PROBE_CAMERA names (its name or identity), chosen in the preview's list; the drags' preferences;
    Rhea's style as MOONRAY_PROBE_RHEA_STYLE says (live, the default; blend, Hybrid; vanilla, Radiance projection; vector)."""
    panel = panel_widget()
    for key, value in (('rt_camera_navigation', True), ('moonlightipr/follow_drags', True), ('xpu2/follow_drags', True),
                       ('xpu2/rhea_style', os.environ.get('MOONRAY_PROBE_RHEA_STYLE') or 'live')):
        panel.preferences.set(key, value)
    cameras = [(c.id, c.name) for c in modo.Scene().items('camera')]
    note('cameras', cameras)
    wanted = os.environ.get('MOONRAY_PROBE_CAMERA', '')
    at = next((panel.camera.findData(i) for i, n in cameras if wanted and wanted in (i, n) and panel.camera.findData(i) >= 0), -1)
    if at < 0 and wanted:
        at = panel.camera.findText(wanted, QtCore.Qt.MatchContains)
    if at >= 0:
        panel.camera.setCurrentIndex(at)
        panel._camera_chosen(at)
    note('camera', '%s (%s)' % (panel.camera.currentText(), panel.camera.currentData()))
    eye = [float(v) for v in os.environ.get('MOONRAY_PROBE_EYE', '').split(',') if v.strip()]
    if len(eye) >= 6:
        lx.eval('camera.transformTo %s %s' % (panel.camera.currentData(), ' '.join('%.7f' % v for v in eye[:6]) + (' targetDistance:%.7f' % eye[6] if len(eye) > 6 else '')))
    fit_window(panel)


def fit_window(panel):
    """MOONRAY_PROBE_SIZE: the window made so large that the picture's own area is, the preview fitted to it."""
    size = os.environ.get('MOONRAY_PROBE_SIZE', '')
    if not size:
        return
    from moonray_modo.preferences import FIT
    wide, high = (int(v) for v in size.lower().split('x'))
    panel.preferences.set('preview_fraction', FIT)
    window = panel.window()
    for _ in range(3):
        window.resize(window.width() + wide - panel.preview.width(), window.height() + high - panel.preview.height())
        QtWidgets.QApplication.processEvents()
    note('window', 'preview %dx%d, window %dx%d' % (panel.preview.width(), panel.preview.height(), window.width(), window.height()))


def steps():
    todo = []
    for turn, engine in enumerate(ENGINES):
        def choose(engine=engine):
            panel = panel_widget()
            if engine == 'moonlightipr':
                panel.preview_engine.setCurrentIndex(panel.preview_engine.findData('moonlightipr'))
            else:
                panel.preferences.set('xpu2/rt_engine', engine)
                panel._preferences_changed()
                panel.preview_engine.setCurrentIndex(panel.preview_engine.findData('moonray'))
            if DRAGS:
                look_through()
        if ON_ALONE:
            name = '%d %s' % (turn + 1, engine)
            todo += [(name + ': chosen', choose, 4.0), (name + ': rt on', lambda: rt(True), GAP), (name + ': rt off', lambda: rt(False), 4.0)]
            continue
        if DRAGS:
            todo += [(engine + ': chosen', choose, 4.0), (engine + ': rt on', lambda: rt(True), ON), (engine + ': drag', press, DRAG),
                     (engine + ': let go', let_go, GAP), (engine + ': drag again', press, DRAG), (engine + ': let go again', let_go, GAP),
                     (engine + ': rt off', lambda: rt(False), 4.0)]
            continue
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
    # What XPU2 rendered with, first: a test whose graphics card was not used says so.
    said = sorted({e[3].split('preview session: ')[1].split(',')[0] for e in result['events'] if 'preview session: ' in str(e[3])})
    if said:
        lines.insert(0, 'XPU2 rendered with: ' + ', '.join(said))
    (out / 'summary.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    for name, shown in (held.get('drag') or {}).items():
        began = next(t for t, n in result['phases'] if n == name)
        times, small, changes = [t - began for t, _ in shown], None, 0
        for k, (t, image) in enumerate(shown):
            before, small = small, image.scaled(96, 54, QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.SmoothTransformation).convertToFormat(QtGui.QImage.Format_RGB888)
            if before is not None:
                a, b = bytes(before.constBits()), bytes(small.constBits())
                changes += sum(abs(x - y) for x, y in zip(a[::7], b[::7])) / max(1, len(a[::7])) > 0.6
            if k % max(1, len(shown) // 8) == 0:
                image.save(str(out / ('%s-%05.2f.png' % (name.replace(' ', '-').replace(':', ''), t - began))))
        gaps = [b - a for a, b in zip([0.0] + times, times + [DRAG])]
        with open(str(out / 'summary.txt'), 'a', encoding='utf-8') as f:
            late = sorted((held.get('behind') or {}).get(name) or [0.0])
            f.write('%-20s %d pictures in %.1f s (%.1f a second), %d of them turned; longest wait %.2f s; %.0f ms behind the hand (most %.0f), at %s\n' % (
                name, len(shown), DRAG, len(shown) / DRAG, changes, max(gaps), 1000 * late[len(late) // 2], 1000 * late[-1], ' '.join('%.2f' % t for t in times[:60])))
    lines = []
    for (name, which), found in stacks.items():
        lines.append('===== %s, %s: %d samples' % (name, which, found.get('(samples)', 0)))
        lines += ['%6d  %s' % (n, key) for key, n in sorted(found.items(), key=lambda kv: -kv[1])[:70]]
    (out / 'stacks.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    began = {n: t for t, n in result['phases']}
    (out / 'thread.txt').write_text('\n'.join('%s %8.3f %6.0f ms  %s' % (n, a - began.get(n, 0), (b - a) * 1000, what)
                                              for a, b, n, what in line) + '\n', encoding='utf-8')


def full_collection():
    # MOONRAY_PROBE_GC=1: what a full collection of Python's garbage costs Modo's thread with this scene read, as it is, and
    # once what lives has been set aside (gc.freeze).
    for what in ('as it is', 'again', 'set aside'):
        if what == 'set aside':
            gc.freeze()
        count, began = len(gc.get_objects()), time.perf_counter()
        found = gc.collect(2)
        note('full collection', '%s: %.0f ms, %d objects looked at, %d found' % (what, (time.perf_counter() - began) * 1000, count, found))
    gc.unfreeze()


def finish():
    phase('end')
    try:
        panel = panel_widget()
        if os.environ.get('MOONRAY_PROBE_GC') == '1':
            full_collection()
        rt(False)
        for key, value in held['kept'].items():
            if value is None:
                panel.preferences.store.remove(key)
            else:
                panel.preferences.store.setValue(key, value)
        summary()
        for name, image in held.get('files', []):
            image.save(str(out / name))
        if held.get('profile'):
            import io
            import pstats
            text = io.StringIO()
            pstats.Stats(held['profile'], stream=text).sort_stats('cumulative').print_stats(70)
            (out / 'profile.txt').write_text(text.getvalue(), encoding='utf-8')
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
        for key in ('xpu2/rt_engine', 'xpu2/renderer', 'xpu2/follow_drags', 'xpu2/rhea_style', 'moonlightipr/follow_drags', 'rt_camera_navigation', 'preview_camera',
                    'preview_fraction'):
            held['kept'][key] = store.value(key)
        panel.preferences.set('xpu2/renderer', 'xpu2')
        if os.environ.get('MOONRAY_PROBE_XPU2_RUNTIME'):
            from moonray_modo import native
            native.xpu2_runtime = lambda: pathlib.Path(os.environ['MOONRAY_PROBE_XPU2_RUNTIME'])
            native._XPU2_AVAILABLE[:] = []
            result['xpu2_runtime'] = os.environ['MOONRAY_PROBE_XPU2_RUNTIME']
            # The window's opening asked already which devices there are (first_start), of the test profile's kit, which holds
            # no XPU2: no graphics card, and every render of the test the processor's alone. Asked again of this one.
            from moonray_modo import devices
            result['devices'] = [devices.listed(again=True), devices.mode()]
        result['preferences'] = {key: panel.preferences.get(key) for key in held['kept']}
        hook(panel)
        hook_session()
        timer = QtCore.QTimer(panel)
        timer.timeout.connect(beat)
        timer.start(20)
        threading.Thread(target=watch_beat, daemon=True).start()
        if os.environ.get('MOONRAY_PROBE_STACKS') == '1':
            threading.Thread(target=sample_stacks, daemon=True).start()
        run(steps())
    except Exception:
        result['errors'].append('begin: ' + traceback.format_exc())
        finish()


try:
    if os.environ.get('MOONRAY_PROBE_READINGS'):
        from moonray_modo import cache_folder
        usual = cache_folder._file

        def filed(kind, signature):
            path = usual(kind, signature)
            return pathlib.Path(os.environ['MOONRAY_PROBE_READINGS']) / kind / path.name if kind in ('Scenes', 'Geometry') else path
        cache_folder._file = filed
    lx.eval('!!scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    note('scene open')
    lx.eval('moonray.open')
except Exception:
    result['errors'].append('open: ' + traceback.format_exc())
save()
QtCore.QTimer.singleShot(8000, begin)

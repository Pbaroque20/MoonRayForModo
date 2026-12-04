# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Soak suite: a session's stability (stage A, in a test Modo; tools/soak/watch_session.py runs it and watches it).

Not a picture grid: for each engine in turn (MOONRAY_SOAK_ENGINES, default "moonray xpu2 moonlightipr") realtime is
switched on and a loop of edits is run for MOONRAY_SOAK_MINUTES (default 10) per engine:

    move an item, change a material channel, add a cube, change the light, change the camera, delete the cube,
    RT off and on again, Render then Stop (RT off for it, on again after)

each edit followed by a wait for the preview's picture to change (MOONRAY_SOAK_PICTURE_SECONDS, 60). Then the close
path of his crash report (2026-11-29: after MoonRay realtime, with several scenes open, closing a scene brings Modo's
"save changes?" prompt, Save does not save and Modo crashes): a second scene saved, closed and opened again, made dirty,
realtime on over it (MOONRAY_SOAK_CLOSE_ENGINE, xpu2; MOONRAY_SOAK_CLOSE_RT on|off, on), then each scene closed with
Modo's own scene.close (no '!': the prompt is asked) and the prompt answered by MOONRAY_SOAK_SAVE_ANSWERS ("save,discard":
the second scene Save, the first Don't Save; 'manual' leaves it to a person, with --show). Modo then quits.

Engines: 'moonray' is the preview engine MoonRay with Preferences > XPU2 > Renderer set to MoonRay XPU ('xpu'); 'xpu2'
the same with MoonRay XPU2 ('xpu2', the default); 'moonlightipr' the preview engine MoonLightIPR.

Out (MOONRAY_SOAK_OUT or test-results/soak/session): progress.jsonl (a JSON line per step, a heartbeat every 5 s: the
watcher's hang clock), probe.json (every step, its time and any exception), terminal.txt (the MoonRay Terminal)."""
import json
import os
import pathlib
import time
import traceback

import lx
import modo
from PySide2 import QtCore, QtWidgets

ROOT = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
OUT = pathlib.Path(os.environ.get('MOONRAY_SOAK_OUT') or ROOT / 'test-results/soak/session')
OUT.mkdir(parents=True, exist_ok=True)
ROOT_KIT_RUNTIME = ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime'
MINUTES = float(os.environ.get('MOONRAY_SOAK_MINUTES', '10'))
ENGINES = os.environ.get('MOONRAY_SOAK_ENGINES', 'moonray xpu2 moonlightipr').split()
PICTURE_SECONDS = float(os.environ.get('MOONRAY_SOAK_PICTURE_SECONDS', '60'))
STEP_GAP_MS = int(float(os.environ.get('MOONRAY_SOAK_STEP_SECONDS', '3')) * 1000)
RENDER_SECONDS = float(os.environ.get('MOONRAY_SOAK_RENDER_SECONDS', '15'))
CLOSE_ENGINE = os.environ.get('MOONRAY_SOAK_CLOSE_ENGINE', 'xpu2')
CLOSE_RT = os.environ.get('MOONRAY_SOAK_CLOSE_RT', 'on') == 'on'
SAVE_ANSWERS = (os.environ.get('MOONRAY_SOAK_SAVE_ANSWERS') or 'save,discard').split(',')
# Each engine: the preview engine (panel.preview_engine's data) and Preferences > XPU2 > Renderer (preferences.py KEYS).
ENGINE_SETUP = {'moonray': ('moonray', 'xpu'), 'xpu2': ('moonray', 'xpu2'), 'moonlightipr': ('moonlightipr', None)}
# The prompt's buttons, by answer (the words of Modo's save prompt are not in this repository: UNVERIFIED, every button
# seen is recorded so that the list can be put right after a first run).
BUTTONS = {'save': ('Save', 'Yes', 'Save Changes'), 'discard': ("Don't Save", 'Dont Save', 'Discard', 'No', 'Close Without Saving'),
           'cancel': ('Cancel',)}
LOOP = ('move', 'material', 'add', 'light', 'camera', 'delete', 'rt_toggle', 'render_stop')

report = {'suite': 'session', 'minutes': MINUTES, 'engines': ENGINES, 'steps': [], 'errors': [], 'dialogs': [], 'close': {}}
held = {'began': time.monotonic(), 'wall': time.time(), 'phase': 'setup', 'n': 0}
progress = (OUT / 'progress.jsonl').open('a', encoding='utf-8')


def stamp():
    return round(time.monotonic() - held['began'], 2)


def line(kind, **fields):
    """A progress line for the watcher (flushed at once: a crash must not take the last lines with it)."""
    entry = dict({'t': stamp(), 'wall': round(time.time(), 2), 'kind': kind, 'phase': held['phase']}, **fields)
    try:
        progress.write(json.dumps(entry, default=str) + '\n')
        progress.flush()
        os.fsync(progress.fileno())
    except Exception:
        pass
    return entry


def save():
    report['at'] = stamp()
    try:
        from moonray_modo import terminal
        rows = ['%8.2f %-7s %s: %s' % (when - held['wall'], kind, source, text[:300])
                for _, when, kind, source, text in terminal.entries()
                if not text.startswith(('@@MODO_TILES', '@@MODO_WORKERS', '@@MODO_GPU_WORKERS', '@@MODO_PROGRESS'))]
        (OUT / 'terminal.txt').write_text('\n'.join(rows[-4000:]), encoding='utf-8')
    except Exception:
        report['terminal_error'] = traceback.format_exc(limit=2)
    (OUT / 'probe.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')


def later(ms, call):
    def run():
        try:
            call()
        except Exception:
            text = traceback.format_exc()
            report['errors'].append({'t': stamp(), 'phase': held['phase'], 'in': getattr(call, '__name__', '?'), 'error': text})
            line('exception', where=getattr(call, '__name__', '?'), error=text[-1500:])
            save()
            # A failed step does not end the soak: the loop goes on (a crash or a hang is what it looks for).
            if held['phase'] != 'quit':
                QtCore.QTimer.singleShot(STEP_GAP_MS, next_step if held['phase'] in ENGINES else finish)
    QtCore.QTimer.singleShot(int(ms), run)


# -- the preview window ---------------------------------------------------------------------------------------------
def panel():
    # live_panels, not QApplication.allWidgets(): wrapping every Modo widget crashed Modo as it quit (panel.py).
    from moonray_modo.panel import live_panels
    panels = live_panels()
    return panels[0] if panels else None


def state():
    p = panel()
    if p is None:
        return {'panel': None}
    session = getattr(getattr(p, 'renderer', None), 'session', None)
    try:
        running = session.running() if session is not None and hasattr(session, 'running') else None
    except Exception:
        running = 'error'
    return {'status': p.status.text()[:200], 'button': p.start.text(), 'rt': p.rt.isChecked(), 'rendering': p._rendering,
            'engine': p.preview_engine.currentData(), 'xpu2': getattr(session, 'xpu2_active', None), 'running': running}


def picture_key():
    p = panel()
    if p is None:
        return None
    image = p.preview.image
    return None if image.isNull() else image.cacheKey()


def wait_picture(entry, then, limit=None):
    """Until the preview's picture is another than the one held at the edit, or limit seconds: noted in entry."""
    limit = PICTURE_SECONDS if limit is None else limit
    began = time.monotonic()

    def look():
        if picture_key() not in (None, held.get('picture')):
            entry['picture_seconds'] = round(time.monotonic() - began, 2)
            then()
            return
        if time.monotonic() - began > limit:
            entry['picture_seconds'] = None
            entry['stall'] = 'no new picture in %g s' % limit
            entry['state_at_stall'] = state()
            then()
            return
        later(250, look)
    later(250, look)


def set_rt(on):
    p = panel()
    if p is not None and p.rt.isChecked() != on:
        p.rt.click()
    return p is not None and p.rt.isChecked() == on


def choose_engine(name):
    p = panel()
    engine, renderer = ENGINE_SETUP[name]
    if renderer is not None:
        # Read again at the session's launch (persistent.xpu2_chosen is part of its signature: a change starts it again).
        p.preferences.set('xpu2/renderer', renderer)
    p.preview_engine.setCurrentIndex(p.preview_engine.findData(engine))
    return p.preview_engine.currentData() == engine


# -- the scene ------------------------------------------------------------------------------------------------------
def cube(name, x, y=0.5, size=1.0, height=1.0):
    """A mesh made by Modo's commands, as tools/probe_assign_dialog.py makes one (an item added outside a command is refused)."""
    lx.eval('select.typeFrom item')
    lx.eval('item.create mesh')
    lx.eval('tool.set prim.cube on')
    for key, value in (('cenX', x), ('cenY', y), ('cenZ', 0.0), ('sizeX', size), ('sizeY', height), ('sizeZ', size),
                       ('segmentsX', 1), ('segmentsY', 1), ('segmentsZ', 1)):
        lx.eval('tool.attr prim.cube %s %s' % (key, value))
    lx.eval('tool.apply')
    lx.eval('tool.set prim.cube off')
    mesh = modo.Scene().selected[0]
    lx.eval('!item.name {%s} item:{%s}' % (name, mesh.id))
    return mesh.id


def channel(item_id, name, value):
    lx.eval('item.channel {%s} {%s} item:{%s}' % (name, value, item_id))


def move(item_id, axis, value):
    lx.eval('select.item {%s} set' % item_id)
    lx.eval('transform.channel pos.%s %s' % (axis, value))


def scene_files():
    count = lx.eval('query sceneservice scene.N ?')
    return [lx.eval('query sceneservice scene.file ? %d' % i) or lx.eval('query sceneservice scene.name ? %d' % i)
            for i in range(count)]


def setup():
    scene = modo.Scene()
    held['scene_a'] = str(OUT / 'soak-scene-a.lxo')
    held['scene_b'] = str(OUT / 'soak-scene-b.lxo')
    held['cube'] = cube('Soak Cube', 0.0)
    held['floor'] = cube('Soak Floor', 0.0, y=-0.05, size=8.0, height=0.1)
    held['material'] = next(iter(scene.items('advancedMaterial'))).id
    lights = list(scene.items('sunLight')) or list(scene.items('light'))
    held['light'] = lights[0].id if lights else None
    held['camera'] = scene.renderCamera.id
    lx.eval('!scene.saveAs {%s} $LXOB false' % held['scene_a'])
    line('setup', items={k: held[k] for k in ('cube', 'material', 'light', 'camera')}, scene=held['scene_a'])
    lx.eval('moonray.page preview')
    later(4000, start_engine)


def safe_setup():
    try:
        setup()
    except Exception:
        # The floor's refused channel (or any other) must not stop the soak.
        text = traceback.format_exc()
        report['errors'].append({'t': stamp(), 'phase': 'setup', 'in': 'setup', 'error': text})
        line('exception', where='setup', error=text[-1500:])
        if 'material' not in held:
            scene = modo.Scene()
            held['material'] = next(iter(scene.items('advancedMaterial'))).id
            lights = list(scene.items('sunLight')) or list(scene.items('light'))
            held['light'] = lights[0].id if lights else None
            held['camera'] = scene.renderCamera.id
            lx.eval('!scene.saveAs {%s} $LXOB false' % held['scene_a'])
        lx.eval('moonray.page preview')
        later(4000, start_engine)


# -- the loop -------------------------------------------------------------------------------------------------------
def start_engine():
    if panel() is None:
        held['panel_waits'] = held.get('panel_waits', 0) + 1
        if held['panel_waits'] > 30:
            raise RuntimeError('no MoonRay preview window after moonray.page preview')
        later(1000, start_engine)
        return
    if not held.get('runtime_set'):
        # The test profile's kit is the repo's, which has no runtime of its own: its preview said "The selected runtime
        # has no XPU GPU program/CUDA runtime" and rendered nothing in any engine (the session soak, 2026-11-30). The
        # staged kit's runtime (MOONRAY_PROBE_RUNTIME names another), in the test profile's preferences only.
        held['runtime_set'] = True
        chosen = os.environ.get('MOONRAY_PROBE_RUNTIME') or str(ROOT_KIT_RUNTIME)
        try:
            panel().preferences.set('runtime', chosen)
            line('runtime', runtime=chosen)
        except Exception:
            report['errors'].append({'t': stamp(), 'phase': 'setup', 'in': 'runtime', 'error': traceback.format_exc(limit=2)})
    name = ENGINES[held['engine_index']]
    held['phase'] = name
    held['engine_began'] = time.monotonic()
    held['n'] = 0
    set_rt(False)
    entry = {'t': stamp(), 'phase': name, 'step': 'engine_start', 'chosen': choose_engine(name)}
    held['picture'] = picture_key()
    entry['rt_on'] = set_rt(True)
    report['steps'].append(entry)
    line('phase', engine=name, minutes=MINUTES)

    def first():
        entry.update(state())
        entry['seconds'] = round(time.monotonic() - held['engine_began'], 2)
        line('step', **entry)
        save()
        later(STEP_GAP_MS, next_step)
    wait_picture(entry, first, limit=max(PICTURE_SECONDS, 600))


def next_step():
    name = held['phase']
    if time.monotonic() - held['engine_began'] > MINUTES * 60:
        set_rt(False)
        line('phase_end', engine=name, steps=held['n'])
        held['engine_index'] += 1
        if held['engine_index'] < len(ENGINES):
            later(8000, start_engine)
        else:
            later(8000, close_phase)
        save()
        return
    kind = LOOP[held['n'] % len(LOOP)]
    held['n'] += 1
    entry = {'t': stamp(), 'phase': name, 'step': kind, 'n': held['n']}
    report['steps'].append(entry)
    began = time.monotonic()

    def done():
        entry['seconds'] = round(time.monotonic() - began, 2)
        entry.update(state())
        line('step', **entry)
        if held['n'] % 8 == 0:
            save()
        later(STEP_GAP_MS, next_step)

    try:
        held['picture'] = picture_key()
        n = held['n']
        if kind == 'move':
            move(held['cube'], 'X', round(((n // len(LOOP)) % 5 - 2) * 0.4 + 0.1, 3))
        elif kind == 'material':
            channel(held['material'], 'diffAmt', round(0.2 + (n * 0.137) % 0.7, 3))
            channel(held['material'], 'rough', round(0.1 + (n * 0.071) % 0.8, 3))
        elif kind == 'add':
            held['added'] = cube('Soak Added %d' % n, 2.0)
        elif kind == 'light':
            if held.get('light'):
                channel(held['light'], 'radiance', round(1.0 + (n % 5) * 0.5, 2))
                lx.eval('select.item {%s} set' % held['light'])
                lx.eval('transform.channel rot.X %s' % round(-30 - (n % 3) * 10, 1))
            else:
                entry['skipped'] = 'no light in the scene'
        elif kind == 'camera':
            channel(held['camera'], 'focalLen', round(0.035 + (n % 4) * 0.01, 3))
            move(held['camera'], 'Y', round(1.0 + (n % 3) * 0.3, 2))
        elif kind == 'delete':
            if held.get('added'):
                lx.eval('select.item {%s} set' % held.pop('added'))
                lx.eval('!item.delete')
            else:
                entry['skipped'] = 'nothing added'
        elif kind == 'rt_toggle':
            entry['off'] = set_rt(False)
            later(3000, lambda: (entry.update(on=set_rt(True)), held.update(picture=picture_key()),
                                 wait_picture(entry, done, limit=max(PICTURE_SECONDS, 120))))
            return
        elif kind == 'render_stop':
            render_then_stop(entry, done)
            return
    except Exception:
        entry['error'] = traceback.format_exc()[-1500:]
        report['errors'].append({'t': stamp(), 'phase': name, 'in': kind, 'error': entry['error']})
        done()
        return
    wait_picture(entry, done)


def render_then_stop(entry, then):
    """RT off, Render, RENDER_SECONDS of it (or its end), Stop (or Pause: XPU2 under Safe Denoising), until it has
    stopped (60 s at most), then RT on again."""
    p = panel()
    entry['rt_off'] = set_rt(False)

    def press():
        p.start.click()
        entry['pressed'] = p.start.text()
        began = time.monotonic()

        def look():
            if not p._rendering and time.monotonic() - began > 3:
                entry['ended_by_itself'] = round(time.monotonic() - began, 2)
                again()
                return
            if time.monotonic() - began > RENDER_SECONDS:
                entry['stop_pressed_on'] = p.start.text()
                p.start.click()
                stopped = time.monotonic()

                def wait_stop():
                    if not p._rendering:
                        entry['stop_seconds'] = round(time.monotonic() - stopped, 2)
                        again()
                    elif time.monotonic() - stopped > 60:
                        entry['stall'] = 'still rendering 60 s after Stop'
                        entry['state_at_stall'] = state()
                        again()
                    else:
                        later(250, wait_stop)
                later(250, wait_stop)
                return
            later(500, look)
        later(500, look)

    def again():
        held['picture'] = picture_key()
        entry['rt_on'] = set_rt(True)
        wait_picture(entry, then, limit=max(PICTURE_SECONDS, 120))
    later(2000, press)


# -- the close path of the crash report -----------------------------------------------------------------------------
def answerer_tick():
    """Modo's prompt while scene.close waits on it: answered by its buttons (QApplication.activeModalWidget, else a
    visible top-level window with buttons, as tools/probe_gui_realtime_camera.py answers the Octane popup). This runs
    only if Qt's timers tick under the prompt (UNVERIFIED for this prompt; the realtime-camera probe found that scene
    open's popups hold Python still). If they do not, the watcher sees the heartbeat stop and records Modo's windows."""
    answer = held.get('answer')
    if not answer:
        return
    try:
        widget = QtWidgets.QApplication.activeModalWidget()
        candidates = [widget] if widget is not None else [w for w in QtWidgets.QApplication.topLevelWidgets()
                                                          if w.isVisible() and w is not held.get('main')]
        for widget in candidates:
            buttons = {b.text().replace('&', ''): b for b in widget.findChildren(QtWidgets.QAbstractButton) if b.isVisible()}
            if not buttons:
                continue
            words = (widget.windowTitle() + ' ' + ' '.join(l.text() for l in widget.findChildren(QtWidgets.QLabel)))[:400]
            seen = {'t': stamp(), 'scene': held.get('closing'), 'kind': type(widget).__name__, 'text': words,
                    'buttons': sorted(buttons), 'answer': answer, 'pressed': None}
            if answer != 'manual':
                for label in BUTTONS.get(answer, ()):
                    if label in buttons:
                        seen['pressed'] = label
                        report['dialogs'].append(seen)
                        line('dialog', **seen)
                        held['answer'] = None
                        buttons[label].click()
                        return
            key = seen['kind'] + words[:120]
            if key not in held.setdefault('noted', set()):
                held['noted'].add(key)
                report['dialogs'].append(seen)
                line('dialog', **seen)
    except Exception:
        line('exception', where='answerer', error=traceback.format_exc()[-800:])


def close_phase():
    held['phase'] = 'close'
    line('phase', engine=CLOSE_ENGINE, close_rt=CLOSE_RT, answers=SAVE_ANSWERS)
    held['main'] = next((w for w in QtWidgets.QApplication.topLevelWidgets()
                         if isinstance(w, QtWidgets.QMainWindow) and w.isVisible()), None)
    c = report['close']
    c['engine'] = CLOSE_ENGINE
    c['chosen'] = choose_engine(CLOSE_ENGINE)
    # The second scene: made, saved (so that Save has a file and asks no file dialog), closed and opened again.
    lx.eval('scene.new')
    held['cube_b'] = cube('Soak Cube B', 0.0)
    lx.eval('!scene.saveAs {%s} $LXOB false' % held['scene_b'])
    lx.eval('!scene.close')
    lx.eval('!scene.open {%s} normal' % held['scene_b'])
    c['open'] = scene_files()
    c['b_saved_mtime'] = os.path.getmtime(held['scene_b'])
    line('close_step', step='second scene opened', scenes=c['open'])
    held['picture'] = picture_key()
    c['rt_on'] = set_rt(True)
    entry = {}
    wait_picture(entry, lambda: (c.update(rt_first_picture=entry.get('picture_seconds')), later(5000, dirty_b)),
                 limit=max(PICTURE_SECONDS, 300))


def dirty_b():
    c = report['close']
    # Made dirty under realtime: the cube moved (the item is found again by name: the scene was opened from its file).
    found = next((i for i in modo.Scene().items('mesh') if i.name == 'Soak Cube B'), None)
    if found is not None:
        held['cube_b'] = found.id
        move(found.id, 'X', 0.7)
    c['b_dirty_by'] = 'cube moved' if found is not None else 'cube not found'
    line('close_step', step='second scene dirty', how=c['b_dirty_by'])
    held['picture'] = picture_key()
    wait_picture({}, lambda: later(4000, close_one), limit=60)


def close_one():
    """The current scene closed by Modo's scene.close (the prompt asked), answered by SAVE_ANSWERS in turn."""
    c = report['close']
    index = len(c.setdefault('closes', []))
    if index >= 2:
        later(3000, finish)
        return
    if index == 0 and not CLOSE_RT:
        c['rt_off_before_close'] = set_rt(False)
    files = scene_files()
    # The second scene first (as the report has it: the other scene of several closed), then the first.
    target = held['scene_b'] if index == 0 else held['scene_a']
    at = next((i for i, f in enumerate(files) if f and pathlib.Path(f).name == pathlib.Path(target).name), None)
    entry = {'t': stamp(), 'scene': target, 'open_before': files, 'answer': SAVE_ANSWERS[min(index, len(SAVE_ANSWERS) - 1)],
             'rt': panel().rt.isChecked() if panel() else None, 'mtime_before': os.path.getmtime(target)}
    c['closes'].append(entry)
    if at is None:
        entry['error'] = 'scene not open'
        later(1000, close_one)
        return
    lx.eval('scene.set %d' % at)
    held['closing'] = pathlib.Path(target).name
    held['answer'] = entry['answer']
    line('close_step', step='closing', **{k: entry[k] for k in ('scene', 'answer', 'rt')})
    save()
    began = time.monotonic()
    try:
        lx.eval('scene.close')
        entry['returned'] = True
    except Exception:
        # Cancel (or a refused close) raises.
        entry['returned'] = False
        entry['error'] = traceback.format_exc()[-800:]
    held['answer'] = None
    entry['close_seconds'] = round(time.monotonic() - began, 2)
    entry['dialog_answered_in_probe'] = any(d.get('scene') == held['closing'] and d.get('pressed') for d in report['dialogs'])
    entry['saved'] = os.path.getmtime(target) != entry['mtime_before']
    entry['open_after'] = scene_files()
    line('close_step', step='closed', **{k: entry.get(k) for k in ('scene', 'returned', 'saved', 'close_seconds',
                                                                   'dialog_answered_in_probe', 'open_after')})
    save()

    def survived():
        entry['survived_8s'] = True
        entry['state'] = state()
        line('close_step', step='survived', scene=target)
        save()
        later(2000, close_one)
    later(8000, survived)


def finish():
    if held['phase'] == 'quit':
        return
    held['phase'] = 'quit'
    try:
        set_rt(False)
    except Exception:
        pass
    report['done'] = True
    line('quit')
    save()
    # Modo let quit, not killed: a test Modo killed asks at its next start about the work it lost.
    QtCore.QTimer.singleShot(6000, lambda: lx.eval('!app.quit'))


def heartbeat():
    try:
        s = state() if held['phase'] != 'quit' else {}
    except Exception:
        s = {'state_error': True}
    line('heartbeat', **s)


held['engine_index'] = 0
beat = QtCore.QTimer()
beat.timeout.connect(heartbeat)
beat.start(5000)
answers = QtCore.QTimer()
answers.timeout.connect(answerer_tick)
answers.start(250)
line('begin', minutes=MINUTES, engines=ENGINES, pid=os.getpid())
later(3000, safe_setup)
save()

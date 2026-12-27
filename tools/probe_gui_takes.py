# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI (tools/launch_gui_probe.py): the takes of real renders in Modo's preview window. PROBE_SCENE is opened, made small
(PROBE_SIZE, its width) and rendered as PROBE_STEPS says, a JSON list of steps, each of them any of
  engine: XPU2, MoonRay, LS or MoonLightIPR        store: scene settings changed first (scene_settings' names; dicts merged)
  rt: seconds realtime follows the scene (no take)  look: ways of comparing photographed after it (a, b, split, difference)
  stop: seconds after which it is stopped by hand   keep: true presses Keep Picture           back: true: Use A's Settings
  buffer: the buffer shown                          longest: seconds it is waited for (60)
What each take says, how long each render took from the click, and the pictures: MOONRAY_PROBE_OUT/report.json and *.png. The
scene is never saved; Modo then quits. MOONRAY_PROBE_XPU2_RUNTIME: XPU2 from there. PROBE_NO_READINGS: the renderer is not asked how
noisy its picture is, to see what the asking costs."""
import json
import os
import pathlib
import time
import traceback

import lx
import modo
from PySide2 import QtCore, QtWidgets

OUT = pathlib.Path(os.environ['MOONRAY_PROBE_OUT'])
OUT.mkdir(parents=True, exist_ok=True)
STEPS = json.loads(os.environ['PROBE_STEPS'])
result = {'errors': [], 'steps': []}
held = {'ended': 0, 'status': []}


def save():
    (OUT / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def later(ms, step, *arguments):
    def run():
        try:
            step(*arguments)
        except Exception:
            result['errors'].append(getattr(step, '__name__', 'step') + ': ' + traceback.format_exc())
            finish()
        save()
    QtCore.QTimer.singleShot(int(ms), run)


def build():
    from moonray_modo import native
    if os.environ.get('MOONRAY_PROBE_XPU2_RUNTIME'):
        native.xpu2_runtime = lambda: pathlib.Path(os.environ['MOONRAY_PROBE_XPU2_RUNTIME'])
        native._XPU2_AVAILABLE[:] = []
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    wide = int(os.environ.get('PROBE_SIZE', '480'))
    output = modo.Scene().renderItem
    size = [output.channel(name).get() for name in ('resX', 'resY')]
    output.channel('resX').set(wide)
    output.channel('resY').set(max(16, int(round(wide * size[1] / float(size[0])))))
    lx.eval('moonray.page preview')
    later(7000, first)


def ended(*_):
    held['ended'] += 1


def heard(text):
    held.setdefault('heard', []).append((round(time.monotonic() - held.get('asked', 0), 1), str(text)[:110]))
    del held['heard'][:-14]


def first():
    from moonray_modo.panel import live_panels
    p = held['panel'] = next(iter(live_panels()))
    p.renderer.finished.connect(ended)
    p.renderer.kept.connect(ended)
    p.renderer.stopped.connect(ended)
    p.renderer.status.connect(heard)
    p.renderer.failed.connect(lambda message: held['status'].append('FAILED ' + str(message)[:300]))
    p.takes_button.setChecked(True)
    if os.environ.get('PROBE_NO_READINGS'):
        from moonray_modo.render import Renderer
        Renderer._ask_readings = lambda self, request, snapshot: setattr(self, 'readings', None)
    window = p.window()
    result['window'] = [window.metaObject().className(), p.width(), p.height()]
    begin(0)


def take_words(take):
    frame = take.frame or {}
    return {'number': take.number, 'name': take.name, 'engine': take.engine, 'lines': take.lines(), 'sampling': take.sampling, 'size': take.size,
            'seconds': take.seconds, 'whole': take.whole, 'samples': take.samples, 'noise': take.noise, 'worst': take.worst, 'measuring': take.measuring,
            'trouble': take.trouble, 'parts': take.parts, 'files': sorted(frame.get('files', {})), 'stored': sorted(frame.get('stored') or {}),
            'megabytes': round(take.bytes / 1e6, 1), 'thumbnail': take.thumbnail is not None, 'by hand': take.by_hand}


def begin(index):
    from moonray_modo import native, takes
    p, step = held['panel'], STEPS[index]
    engine = step.get('engine', held.get('engine', 'XPU2'))
    if engine != held.get('engine'):
        p.preferences.store.setValue('xpu2/renderer', 'xpu2' if engine == 'XPU2' else 'moonray')
        native.settings_forget()
        # (MoonRay LS is in the list only where MoonRay XPU is chosen.)
        p._sync_engines()
        p.preview_engine.setCurrentIndex(p.preview_engine.findData({'LS': 'moonray_ls', 'MoonLightIPR': 'moonlightipr'}.get(engine, 'moonray')))
        held['engine'] = engine
    if step.get('store'):
        now = p._settings_values_stored()
        p._store(**{name: dict(now.get(name) or {}, **value) if isinstance(value, dict) else value for name, value in step['store'].items()})
    if step.get('buffer'):
        p.buffer.setCurrentIndex(p.buffer.findData(step['buffer']))
    held['since'], held['asked'], held['takes'] = held['ended'], time.monotonic(), len(takes.STORE.takes)
    held['shown'] = None
    held['status'] = []
    held['heard'] = []
    if step.get('rt'):
        p.rt.setChecked(True)
        later(1000 * step['rt'], follow_over, index)
        return
    p.start_render()
    held['read'] = time.monotonic() - held['asked']
    later(100, waited, index)


def follow_over(index):
    p, step = held['panel'], STEPS[index]
    if step.get('look'):
        p.takes.set_mode(step['look'][0])
        QtWidgets.QApplication.processEvents()
        p.grab().save(str(OUT / ('%d rt %s.png' % (index + 1, step['look'][0]))))
    if step.get('keep'):
        p.takes.keep()
    later(1200, rt_off, index)


def rt_off(index):
    p = held['panel']
    result['steps'].append({'step': STEPS[index], 'names': p.takes.names(), 'status': p.status.text()[:120], 'info': p.image_info.text(),
                            'backend': p.renderer.backend_status})
    p.rt.setChecked(False)
    later(2500, go_on, index)


def waited(index):
    p, step = held['panel'], STEPS[index]
    passed = time.monotonic() - held['asked']
    if held['shown'] is None and not p.preview.image.isNull():
        held['shown'] = passed
    if step.get('stop') and passed > step['stop'] and not held.get('stopping'):
        held['stopping'] = True
        p.stop()
    if (held['ended'] > held['since'] and passed > 1) or passed > step.get('longest', 25) or held['status']:
        held['stopping'] = False
        if step.get('keep'):
            later(600, lambda: held['panel'].takes.keep())
        later(1200, measured, index, round(passed, 1), time.monotonic())
    else:
        later(50, waited, index)


def measured(index, passed, since):
    """The noise worked out, and the picture and its card there."""
    p = held['panel']
    board = p.takes
    if (board.measured or board.collecting is not None or board.pictures.worker is not None or p.renderer.buffers.worker is not None) and time.monotonic() - since < 15:
        later(50, measured, index, passed, since)
        return
    later(300, look, index, passed, round(time.monotonic() - since, 2))


def look(index, passed, waiting):
    from moonray_modo import takes
    p, step = held['panel'], STEPS[index]
    kept = takes.STORE.of(p.takes.scene)
    said = {'step': step, 'seconds from the click': passed, 'read': round(held['read'], 2), 'first picture': held['shown'], 'noise after': waiting,
            'status': p.status.text()[:160], 'heard': held['heard'], 'ended': held['ended'] > held['since'], 'failed': held['status'], 'timing': p.render_timing.text(), 'info': p.image_info.text(), 'backend': p.renderer.backend_status,
            'continue': [p.start.text(), bool(getattr(p, '_continuable', None)), sorted(getattr(p.renderer, 'resumable', None) or {})],
            'readings': getattr(p.renderer, 'readings', None), 'takes': len(kept), 'names': p.takes.names(), 'new': [take_words(take) for take in kept[held['takes']:]],
            'fatal': [line[:220] for line in str(getattr(p.renderer, 'log', '')).splitlines() if 'Fatal' in line or 'rror' in line][-3:]}
    one, other = p.takes.sides()
    if one is not None and other is not None:
        settings, results = takes.rows(one, other)
        said['compared'] = {'settings': [row[:4] for row in settings], 'results': [row[:4] for row in results], 'scene': takes.changed_parts(one, other),
                            'back': [button.isEnabled() for button in p.takes.differences.back.values()]}
    result['steps'].append(said)
    photograph(index, list(step.get('look') or ['b']))


def photograph(index, modes):
    p = held['panel']
    if not modes:
        if STEPS[index].get('back'):
            began = time.perf_counter()
            p.takes.bring_back(p.takes.side('a'))
            result['steps'][-1]['brought back'] = {'status': p.status.text(), 'ms': round(1000 * (time.perf_counter() - began), 1),
                                                   'left': [p.takes.would_change(take) for take in p.takes.sides()]}
        go_on(index)
        return
    began = time.perf_counter()
    p.takes.set_mode(modes[0])
    took = 1000 * (time.perf_counter() - began)

    def shoot(tries=0):
        if p.takes.pictures.worker is not None and tries < 60:
            later(50, shoot, tries + 1)
            return
        QtWidgets.QApplication.processEvents()
        p.grab().save(str(OUT / ('%d %s.png' % (index + 1, modes[0]))))
        result['steps'][-1].setdefault('ms to compare', {})[modes[0]] = [round(took, 1), 50 * tries]
        photograph(index, modes[1:])
    later(120, shoot)


def go_on(index):
    if index + 1 < len(STEPS):
        begin(index + 1)
    else:
        later(500, finish)


def finish():
    if held.get('finished'):
        return
    held['finished'] = True
    try:
        held['panel'].preferences.store.remove('xpu2/renderer')
        for name in ('takes/open', 'takes/settings', 'takes/gain'):
            held['panel'].preferences.store.remove(name)
    except Exception:
        result['errors'].append(traceback.format_exc())
    save()
    QtCore.QTimer.singleShot(1200, lambda: lx.eval('!app.quit'))


try:
    build()
except Exception:
    result['errors'].append('build: ' + traceback.format_exc())
    save()
    lx.eval('!app.quit')

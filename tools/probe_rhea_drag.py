# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test: XPU2 RT in Modo while the render camera is dragged, Rhea's engine or XPU2's (rhea/DESIGN.md 26).

A scene (MOONRAY_PROBE_SCENE) with XPU2 RT on and Follow drags on (the probe's own test preferences, put back at the end),
the RT engine MOONRAY_PROBE_RT_ENGINE (rhea or xpu2). Phases: the scene's first picture at rest (MOONRAY_PROBE_REST
seconds), the render camera dragged (moved every 30 ms by MOONRAY_PROBE_STEP along X for MOONRAY_PROBE_SPAN seconds, the
mouse held as far as the kit can tell), and the release (MOONRAY_PROBE_RELEASE seconds). Recorded: each move, every call
of the preview's tick on Modo's thread (timed and profiled), every render the kit asked for, every picture the session
handed over (when), and the session's own lines about Rhea, its frames and anything that went wrong. Written to
test-results/rhea/modo-drag/<MOONRAY_PROBE_TAG>/report.json, then Modo quits."""
import cProfile
import io
import json
import os
import pathlib
import pstats
import time
import traceback
import lx
import modo
from PySide2 import QtCore, QtWidgets

root = pathlib.Path(os.environ.get('MOONRAY_PROBE_ROOT', r'C:\Users\Raphael Tobar\MoonRayForModo\.claude\worktrees\bvd-realtime-b5ce9a'))
out = root / 'test-results/rhea/modo-drag' / os.environ.get('MOONRAY_PROBE_TAG', 'run')
out.mkdir(parents=True, exist_ok=True)
REST = float(os.environ.get('MOONRAY_PROBE_REST', '3'))
SPAN = float(os.environ.get('MOONRAY_PROBE_SPAN', '4'))
RELEASE = float(os.environ.get('MOONRAY_PROBE_RELEASE', '5'))
STEP = float(os.environ.get('MOONRAY_PROBE_STEP', '0.01'))
T0 = time.perf_counter()
T0_WALL = time.time()
result = {'engine': os.environ.get('MOONRAY_PROBE_RT_ENGINE', 'rhea'), 'moves': [], 'ticks': [], 'submits': [], 'pictures': [],
          'session': [], 'phases': {}}
held = {'mover': None, 'profile': None, 'kept': {}}


def now():
    return round(time.perf_counter() - T0, 4)


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str))


def panel_widget():
    from moonray_modo.panel import Panel
    return next(w for w in QtWidgets.QApplication.allWidgets() if isinstance(w, Panel))


def begin():
    # The preview panel, once Modo has opened it (a minute at most).
    try:
        panel_widget()
    except StopIteration:
        held['waits'] = held.get('waits', 0) + 1
        if held['waits'] < 60:
            QtCore.QTimer.singleShot(1000, begin)
            return
    result['panel_found_after_s'] = now()
    try:
        import faulthandler
        held['crash'] = open(str(out / 'crash.txt'), 'wb', 0)
        faulthandler.enable(file=held['crash'], all_threads=True)
        panel = panel_widget()
        store = panel.preferences.store
        for key in ('xpu2/rt_engine', 'xpu2/follow_drags', 'xpu2/renderer'):
            held['kept'][key] = store.value(key)
        panel.preferences.set('xpu2/renderer', 'xpu2')
        panel.preferences.set('xpu2/rt_engine', result['engine'])
        panel.preferences.set('xpu2/follow_drags', True)
        # MOONRAY_PROBE_LIVE_REST: the rest after an update (panel.LIVE_REST), to compare.
        from moonray_modo import panel as panel_module
        if os.environ.get('MOONRAY_PROBE_LIVE_REST'):
            panel_module.LIVE_REST = float(os.environ['MOONRAY_PROBE_LIVE_REST'])
        result['live_rest'] = panel_module.LIVE_REST
        panel.preview_engine.setCurrentIndex(panel.preview_engine.findData('moonray'))
        QtWidgets.QApplication.processEvents()
        tick, submit = panel._live_tick, panel.renderer.submit

        def timed():
            started = time.perf_counter()
            if held['profile'] is not None:
                held['profile'].enable()
            try:
                return tick()
            finally:
                if held['profile'] is not None:
                    held['profile'].disable()
                result['ticks'].append([now(), round(1000 * (time.perf_counter() - started), 2)])

        def counted(*a, **k):
            step = a[0] if a and isinstance(a[0], dict) else {}
            # A drag's step (MoonLightIPR's _drag, XPU2 RT's _xpu2_drag), and whether it went as the camera's place alone.
            result['submits'].append([now(), bool(step.get('_drag') or step.get('_xpu2_drag')), bool(step.get('_camera_delta'))])
            return submit(*a, **k)
        panel._live_tick, panel.renderer.submit = timed, counted
        # Which parts of the scene a step's name check found new (incremental.named_elsewhere walks them all again when
        # any is a new object: 165 ms a step on the Christmas Tree, 2026-12-14), and what each walk cost.
        from moonray_modo import incremental
        named = incremental.named_elsewhere
        seen = {}

        def watched_named(snapshot):
            parts = {key: id(value) for key, value in snapshot.items() if key not in ('meshes', 'extra_geometry', 'camera')}
            fresh = sorted(key for key, value in parts.items() if seen.get(key) != value)
            seen.clear()
            seen.update(parts)
            started = time.perf_counter()
            try:
                return named(snapshot)
            finally:
                result.setdefault('named_elsewhere', []).append([now(), round(1000 * (time.perf_counter() - started), 2), fresh[:12]])
        incremental.named_elsewhere = watched_named
        panel.timer.timeout.disconnect()
        panel.timer.timeout.connect(timed)
        result['tick_interval_ms'] = panel.timer.interval()
        held['camera'] = modo.Scene().renderCamera.id
        if not panel.rt.isChecked():
            panel.rt.click()
        result['rt_on_at'] = now()
        result['xpu2_drags'] = panel._xpu2_drags()
    except Exception:
        result['error'] = traceback.format_exc()
    save()
    # The session's pictures and lines, once it is there; the drag once the first picture has been shown for REST
    # seconds (two minutes at most), so that a drag begins from a picture as an artist's does.
    QtCore.QTimer.singleShot(500, hook_session)
    QtCore.QTimer.singleShot(500, wait_for_picture)


def wait_for_picture():
    pictures = result['pictures']
    # (Waited for up to MOONRAY_PROBE_WAIT_MAX seconds: a heavy scene's first picture came after 114 to 119 s, and a
    # two-minute cap began the drag before Rhea's store had learned anything.)
    if (pictures and now() - pictures[0][0] >= REST) or now() > float(os.environ.get('MOONRAY_PROBE_WAIT_MAX', '300')):
        result['first_picture_at'] = pictures[0][0] if pictures else None
        drag()
        return
    QtCore.QTimer.singleShot(250, wait_for_picture)


def hook_session():
    session = getattr(panel_widget().renderer, 'session', None)
    if session is None or held.get('hooked'):
        if not held.get('hooked'):
            QtCore.QTimer.singleShot(250, hook_session)
        return
    held['hooked'] = True
    session.memory_image.connect(lambda packet: result['pictures'].append([now(), packet[0] if isinstance(packet, (list, tuple)) else None]))
    words = ('Rhea', 'realtime by', 'APPLIED', 'CANCELED', 'DONE', 'FALLBACK', 'exception', 'XPU2 preview session', 'frames by XPU2',
             '@@MODO_WORKERS', 'out of the memory')

    def heard(text):
        for line in str(text).splitlines():
            if any(w in line for w in words):
                result['session'].append([now(), line.strip()[:240]])
            elif line.strip() and 'cannot open texture' not in line:
                result.setdefault('session_other', []).append([now(), line.strip()[:200]])
    session.output.connect(heard)
    # The kit's sends: each dispatch (a request to the session), and each delta made again on a thread (_Rediff).
    dispatch = session._dispatch

    def timed_dispatch(*a, **k):
        started = time.perf_counter()
        sent_before = session.sent
        try:
            return dispatch(*a, **k)
        finally:
            result.setdefault('dispatches', []).append([now(), round(1000 * (time.perf_counter() - started), 2),
                                                        session.sent is not None and session.sent is not sent_before,
                                                        getattr(getattr(session, '_rediff', None), 'isRunning', lambda: False)()])
    session._dispatch = timed_dispatch
    result['session_hooked_at'] = now()


def drag():
    try:
        result['phases']['drag_began'] = now()
        from moonray_modo import interaction
        interaction.dragging = lambda: True
        lx.eval('select.item {%s} set' % held['camera'])
        held['here'] = lx.eval('transform.channel pos.X ?')
        held['offset'] = 0.0
        # MOONRAY_PROBE_PROFILE=0: the ticks timed without the profiler, which more than doubled them.
        held['profile'] = cProfile.Profile() if os.environ.get('MOONRAY_PROBE_PROFILE', '1') != '0' else None

        def move():
            started = time.perf_counter()
            held['offset'] += STEP
            lx.eval('transform.channel pos.X %s' % (held['here'] + held['offset']))
            result['moves'].append([now(), round(1000 * (time.perf_counter() - started), 2)])
        held['mover'] = QtCore.QTimer()
        held['mover'].setInterval(30)
        held['mover'].timeout.connect(move)
        held['mover'].start()
    except Exception:
        result.setdefault('errors', []).append(traceback.format_exc())
    save()
    QtCore.QTimer.singleShot(int(1000 * SPAN), release)


def release():
    try:
        if held['mover'] is not None:
            held['mover'].stop()
        # The kit's own drag report (panel._drag_note, drag_timing), taken before the release ends it.
        from moonray_modo import drag_timing
        result['drag_timing'] = {part: [round(v, 2) for v in values] for part, values in drag_timing._times.items()}
        result['drag_steps'] = dict(getattr(panel_widget(), '_drag_steps', None) or {})
        from moonray_modo import interaction
        interaction.dragging = lambda: False
        result['phases']['released'] = now()
        if held['profile'] is not None:
            text = io.StringIO()
            pstats.Stats(held['profile'], stream=text).sort_stats('cumulative').print_stats(40)
            (out / 'tick_profile.txt').write_text(text.getvalue())
            held['profile'] = None
    except Exception:
        result.setdefault('errors', []).append(traceback.format_exc())
    save()
    QtCore.QTimer.singleShot(int(1000 * RELEASE), finish)


def finish():
    try:
        panel = panel_widget()
        result['frames_shown'] = getattr(panel.renderer, 'frames_shown', None)
        result['status'] = panel.status.text() if hasattr(panel, 'status') and hasattr(panel.status, 'text') else None
        panel.stop()
        store = panel.preferences.store
        for key, value in held['kept'].items():
            if value is None:
                store.remove(key)
            else:
                store.setValue(key, value)
    except Exception:
        result.setdefault('errors', []).append(traceback.format_exc())
    result['ended'] = now()
    save()
    # The MoonRay Terminal's lines (every session's, a session made again included), as probe_gui_hide_unhide.py keeps them.
    try:
        from moonray_modo import terminal
        lines = ['%8.3f %-7s %s: %s' % (when - T0_WALL, kind, source, text) for serial, when, kind, source, text in terminal.entries()
                 if not text.startswith(('@@MODO_TILES', '@@MODO_WORKERS', '@@MODO_GPU_WORKERS', '@@MODO_PROGRESS'))]
        (out / 'terminal.txt').write_text('\n'.join(lines), encoding='utf-8')
    except Exception:
        result.setdefault('errors', []).append('terminal: ' + traceback.format_exc())
        save()
    lx.eval('!app.quit')


try:
    if os.environ.get('MOONRAY_PROBE_SCENE'):
        # Its dialogs answered as Modo's defaults would ('!!'): a scene naming a plug-in's items that are not installed
        # (an Octane item) held a minimized test Modo for hours on its popup (2026-12-14).
        lx.eval('!!scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    lx.eval('moonray.open')
except Exception:
    result['error'] = traceback.format_exc()
save()
QtCore.QTimer.singleShot(8000, begin)

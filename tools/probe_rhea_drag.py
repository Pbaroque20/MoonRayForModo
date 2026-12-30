# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test: XPU2 RT in Modo while the render camera is dragged, Rhea's engine or XPU2's (rhea/DESIGN.md 26).

A scene (MOONRAY_PROBE_SCENE) with XPU2 RT on and Follow drags on (the probe's own test preferences, put back at the end),
the RT engine MOONRAY_PROBE_RT_ENGINE (rhea or xpu2). Phases: the scene's first picture at rest (MOONRAY_PROBE_REST
seconds), the render camera dragged (moved every 30 ms by MOONRAY_PROBE_STEP along X for MOONRAY_PROBE_SPAN seconds, the
mouse held as far as the kit can tell), and the release (MOONRAY_PROBE_RELEASE seconds). MOONRAY_PROBE_ITEM drags another
item, a light or a mesh by its name, along MOONRAY_PROBE_CHANNEL (pos.X; rot.Y turns it); MOONRAY_PROBE_HANDLE=x (y, z) pulls
it with the mouse at its transform handle in the picture instead (transform_tool), by MOONRAY_PROBE_STEP pixels every 30 ms;
MOONRAY_PROBE_SET=<item>|<channel>|<value>;... sets channels of the scene as it opens (it is never saved); MOONRAY_PROBE_KEEP=n
keeps every nth picture the window showed as picture-<seconds>.png. Recorded: each move, every call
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
from PySide2 import QtCore, QtGui, QtWidgets

root = pathlib.Path(os.environ.get('MOONRAY_PROBE_ROOT', r'C:\Users\Raphael Tobar\MoonRayForModo\.claude\worktrees\bvd-realtime-b5ce9a'))
out = root / 'test-results/rhea/modo-drag' / os.environ.get('MOONRAY_PROBE_TAG', 'run')
out.mkdir(parents=True, exist_ok=True)
REST = float(os.environ.get('MOONRAY_PROBE_REST', '3'))
SPAN = float(os.environ.get('MOONRAY_PROBE_SPAN', '4'))
RELEASE = float(os.environ.get('MOONRAY_PROBE_RELEASE', '5'))
STEP = float(os.environ.get('MOONRAY_PROBE_STEP', '0.01'))
CHANNEL = os.environ.get('MOONRAY_PROBE_CHANNEL', 'pos.X')
HANDLE = os.environ.get('MOONRAY_PROBE_HANDLE', '')
KEEP = int(os.environ.get('MOONRAY_PROBE_KEEP', '0'))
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
        for key in ('xpu2/rt_engine', 'xpu2/follow_drags', 'xpu2/renderer', 'moonlightipr/follow_drags', 'moonlightipr/hold_first'):
            held['kept'][key] = store.value(key)
        # An XPU2 of my own (MOONRAY_PROBE_XPU2_RUNTIME), where the kit's folder has none.
        if os.environ.get('MOONRAY_PROBE_XPU2_RUNTIME'):
            from moonray_modo import native
            native.xpu2_runtime = lambda: pathlib.Path(os.environ['MOONRAY_PROBE_XPU2_RUNTIME'])
            native._XPU2_AVAILABLE[:] = []
        # MOONRAY_PROBE_CACHE: the Cache folder a test's own (converted textures, scenes), whatever the preferences say.
        if os.environ.get('MOONRAY_PROBE_CACHE'):
            from moonray_modo import cache_folder
            own, usual_forget = pathlib.Path(os.environ['MOONRAY_PROBE_CACHE']), cache_folder.forget

            def forget(*a, **k):
                usual_forget(*a, **k)
                cache_folder._HELD['root'] = own
            own.mkdir(parents=True, exist_ok=True)
            cache_folder.forget = forget
            cache_folder._HELD['root'] = own
        # MOONRAY_PROBE_HOLD_FIRST=1: MoonLightIPR's Hold at first samples on, and each release's picture refined
        # (renderer.moonlightipr_refine, as Alt-click on the picture does) MOONRAY_PROBE_REFINE_AFTER seconds after it.
        panel.preferences.set('moonlightipr/hold_first', os.environ.get('MOONRAY_PROBE_HOLD_FIRST') == '1')
        panel.preferences.set('xpu2/renderer', 'xpu2')
        # MOONRAY_PROBE_RT_ENGINE=moonlightipr: MoonLightIPR's realtime with its Follow drags on, in place of XPU2 RT.
        moonlightipr = result['engine'] == 'moonlightipr'
        if not moonlightipr:
            panel.preferences.set('xpu2/rt_engine', result['engine'])
        panel.preferences.set('xpu2/follow_drags', True)
        panel.preferences.set('moonlightipr/follow_drags', True)
        # MOONRAY_PROBE_LIVE_REST: the rest after an update (panel.LIVE_REST), to compare.
        from moonray_modo import panel as panel_module
        if os.environ.get('MOONRAY_PROBE_LIVE_REST'):
            panel_module.LIVE_REST = float(os.environ['MOONRAY_PROBE_LIVE_REST'])
        result['live_rest'] = panel_module.LIVE_REST
        panel.preview_engine.setCurrentIndex(panel.preview_engine.findData('moonlightipr' if moonlightipr else 'moonray'))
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
        # MOONRAY_PROBE_CHANNELS=1: every channel Modo tells of (its item's type and the channel's name), and when, to
        # learn what a release tells of the camera item itself ("not a move: camera", 2026-12-14).
        if os.environ.get('MOONRAY_PROBE_CHANNELS') == '1':
            changes = panel.changes
            told = changes.sil_ChannelValue

            def channel_value(action, item, index, told=told):
                try:
                    import lx as lx_module
                    found = lx_module.object.Item(item)
                    result.setdefault('channels', []).append([now(), found.Type(), found.ChannelName(index)])
                except Exception:
                    pass
                return told(action, item, index)
            changes.sil_ChannelValue = channel_value
        panel.timer.timeout.disconnect()
        panel.timer.timeout.connect(timed)
        result['tick_interval_ms'] = panel.timer.interval()
        held['camera'] = modo.Scene().renderCamera.id
        if os.environ.get('MOONRAY_PROBE_ITEM'):
            held['camera'] = next(i.id for i in modo.Scene().items() if os.environ['MOONRAY_PROBE_ITEM'] in (i.name, i.id))
        # The pictures as the window has them, each nth: looked at after the tick that brought it.
        if KEEP:
            held['pictures'] = 0

            def keep():
                image = panel.preview.image
                if image is None or image.isNull() or image.cacheKey() == held.get('last'):
                    return
                held['last'] = image.cacheKey()
                held['pictures'] += 1
                result.setdefault('seen', []).append(now())
                if held['pictures'] % KEEP == 0 and len(held.setdefault('kept_pictures', [])) < 60:
                    held['kept_pictures'].append((now(), image.copy()))
            held['keeper'] = QtCore.QTimer()
            held['keeper'].setInterval(8)
            held['keeper'].timeout.connect(keep)
            held['keeper'].start()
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
    # MoonLightIPR's pictures come from its own session (render.MoonLightIPRSession).
    moonlightipr = getattr(panel_widget().renderer, 'moonlightipr', None)
    if moonlightipr is not None and hasattr(moonlightipr, 'memory_image'):
        moonlightipr.memory_image.connect(lambda *packet: result['pictures'].append([now(), 'moonlightipr']))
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


def mouse(kind, x, y, button=QtCore.Qt.LeftButton, held=QtCore.Qt.LeftButton):
    """The mouse in the preview's picture."""
    view, at = panel_widget().preview, QtCore.QPointF(x, y)
    QtWidgets.QApplication.sendEvent(view, QtGui.QMouseEvent(kind, at, view.mapToGlobal(at.toPoint()), button, held, QtCore.Qt.NoModifier))


def take_handle():
    """The item's arrow taken hold of in the picture: where, and which way it goes on screen."""
    lx.eval('tool.set TransformMove on')
    tool = panel_widget().transform_tool
    tool.look()
    found = next(h for h in tool.found if h.kind == 'move' and h.axes == ('xyz'.index(HANDLE),) and not h.square)
    (ax, ay), (x, y) = found.line[0], found.tip
    long = ((x - ax) ** 2 + (y - ay) ** 2) ** 0.5
    mouse(QtCore.QEvent.MouseMove, x, y, QtCore.Qt.NoButton, QtCore.Qt.NoButton)
    mouse(QtCore.QEvent.MouseButtonPress, x, y)
    result.setdefault('pulled', []).append(['at', x, y, tool.pull is not None, lx.eval('transform.channel pos.X ?'), lx.eval('transform.channel pos.Y ?'), lx.eval('transform.channel pos.Z ?')])
    panel_widget().preview.grab().toImage().save(str(out / 'handles.png'))
    return x, y, ((x - ax) / long, (y - ay) / long)


def drag():
    try:
        result['phases']['drag_began'] = now()
        # Each drag's beginning and release (MOONRAY_PROBE_DRAGS drags one after another).
        result.setdefault('drags', []).append({'began': now()})
        from moonray_modo import interaction
        interaction.dragging = lambda: True
        lx.eval('select.item {%s} set' % held['camera'])
        held['handle'] = take_handle() if HANDLE else None
        held['here'] = lx.eval('transform.channel %s ?' % CHANNEL)
        held['offset'] = 0.0
        # MOONRAY_PROBE_PROFILE=0: the ticks timed without the profiler, which more than doubled them.
        held['profile'] = cProfile.Profile() if os.environ.get('MOONRAY_PROBE_PROFILE', '1') != '0' else None

        def move():
            started = time.perf_counter()
            held['offset'] += STEP
            if held['handle']:
                x, y, along = held['handle']
                mouse(QtCore.QEvent.MouseMove, x + along[0] * held['offset'], y + along[1] * held['offset'], QtCore.Qt.NoButton)
            else:
                lx.eval('transform.channel %s %s' % (CHANNEL, held['here'] + held['offset']))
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
        if held.get('handle'):
            x, y, along = held['handle']
            mouse(QtCore.QEvent.MouseButtonRelease, x + along[0] * held['offset'], y + along[1] * held['offset'], held=QtCore.Qt.NoButton)
            result.setdefault('pulled', []).append(['to', lx.eval('transform.channel pos.X ?'), lx.eval('transform.channel pos.Y ?'), lx.eval('transform.channel pos.Z ?')])
        # The kit's own drag report (panel._drag_note, drag_timing), taken before the release ends it.
        from moonray_modo import drag_timing
        result['drag_timing'] = {part: [round(v, 2) for v in values] for part, values in drag_timing._times.items()}
        result['drag_steps'] = dict(getattr(panel_widget(), '_drag_steps', None) or {})
        from moonray_modo import interaction
        interaction.dragging = lambda: False
        result['phases']['released'] = now()
        result['drags'][-1]['released'] = now()
        if held['profile'] is not None:
            text = io.StringIO()
            pstats.Stats(held['profile'], stream=text).sort_stats('cumulative').print_stats(40)
            (out / 'tick_profile.txt').write_text(text.getvalue())
            held['profile'] = None
        # MOONRAY_PROBE_PROFILE_RELEASE=1: the ticks after the release profiled (one held Modo 7.9 s on the Christmas
        # Tree, 2026-12-14: "Rhea upon letting go stalls responsiveness"), written at the end as release_profile.txt.
        # (After the last drag's release alone, where there are several: what the earlier ones read is then kept.)
        if (os.environ.get('MOONRAY_PROBE_PROFILE_RELEASE') == '1' and held.get('profile') is None
                and len(result['drags']) >= int(os.environ.get('MOONRAY_PROBE_DRAGS', '1'))):
            held['profile'] = cProfile.Profile()
            held['release_profiled'] = True
    except Exception:
        result.setdefault('errors', []).append(traceback.format_exc())
    save()
    if os.environ.get('MOONRAY_PROBE_HOLD_FIRST') == '1':
        def refine():
            renderer = panel_widget().renderer
            result.setdefault('refines', []).append([now(), renderer.moonlightipr_first_held(), renderer.moonlightipr_refine()])
            save()
        QtCore.QTimer.singleShot(int(1000 * float(os.environ.get('MOONRAY_PROBE_REFINE_AFTER', '4'))), refine)
    # MOONRAY_PROBE_DRAGS: drags one after another (the second's release finds what the first's read), each RELEASE
    # seconds after the last was let go.
    if len(result['drags']) < int(os.environ.get('MOONRAY_PROBE_DRAGS', '1')):
        QtCore.QTimer.singleShot(int(1000 * RELEASE), drag)
    else:
        QtCore.QTimer.singleShot(int(1000 * RELEASE), finish)


def finish():
    try:
        panel = panel_widget()
        result['frames_shown'] = getattr(panel.renderer, 'frames_shown', None)
        for when, image in held.get('kept_pictures', []):
            image.save(str(out / ('picture-%07.3f.png' % when)))
        if held.get('release_profiled') and held['profile'] is not None:
            held['profile'].disable()
            text = io.StringIO()
            pstats.Stats(held['profile'], stream=text).sort_stats('cumulative').print_stats(60)
            (out / 'release_profile.txt').write_text(text.getvalue())
            held['profile'] = None
        # How the release went (panel._drag_count after it: released as a move alone, or read the usual way and why).
        result['steps_at_end'] = dict(getattr(panel, '_drag_steps', None) or {})
        from moonray_modo import incremental
        result['refused'] = list(getattr(incremental, 'REFUSED', []) or [])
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
        for name, channel, value in (one.split('|') for one in os.environ.get('MOONRAY_PROBE_SET', '').split(';') if one):
            lx.eval('!item.channel %s %s item:{%s}' % (channel, value, next(i.id for i in modo.Scene().items() if name in (i.name, i.id))))
    lx.eval('moonray.open')
except Exception:
    result['error'] = traceback.format_exc()
save()
QtCore.QTimer.singleShot(8000, begin)

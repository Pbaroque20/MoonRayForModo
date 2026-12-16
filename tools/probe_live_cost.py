# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test: what following the scene costs Modo's own thread while something is dragged.

A scene (MOONRAY_PROBE_SCENE) with realtime on (MOONRAY_PROBE_ENGINE, MoonLightIPR unless named). For three seconds each:
nothing is touched; the render camera is moved a little every 30 ms as a drag does; a mesh is moved the same way. Every
call of the preview's own tick is timed and profiled: that time is taken from Modo, whose viewport waits for it."""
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

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results/live-cost'
out.mkdir(parents=True, exist_ok=True)
result = {'phases': []}
held = {'ticks': [], 'moves': [], 'submits': 0, 'profile': None, 'mover': None, 'offset': 0.0}
SPAN = 3000
# The phases, in order (MOONRAY_PROBE_PHASES): the first touches nothing; each other drags the camera or a mesh.
NAMES = tuple(['nothing touched'] + [word + ' dragged' for word in os.environ.get('MOONRAY_PROBE_PHASES', 'camera,mesh').split(',')] + (['release settle'] if os.environ.get('MOONRAY_PROBE_SETTLE')=='1' else []))


def save():
    # MoonLightIPR's own lines from the Terminal (a session that crashes says why there: "terminate called ...").
    try:
        from moonray_modo import terminal
        result['moonlightipr_terminal'] = [[str(x)[:300] for x in e] for e in list(terminal._entries)
                                           if 'MoonLightIPR' in str(e[3:4]) or 'terminate' in str(e[4:5]) or 'crashed' in str(e[4:5]) or 'drag of' in str(e[4:5])][-60:]
    except Exception as exc:
        result['moonlightipr_terminal'] = ['not read: %s' % exc]
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str))


def keyed_item():
    """The first locator-like item whose position is keyed, with which of its channels are."""
    for item in modo.Scene().items(superType=True):
        try:
            if item.type not in ('mesh', 'locator', 'groupLocator', 'meshInst'):
                continue
            position = modo.LocatorSuperType(item).position
            keyed = [channel.name for channel in position.channels() if channel.isAnimated]
            if keyed:
                result['keyed channels'] = {'item': item.name, 'id': item.id, 'channels': keyed}
                return item.id
        except Exception:
            continue
    return None


def shoot(label):
    """The preview's picture now (MOONRAY_PROBE_SHOTS=1), to see where it draws what was dragged."""
    if os.environ.get('MOONRAY_PROBE_SHOTS') != '1':
        return
    try:
        image = panel_widget().preview.image
        if not image.isNull():
            image.save(str(out / ('shot_%s.png' % label)))
    except Exception:
        pass


def panel_widget():
    from moonray_modo.panel import Panel
    return next(w for w in QtWidgets.QApplication.allWidgets() if isinstance(w, Panel))


def begin():
    try:
        # Should Modo fall over, where every thread of Python stood is written down.
        import faulthandler
        held['crash'] = open(str(out / 'crash.txt'), 'wb', 0)
        faulthandler.enable(file=held['crash'], all_threads=True)
        panel = panel_widget()
        panel.preferences.set('runtime', str(root / os.environ.get('MOONRAY_PROBE_RUNTIME', 'runtime/steady-0351-tiles')))
        panel.preview_engine.setCurrentIndex(panel.preview_engine.findData(os.environ.get('MOONRAY_PROBE_ENGINE', 'moonlightipr')))
        # MOONRAY_PROBE_DRAGS=0: MoonLightIPR waits for the release (Follow drags off), to compare with drags followed. The
        # test preferences' own value is put back as the probe ends (restore_follow).
        held['follow_kept'] = panel.preferences.store.value('moonlightipr/follow_drags')
        panel.preferences.set('moonlightipr/follow_drags', os.environ.get('MOONRAY_PROBE_DRAGS', '1') != '0')
        result['drags_followed'] = panel._ipr_drags()
        QtWidgets.QApplication.processEvents()
        tick, submit = panel._live_tick, panel.renderer.submit

        def timed():
            started = time.perf_counter()
            submissions_before = held['submits']
            held['in_tick'] = True
            if held['profile'] is not None:
                held['profile'].enable()
            try:
                return tick()
            finally:
                held['in_tick'] = False
                if held['profile'] is not None:
                    held['profile'].disable()
                elapsed=time.perf_counter() - started
                held['ticks'].append(elapsed)
                if held['submits']>submissions_before:held.setdefault('update_ticks',[]).append(elapsed)

        # MOONRAY_PROBE_DRAG_MODE=sampling: a drag's steps sampled on at the usual pace as MoonLightIPR did up to 0.5.5,
        # nothing held at the press, to compare with each step frozen at its first samples (frozen, the default).
        sampling = os.environ.get('MOONRAY_PROBE_DRAG_MODE', 'frozen') == 'sampling'
        result['drag_mode'] = 'sampling' if sampling else 'frozen'
        if sampling:
            panel.renderer.moonlightipr_hold = lambda: False

        def counted(*a, **k):
            held['submits'] += 1
            if sampling and a and isinstance(a[0], dict) and a[0].get('_drag'):
                a = (dict(a[0]),) + a[1:]
                del a[0]['_drag']
            return submit(*a, **k)
        panel._live_tick, panel.renderer.submit = timed, counted
        # How long each scene takes to make ready for MoonLightIPR, on its own thread (which holds Python's lock).
        from moonray_modo import moonlightipr_scene
        pack = moonlightipr_scene.pack

        def timed_pack(*a, **k):
            started = time.perf_counter()
            # The first two packs of each drag profiled, on the packer's own thread.
            profiled = held.get('in_drag') and held.get('pack_profiled', 0) < 2
            try:
                if not profiled:
                    return pack(*a, **k)
                profile = cProfile.Profile()
                try:
                    return profile.runcall(pack, *a, **k)
                finally:
                    text = io.StringIO()
                    pstats.Stats(profile, stream=text).sort_stats('cumulative').print_stats(40)
                    held['pack_profiled'] = held.get('pack_profiled', 0) + 1
                    (out / ('pack_profile_%s_%d.txt' % (held.get('in_drag'), held['pack_profiled']))).write_text(text.getvalue())
            finally:
                held.setdefault('packs', []).append(time.perf_counter() - started)
        moonlightipr_scene.pack = timed_pack
        consume = panel.changes.consume

        def told():
            full, items = consume()
            if full or items:
                held.setdefault('told', []).append([round(time.perf_counter() - held.get('began', 0), 2), bool(full), sorted(str(i) for i in items)[:6]])
            return full, items
        panel.changes.consume = told
        # The samples a pixel of every frame MoonLightIPR sends, and when: a drag shows none past its first samples.
        session = getattr(panel.renderer, 'moonlightipr', None)

        def frame_seen(packet):
            now = getattr(session, 'samples_now', None)
            held.setdefault('frame_samples', []).append([round(time.perf_counter() - held.get('began', 0), 2), packet[0],
                                                         now[1] if now and now[0] == packet[0] else None])
        if session is not None:
            session.memory_image.connect(frame_seen)
        # What a render's beginning costs Modo's thread when it is begun from outside the tick (one render ending
        # and the next taking its place).
        begin_pass = panel.renderer._begin_pass

        def timed_pass(*a, **k):
            started = time.perf_counter()
            inside = held.get('in_tick')
            try:
                return begin_pass(*a, **k)
            finally:
                if not inside:
                    held['outside'] = held.get('outside', 0.0) + time.perf_counter() - started
                held['passes'] = held.get('passes', 0) + 1
                held['pass_time'] = held.get('pass_time', 0.0) + time.perf_counter() - started
        panel.renderer._begin_pass = timed_pass
        # Which of Modo's notices ask for the whole scene to be read again.
        kind = type(panel.changes)
        for name in [n for n in dir(kind) if n.startswith('sil_')]:
            def wrap(inner, name=name):
                def heard(self, *a):
                    was = self.full
                    value = inner(self, *a)
                    if self.full and not was:
                        held.setdefault('whole', []).append(name)
                    return value
                return heard
            setattr(kind, name, wrap(getattr(kind, name)))
        # The timers were joined to the tick as it was: joined again to the timed one.
        panel.timer.timeout.disconnect()
        panel.timer.timeout.connect(timed)
        named = os.environ.get('MOONRAY_PROBE_MESH')
        if named == 'keyed':
            # The item whose place is keyed (MOONRAY_PROBE_MESH=keyed): an item dragged on its key, Auto Key on.
            held['mesh'] = keyed_item()
            try:
                result['auto key'] = lx.eval('anim.autoKey mode:?')
            except Exception as exc:
                result['auto key'] = 'not asked: %s' % exc
            result['keyed item'] = held['mesh']
        else:
            held['mesh'] = next((m.id for m in modo.Scene().items('mesh') if not named or m.name == named), None)
        held['camera'] = modo.Scene().renderCamera.id
        result['interval_ms'] = panel.timer.interval()
        # Realtime on, as the RT button is pressed (Render is a render of its own).
        if not panel.rt.isChecked():
            panel.rt.click()
    except Exception:
        result['error'] = traceback.format_exc()
    save()
    # MOONRAY_PROBE_WARMUP: seconds from RT on to the first phase (18); a few, to drag as the first picture comes.
    QtCore.QTimer.singleShot(int(1000 * float(os.environ.get('MOONRAY_PROBE_WARMUP', '18'))), lambda: phase(0))


def standing_check():
    """Where the kit has the meshes and the camera, against where Modo has them: in the reading kept (_geometry_cache)
    and in the scene last sent (_kept_capture), with which scene the newest frame shown is of."""
    panel = panel_widget()
    from moonray_modo.host import world_matrix
    scene = modo.Scene()
    found = {}
    for label, kept in (('kept_reading', panel._geometry_cache), ('scene_sent', getattr(panel, '_kept_capture', None))):
        wrong = []
        for mesh in (kept or {}).get('meshes', []):
            if mesh.get('volumetric') or 'instances' in mesh or not mesh.get('matrix'):
                continue
            identity = mesh.get('source_item') or mesh['identity'].split('|')[0]
            try:
                item = scene.item(identity)
                actual = world_matrix(item)
            except Exception:
                continue
            off = max(abs(a - b) for a, b in zip(actual, mesh['matrix']))
            if off > 1e-5:
                chain, parent = [], item.parent
                while parent is not None and len(chain) < 6:
                    chain.append(parent.id)
                    parent = parent.parent
                wrong.append({'item': identity, 'name': item.name, 'parents': chain, 'off_by': round(off, 4)})
        camera = (kept or {}).get('camera') or {}
        try:
            camera_off = max(abs(a - b) for a, b in zip(world_matrix(scene.item(camera['identity'])), camera['matrix']))
        except Exception:
            camera_off = None
        found[label] = {'meshes_elsewhere': len(wrong), 'first': wrong[:6], 'camera_off_by': None if camera_off is None else round(camera_off, 4)}
    # By the rule the drag's last-transforms look uses (incremental.out_of_place): copies that stand with no item of their
    # own (loose) left out.
    try:
        from moonray_modo.incremental import out_of_place
        kept = getattr(panel, '_kept_capture', None)
        held = out_of_place(scene, kept, loose=(panel._geometry_cache or {}).get('_loose_items') or ()) if kept else None
        found['sent_out_of_place'] = sorted(held[1])[:8] if held else []
        # What the scene sent holds of its shutter, and of each mesh out of place: its matrices, and its item's now.
        found['motion_steps'] = (kept or {}).get('motion_steps')
        found['preview_blurred'] = panel._preview_blurred()
        found['surface'] = panel._settings_values().get('surface')
        from moonray_modo.host import world_matrix as now_at
        for mesh in (kept or {}).get('meshes', []):
            identity = mesh.get('source_item') or mesh['identity'].split('|')[0]
            if held and identity in held[1]:
                found.setdefault('out_of_place_detail', []).append({'identity': mesh['identity'], 'matrix_x': (mesh.get('matrix') or [0] * 16)[12],
                    'matrix_close_x': (mesh.get('matrix_close') or [None] * 16)[12], 'now_x': now_at(scene.item(identity))[12],
                    'keys': sorted(key for key in mesh if 'close' in key or 'motion' in key)})
    except Exception as exc:
        found['sent_out_of_place'] = 'not looked at: %s' % exc
    renderer = panel.renderer
    session = getattr(renderer, 'moonlightipr', None)
    found.update(newest_frame_scene=getattr(renderer, 'moonlightipr_newest', None), newest_scene_asked=getattr(renderer, 'moonlightipr_serial', None),
                 samples_asked_last=getattr(renderer, 'moonlightipr_gathering', None), session_current=getattr(session, 'current', None),
                 session_held=getattr(session, 'held', None), session_done=getattr(session, 'done', None))
    return found


def phase(index):
    names = NAMES
    if index:
        close(names[index - 1])
    if index == len(names):
        if os.environ.get('MOONRAY_PROBE_SETTLE')=='1':
            panel=panel_widget()
            result['release_digest_pending']=getattr(panel,'_live_digest_pending',False)
            result['release_digest_is_string']=isinstance(panel.last_digest,str)
            from moonray_modo.host import world_matrix
            mismatches=[]
            for mesh in panel._geometry_cache['meshes']:
                identity=mesh.get('source_item') or mesh['identity'].split('|')[0]
                actual=world_matrix(modo.Scene().item(identity))
                if any(abs(a-b)>1e-5 for a,b in zip(actual,mesh['matrix'])):mismatches.append(identity)
            result['transform_mismatches']=mismatches
        result.setdefault('after_release', {})['end'] = standing_check()
        panel_widget().stop()
        # Follow drags as the test preferences held it.
        store = panel_widget().preferences.store
        if held.get('follow_kept') is None:
            store.remove('moonlightipr/follow_drags')
        else:
            store.setValue('moonlightipr/follow_drags', held['follow_kept'])
        save()
        lx.eval('!app.quit')
        return
    # A second between phases, the mouse let go: each drag ends as a drag does, its release rendered.
    QtCore.QTimer.singleShot(1000 if index else 0, lambda: begin_phase(index))


def begin_phase(index):
    if index:
        # A second after the last phase ended, the mouse let go: where the kit has things, and what was shown.
        result.setdefault('after_release', {})[NAMES[index - 1]] = standing_check()
        shoot('%s_after_release' % NAMES[index - 1].split()[0])
    held['ticks'], held['moves'], held['submits'], held['update_ticks'] = [], [], 0, []
    held['frame_samples'] = []
    held['frames'] = getattr(panel_widget().renderer, 'frames_shown', 0)
    held['fast'] = getattr(panel_widget(), '_moves_only', 0)
    # Should Modo's thread stop answering, where every thread stands is written down.
    import faulthandler
    held['stuck'] = open(str(out / ('stuck_%d.txt' % index)), 'wb', 0)
    faulthandler.dump_traceback_later(2 if index == 0 else 9, file=held['stuck'])
    held['profile'] = cProfile.Profile()
    held['began'] = time.perf_counter()
    try:
        drag(index)
    except Exception:
        result.setdefault('errors', []).append(traceback.format_exc())
        save()
    QtCore.QTimer.singleShot(SPAN, lambda: phase(index + 1))


def drag(index):
    held['in_drag'] = None
    # The drag report's timings (drag_timing), as a mouse-held drag gathers them: the last phase's said, this one's begun.
    try:
        from moonray_modo import drag_timing
        said = drag_timing.end()
        if said:
            result.setdefault('drag_timings', []).append([NAMES[index - 1], said])
        if index and NAMES[index] != 'release settle':
            drag_timing.begin()
    except Exception:
        result.setdefault('errors', []).append(traceback.format_exc())
    if NAMES[index]=='release settle':return
    if index:
        held['in_drag'], held['pack_profiled'] = NAMES[index].split()[0], 0
        from moonray_modo import interaction
        interaction.dragging = lambda: True
        if NAMES[index].startswith('view'):
            # A viewport looking through the camera navigated: the view moved, the camera item left as it is.
            try:
                lx.eval('view3d.projection cam')
            except Exception:
                pass
            ports = lx.service.View3Dport()
            view = lx.object.View3D(ports.View(ports.Current()))
            held['view_start'] = tuple(view.Center())
            held['offset'] = 0.0

            def navigate():
                started = time.perf_counter()
                held['offset'] += 0.01
                x, y, z = held['view_start']
                try:
                    view.SetCenter((x + held['offset'], y, z))
                except Exception as exc:
                    result['navigate_error'] = str(exc)
                held['moves'].append(time.perf_counter() - started)
            held['mover'] = QtCore.QTimer()
            held['mover'].setInterval(30)
            held['mover'].timeout.connect(navigate)
            held['mover'].start()
            return
        what = held['camera'] if NAMES[index].startswith('camera') else held['mesh']
        kept = getattr(panel_widget(), '_kept_capture', None)
        if not NAMES[index].startswith('camera') and not os.environ.get('MOONRAY_PROBE_MESH') and kept:
            # A mesh that is rendered: the first in the scene last sent.
            first = next((m for m in kept['meshes'] if not m.get('volumetric') and 'instances' not in m), None)
            if first is not None:
                what = first.get('source_item') or first['identity'].split('|')[0]
        elif not NAMES[index].startswith('camera') and os.environ.get('MOONRAY_PROBE_MESH') == 'keyed' and kept:
            # A rendered mesh whose place is keyed, before any other keyed item.
            for mesh in kept['meshes']:
                identity = mesh.get('source_item') or mesh['identity'].split('|')[0]
                try:
                    position = modo.LocatorSuperType(modo.Scene().item(identity)).position
                    if any(channel.isAnimated for channel in position.channels()):
                        what = identity
                        result['keyed rendered'] = identity
                        break
                except Exception:
                    continue
        result.setdefault('dragged', []).append(what)
        lx.eval('select.item {%s} set' % what)
        held['here'] = lx.eval('transform.channel pos.X ?')
        # Where Modo has what is dragged, before the drag and (close) after it, and the meshes of the scene last sent.
        held['dragged_item'] = what
        try:
            from moonray_modo.host import world_matrix
            result.setdefault('placed', []).append({'phase': NAMES[index], 'pos.X before': held['here'],
                                                    'world X before': world_matrix(modo.Scene().item(what))[12]})
            if kept and 'meshes listed' not in result:
                result['meshes listed'] = [[m['identity'], m.get('name'), len(m.get('vertices') or [])] for m in kept['meshes']][:20]
        except Exception as exc:
            result['placed error'] = str(exc)
        held['offset'] = 0.0
        # MOONRAY_PROBE_STEP: how far each move goes (0.002); larger to see the move in the pictures.
        step = float(os.environ.get('MOONRAY_PROBE_STEP', '0.002'))
        phase_name = NAMES[index].split()[0]
        shoot('%s_before' % phase_name)

        def move():
            started = time.perf_counter()
            held['offset'] += step
            lx.eval('transform.channel pos.X %s' % (held['here'] + held['offset']))
            held['moves'].append(time.perf_counter() - started)
            if len(held['moves']) % 16 == 0:
                shoot('%s_during_%02d' % (phase_name, len(held['moves']) // 16))
        held['mover'] = QtCore.QTimer()
        held['mover'].setInterval(30)
        held['mover'].timeout.connect(move)
        held['mover'].start()


def close(name):
    import faulthandler
    faulthandler.cancel_dump_traceback_later()
    if held['mover'] is not None:
        held['mover'].stop()
        held['mover'] = None
    from moonray_modo import interaction
    interaction.dragging = lambda: False
    if held.get('dragged_item') and result.get('placed') and 'pos.X after' not in result['placed'][-1]:
        try:
            from moonray_modo.host import world_matrix
            result['placed'][-1].update({'pos.X after': lx.eval('transform.channel pos.X ?'),
                                         'world X after': world_matrix(modo.Scene().item(held['dragged_item']))[12]})
        except Exception as exc:
            result['placed'][-1]['after error'] = str(exc)
    span = time.perf_counter() - held['began']
    ticks = sorted(held['ticks'])
    text = io.StringIO()
    pstats.Stats(held['profile'], stream=text).sort_stats('cumulative').print_stats(32)
    (out / ('profile_%s.txt' % name.replace(' ', '_'))).write_text(text.getvalue())
    held['profile'] = None
    result['phases'].append({'phase': name, 'seconds': round(span, 2), 'ticks': len(ticks), 'in_ticks_seconds': round(sum(ticks), 3),
                             'share_of_modo_thread': round(sum(ticks) / span, 3), 'tick_median_ms': round(1000 * ticks[len(ticks) // 2], 1) if ticks else None,
                             'update_tick_median_ms': round(1000 * sorted(held['update_ticks'])[len(held['update_ticks'])//2], 1) if held.get('update_ticks') else None,
                             'tick_longest_ms': round(1000 * ticks[-1], 1) if ticks else None, 'renders_asked': held['submits'],
                             'move_only_refused': list(getattr(__import__('moonray_modo.incremental',fromlist=['x']),'REFUSED',[])),
                             'kept_capture': getattr(panel_widget(), '_kept_capture', None) is not None,
                             'pack_ms': sorted(round(1000 * s, 1) for s in held.pop('packs', [])),
                             'moves_only': getattr(panel_widget(), '_moves_only', 0) - held.get('fast', 0),
                             'frames_shown': getattr(panel_widget().renderer, 'frames_shown', 0) - held.get('frames', 0),
                             'moonray_passes_begun': held.pop('passes', 0), 'pass_begin_seconds': round(held.pop('pass_time', 0.0), 3), 'of_which_outside_ticks': round(held.pop('outside', 0.0), 3),
                             'whole_asked_by': held.pop('whole', [])[:12],
                             'told_of': held.pop('told', [])[:12], 'time_now': lx.service.Selection().GetTime(),
                             # [seconds into the phase, scene, samples a pixel] of each frame sent; past_first counts those
                             # of a drag with more than the first samples (render.DRAG_SAMPLES) after its first tick, none expected.
                             'frames_sent': held.get('frame_samples', [])[:40],
                             'past_first': sum(1 for f in held.get('frame_samples', []) if name.endswith('dragged') and f[0] > 0.15 and (f[2] or 0) > 1),
                             'moves_made': len(held['moves']), 'moves_expected': int(span / 0.03),
                             # The samples MoonLightIPR was last asked to gather: render.DRAG_SAMPLES for a step of a drag.
                             'samples_asked_last': getattr(panel_widget().renderer, 'moonlightipr_gathering', None),
                             'move_command_median_ms': round(1000 * sorted(held['moves'])[len(held['moves']) // 2], 1) if held['moves'] else None})
    save()


try:
    if os.environ.get('MOONRAY_PROBE_SCENE'):
        lx.eval('scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    lx.eval('moonray.open')
except Exception:
    result['error'] = traceback.format_exc()
save()
QtCore.QTimer.singleShot(8000, begin)

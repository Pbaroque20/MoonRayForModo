# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Run in the artist's own Modo, with the preview open (System > Run Script, or the command line: @"<this file>"): every
reading of Modo's scene the preview makes from then on, and why, written as it happens to
test-results/readings/live-<date>-<time>.log (the user, 2026-12-15: "in moonlightIPR, why does it read modo's scene graph
several times? it should read it once"; "it happens erratically for no reason"; "run the probe while i use it").

Each line: the time, what happened, how long it took and the panel's functions that asked for it:
  READ (panel._capture_read: the scene read whole, or its meshes kept, from Modo or the Scene cache), SNAPSHOT
  (host.snapshot: Modo asked), STATUS (a "Reading..." said), SUBMIT (a picture asked of the engine, with its marks; the
  detail pass's name panel._refine_detail), MOONLIGHTIPR (a scene handed to MoonLightIPR: its picture's number and
  samples), HOLD and REFINE (Hold at first samples); FULL (a notice of Modo's that marks the scene to be read whole:
  the notice, the item and channel it named) and WHY (before a whole reading: those notices, and the settings or time
  found changed); TOLD (what Modo told of, as it is taken up: the scene marked whole, and the items named).
Run again, the same watcher stops; a newer one replaces an older one still running.
Run it again to stop watching. Nothing of the scene or the preview is changed."""
import inspect
import pathlib
import sys
import time

FOLDER = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\readings')
KEY = '_moonray_watch_readings'


def callers():
    names = []
    for frame in inspect.stack()[2:40]:
        path = frame.filename.replace('\\', '/')
        if 'moonray_modo' in path and 'watch_readings' not in path:
            names.append('%s.%s' % (pathlib.Path(path).stem, frame.function))
    return ' < '.join(names[:8])


VERSION = 2


def stop(held):
    # The newest wrapping first: a function wrapped twice is given back as it was before both.
    for owner, name, original in reversed(held['restore']):
        setattr(owner, name, original)
    for undo in held.get('undo', ()):
        try:
            undo()
        except Exception:
            pass
    held['log'].write('%s STOPPED\n' % time.strftime('%H:%M:%S'))
    held['log'].close()
    del sys.modules[KEY]
    print('Watching readings stopped: ' + str(held['path']))


def item_words(item, index=None):
    """An item Modo named in a notice: its name and type, and the channel's name where one is given."""
    import lx
    try:
        item = lx.object.Item(item)
        said = '%s (%s)' % (item.UniqueName(), lx.service.Scene().ItemTypeName(item.Type()))
        if index is not None:
            said += ' channel ' + item.ChannelName(index)
        return said
    except Exception:
        return None


def watch_changes(panel, write):
    """Why the scene is read whole: each time Modo's notices (panel.changes) mark it so, the notice and what it named,
    written as FULL; the ones marked since it was last looked at are handed to the next reading (pending/consumed)."""
    changes = panel.changes
    original = type(changes)
    state = {'event': None, 'pending': [], 'consumed': []}

    def note():
        frame = sys._getframe(2)
        found = frame.f_locals
        said = [state['event'] or frame.f_code.co_name]
        named = item_words(found['item'], found.get('index')) if found.get('item') is not None else None
        if named:
            said.append(named)
        if found.get('graph') is not None:
            said.append('graph %s' % original._graph_name(found['graph']))
        return ' '.join(said)

    members = {}
    for name in dir(original):
        if name.startswith('sil_') and callable(getattr(original, name)):
            def told(self, *a, _name=name, _call=getattr(original, name)):
                state['event'] = _name
                try:
                    return _call(self, *a)
                finally:
                    state['event'] = None
            members[name] = told

    def get_full(self):
        return self.__dict__.get('_watched_full', False)

    def set_full(self, value):
        if value and not self.__dict__.get('_watched_full', False):
            try:
                said = note()
                state['pending'].append(said)
                write('FULL', said)
            except Exception:
                pass
        self.__dict__['_watched_full'] = value

    def consume(self):
        state['consumed'], state['pending'] = state['pending'], []
        result = original.consume(self)
        # What was told, taken up: the whole scene marked, and the items named (by name and type).
        try:
            if result[0] or result[1]:
                import modo
                scene = modo.Scene()
                named = []
                for identity in sorted(result[1])[:6]:
                    try:
                        item = scene.item(identity)
                        named.append('%s (%s)' % (item.name, item.type))
                    except Exception:
                        named.append(str(identity))
                write('TOLD', 'whole=%s items=%d: %s%s | %s' % (result[0], len(result[1]), ', '.join(named),
                                                                ' ...' if len(result[1]) > 6 else '', callers()))
        except Exception:
            pass
        return result
    members.update(full=property(get_full, set_full), consume=consume)
    watched = type('Watched' + original.__name__, (original,), members)
    changes.__dict__['_watched_full'] = changes.__dict__.pop('full', False)
    changes.__class__ = watched

    def undo():
        changes.__class__ = original
        changes.__dict__['full'] = changes.__dict__.pop('_watched_full', False)
    return state, undo


def main():
    held = sys.modules.get(KEY)
    if held is not None:
        stop(held)
        # An older watcher is put away and this one started in its place; the same one run again stops.
        if held.get('version') == VERSION:
            return
    from moonray_modo.panel import live_panels
    from moonray_modo import host
    panel = next(iter(live_panels()), None)
    if panel is None:
        print('Open the MoonRay preview first, then run this again.')
        return
    FOLDER.mkdir(parents=True, exist_ok=True)
    path = FOLDER / time.strftime('live-%Y%m%d-%H%M%S.log')
    log = open(path, 'a', encoding='utf-8', buffering=1)
    began = time.perf_counter()
    restore = []

    def write(kind, text, seconds=None):
        stamp = '%s %8.3f' % (time.strftime('%H:%M:%S'), time.perf_counter() - began)
        log.write('%s %-12s %s%s\n' % (stamp, kind, ('%.3fs ' % seconds) if seconds is not None else '', text))

    def wrap(owner, name, kind, describe=lambda a, k: ''):
        original = getattr(owner, name)

        def watched(*a, **k):
            started = time.perf_counter()
            try:
                return original(*a, **k)
            finally:
                try:
                    write(kind, '%s | %s' % (describe(a, k), callers()), time.perf_counter() - started)
                except Exception:
                    pass
        setattr(owner, name, watched)
        restore.append((owner, name, original))

    wrap(host, 'snapshot', 'SNAPSHOT', lambda a, k: 'evaluated=%s meshes kept=%s' % (k.get('evaluated_geometry'), k.get('reuse_geometry') is not None))
    undo = []
    try:
        told, put_back = watch_changes(panel, write)
        undo.append(put_back)
    except Exception as exc:
        told = {'consumed': []}
        write('NOTE', 'notices not watched: %s' % exc)

    # (The detail pass is connected to its timer as it was when the window opened: its pictures show as SUBMIT lines
    # whose callers name panel._refine_detail.)
    def reuse(a, k):
        value = a[0] if a else k.get('reuse', False)
        return 'reuse=%s' % ('some meshes' if isinstance(value, dict) else value)
    wrap(panel, '_capture_read', 'READ', reuse)
    reading = panel._capture_read

    def why(*a, **k):
        # Before a whole reading: what Modo told that marked the scene so, and the settings or time that changed.
        value = a[0] if a else k.get('reuse', False)
        if not value:
            try:
                import lx
                settings = {key: v for key, v in panel._settings_values().items() if key not in (
                    'display', 'preview_buffer', 'aovs', 'moonlightipr_aovs', 'recovery', 'denoising', 'compositor')}
                changed = panel._what_changed(settings, lx.service.Selection().GetTime())
                write('WHY', 'notices: %s | settings or time: %s | geometry kept before: %s' % (
                    '; '.join(told['consumed'][:6]) or 'none', changed, panel._geometry_cache is not None))
            except Exception as exc:
                write('WHY', 'not found: %s' % exc)
        return reading(*a, **k)
    panel._capture_read = why
    restore.append((panel, '_capture_read', reading))
    renderer = panel.renderer

    def submitted(a, k):
        snapshot = a[0] if a and isinstance(a[0], dict) else {}
        marks = [m for m in ('_drag', '_xpu2_drag', '_camera_delta') if m in snapshot]
        return 'engine=%s marks=%s' % (k.get('engine', panel._engine()), ','.join(marks) or '-')
    wrap(renderer, 'submit', 'SUBMIT', submitted)
    session = getattr(renderer, 'moonlightipr', None)
    if session is not None:
        wrap(session, 'submit', 'MOONLIGHTIPR', lambda a, k: 'picture %s, samples %s' % (a[5] if len(a) > 5 else '?', a[6] if len(a) > 6 else '?'))
        wrap(session, 'hold', 'HOLD')
    if hasattr(renderer, 'moonlightipr_refine'):
        wrap(renderer, 'moonlightipr_refine', 'REFINE')
    status = panel.status
    said = status.setText

    def setText(text, said=said):
        if 'eading' in str(text) or 'Held' in str(text) or 'Refining' in str(text):
            try:
                write('STATUS', str(text)[:160])
            except Exception:
                pass
        return said(text)
    status.setText = setText
    restore.append((status, 'setText', said))
    held = {'restore': restore, 'log': log, 'path': path, 'undo': undo, 'version': VERSION}
    sys.modules[KEY] = held
    write('STARTED', 'engine=%s RT=%s' % (panel._engine(), panel.rt.isChecked()))
    print('Watching readings: ' + str(path) + ' (run this script again to stop)')


main()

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
  samples), HOLD and REFINE (Hold at first samples).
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


def main():
    held = sys.modules.get(KEY)
    if held is not None:
        for owner, name, original in held['restore']:
            setattr(owner, name, original)
        held['log'].write('%s STOPPED\n' % time.strftime('%H:%M:%S'))
        held['log'].close()
        del sys.modules[KEY]
        print('Watching readings stopped: ' + str(held['path']))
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
    # (The detail pass is connected to its timer as it was when the window opened: its pictures show as SUBMIT lines
    # whose callers name panel._refine_detail.)
    def reuse(a, k):
        value = a[0] if a else k.get('reuse', False)
        return 'reuse=%s' % ('some meshes' if isinstance(value, dict) else value)
    wrap(panel, '_capture_read', 'READ', reuse)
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
    held = {'restore': restore, 'log': log, 'path': path}
    sys.modules[KEY] = held
    write('STARTED', 'engine=%s RT=%s' % (panel._engine(), panel.rt.isChecked()))
    print('Watching readings: ' + str(path) + ' (run this script again to stop)')


main()

# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test: closing one scene of two (the user, 2026-11-28: "modo just crashed when trying to close a scene when
multiple scenes are open"; RT off). PROBE_SCENES (paths joined by ';') opened in turn; PROBE_PAGE=1 opens the MoonRay
preview page first (RT left off); PROBE_GRAPH=1 opens the MoonShine Graph Editor window; PROBE_CLOSE names the scene
closed by its index in the open order (default 0: the first, after the second was opened, as in his log: scene.set,
scene.close). report.json in MOONRAY_PROBE_OUT says how far it got: 'closed' and then 'survived' 8 s after the close."""
import json
import os
import pathlib
import traceback
import lx
from PySide2 import QtCore

out = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\close-scene')
out.mkdir(parents=True, exist_ok=True)
scenes = [s for s in os.environ.get('PROBE_SCENES', '').split(';') if s]
result = {'errors': [], 'steps': []}


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str))


def step(name):
    result['steps'].append(name)
    save()


def later(call, ms=1500):
    def run():
        try:
            call()
        except Exception:
            result['errors'].append(traceback.format_exc())
            finish()
    QtCore.QTimer.singleShot(ms, run)


def finish():
    save()
    QtCore.QTimer.singleShot(2000, lambda: lx.eval('!app.quit'))


def opened():
    # The open scenes, by their files.
    found = []
    count = lx.eval('query sceneservice scene.N ?')
    for i in range(count):
        found.append(lx.eval('query sceneservice scene.file ? %d' % i) or lx.eval('query sceneservice scene.name ? %d' % i))
    return found


def rt(on):
    from moonray_modo.panel import live_panels
    for p in live_panels():
        p.rt.setChecked(on)
    step('rt %s (%d panels)' % ('on' if on else 'off', len(live_panels())))


def render_then(go, waited=0):
    # The panel's Render (the start button) over the first scene, to its end (or PROBE_RENDER_SECONDS), then go.
    from moonray_modo.panel import live_panels
    p = live_panels()[0]
    if waited == 0:
        p.start.click()
        step('render started (%s)' % p.start.text())
    elif not p._rendering or waited >= int(os.environ.get('PROBE_RENDER_SECONDS', '120')):
        step('render over after %d s (rendering %s, status %s)' % (waited, p._rendering, p.status.text()))
        later(go, 3000)
        return
    later(lambda: render_then(go, waited + 2), 2000)


def open_next(i=0):
    if i == 1 and os.environ.get('PROBE_RENDER') and 'render over' not in ' '.join(result['steps']):
        render_then(lambda: open_next(1))
        return
    if i == 1 and os.environ.get('PROBE_RT_CYCLE') and 'rt off' not in ' '.join(result['steps']):
        # RT on over the first scene for a while, then off, before the second is opened.
        if 'rt on' not in ' '.join(result['steps']):
            rt(True)
            later(lambda: open_next(1), int(os.environ.get('PROBE_RT_SECONDS', '25')) * 1000)
        else:
            rt(False)
            later(lambda: open_next(1), 3000)
        return
    if i < len(scenes):
        lx.eval('!scene.open {%s} normal' % scenes[i])
        step('opened %s' % pathlib.Path(scenes[i]).name)
        later(lambda: open_next(i + 1), 3000)
        return
    result['open'] = opened()
    if os.environ.get('PROBE_GRAPH'):
        lx.eval('moonray.graph.open')
        step('graph editor open')
    later(close, 3000)


def close():
    which = int(os.environ.get('PROBE_CLOSE', '0'))
    target = pathlib.Path(scenes[which]).name
    files = opened()
    index = next(i for i, f in enumerate(files) if f and pathlib.Path(f).name == target)
    lx.eval('scene.set %d' % index)
    step('set %d (%s)' % (index, target))
    lx.eval('scene.close')
    step('closed')
    result['open_after'] = opened()
    later(lambda: (step('survived'), finish()), 8000)


try:
    if os.environ.get('PROBE_PAGE'):
        lx.eval('moonray.page preview')
        step('preview page')
    later(open_next, 3000)
except Exception:
    result['errors'].append(traceback.format_exc())
    finish()

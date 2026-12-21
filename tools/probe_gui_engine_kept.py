# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: a preview window made anew opens on the engine last chosen (the user, 2026-12-21: "switching workspaces resets
the engine to moonray, when, for example, moonlightIPR, was selected before"). A workspace switched to makes Modo's
CustomView, and the kit's window in it, anew (lxserv/moonray_commands.MoonRayView); here the preview window is closed
and opened again, which does the same. Each engine is chosen in turn, the window made anew, and the engine it opens on
recorded, with whether realtime came on by itself (it must not). Writes test-results/engine-kept/report.json; Modo
then quits."""
import json
import pathlib
import traceback

import lx
from PySide2 import QtCore

OUT = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\engine-kept')
OUT.mkdir(parents=True, exist_ok=True)
result = {'rounds': [], 'errors': []}
held = {'engines': ['moonlightipr', 'moonray', 'moonlightipr']}
OPEN = 'layout.createOrClose MoonRayForModoWindow MoonRayForModoLayout true "MoonRay Preview" width:1000 height:720 persistent:true style:palette'
CLOSE = 'layout.createOrClose MoonRayForModoWindow MoonRayForModoLayout false'


def save():
    (OUT / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def later(ms, step):
    def run():
        try:
            step()
        except Exception:
            result['errors'].append(traceback.format_exc())
            finish()
        save()
    QtCore.QTimer.singleShot(int(ms), run)


def panels():
    from moonray_modo.panel import live_panels
    return [p for p in live_panels() if not p.disposed]


def first():
    lx.eval(OPEN)
    later(4000, choose)


def choose():
    found = panels()
    if not held['engines']:
        finish()
        return
    engine = held['engines'].pop(0)
    p = found[0]
    result.setdefault('first_opened_on', p.preview_engine.currentData())
    p.preview_engine.setCurrentIndex(p.preview_engine.findData(engine))
    held['round'] = {'chosen': engine, 'shown_before': p.preview_engine.currentData(), 'panel_before': id(p)}
    later(1000, close)


def close():
    lx.eval(CLOSE)
    held['round']['open_after_close'] = len(panels())
    later(2000, reopen)


def reopen():
    lx.eval(OPEN)
    later(4000, look)


def look():
    found = panels()
    p = found[0] if found else None
    held['round'].update(opened_on=p.preview_engine.currentData() if p else None, new_window=p is not None and id(p) != held['round']['panel_before'],
                         realtime_on=bool(p and p.rt.isChecked()), rendering=bool(p and p._rendering))
    held['round'].pop('panel_before', None)
    result['rounds'].append(held['round'])
    later(500, choose)


def finish():
    result['done'] = True
    save()
    QtCore.QTimer.singleShot(1500, lambda: lx.eval('!app.quit'))


try:
    later(3000, first)
except Exception:
    result['errors'].append(traceback.format_exc())
    finish()
save()

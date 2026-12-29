# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: a render goes on as the preview's viewport is maximized and as it is put back (moonray_modo/preview_place). Records, in the order
they come, each view of Modo's that is begun and each that goes, with the widget it stands in and the identifier Modo gives the pane;
and before and after each change the preview shown, whether it renders, how far, and its renderer's process.

The preview stands in the window Open Preview makes, then (PROBE_DOCK=1) in a viewport of the layout, which changes the test profile's
layout: give it a profile of its own. PROBE_ENGINE: moonray (default) or moonlightipr; PROBE_RT=1 renders with RT on.
PROBE_QUIT: Modo quits after the first two changes with nothing stopped before it: 'rendering', as the render goes on, 'closing', in the
second in which the preview of a closed window waits for a view (the launcher's exit code says how: 1 is a clean scripted quit).
Writes report.json, and a picture of the preview's window at each step, to MOONRAY_PROBE_OUT, else to test-results/maximize; Modo then
quits. (Start it with --show: a window that is minimized makes no views.)"""
import json
import os
import pathlib
import time
import traceback

import lx
import modo
from PySide2 import QtCore, QtGui, QtWidgets

OUT = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\maximize')
OUT.mkdir(parents=True, exist_ok=True)
result = {'views': [], 'steps': [], 'errors': []}
held = {'began': time.monotonic(), 'over': False, 'names': {}}


def save():
    (OUT / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def now():
    return round(time.monotonic() - held['began'], 3)


def name(thing):
    """A short name for an object, the same each time it is seen."""
    return None if thing is None else held['names'].setdefault(id(thing), '%s %d' % (type(thing).__name__, len(held['names']) + 1))


def later(ms, step, *arguments):
    def run():
        try:
            step(*arguments)
        except Exception:
            result['errors'].append(getattr(step, '__name__', 'step') + ': ' + traceback.format_exc())
            over()
        save()
    QtCore.QTimer.singleShot(int(ms), run)


def over():
    if held['over']:
        return
    held['over'] = True
    try:
        for panel in panels():
            panel.stop()
            if panel.rt.isChecked():
                panel.rt.setChecked(False)
    except Exception:
        result['errors'].append(traceback.format_exc())
    save()
    QtCore.QTimer.singleShot(1500, lambda: lx.eval('!app.quit'))


QtCore.QTimer.singleShot(int(os.environ.get('PROBE_LIMIT', '150')) * 1000, over)


def panels():
    from moonray_modo.panel import live_panels
    return live_panels()


def watch():
    """Each view begun and each that goes, written down; the kit's own part goes on as it is."""
    from moonray_modo import panel as module
    try:
        from moonray_modo import preview_place
    except ImportError:
        preview_place = None      # (a kit from before it: the preview's making and ending alone)
    made, ended = module.Panel.__init__, module.Panel.dispose

    def note(what, panel, **more):
        result['views'].append(dict(at=now(), what=what, preview=name(panel), **more))

    def making(self, *args, **named):
        note('preview made', self)
        made(self, *args, **named)

    def ending(self):
        if not self.disposed:
            note('preview ended', self)
        ended(self)
    module.Panel.__init__, module.Panel.dispose = making, ending
    if preview_place is not None:
        enter, leave = preview_place.enter, preview_place.leave

        def entering(parent):
            result['views'].append(dict(at=now(), what='view begins', widget=name(parent), window=name(parent.window()), visible=parent.isVisible()))
            panel = enter(parent)
            note('preview in it', panel)
            return panel

        def leaving(panel):
            note('view goes', panel, widget=name(panel.parentWidget()))
            leave(panel)
        preview_place.enter, preview_place.leave = entering, leaving


def icon():
    """A click on the icon at the right of the viewport's heading, over the preview: with several viewports in a window the command by
    itself takes those selected."""
    panel = panels()[-1]
    click(panel.window(), panel.mapTo(panel.window(), QtCore.QPoint(panel.width() - 10, -19)))


def click(window, place):
    """A click at a place of a window's, wherever that window is on the screen, behind others too."""
    widget = window.childAt(place) or window
    result['views'].append(dict(at=now(), what='clicked', on=type(widget).__name__))
    for kind, held_down in ((QtCore.QEvent.MouseMove, QtCore.Qt.NoButton), (QtCore.QEvent.MouseButtonPress, QtCore.Qt.LeftButton), (QtCore.QEvent.MouseButtonRelease, QtCore.Qt.NoButton)):
        button = QtCore.Qt.NoButton if kind == QtCore.QEvent.MouseMove else QtCore.Qt.LeftButton
        QtWidgets.QApplication.sendEvent(widget, QtGui.QMouseEvent(kind, QtCore.QPointF(widget.mapFrom(window, place)), QtCore.QPointF(window.mapToGlobal(place)), button, held_down, QtCore.Qt.NoModifier))


def look(step):
    seen = []
    for panel in panels():
        process = getattr(getattr(panel.renderer, 'session', None), 'process', None) or getattr(panel.renderer, 'process', None)
        seen.append(dict(preview=name(panel), visible=panel.isVisible(), size=[panel.preview.width(), panel.preview.height()], window=panel.window().windowTitle(),
                         rendering=bool(panel._rendering), rt=panel.rt.isChecked(), picture=[panel.preview.image.width(), panel.preview.image.height()],
                         generation=getattr(panel.renderer, 'generation', None), process=process.processId() if process is not None else None, status=panel.status.text()[:120]))
    result['steps'].append(dict(at=now(), step=step, previews=seen))


def picture(step):
    """The window the preview stands in, drawn (not taken from the screen, where another may be before it)."""
    held['window'] = panels()[-1].window() if panels() else held.get('window')
    try:
        held['window'].grab().save(str(OUT / (step.replace(' ', '-') + '.png')))
    except RuntimeError:
        result['steps'].append(dict(at=now(), step=step + ': its window is gone', previews=[]))


def scene():
    lx.eval('!item.create mesh Ball')
    mesh = next(item for item in modo.Scene().items('mesh') if item.name == 'Ball')
    lx.eval('!select.item {%s} set' % mesh.id)
    lx.eval('!tool.set prim.sphere on')
    for key, value in (('cenX', 0.0), ('cenY', 0.0), ('cenZ', 0.0), ('sizeX', 0.5), ('sizeY', 0.5), ('sizeZ', 0.5), ('sides', 64), ('segments', 32)):
        lx.eval('!tool.attr prim.sphere %s %s' % (key, value))
    lx.eval('!tool.apply')
    lx.eval('!tool.set prim.sphere off')
    render = modo.Scene().renderItem.id
    for key, value in (('resX', 1280), ('resY', 720)):
        lx.eval('!item.channel polyRender$%s %d item:{%s}' % (key, value, render))


try:
    scene()
    watch()
except Exception:
    result['errors'].append(traceback.format_exc())
save()


def first():
    if os.environ.get('PROBE_DOCK') and panels():
        # (A window of its own that the profile's layout still had open: the viewport would be made in that one.)
        lx.eval('layout.createOrClose MoonRayForModoWindow MoonRayForModoLayout false')
        later(2500, opened)
        return
    opened()


def spot(across, down):
    """A click at a place of Modo's main window, in shares of its size."""
    window = max((w for w in QtWidgets.QApplication.topLevelWidgets() if isinstance(w, QtWidgets.QMainWindow) and w.isVisible()), key=lambda w: w.width() * w.height())
    click(window, QtCore.QPoint(int(window.width() * across), int(window.height() * down)))


def opened():
    if not os.environ.get('PROBE_DOCK'):
        lx.eval('moonray.open')
        later(6000, begin)
        return
    # Modo's own layout starts with one of its four views maximized. What is put into that one goes with it as the four come back: so
    # they are shown first.
    spot(0.45, 0.5)
    lx.eval('viewport.maximize 1')
    later(1500, docked)


def docked():
    """The upper left one of the four becomes the preview's."""
    spot(0.3, 0.32)
    lx.eval('viewport.restore base.MoonRayForModoViewport false customview')
    later(6000, begin)


def begin():
    panel = held['panel'] = panels()[-1]
    panel.renderer.failed.connect(lambda words: result['errors'].append('renderer: ' + str(words)[:300]))
    panel.preview_engine.setCurrentIndex(panel.preview_engine.findData(os.environ.get('PROBE_ENGINE', 'moonray')))
    # Long enough to be under way throughout.
    panel._store(xpu2_generations=dict((panel._settings_values_stored().get('xpu2_generations') or {}), on=True, samples=4096, spend='time', noise=0.0))
    panel._store(moonlightipr=dict((panel._settings_values_stored().get('moonlightipr') or {}), render_samples=100000))
    if os.environ.get('PROBE_RT'):
        panel.rt.setChecked(True)
    else:
        panel.start_render()
    later(14000, before)


def before():
    look('rendering')
    picture('rendering')
    held['rounds'] = [('maximized', 'viewport.maximize 1'), ('put back', 'viewport.maximize 1'), ('maximized again', 'viewport.maximize 1'), ('put back again', 'viewport.maximize 1')]
    if os.environ.get('PROBE_QUIT'):
        del held['rounds'][2:]
    later(200, change)


def change():
    if not held['rounds']:
        later(500, leave if os.environ.get('PROBE_QUIT') else close)
        return
    step, line = held['rounds'].pop(0)
    result['views'].append(dict(at=now(), what='asked: ' + line))
    if os.environ.get('PROBE_DOCK'):
        icon()
    else:
        lx.eval(line)
    result['views'].append(dict(at=now(), what='done'))
    look(step + ', at once')
    later(3000, settled, step)


def settled(step):
    look(step + ', 3 s later')
    picture(step)
    if panels():
        later(300, change)
    else:
        result['errors'].append(step + ': no preview is left')
        over()


def leave():
    """Modo quits as things stand."""
    if os.environ['PROBE_QUIT'] == 'closing':
        lx.eval('layout.createOrClose MoonRayForModoWindow MoonRayForModoLayout false')
        look('closed, at once')
    held['over'] = True
    save()
    lx.eval('!app.quit')


def close():
    """The window closed: its render is to end a moment later."""
    if os.environ.get('PROBE_DOCK'):
        over()
        return
    lx.eval('layout.createOrClose MoonRayForModoWindow MoonRayForModoLayout false')
    look('closed, at once')
    later(3000, closed)


def closed():
    look('closed, 3 s later')
    over()


later(5000, first)

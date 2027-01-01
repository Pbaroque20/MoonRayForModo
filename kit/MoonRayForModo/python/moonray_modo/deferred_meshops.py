# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's redraw of a character's skin put off while one of its joints is pulled, where that takes Modo long (the user, 2027-01-01: "it's the skin deformation
redraw"; "it should be automatic, this should be a setting in moonray system prefs to use deferred meshops").

Modo draws the whole bent skin anew in its 3D view at each step of a joint pulled there: half a second for a dragon (rhea/DESIGN.md 76). Its own preference
Defer Meshop Evaluation has it move the joints alone and leave the skin as it was until they are let go. That holds for every scene and for all that shapes a mesh, so the kit does not
leave it on: a light character bends in the view as ever. The steps of a pull are timed here; where STEPS of them take Modo longer than SLOW, and what is pulled
shapes a mesh, the preference goes on for the rest of that pull, and off again once it is over. A mesh found slow has it from the first step of its next pull on.

Nothing is done where the artist has that preference on, where *Use deferred meshops* is off (MoonRay's page in Modo's Preferences), or for a pull by the
handles in the preview's picture, during which Modo's own views stand still."""
import time

from PySide2 import QtCore

from . import interaction

# A step of a pull that is worth putting off, in seconds, and how many of them there have to be: one alone may be Modo's first look at something.
SLOW, STEPS = .15, 2
# How long a pull's steps are timed at most, in seconds: one that was quick for so long stays so.
TIMED = 2.0
# How often the mouse button is looked at, in milliseconds.
LOOK_MS = 30
# More items than this are not asked what they shape.
MOST_ITEMS = 256
PREFERENCE = 'defeval.deferDeformers'


def wanted():
    """Whether the kit may do so (MoonRay's page in Modo's Preferences)."""
    from .preferences import Preferences
    return bool(Preferences().get('deferred_meshops'))


def deferring():
    """Whether Modo's preference is on."""
    import lx
    return str(lx.eval('pref.value %s ?' % PREFERENCE)).lower() in ('1', 'true', 'on')


def defer(on):
    import lx
    lx.eval('!pref.value %s %s' % (PREFERENCE, 'true' if on else 'false'))


def shaped_by(graph, items, mesh_type):
    """The meshes (identities) that take their shape from these items or from what hangs from them, by Modo's graph of deformers: a joint leads to its
    influence, that to the mesh."""
    found, seen, waiting = set(), set(), list(items)
    hanging = list(items)
    while hanging:
        item = hanging.pop()
        for index in range(item.SubCount()):
            child = item.SubByIndex(index)
            waiting.append(child)
            hanging.append(child)
    while waiting:
        item = waiting.pop()
        for index in range(graph.FwdCount(item)):
            to = graph.FwdByIndex(item, index)
            identity = to.Ident()
            if identity in seen:
                continue
            seen.add(identity)
            if to.TestType(mesh_type):
                found.add(identity)
            waiting.append(to)
    return found


def pulled():
    """The meshes that what one of Modo's transform tools has hold of gives their shape: each with the scene it is in. None of them where nothing is pulled
    so, and for a pull in the preview's picture."""
    import lx
    import modo
    from .shapes import GRAPH
    from .transform_tool import active_tool
    if interaction.left_and_alt()[1] or not active_tool():      # (with Alt it is the view that is turned)
        return frozenset()
    from .panel import live_panels
    if any(panel.transform_tool.pull is not None for panel in live_panels()):
        return frozenset()
    scene = modo.Scene()
    items = scene.selected
    if not items or len(items) > MOST_ITEMS:
        return frozenset()
    graph = lx.object.ItemGraph(lx.object.Scene(scene).GraphLookup(GRAPH))
    where = scene.filename or scene.name
    return frozenset((where, mesh) for mesh in shaped_by(graph, [lx.object.Item(item) for item in items], lx.service.Scene().ItemTypeLookup('mesh')))


def said(text):
    """A line for the drag log, where there is one."""
    from . import drag_timing
    drag_timing.log(text)


class Watch(QtCore.QObject):
    """One for Modo. pressed, ours: whether a button is down, and whether the preference is on by our doing. slow: the meshes found slow."""

    def __init__(self, clock=time.perf_counter):
        super().__init__()
        self.clock, self.pressed, self.ours, self.timing, self.slow = clock, False, False, None, set()
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(LOOK_MS)
        self.timer.timeout.connect(self.look)
        self.timer.start()

    def look(self):
        """At the mouse button, a few times while it is down. That this is called says that Modo has a moment, too."""
        try:
            if not interaction.dragging():
                if self.pressed or self.ours:
                    self._over()
            elif not self.pressed:
                self.pressed = True
                if interaction.in_modo():
                    self._begun()
            else:
                self._heard()
        except Exception as exc:    # (Modo's own way, then)
            self._stop_timing()
            said('Deferred meshops: %s: %s' % (type(exc).__name__, exc))

    def _begun(self):
        if not wanted():
            return
        meshes = pulled()
        if not meshes or deferring():       # (on already: the artist's own choice)
            return
        if meshes & self.slow:
            self._defer('from its first step')
            return
        self.timing = {'meshes': meshes, 'slow': 0, 'at': self.clock(), 'until': self.clock() + TIMED}
        QtCore.QCoreApplication.instance().installEventFilter(self)

    def eventFilter(self, target, event):
        """Each move of the mouse, while a pull is timed: Modo is done with the one before it. (Windows gives a timer its turn only when no move waits.)"""
        if event.type() == QtCore.QEvent.MouseMove:
            try:
                self._heard()
            except Exception as exc:
                self._stop_timing()
                said('Deferred meshops: %s: %s' % (type(exc).__name__, exc))
        return False

    def _heard(self):
        """Modo's thread is free, for the first time since it was last heard of: how long it was not."""
        held = self.timing
        if held is None:
            return
        now = self.clock()
        took, held['at'] = now - held['at'], now
        if took > SLOW:
            held['slow'] += 1
            if held['slow'] >= STEPS:
                self.slow |= held['meshes']
                self._defer('a step took %.2f s' % took)
        elif now > held['until']:
            self._stop_timing()

    def _defer(self, why):
        self._stop_timing()
        from .host import command_running
        if command_running():
            return
        defer(True)
        self.ours = True
        said("Deferred meshops: on for this pull (%s)" % why)

    def _stop_timing(self):
        if self.timing is not None:
            self.timing = None
            QtCore.QCoreApplication.instance().removeEventFilter(self)

    def _over(self):
        """Let go, and Modo is done with that."""
        self._stop_timing()
        self.pressed = False
        if self.ours:
            from .host import command_running
            if command_running():       # (looked at again in a moment)
                return
            self.ours = False
            defer(False)


_WATCH = []


def start():
    """Once, as Modo's first scene is there (moonray_entities)."""
    if _WATCH:
        return
    application = QtCore.QCoreApplication.instance()
    if application is None or QtCore.QThread.currentThread() is not application.thread():
        return
    watch = Watch()
    _WATCH.append(watch)
    application.aboutToQuit.connect(stop)


def stop():
    """Modo quits: what it writes of its preferences then is the artist's."""
    while _WATCH:
        watch = _WATCH.pop()
        watch.timer.stop()
        watch._stop_timing()
        if watch.ours:
            watch.ours = False
            try:
                defer(False)
            except Exception:
                pass

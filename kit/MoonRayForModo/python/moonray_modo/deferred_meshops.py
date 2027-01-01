# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's redraw of a character's skin put off while one of its joints is pulled, where that takes Modo long (the user, 2027-01-01: "it's the skin deformation
redraw"; "it should be automatic, this should be a setting in moonray system prefs to use deferred meshops").

Modo draws the whole bent skin anew in its 3D view at each step of a joint pulled there: half a second for a dragon (rhea/DESIGN.md 76). Its own preference
Defer Meshop Evaluation has it move the joints alone and leave the skin as it was until they are let go. That holds for every scene and for all that shapes a mesh, so the kit does not
leave it on: a light character bends in the view as ever. The steps of a pull are timed here; where STEPS of them take Modo longer than SLOW, and what is pulled
shapes a mesh, the preference goes on for the rest of that pull, and off again once Modo has drawn the new skin. A mesh found slow has it from the first step
of its next pull on.

Nothing is done where the artist has that preference on, where the setting is off (Changes to Modo's Behaviour, on MoonRay's page in Modo's Preferences), or for a pull by the
handles in the preview's picture, during which Modo's own views stand still.

The preview follows such a pull live, as any other, but where Modo does redraw a heavy skin at each step (redraws: the setting is off). Then it waits for
the joint to be let go. And whoever asks Modo for the bent mesh while its redraw is put off is given the one of before the pull, after the release as well,
until Modo has drawn its own view once (settling): the preview jumped back to the old pose by it."""
import ctypes
import time

from PySide2 import QtCore

from . import interaction

# A step of a pull that is worth putting off, in seconds, and how many of them there have to be: one alone may be Modo's first look at something.
SLOW, STEPS = .15, 2
# How long a pull's steps are timed at most, in seconds: one that was quick for so long stays so.
TIMED = 2.0
# How often the mouse button is looked at, in milliseconds.
LOOK_MS = 30
# A pause of Modo's thread so long after it has heard of the release is its redraw, in seconds; where none comes, how long the new skin is waited for; and
# how long Modo may take to hear of it at all.
DRAWN, SETTLES, HEARS = .08, .6, 2.0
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


def in_the_picture():
    """Whether what is pulled is pulled by the handles in the preview's picture."""
    from .panel import live_panels
    return any(panel.transform_tool.pull is not None for panel in live_panels())


def pulled():
    """The meshes that what one of Modo's transform tools has hold of gives their shape: each with the scene it is in. None of them where nothing is pulled
    so."""
    import lx
    import modo
    from .shapes import GRAPH
    from .transform_tool import active_tool
    if interaction.left_and_alt()[1] or not active_tool():      # (with Alt it is the view that is turned)
        return frozenset()
    scene = modo.Scene()
    items = scene.selected
    if not items or len(items) > MOST_ITEMS:
        return frozenset()
    graph = lx.object.ItemGraph(lx.object.Scene(scene).GraphLookup(GRAPH))
    where = scene.filename or scene.name
    return frozenset((where, mesh) for mesh in shaped_by(graph, [lx.object.Item(item) for item in items], lx.service.Scene().ItemTypeLookup('mesh')))


# Qt's word for the mouse's among the events of Windows that wait in it (QWindowSystemInterfacePrivate::Mouse), and its look at them, which its Gui library has.
_MOUSE, _PEEK = 0x107, '?peekWindowSystemEvent@QWindowSystemInterfacePrivate@@SAPEAVWindowSystemEvent@1@W4EventType@1@@Z'
_WAITING = []


def _waiting():
    """That look, where this is a Qt that it is known of; else None."""
    if not _WAITING:
        call = None
        try:
            if QtCore.qVersion().startswith('5.'):
                kernel = ctypes.WinDLL('kernel32')
                kernel.GetModuleHandleW.argtypes, kernel.GetModuleHandleW.restype = [ctypes.c_wchar_p], ctypes.c_void_p
                loaded = kernel.GetModuleHandleW('Qt5Gui.dll')
                if loaded:
                    call = getattr(ctypes.CDLL('Qt5Gui.dll', handle=loaded), _PEEK)
                    call.argtypes, call.restype = [ctypes.c_int], ctypes.c_void_p
        except (AttributeError, OSError, TypeError):
            call = None
        _WAITING.append(call)
    return _WAITING[0]


def newer_waits():
    """Whether another move of the mouse waits behind the one that is being handed out. (While the button is down, what waits of the mouse is a move.)"""
    call = _waiting()
    return bool(call is not None and interaction.dragging() and call(_MOUSE))


def said(text):
    """A line for the drag log, where there is one."""
    from . import drag_timing
    drag_timing.log(text)


class Watch(QtCore.QObject):
    """One for Modo. pressed, ours: whether a button is down, and whether the preference is on by our doing. slow: the meshes found slow. redraws: whether
    Modo draws one of those anew at each step of the pull under way. put_off: whether its redraw is put off in this pull, by whoever's choice, or was in the
    last one and Modo has not drawn the new skin yet."""

    def __init__(self, clock=time.perf_counter):
        super().__init__()
        self.clock, self.pressed, self.ours, self.redraws, self.timing, self.slow = clock, False, False, False, None, set()
        # (let_go, told: when the button was found up, and when Modo was handed that: moves of the mouse may wait before it.)
        self.put_off, self.let_go, self.told, self.heard, self.filtering, self.left_out = False, None, None, clock(), False, 0
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(LOOK_MS)
        self.timer.timeout.connect(self.look)
        self.timer.start()

    def look(self):
        """At the mouse button, a few times while it is down. That this is called says that Modo has a moment, too."""
        try:
            now, held = self.clock(), interaction.dragging()
            took, self.heard = now - self.heard, now
            if not held:
                if self.pressed:
                    self.timing = None
                    self.pressed, self.redraws, self.let_go = False, False, now
                    self._filter(self.put_off)
                elif self.put_off and (self.told is not None and (took > DRAWN or now - self.told > SETTLES) or now - self.let_go > HEARS):
                    self._drawn()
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
        self.told = None
        meshes = pulled()
        if self.put_off:        # (pressed again before Modo had drawn the skin of the last pull)
            if self.ours and meshes & self.slow and not in_the_picture():
                self._filter(True)
                return
            self._drawn()
        if not meshes:
            return
        if deferring():         # (on already: the artist's own choice)
            self.put_off = True
            self._filter(True)
            return
        if in_the_picture():
            return
        if meshes & self.slow:
            self._heavy('from its first step')
            return
        self.timing = {'meshes': meshes, 'slow': 0, 'at': self.clock(), 'until': self.clock() + TIMED}
        self._filter(True)

    def passes_over(self):
        """A move of the mouse in a heavy pull that Modo is not to have: of those that wait, it gets the newest alone. Qt keeps each that Windows has given
        it, and Modo drew its view for three that the hand had long left, 40 ms each, before it came to where the hand was."""
        over = self.pressed and self.filtering and self.timing is None and newer_waits()
        self.left_out += over
        return over

    def _filter(self, on):
        """Whether what Modo is handed is looked at (eventFilter)."""
        if on != self.filtering:
            self.filtering, application = on, QtCore.QCoreApplication.instance()
            (application.installEventFilter if on else application.removeEventFilter)(self)

    def eventFilter(self, target, event):
        """Each move of the mouse, while a pull is timed: Modo is done with the one before it. (Windows gives a timer its turn only when no move waits.) And
        the button let go, as Modo is handed it."""
        kind = event.type()
        if kind == QtCore.QEvent.MouseMove and self.timing is not None:
            try:
                self._heard()
            except Exception as exc:
                self._stop_timing()
                said('Deferred meshops: %s: %s' % (type(exc).__name__, exc))
        elif kind == QtCore.QEvent.MouseMove:
            return self.passes_over()
        elif kind == QtCore.QEvent.MouseButtonRelease and self.put_off:
            self.told = self.heard = self.clock()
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
                self._heavy('a step took %.2f s' % took)
        elif now > held['until']:
            self._stop_timing()

    def _heavy(self, why):
        """Modo needs long for each step of this pull."""
        self._stop_timing()
        from .host import command_running
        self.redraws = not wanted()
        if self.redraws or command_running():
            self._filter(self.redraws)
            return
        defer(True)
        self.ours = self.put_off = True
        self._filter(True)
        said("Deferred meshops: on for this pull (%s)" % why)

    def _stop_timing(self):
        self.timing = None
        self._filter(False)

    def _drawn(self):
        """Let go, and Modo has drawn the new skin: nothing is put off any more. (Switched off before that, Modo made up for every step that it had put off.)"""
        if self.ours:
            from .host import command_running
            if command_running():       # (looked at again in a moment)
                return
            defer(False)
        self.ours = self.put_off = False
        self._filter(False)


_WATCH = []


def redraws():
    """Whether Modo draws a heavy skin anew at each step of the pull under way, which leaves the preview no room to follow it."""
    return bool(_WATCH and _WATCH[0].redraws)


def passed_over():
    """Whether the move of the mouse that is being handed out is one that Modo is not to have (Watch.passes_over), for whoever hears of it first."""
    return bool(_WATCH and _WATCH[0].passes_over())


def settling():
    """Whether Modo would still give out the skin of before a pull: until it has drawn its view after the release."""
    return bool(_WATCH and _WATCH[0].put_off)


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

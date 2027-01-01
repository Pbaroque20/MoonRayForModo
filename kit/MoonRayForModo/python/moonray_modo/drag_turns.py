# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Turns for the preview while Modo is busy with a drag.

Windows hands a program its timers and its painting last, after every message of the mouse; and Modo bends a character anew at each move of the
mouse, 50 ms for a dragon, by which time the next one waits. The preview's looks at the drag, the renderer's pictures and their painting all go by
such turns: in 2.5 seconds of a joint pulled by hand it had seven looks, and showed nothing until the hand rested (the user's own drag, 2026-12-31).
So where none has come for a while, one is given between two moves of the mouse: what was posted to this program's own objects, the renderer's words, short
timers and painting among it.

Nothing of Windows' own queue is looked at for it. A turn of Qt's without the mouse (processEvents, ExcludeUserInputEvents) takes the mouse's moves off that
queue all the same and keeps them for later, each by itself, where Windows makes one of however many there are: Modo fell behind the hand by as many, 25 ms
each and half a second with a heavy skin to draw, and went on for up to ten seconds after it had let go (2027-01-01)."""
import time

from PySide2 import QtCore, QtGui

# How long without a turn before one is given, in seconds.
STARVED = 0.035


class Ears:
    """Where a watcher (an object with an eventFilter) hears what the mouse does, before Modo has it: at Modo's windows, each of which Qt hands such an event
    before the widgets in it. At the application itself, as until 2027-01-01, it was asked about every event of everything there is, for each of which PySide
    makes what Python is handed: 2 ms of each step of a joint went on that."""

    def __init__(self, watcher):
        self.watcher, self.windows = watcher, []

    def open(self):
        self.close()
        self.windows = [window for window in QtGui.QGuiApplication.allWindows() if window.isVisible()]
        for window in self.windows:
            window.installEventFilter(self.watcher)

    def close(self):
        windows, self.windows = self.windows, []
        for window in windows:
            try:
                window.removeEventFilter(self.watcher)
            except RuntimeError:        # (one that was closed meanwhile)
                pass


class Turns(QtCore.QObject):
    """busy: whether Modo is in the middle of something (a command) that nothing may come between. moved: told of each move of the mouse while it is
    down, just before Modo has it. over: whether a move is one that Modo is not to have at all (deferred_meshops.passed_over). apart: told how long after
    the one before it each move came to Modo, in seconds: as long as Modo takes over one while the hand goes on."""

    def __init__(self, parent=None, busy=lambda: False, clock=time.perf_counter, moved=None, over=lambda: False, apart=lambda seconds: None):
        super().__init__(parent)
        self.busy, self.clock, self.moved, self.over, self.apart = busy, clock, moved, over, apart
        self.at, self.on, self.inside, self.given, self.handed, self.ears = 0.0, False, False, 0, None, Ears(self)

    def came(self):
        """A turn came by itself (called from a timer)."""
        self.at = self.clock()

    def watch(self, on):
        """While the mouse is down (on), and no longer."""
        if on == self.on:
            return
        self.on, self.handed = on, None
        if on:
            self.came()
            self.ears.open()
        else:
            self.ears.close()

    def eventFilter(self, target, event):
        if event.type() != QtCore.QEvent.MouseMove or self.inside:
            return False
        if self.over():
            return True
        now = self.clock()
        if self.handed is not None:
            self.apart(now - self.handed)
        self.handed = now
        if now - self.at > STARVED and not self.busy():
            self.inside = True
            try:
                QtCore.QCoreApplication.sendPostedEvents()
                self.given += 1
            finally:
                self.inside = False
                self.came()
        # (After the turn: what this asks for is to come once Modo has had the move, not in that turn.)
        if self.moved is not None:
            self.moved()
        return False

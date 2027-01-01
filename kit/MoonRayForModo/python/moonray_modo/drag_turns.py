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

from PySide2 import QtCore

# How long without a turn before one is given, in seconds.
STARVED = 0.035


class Turns(QtCore.QObject):
    """busy: whether Modo is in the middle of something (a command) that nothing may come between. moved: told of each move of the mouse while it is
    down, just before Modo has it. over: whether a move is one that Modo is not to have at all (deferred_meshops.passed_over). apart: told how long after
    the one before it each move came to Modo, in seconds: as long as Modo takes over one while the hand goes on."""

    def __init__(self, parent=None, busy=lambda: False, clock=time.perf_counter, moved=None, over=lambda: False, apart=lambda seconds: None):
        super().__init__(parent)
        self.busy, self.clock, self.moved, self.over, self.apart = busy, clock, moved, over, apart
        self.at, self.on, self.inside, self.given, self.handed = 0.0, False, False, 0, None

    def came(self):
        """A turn came by itself (called from a timer)."""
        self.at = self.clock()

    def watch(self, on):
        """While the mouse is down (on), and no longer."""
        application = QtCore.QCoreApplication.instance()
        if on == self.on or application is None:
            return
        self.on, self.handed = on, None
        if on:
            self.came()
            application.installEventFilter(self)
        else:
            application.removeEventFilter(self)

    def eventFilter(self, target, event):
        if event.type() != QtCore.QEvent.MouseMove or self.inside:
            return False
        if self.over():
            return True
        if target is not None and target.isWindowType():        # (each move goes to its window first, then to a widget in it, and on to those that hold that)
            now = self.clock()
            if self.handed is not None:
                self.apart(now - self.handed)
            self.handed = now
        if self.clock() - self.at > STARVED and not self.busy():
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

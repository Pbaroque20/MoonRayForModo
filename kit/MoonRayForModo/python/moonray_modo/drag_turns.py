# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Turns for the preview while Modo is busy with a drag.

Windows hands a program its timers and its painting last, after every message of the mouse; and Modo bends a character anew at each move of the
mouse, 50 ms for a dragon, by which time the next one waits. The preview's looks at the drag, the renderer's pictures and their painting all go by
such turns: in 2.5 seconds of a joint pulled by hand it had seven looks, and showed nothing until the hand rested (the user's own drag, 2026-12-31).
So where none has come for a while, one is given between two moves of the mouse: all that waits but the mouse and the keyboard, for a moment."""
import time

from PySide2 import QtCore

# How long without a turn before one is given, in seconds; and how long it may take, in milliseconds.
STARVED = 0.035
A_TURN = 12


class Turns(QtCore.QObject):
    """busy: whether Modo is in the middle of something (a command) that nothing may come between. moved: told of each move of the mouse while it is
    down, before Modo has it."""

    def __init__(self, parent=None, busy=lambda: False, clock=time.perf_counter, moved=None):
        super().__init__(parent)
        self.busy, self.clock, self.moved = busy, clock, moved
        self.at, self.on, self.inside, self.given = 0.0, False, False, 0

    def came(self):
        """A turn came by itself (called from a timer)."""
        self.at = self.clock()

    def watch(self, on):
        """While the mouse is down (on), and no longer."""
        application = QtCore.QCoreApplication.instance()
        if on == self.on or application is None:
            return
        self.on = on
        if on:
            self.came()
            application.installEventFilter(self)
        else:
            application.removeEventFilter(self)

    def eventFilter(self, target, event):
        if event.type() != QtCore.QEvent.MouseMove or self.inside:
            return False
        if self.moved is not None:
            self.moved()
        if self.clock() - self.at > STARVED and not self.busy():
            self.inside = True
            try:
                QtCore.QCoreApplication.processEvents(QtCore.QEventLoop.ExcludeUserInputEvents, A_TURN)
                self.given += 1
            finally:
                self.inside = False
                self.came()
        return False

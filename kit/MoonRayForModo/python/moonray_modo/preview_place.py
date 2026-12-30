# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The preview window in a view of Modo's (lxserv/moonray_commands.MoonRayView), and carried from one view to the next.

Modo makes its views anew as a viewport is maximized, again as it is put back, and as a workspace is switched to: the one there was is
told to clean up, another is begun. The preview was ended with its view, and its render with it (the user, 2026-12-29: "while rendering,
if the preview window is maximized, the render will stop. this shouldn't happen"). Now one whose view goes waits a moment for the next
view, and moves into it as it is: its renderer, its picture, its History. Where none comes its window was closed, and it is ended."""
from PySide2 import QtCore, QtWidgets

from . import quit_release

# How long a preview waits for a view: this many turns of so many milliseconds. Turns of Modo's own, and not a time: Modo may hold its
# thread for seconds while it makes its views, and no turn passes meanwhile.
TURNS, TURN = 10, 100
_waiting = []       # those with no view, the one whose view went last at the end


class _Waiting:
    """A preview with no view, and the turns it has left."""
    def __init__(self, panel):
        self.panel, self.left = panel, TURNS
        self.later()

    def later(self):
        QtCore.QTimer.singleShot(TURN, lambda: self.turn())

    def turn(self):
        if self not in _waiting:
            return      # in a view again, or ended with Modo
        self.left -= 1
        if self.left > 0:
            self.later()
            return
        _waiting.remove(self)
        _end(self.panel)


def enter(parent):
    """The preview for a view begun in this widget of Modo's: the one whose view has just gone, else a new one."""
    layout = parent.layout() or QtWidgets.QVBoxLayout(parent)
    layout.setContentsMargins(4, 4, 4, 4)
    if _waiting:
        panel = _waiting.pop().panel
    else:
        from .panel import Panel
        panel = Panel(parent)
    layout.addWidget(panel)
    # (A widget taken out of its window is hidden, and stays so in the next until it is shown.)
    panel.show()
    return panel


def leave(panel):
    """The view this preview stands in goes."""
    if quit_release.released[0]:
        _end(panel)
        return
    # Out of Modo's widget, which is destroyed with all it holds.
    panel.hide()
    panel.setParent(None)
    _waiting.append(_Waiting(panel))


def _end(panel):
    panel.dispose()
    panel.deleteLater()


def _quit():
    """Modo quits: no turn comes any more for one that waits."""
    while _waiting:
        _end(_waiting.pop().panel)


quit_release.forget(_quit)

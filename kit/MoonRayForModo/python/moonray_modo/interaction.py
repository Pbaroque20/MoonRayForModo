# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Read mouse-button state without consuming Modo input or Qt event wrappers."""
import ctypes,sys,time
_key_state=None
if sys.platform=='win32':
    _key_state=ctypes.WinDLL('user32',use_last_error=True).GetAsyncKeyState
    _key_state.argtypes=[ctypes.c_int];_key_state.restype=ctypes.c_short

def dragging():
    if _key_state is not None:
        return any(_key_state(key)&0x8000 for key in (1,2,4))
    from PySide2 import QtCore,QtGui
    return QtGui.QGuiApplication.mouseButtons()!=QtCore.Qt.NoButton


class Paced:
    """What follows the mouse, sent at most once in so many milliseconds, and the last of it always: a mouse that comes to rest between
    two steps left what it moves a step behind it until it was moved again, or let go. later(milliseconds, what): a call so much
    later (QtCore.QTimer.singleShot)."""
    def __init__(self,send,every,later,clock=time.perf_counter):
        self.send,self.every,self.later,self.clock=send,every,later,clock
        self.sent=None;self.held=None;self.due=False

    def __call__(self,*what,now=False):
        self.held=what
        rest=0 if now or self.sent is None else self.every-1000.0*(self.clock()-self.sent)
        if rest<=0:self._go()
        elif not self.due:self.due=True;self.later(max(1,int(rest+.5)),self._late)

    def stop(self):
        """What waits is not sent."""
        self.held=None

    def _late(self):
        self.due=False
        if self.held is not None:self._go()

    def _go(self):
        what,self.held=self.held,None
        self.sent=self.clock()
        self.send(*what)


def in_modo():
    """Whether Modo is the program being worked in: what the mouse does in another is none of its."""
    from PySide2 import QtCore,QtGui
    return QtGui.QGuiApplication.applicationState()==QtCore.Qt.ApplicationActive


def left_and_alt():
    """Whether the left mouse button, and Alt, are held: wherever the pointer is, Modo's viewports included, whose clicks
    no Qt widget of the kit's is told of (an Alt+click there refines a picture held at its first samples, panel)."""
    if _key_state is not None:
        return bool(_key_state(1)&0x8000),bool(_key_state(0x12)&0x8000)
    from PySide2 import QtCore,QtGui
    return (bool(QtGui.QGuiApplication.mouseButtons()&QtCore.Qt.LeftButton),
            bool(QtGui.QGuiApplication.queryKeyboardModifiers()&QtCore.Qt.AltModifier))

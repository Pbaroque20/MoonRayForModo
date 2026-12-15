# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Read mouse-button state without consuming Modo input or Qt event wrappers."""
import ctypes,sys
_key_state=None
if sys.platform=='win32':
    _key_state=ctypes.WinDLL('user32',use_last_error=True).GetAsyncKeyState
    _key_state.argtypes=[ctypes.c_int];_key_state.restype=ctypes.c_short

def dragging():
    if _key_state is not None:
        return any(_key_state(key)&0x8000 for key in (1,2,4))
    from PySide2 import QtCore,QtGui
    return QtGui.QGuiApplication.mouseButtons()!=QtCore.Qt.NoButton


def left_and_alt():
    """Whether the left mouse button, and Alt, are held: wherever the pointer is, Modo's viewports included, whose clicks
    no Qt widget of the kit's is told of (an Alt+click there refines a picture held at its first samples, panel)."""
    if _key_state is not None:
        return bool(_key_state(1)&0x8000),bool(_key_state(0x12)&0x8000)
    from PySide2 import QtCore,QtGui
    return (bool(QtGui.QGuiApplication.mouseButtons()&QtCore.Qt.LeftButton),
            bool(QtGui.QGuiApplication.queryKeyboardModifiers()&QtCore.Qt.AltModifier))

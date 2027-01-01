# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A renderer's programs compiled ahead of their use, in a process beside Modo (moonlightipr_session.warm_up): it goes on at a program's usual priority, so that
it is done on a busy computer too, and gives way while the mouse is down. It takes half of the processor for minutes after an update, and a joint turned in Modo
meanwhile lagged for it (2027-01-01)."""
import ctypes
from ctypes import wintypes

USUAL, AFTER_ALL_OTHERS = 0x20, 0x40
_HELD = []      # the process, and whether it gives way now


def started(process):
    """A process that compiles ahead, begun at the usual priority."""
    _HELD[:] = [process, False]
    return process


def give_way(on):
    """The mouse is down in Modo (on), or let go. Asked at every look at the mouse: it costs something only where that is another than before."""
    if not _HELD or _HELD[1] == bool(on):
        return
    process = _HELD[0]
    if process.poll() is not None:      # (done: nothing is to give way any more)
        _HELD.clear()
        return
    _HELD[1] = bool(on)
    try:
        api = ctypes.WinDLL('kernel32')
        api.SetPriorityClass.argtypes, api.SetPriorityClass.restype = [wintypes.HANDLE, wintypes.DWORD], wintypes.BOOL
        api.SetPriorityClass(int(process._handle), AFTER_ALL_OTHERS if on else USUAL)
    except (AttributeError, OSError, TypeError, ValueError):
        _HELD.clear()

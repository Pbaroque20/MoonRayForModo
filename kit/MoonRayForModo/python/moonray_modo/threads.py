# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Python's stand-ins for threads it did not start.

A QThread runs its run() on a thread Qt starts. The first time Python code there asks which thread it is on, Python
makes a stand-in for it in its table of threads, and never takes it out: Python only takes out threads it started
itself. Every display, packing and scene-writing thread left one behind, eight or so for each MoonRay render.
"""
import functools
import threading


# Threads still running when what owned them was put away (outlive): held here until they end.
_outliving = set()


def outlive(thread, wait_ms=0):
    """A QThread whose owner is going away: waited for up to wait_ms, then, where it still runs, taken from its owner
    and held here until it ends. Qt ends the whole program (qFatal, "QThread: Destroyed while thread is still running")
    when a running thread is deleted with its parent; Modo crashed so in Qt5Core (0xc0000409) on 2026-12-03, with
    XPU2 realtime on and a graph being edited, which this guards against."""
    if thread is None:
        return
    try:
        if not thread.isRunning() or (wait_ms and thread.wait(wait_ms)):
            return
        thread.setParent(None)
        _outliving.add(thread)

        def ended(thread=thread):
            _outliving.discard(thread)
            thread.deleteLater()
        thread.finished.connect(ended)
        if not thread.isRunning():   # it ended between the question and the connection
            ended()
    except RuntimeError:   # its C++ object is already gone
        pass


def forgotten(run):
    """For a QThread's run(): take this thread's stand-in out of Python's table when run() is done."""
    @functools.wraps(run)
    def running(self, *args, **kwargs):
        try:
            return run(self, *args, **kwargs)
        finally:
            held = threading._active.get(threading.get_ident())
            if isinstance(held, threading._DummyThread):
                threading._active.pop(threading.get_ident(), None)
    return running

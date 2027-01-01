# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A drag's pictures in a window of their own over the preview's, drawn by a thread of the plug-in's (native-modo/live_window.cpp).

A finished picture had to be announced to Modo's thread, copied by it and painted by it: up to 35 ms after it was made, as Modo had its own view
to draw at every move of the mouse, and that view waited 5 to 12 ms in turn for each of ours (2026-12-31; the user: "let's also try to decouple the
viewport drag from the preview window, it stutters while the preview is updating in realtime"). Now the renderer writes a drag's picture where the
plug-in's thread finds it (native-port/modo_live_picture.h), and that thread draws it with a graphics device of its own: nothing of it is Modo's
thread's to do. While the mouse is held, that is: let go, the preview goes on from the last of those pictures as before.

That window is a part of the one the preview is in, as a viewport of Modo's is (Live.ready), so that what records or shares Modo's window has the drag's
pictures as well. Until 2027-01-01 it lay above Modo's on the screen, and a recording had the preview black for as long as a drag went on (the user: "the
preview window blacks out, but this only happens when recording the screen"). MOONRAY_MODO_LIVE_WINDOW=above: as it was; 0: no such window at all.

Only where the picture alone is looked at (viewer.picture_alone): a comparison, one channel or a viewing gamma are the preview's own to draw. What the
preview paints over its picture, an outline, the handles, its small windows, is handed to that window as a picture that lies over the others."""
import ctypes
import os
from ctypes import wintypes

from PySide2 import QtCore, QtGui

VARIABLE = 'MOONRAY_MODO_LIVE'
# How long the window stays once the preview has painted the last picture itself, for Windows to have shown that, in milliseconds.
AFTER = 60
_LIVE = {}


def _library():
    """The plug-in's calls, or None: an older plug-in, or none."""
    from .mesh_reader import bridge
    library = bridge()
    if library is None or not hasattr(library, 'MR_live_open'):
        return None
    if not getattr(library, 'live_told', False):
        number = ctypes.POINTER(ctypes.c_uint)
        # (Python's lock is kept through these: each takes no time. MR_live_last copies a picture, and lets go of it.)
        for name, result, takes in (('MR_live_open', ctypes.c_void_p, (ctypes.c_char_p,)),
                                    ('MR_live_place', ctypes.c_int, (ctypes.c_void_p, ctypes.POINTER(ctypes.c_double), ctypes.c_void_p, ctypes.c_uint, ctypes.c_int)),
                                    ('MR_live_shown', ctypes.c_longlong, (ctypes.c_void_p,)), ('MR_live_enough', None, (ctypes.c_void_p,)),
                                    ('MR_live_over', None, (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint)),
                                    ('MR_live_last', ctypes.c_longlong, (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulonglong, number, number)),
                                    ('MR_live_close', None, (ctypes.c_void_p,))):
            call = getattr(library, name)
            call.restype, call.argtypes = result, list(takes)
        if hasattr(library, 'MR_live_within'):
            library.MR_live_within.restype, library.MR_live_within.argtypes = library.MR_live_place.restype, library.MR_live_place.argtypes
        library.live_told = True
    return library


def name():
    """What the renderers are told of the window (VARIABLE): made as the first of them is started; '' where there is none."""
    if os.environ.get('MOONRAY_MODO_LIVE_WINDOW') == '0':
        return ''
    if 'handle' not in _LIVE:
        library = _library()
        _LIVE['name'] = 'Local\\MoonRayLive_%d' % os.getpid()
        _LIVE['handle'] = library.MR_live_open(_LIVE['name'].encode('ascii')) if library is not None else None
        application = QtCore.QCoreApplication.instance()
        if _LIVE['handle'] and application is not None:
            application.aboutToQuit.connect(close)
    return _LIVE['name'] if _LIVE['handle'] else ''


def tell(env):
    """A renderer of the preview's told of it, in the environment (a QProcessEnvironment) it is started with."""
    try:
        called = name()
    except Exception:
        called = ''     # (the preview paints them itself, as before)
    if called:
        env.insert(VARIABLE, called)
    else:
        env.remove(VARIABLE)


def close():
    handle, _LIVE['handle'] = _LIVE.get('handle'), None
    if handle:
        _library().MR_live_close(handle)


def _place_within(view):
    """Where a widget is in the window that holds it, in the screen's own pixels: (x, y, width, height), that window's handle."""
    holder = view.nativeParentWidget() or view.window()
    scale, corner = view.devicePixelRatioF(), view.mapTo(holder, QtCore.QPoint(0, 0))
    return (round(corner.x() * scale), round(corner.y() * scale), round(view.width() * scale), round(view.height() * scale)), int(holder.winId())


def _screen_place(view):
    """Where a widget is on the screen, in the screen's own pixels, and the top window it is in: (x, y, width, height), its handle."""
    place, handle = _place_within(view)
    at = wintypes.POINT(*place[:2])
    user = ctypes.WinDLL('user32')
    user.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user.GetAncestor.argtypes, user.GetAncestor.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
    user.ClientToScreen(handle, ctypes.byref(at))
    top = user.GetAncestor(handle, 2) or handle
    return (at.x, at.y) + place[2:], top


class Live:
    """The window over one preview (view), for one drag after another."""

    def __init__(self, view):
        self.view, self.on, self.turn, self.told, self.covered = view, False, 0, None, False
        # The window of Modo's (its handle) that it is a part of, and the last one it was asked to be a part of.
        self.home = self.asked = None

    def _call(self):
        handle = _LIVE.get('handle')
        return (_library(), handle) if handle else (None, None)

    def _put(self, library, handle, on):
        place, under, within = self.told[:3]
        return bool((library.MR_live_within if within else library.MR_live_place)(handle, (ctypes.c_double * 8)(*place), under, 0x191b20, on))

    def ready(self):
        """Nobody pulls anything: the window is made in the one that holds the preview, unseen, and a drag finds it there. Made in the middle of a drag it
        would have Windows put the input of two threads together while a button is held; where it is not there yet, a drag has it above Modo's window."""
        library, handle = self._call()
        if not handle or self.on or self.told is not None or not self.view.isVisible():
            return
        place, holder = _place_within(self.view)
        if holder == self.asked:
            return
        self.asked, self.home = holder, None
        if hasattr(library, 'MR_live_within') and os.environ.get('MOONRAY_MODO_LIVE_WINDOW') != 'above':
            self.told = place + (0.0, 0.0, 0.0, 0.0), holder, True
            self.home = holder if self._put(library, handle, 0) else None
            self.told = None

    def begin(self, beside=False):
        """A followed drag is under way (called at each look at it): its pictures go to that window from now on, wherever the preview has got to.
        beside: they go to the preview as well, as ever, and that window has them while Modo's thread is busy with something else."""
        library, handle = self._call()
        if not handle:
            return
        view = self.view
        if not view.isVisible() or not view.picture_alone() or view.visibleRegion().boundingRect() != view.rect():
            if self.on:
                self.end()
            return
        place, under = _place_within(view)
        within = under == self.home
        if not within:
            place, under = _screen_place(view)
        frame, scale = view.image_rect(), view.devicePixelRatioF()
        told = place + (frame.x() * scale, frame.y() * scale, frame.width() * scale, frame.height() * scale), under, within, 2 if beside else 1
        if self.on and told == self.told:
            return
        fresh, self.on, self.told = not self.on, True, told
        self.turn += 1
        self.on = self._put(library, handle, told[3])
        if fresh and self.on:
            self.cover()

    def shows(self):
        """Whether a picture of this drag is seen in that window: the preview beneath it need not paint its own."""
        library, handle = self._call()
        return bool(self.on and handle and library.MR_live_shown(handle) > 0)

    def cover(self):
        """What the preview paints over its picture, as it now is, laid over those of the window."""
        library, handle = self._call()
        if not handle or not self.on:
            return
        image = self.view.over_picture()
        if image is None:
            if self.covered:
                library.MR_live_over(handle, None, 0, 0, 0)
            self.covered = False
            return
        library.MR_live_over(handle, ctypes.addressof(ctypes.c_char.from_buffer(image.bits())), image.width(), image.height(), image.bytesPerLine())
        self.covered = True

    def last(self):
        """The last picture shown there: (its number, the picture), or (0, None)."""
        library, handle = self._call()
        width, height = ctypes.c_uint(), ctypes.c_uint()
        if not handle or not library.MR_live_last(handle, None, 0, width, height):
            return 0, None
        image = QtGui.QImage(width.value, height.value, QtGui.QImage.Format_RGBX8888)
        if image.isNull() or image.bytesPerLine() != width.value * 4:
            return 0, None
        number = library.MR_live_last(handle, ctypes.addressof(ctypes.c_char.from_buffer(image.bits())), width.value * height.value * 4, width, height)
        return (number, image) if number and (image.width(), image.height()) == (width.value, height.value) else (0, None)

    def end(self, newer=False):
        """The drag is over: the preview goes on from the last picture. newer: it has a newer one of its own already."""
        library, handle = self._call()
        if not self.on or not handle:
            self.on = False
            return
        shown = library.MR_live_shown(handle) > 0
        self.on = False
        library.MR_live_enough(handle)
        if not shown:
            self._off()
            return
        number, image = (0, None) if newer else self.last()
        if image is not None:
            self.view.set_image(image)
        self.view.repaint()
        # Taken away once Windows has shown what the preview painted. One that was on its way as the mouse was let go is taken over first.
        self.turn += 1
        turn, held = self.turn, self.view.image

        def off():
            if self.turn != turn:
                return
            if image is not None and self.view.image is held:
                later, one = self.last()
                if one is not None and later > number:
                    self.view.set_image(one)
                    self.view.repaint()
            self._off()
        QtCore.QTimer.singleShot(AFTER, off)

    def _off(self):
        library, handle = self._call()
        if handle and self.told:
            self._put(library, handle, 0)
        self.told = None

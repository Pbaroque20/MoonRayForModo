# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Memory for the pictures that come ready to draw (a drag's, a film's), used again once nobody holds them.

Such a picture was copied out of the renderer's memory into bytes made for it, from those into an image, and that turned into another
the window draws: each time as much memory as the picture, handed out by Windows page by page. At Full HD 8.5 ms of Modo's own thread
for each, at 1920 x 1600 twelve, in a drag whose pictures the graphics card draws in 25 (2026-12-31). It is copied once now, to where the
window draws it from: 1.2 ms."""
import ctypes
import weakref

from PySide2 import QtGui

# So many of a size are kept: the one shown, the one that comes, and one held a moment longer elsewhere.
MOST = 4


class Room:
    def __init__(self):
        # [the image whose memory it is, the image last handed out on it (weakly: whether anybody holds it still), room for its depths]
        self.held = []

    def __call__(self, width, height):
        """Room for a picture: where its bytes go, red, green, blue and one that is 255 for each pixel, rows top to bottom, and the image
        that has them.

        An image handed out keeps what it shows whatever comes after it: where somebody holds one still, Qt gives the next picture memory
        of its own as it is asked for room (its images are copied as they are written to, where they are shared)."""
        mine = [entry for entry in self.held if (entry[0].width(), entry[0].height()) == (width, height)]
        entry = next((entry for entry in mine if entry[1]() is None), None)
        if entry is None and len(mine) >= MOST:
            entry = mine[0]
        if entry is None:
            image = QtGui.QImage(width, height, QtGui.QImage.Format_RGBX8888)
            if image.isNull() or image.bytesPerLine() != width * 4:
                raise OSError('no memory for a picture of %d x %d' % (width, height))
            entry = [image, None, None]
        else:
            mine.remove(entry)
        place = ctypes.addressof(ctypes.c_char.from_buffer(entry[0].bits()))
        shown = QtGui.QImage(entry[0])
        shown.place = place         # (for OpenGL: asked of the image itself, Qt would copy it first)
        entry[1] = weakref.ref(shown)
        self.held = mine + [entry]      # (the longest unused first)
        return place, shown

    def depths(self, image, count):
        """Room for how deep a picture just handed out lies (moved_picture.Depths): so many numbers of two bytes, that image's own for as long as it is held."""
        entry = next(entry for entry in self.held if entry[1] is not None and entry[1]() is image)
        if entry[2] is None or len(entry[2]) < count:
            entry[2] = (ctypes.c_uint16 * count)()
        return entry[2]

    def let_go(self):
        """No more such pictures for now: their memory is given back (an image still held keeps its own)."""
        self.held = []

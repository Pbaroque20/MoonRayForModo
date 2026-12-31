# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The memory a drag's pictures are drawn from (picture_room) in Modo's own Python with Qt, without Modo: used again once nobody holds a
picture, and never while somebody does; the preview draws from it as it is, its channels and its gamma right. Prints ok or what is wrong."""
import ctypes
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from PySide2 import QtGui, QtWidgets  # noqa: E402

application = QtWidgets.QApplication.instance() or QtWidgets.QApplication(['check'])
from moonray_modo import compare_view, viewer  # noqa: E402
from moonray_modo.picture_room import MOST, Room  # noqa: E402

WIDTH, HEIGHT = 320, 200


def drawn(room, colour):
    place, image = room(WIDTH, HEIGHT)
    data = bytes(colour + (255,)) * (WIDTH * HEIGHT)
    ctypes.memmove(place, data, len(data))
    return place, image


def seen(image):
    colour = QtGui.QColor(image.pixel(WIDTH - 1, HEIGHT - 1))
    return colour.red(), colour.green(), colour.blue()


room, places = Room(), set()
for k in range(40):     # as the preview holds them: each until the next one comes
    place, shown = drawn(room, (k, 2 * k, 3 * k))
    places.add(place)
    assert seen(shown) == (k, 2 * k, 3 * k)
assert len(places) == 2 and len(room.held) == 2, (len(places), len(room.held))
# Held by somebody, whatever comes after: each stays what it was, and no more than MOST are kept for the next.
held = [drawn(room, (k, 100, 200))[1] for k in range(12)]
assert [seen(image) for image in held] == [(k, 100, 200) for k in range(12)], [seen(image) for image in held]
assert len(room.held) <= MOST, len(room.held)
kept = held[3].copy()
del held
assert seen(kept) == (3, 100, 200)
# Another size begins anew; let go of, an image still held stays.
_, small = room(16, 16)
assert (small.width(), len(room.held)) == (16, 1)
_, last = drawn(room, (9, 8, 7))
room.let_go()
assert not room.held and seen(last) == (9, 8, 7)
# The preview draws from it as it is; its channels and its gamma are those of the picture made over.
preview = viewer.SoftwarePreview()
preview.resize(WIDTH, HEIGHT)
_, picture = drawn(room, (40, 90, 200))
preview.set_image(picture)
assert preview.image.format() == QtGui.QImage.Format_RGBX8888
over = picture.convertToFormat(QtGui.QImage.Format_RGB32)
for channel, value in (('r', 40), ('g', 90), ('b', 200)):
    for image in (picture, over):
        assert seen(compare_view.single(image, channel)[1]) == (value,) * 3, (channel, seen(compare_view.single(image, channel)[1]))
assert seen(compare_view.curved(picture, 2.0)[1]) == seen(compare_view.curved(over, 2.0)[1]) != (40, 90, 200)
preview.paper = ('#ffffff', '#ffffff')
preview.set_image(picture)
assert preview.image.format() == QtGui.QImage.Format_ARGB32
print('ok: pictures drawn from where they were copied, %d places for forty of them' % len(places))

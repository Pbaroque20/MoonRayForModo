# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A drag's picture moved on with the camera (moved_picture) in Modo's own Python with Qt, by this computer's OpenGL, without Modo. A small
scene is drawn here, a patterned floor and three balls before a sky, from one camera with its depths; moved to others, it is held against
the scene drawn from those. From where it was made it is the picture itself. Prints how far off each is and ok, or what is wrong.

Needs a window system (QT_QPA_PLATFORM=windows) and a graphics card with OpenGL 3; a folder named keeps the pictures."""
import array
import ctypes
import math
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from PySide2 import QtGui, QtWidgets  # noqa: E402

application = QtWidgets.QApplication.instance() or QtWidgets.QApplication(['check'])
from moonray_modo import moved_picture  # noqa: E402

WIDTH, HEIGHT = 240, 136
BALLS = (((0.0, 0.5, 0.0), 0.5, (200, 60, 40)), ((-1.3, 0.35, -1.6), 0.35, (50, 90, 200)), ((1.1, 0.25, 1.0), 0.25, (240, 200, 60)))
keep = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else None


def camera(x, y, z, turn=0.0, tip=-0.12, focal=35.0):
    c, s, a, b = math.cos(turn), math.sin(turn), math.cos(tip), math.sin(tip)
    return {'projection': 'persp', 'focal_mm': focal, 'film_mm': 36.0, 'pixel_aspect': 1.0, 'film_offset': [1.0, -0.5],
            'matrix': [c, 0, -s, 0, s * b, a, c * b, 0, s * a, -b, c * a, 0, x, y, z, 1]}


def drawn(held):
    """The scene from a camera: (its bytes, one over each pixel's depth), rows top to bottom."""
    place, axes, lay, _ = moved_picture.seen(held, WIDTH, HEIGHT)
    made, inverse = bytearray(), array.array('f')
    for row in range(HEIGHT):
        for column in range(WIDTH):
            slope = (lay[0] * (column + 0.5) / WIDTH + lay[2], lay[1] * (row + 0.5) / HEIGHT + lay[3], -1.0)
            d = [sum(slope[a] * axes[a][k] for a in range(3)) for k in range(3)]
            nearest, colour = 1e30, (120 + int(60 * max(-1.0, min(1.0, d[1]))), 160, 220)
            if d[1] < 0:
                t = -place[1] / d[1]
                x, z = place[0] + t * d[0], place[2] + t * d[2]
                if t < 40:
                    nearest, tile = t, (math.floor(x * 2) + math.floor(z * 2)) & 1
                    colour = (90 + 60 * tile, 100 + 50 * tile, 80 + int(20 * math.sin(x)) + 30 * tile)
            for middle, radius, paint in BALLS:
                o = [place[k] - middle[k] for k in range(3)]
                a, b, c = sum(v * v for v in d), sum(p * q for p, q in zip(o, d)), sum(v * v for v in o) - radius * radius
                inside = b * b - a * c
                if inside > 0:
                    t = (-b - math.sqrt(inside)) / a
                    if 0 < t < nearest:
                        up = (o[1] + t * d[1]) / radius
                        nearest, colour = t, tuple(int(v * (0.6 + 0.4 * up)) for v in paint)
            made += bytes(max(0, min(255, v)) for v in colour) + b'\xff'
            inverse.append(1.0 / nearest if nearest < 1e29 else 0.0)
    return made, inverse


def handed(inverse):
    """Those depths as a renderer hands them over (native-port/picture_depths.h)."""
    known = sorted(value for value in inverse if value > 0)
    nearest = known[len(known) - 1 - len(known) // 200]
    numbers = (ctypes.c_uint16 * len(inverse))(*(int(min(65535, value / nearest * 65535 + 0.5)) for value in inverse))
    return moved_picture.Depths(WIDTH, HEIGHT, nearest, numbers)


context = QtGui.QOpenGLContext()
surface = QtGui.QOffscreenSurface()
if not context.create():
    sys.exit('no OpenGL here')
surface.setFormat(context.format())
surface.create()
context.makeCurrent(surface)
target = QtGui.QOpenGLFramebufferObject(WIDTH, HEIGHT)
target.bind()
drawing = moved_picture.Drawing()


def moved(key, picture, depths, then, now):
    held = (ctypes.c_ubyte * len(picture)).from_buffer_copy(picture)
    drawing.give(key, ctypes.addressof(held), WIDTH, HEIGHT, depths)
    drawing.draw((0, 0, WIDTH, HEIGHT), moved_picture.seen(then, WIDTH, HEIGHT), moved_picture.seen(now, WIDTH, HEIGHT), depths.nearest)
    return target.toImage().convertToFormat(QtGui.QImage.Format_RGBA8888)


def whole(picture):
    """Its bytes as an image of its own (Qt keeps no hold of the bytes it is given)."""
    held = bytes(picture)
    return QtGui.QImage(held, WIDTH, HEIGHT, WIDTH * 4, QtGui.QImage.Format_RGBA8888).copy()


def off(image, other):
    """How far a picture is off another: the mean of all, and the share of pixels that are clearly another."""
    one = bytes(image.constBits())
    apart = [max(abs(a - b) for a, b in zip(one[k:k + 3], other[k:k + 3])) for k in range(0, len(other), 4)]
    return sum(apart) / len(apart), sum(value > 40 for value in apart) / len(apart)


start = camera(0.6, 0.9, 4.0)
picture, inverse = drawn(start)
depths, wrong = handed(inverse), []
mean, _ = off(moved(1, picture, depths, start, start), picture)
print('from where it was made: off by %.3f of 255' % mean)
if mean > 0.01:
    wrong.append('not the picture itself')
for name, now in (('a step aside', camera(0.64, 0.9, 4.0)), ('a turn', camera(0.6, 0.9, 4.0, 0.03)), ('a step on', camera(0.58, 0.88, 3.85)),
                  ('aside and turned, far', camera(0.9, 0.95, 3.9, 0.06)), ('a longer lens', camera(0.6, 0.9, 4.0, focal=37.0))):
    true, _ = drawn(now)
    image = moved(1, picture, depths, start, now)
    mean, share = off(image, true)
    still = off(whole(picture), true)
    print('%-22s off by %.1f of 255, %.1f %% of its pixels clearly; not moved, %.1f and %.1f %%' % (name, mean, 100 * share, still[0], 100 * still[1]))
    # (What is left is the strip that comes into view at an edge, what was hidden, and the pattern's hard edges, drawn here without any smoothing.)
    if not (mean < 0.55 * still[0] and share < 0.5 * still[1]):
        wrong.append(name)
    if keep:
        keep.mkdir(parents=True, exist_ok=True)
        image.save(str(keep / (name.replace(' ', '-').replace(',', '') + '.png')))
        whole(true).save(str(keep / (name.replace(' ', '-').replace(',', '') + '-true.png')))
# And in the preview itself, as its window paints it: a drag's picture as it comes, seen from elsewhere, and once the next one is there; and a
# picture at rest, whose depths are told beside it. (Painted wrongly it is seen here: once an error in it left the window black.)
from moonray_modo import viewer  # noqa: E402
preview = viewer.Preview()
preview.resize(2 * WIDTH, 2 * HEIGHT)
preview.show()


def painted():
    for _ in range(12):
        application.processEvents()
        time.sleep(0.01)
    image = preview.grabFramebuffer().scaled(WIDTH, HEIGHT).convertToFormat(QtGui.QImage.Format_RGBA8888)
    return image


def drags(picture, held):
    image = whole(picture).convertToFormat(QtGui.QImage.Format_RGBX8888)
    image.depths, image.camera, image.place = depths, held, None
    return image


preview.get_ready()
painted()
if not isinstance(preview.drawing, moved_picture.Drawing):
    wrong.append('the preview has nothing to draw it with: %r' % (preview.drawing,))
aside = camera(0.7, 0.92, 3.95, 0.04)
there, _ = drawn(aside)
rest = whole(picture).convertToFormat(QtGui.QImage.Format_RGB32)


def plainly(pixels):
    """The window's own painting of a picture that is not moved: what the others are held against."""
    preview.set_image(whole(pixels).convertToFormat(QtGui.QImage.Format_RGB32))
    return bytes(painted().constBits())


here, elsewhere = plainly(picture), plainly(there)
still = off(QtGui.QImage(here, WIDTH, HEIGHT, WIDTH * 4, QtGui.QImage.Format_RGBA8888), elsewhere)[0]
if not still > 5.0:
    wrong.append('the window paints two pictures alike')
for name, shown, tells in (("a drag's picture", drags(picture, start), False), ('a picture at rest', rest, True)):
    preview.set_image(shown)
    before = off(painted(), here)[0]
    if tells:
        preview.lies((depths, start))
    moves = preview.seen_from(aside)
    after = off(painted(), elsewhere)[0]
    print('in the window, %-18s off by %.2f of 255 as it comes; seen from elsewhere %.1f, where not moved it is %.1f' % (name + ':', before, after, still))
    if before > 1.0 or not moves or not after < 0.5 * still:
        wrong.append(name + ' in the window')
preview.set_image(rest)
if preview.moving is not None or preview.standing is not None or off(painted(), here)[0] > 1.0:
    wrong.append('the picture after a drag')
preview.close()
# Cameras whose pictures are not moved so.
for other in (None, dict(start, projection='ortho'), dict(start, stereo={'eye': 'left'}), dict(start, matrix=[0] * 16), dict(start, focal_mm=0)):
    if moved_picture.seen(other, WIDTH, HEIGHT) is not None:
        wrong.append('moved for %r' % (other,))
if wrong:
    sys.exit('wrong: ' + '; '.join(wrong))
print('ok')

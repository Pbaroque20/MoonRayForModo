# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The orange outline a mesh selected in the preview's picture shows for a moment (the user, 2026-12-18: "when a mesh is
selected in preview window while cam nav is active, an orange 2 pixel outline fades in and out that borders the mesh").

The mesh's faces, where the picked placement puts them, are carried into the picture by the camera the picture was
rendered through, the inverse of focus.ray (project), and filled into a mask as large as the picture is shown; the mask
grown by WIDTH pixels, less itself, is the outline (outline_image). It borders the mesh's whole shape, behind other
surfaces too: telling which of its pixels are seen would take a ray each. OutlineOverlay shows it over the picture,
fading in, holding and fading out."""
import math

# Modo's selection orange.
ORANGE = (244, 156, 28)
# The outline's width in screen pixels.
WIDTH = 2
# How long it fades in, holds and fades out, in seconds.
FADE_IN, HOLD, FADE_OUT = 0.15, 0.55, 0.7
# A mesh of more faces than this is not outlined: carried into the picture face by face in Python, it would hold the
# click up for seconds.
MOST_FACES = 400000

IDENTITY = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]


def projector(camera, width, height):
    """A function of a world point giving where it falls in the picture, (u, v) from the top left (0..1), as focus.ray
    makes the ray through (u, v); None for a point behind a perspective camera."""
    m = [float(value) for value in camera.get('matrix', IDENTITY)]
    orthographic = camera.get('projection', 'persp') == 'ortho'
    across = float(camera.get('ortho_width') or 1.0) if orthographic else float(camera['film_mm'])
    offset = camera.get('film_offset') or [0.0, 0.0]
    aspect = float(camera.get('pixel_aspect') or 1.0)
    half = across / 2.0
    tall = half * height / max(1, width)
    focal = float(camera.get('focal_mm') or 50.0)
    axes = [m[0:3], m[4:7], m[8:11]]
    lengths = [math.sqrt(sum(v * v for v in a)) or 1.0 for a in axes]
    place = m[12:15]
    ox, oy = float(offset[0]), float(offset[1])

    def project(p):
        d = [p[0] - place[0], p[1] - place[1], p[2] - place[2]]
        lx, ly, lz = (sum(d[k] * axes[a][k] for k in range(3)) / (lengths[a] * lengths[a]) for a in range(3))
        if orthographic:
            x, y = lx, ly
        else:
            if lz > -1e-6:
                return None
            x, y = lx / -lz * focal, ly / -lz * focal
        u = ((x - ox) / half + 1.0) / 2.0
        v = (1.0 - (y * aspect - oy) / tall) / 2.0
        return u, v
    return project


def placed(point, matrix):
    """A point of a mesh where a placement (row vectors: p . R + T) puts it."""
    x, y, z = point[0], point[1], point[2]
    return [x * matrix[0] + y * matrix[4] + z * matrix[8] + matrix[12],
            x * matrix[1] + y * matrix[5] + z * matrix[9] + matrix[13],
            x * matrix[2] + y * matrix[6] + z * matrix[10] + matrix[14]]


def screen_faces(scene, mesh, number=0, size=(640, 360)):
    """The mesh's faces in the picture shown at size (width, height in screen pixels): a list of point lists, each a
    face's corners (x, y) there; faces with a corner behind the camera are left out. None for a mesh of more than
    MOST_FACES faces, or none to draw."""
    vertices, faces = mesh.get('vertices') or [], mesh.get('faces') or []
    if not vertices or not faces or len(faces) > MOST_FACES:
        return None
    placements = mesh['instances'] if 'instances' in mesh else [mesh.get('matrix', IDENTITY)]
    matrix = [float(v) for v in placements[min(max(0, number), len(placements) - 1)]]
    project = projector(scene['camera'], scene['width'], scene['height'])
    w, h = size
    on_screen = []
    for p in vertices:
        found = project(placed(p, matrix))
        on_screen.append(None if found is None else (found[0] * w, found[1] * h))
    out = []
    for face in faces:
        corners = [on_screen[i] for i in face]
        if any(c is None for c in corners):
            continue
        out.append(corners)
    return out or None


def outline_image(polygons, size, width=WIDTH, colour=ORANGE):
    """The outline of the filled polygons (screen pixels, size (w, h)): a QImage, transparent but for a band width pixels
    wide around them, in colour."""
    from PySide2 import QtCore, QtGui
    w, h = int(size[0]), int(size[1])
    mask = QtGui.QImage(w, h, QtGui.QImage.Format_ARGB32_Premultiplied)
    mask.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(mask)
    painter.setPen(QtCore.Qt.NoPen)
    painter.setBrush(QtGui.QColor(255, 255, 255))
    for corners in polygons:
        painter.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in corners]))
    painter.end()
    grown = QtGui.QImage(w, h, QtGui.QImage.Format_ARGB32_Premultiplied)
    grown.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(grown)
    # The mask laid at every offset within the width (a disc): the shape grown by it.
    for dx in range(-width, width + 1):
        for dy in range(-width, width + 1):
            if dx * dx + dy * dy <= width * width + 1:
                painter.drawImage(dx, dy, mask)
    # Less the shape itself: the band around it.
    painter.setCompositionMode(QtGui.QPainter.CompositionMode_DestinationOut)
    painter.drawImage(0, 0, mask)
    # In the outline's colour.
    painter.setCompositionMode(QtGui.QPainter.CompositionMode_SourceIn)
    painter.fillRect(0, 0, w, h, QtGui.QColor(*colour))
    painter.end()
    return grown


def opacity_at(seconds):
    """How opaque the outline is this long after it was shown: fading in, holding, fading out; 0 after."""
    if seconds < 0:
        return 0.0
    if seconds < FADE_IN:
        return seconds / FADE_IN
    if seconds < FADE_IN + HOLD:
        return 1.0
    if seconds < FADE_IN + HOLD + FADE_OUT:
        return 1.0 - (seconds - FADE_IN - HOLD) / FADE_OUT
    return 0.0


def overlay_class():
    """OutlineOverlay, made where Qt is at hand (the module is read by tests without it)."""
    import time
    from PySide2 import QtCore, QtGui, QtWidgets

    class OutlineOverlay(QtWidgets.QWidget):
        """Over the preview's picture: an outline shown at the picture's place as it was then (rect), fading in and out
        (opacity_at); the mouse goes through it to the picture."""
        def __init__(self, parent):
            super().__init__(parent)
            self.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
            self.setAttribute(QtCore.Qt.WA_NoSystemBackground, True)
            self.image, self.rect_at, self.began = None, None, 0.0
            self.timer = QtCore.QTimer(self)
            self.timer.setInterval(16)
            self.timer.timeout.connect(self._tick)
            self.hide()

        def show_outline(self, image, rect):
            """image: the outline at the picture's size then; rect: the picture's place in the preview then."""
            self.image, self.rect_at, self.began = image, QtCore.QRectF(rect), time.monotonic()
            self.setGeometry(self.parentWidget().rect())
            self.show()
            self.raise_()
            self.timer.start()
            self.update()

        def _tick(self):
            if opacity_at(time.monotonic() - self.began) <= 0.0 and time.monotonic() - self.began > FADE_IN:
                self.timer.stop()
                self.image = None
                self.hide()
                return
            self.update()

        def paintEvent(self, event):
            if self.image is None:
                return
            painter = QtGui.QPainter(self)
            painter.setOpacity(opacity_at(time.monotonic() - self.began))
            painter.drawImage(self.rect_at, self.image)
            painter.end()
    return OutlineOverlay

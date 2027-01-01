# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The orange outline a mesh selected in the preview's picture shows for a moment (the user, 2026-12-18: "when a mesh is
selected in preview window while cam nav is active, an orange 2 pixel outline fades in and out that borders the mesh").

The mesh's faces, where the picked placement puts them, are carried into the picture by the camera the picture was
rendered through, the inverse of focus.ray (project), and filled into a mask as large as the picture is shown; the mask
grown by WIDTH pixels, less itself, is the outline: by the geometry adapter (picture; native-modo/pick.cpp), whatever the
mesh's size, without it by Qt (outline_image). It borders the mesh's whole shape, behind other surfaces too: telling which
of its pixels are seen would take a ray each. Outline shows it over the picture, fading in, holding and fading out."""
import ctypes
import math

# Modo's selection orange.
ORANGE = (244, 156, 28)
# The outline's width in screen pixels.
WIDTH = 2
# How long it fades in, holds and fades out, in seconds.
FADE_IN, HOLD, FADE_OUT = 0.15, 0.55, 0.7
# How much of that one step may take at most, however long Modo was busy meanwhile.
STEP = 0.05
# Without the geometry adapter a mesh of more faces than this is not outlined: carried into the picture face by face in
# Python, it would hold the click up for seconds.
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
    # (Written out: a list and four small loops for each point, 300 of which the transform handles are, took Modo's thread 2 ms ten times a second.)
    (ax, ay, az), (bx, by, bz), (cx, cy, cz) = axes
    al, bl, cl = (length * length for length in (math.sqrt(sum(v * v for v in a)) or 1.0 for a in axes))
    px, py, pz = m[12:15]
    ox, oy = float(offset[0]), float(offset[1])

    def project(p):
        dx, dy, dz = p[0] - px, p[1] - py, p[2] - pz
        lx, ly, lz = (dx * ax + dy * ay + dz * az) / al, (dx * bx + dy * by + dz * bz) / bl, (dx * cx + dy * cy + dz * cz) / cl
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


def _plain(sequence):
    """Points or faces as the plain list they stand for (rows.Rows, read item by item through Python, makes it once)."""
    rows = getattr(sequence, 'rows', None)
    return rows() if callable(rows) else sequence


def screen_faces(scene, mesh, number=0, size=(640, 360)):
    """The mesh's faces in the picture shown at size (width, height in screen pixels): a list of point lists, each a
    face's corners (x, y) there; faces with a corner behind the camera are left out. None for a mesh of more than
    MOST_FACES faces, or none to draw."""
    found = screen_mesh(scene, mesh, number, size)
    if found is None:
        return None
    points, faces = found
    return [[points[i] for i in face] for face in faces] or None


def screen_mesh(scene, mesh, number=0, size=(640, 360)):
    """The mesh in the picture shown at size: its points there ((x, y) in screen pixels, None behind the camera) and the
    faces with every corner in front (lists of point indices: the mesh's own list where none is behind). None for a
    mesh of more than MOST_FACES faces, or none to draw. As projector carries each point, with the placement and the
    camera's axes made one matrix (_view) and the loop written out: a call or two a point and a list made for each took 0.8 s
    for 76,000 faces on the user's scene (2026-12-18), 0.2 s since."""
    from . import face_tags
    vertices, faces = mesh.get('vertices'), mesh.get('faces')
    if not vertices or not faces or len(faces) > MOST_FACES:
        return None
    (xa, ya, za, ta), (xb, yb, zb, tb), (xc, yc, zc, tc), (kx, bx, ky, by, ox, oy, aspect, focal) = _view(scene, mesh, number, size)
    on_screen = []
    put = on_screen.append
    for p in _plain(vertices):
        x, y, z = p[0], p[1], p[2]
        lx = x * xa + y * ya + z * za + ta
        ly = x * xb + y * yb + z * zb + tb
        if not focal:
            put((kx * (lx - ox) + bx, ky * (ly * aspect - oy) + by))
            continue
        lz = x * xc + y * yc + z * zc + tc
        if lz > -1e-6:
            put(None)
            continue
        s = focal / -lz
        put((kx * (lx * s - ox) + bx, ky * (ly * s * aspect - oy) + by))
    faces = _plain(faces)
    left_out = face_tags.gone(mesh)
    if left_out is not None:
        faces = [face for face, out in zip(faces, left_out) if not out]
    behind = {i for i, point in enumerate(on_screen) if point is None}
    if behind:
        faces = [face for face in faces if behind.isdisjoint(face)]
    return (on_screen, faces) if faces else None


def _view(scene, mesh, number, size):
    """How a point of the mesh, where that placement puts it, comes into the picture shown at size: three rows (x, y, z and
    what is added) that carry it to the camera's own axes, and (kx, bx, ky, by, the film's offsets, the pixels' aspect, the
    focal length, 0 for an orthographic camera) that lay those on the picture."""
    placements = mesh['instances'] if 'instances' in mesh else [mesh.get('matrix', IDENTITY)]
    r = [float(v) for v in placements[min(max(0, number), len(placements) - 1)]]
    camera, width, height = scene['camera'], scene['width'], scene['height']
    m = [float(value) for value in camera.get('matrix', IDENTITY)]
    orthographic = camera.get('projection', 'persp') == 'ortho'
    across = float(camera.get('ortho_width') or 1.0) if orthographic else float(camera['film_mm'])
    offset = camera.get('film_offset') or [0.0, 0.0]
    aspect = float(camera.get('pixel_aspect') or 1.0)
    half = across / 2.0
    tall = half * height / max(1, width)
    focal = float(camera.get('focal_mm') or 50.0)
    place = m[12:15]
    ox, oy = float(offset[0]), float(offset[1])
    # A point p of the mesh is placed at p . R + T; the camera's coordinate a of that is its offset from the camera
    # along the camera's axis a over the axis's length squared: both made one row of four for each axis.
    rows = []
    for a in range(3):
        axis = m[4 * a:4 * a + 3]
        scale = 1.0 / (sum(v * v for v in axis) or 1.0)
        rows.append([(r[4 * i] * axis[0] + r[4 * i + 1] * axis[1] + r[4 * i + 2] * axis[2]) * scale for i in range(3)]
                    + [((r[12] - place[0]) * axis[0] + (r[13] - place[1]) * axis[1] + (r[14] - place[2]) * axis[2]) * scale])
    w, h = size
    return (*rows, (w / (2.0 * half), w / 2.0, -h / (2.0 * tall), h / 2.0, ox, oy, aspect, 0.0 if orthographic else focal))


def pixels(scene, mesh, number=0, size=(640, 360), width=WIDTH, colour=ORANGE):
    """The outline by the geometry adapter (MR_outline): the picture's pixels, 32 bits each (premultiplied ARGB), clear but
    for the band around the mesh; () where the mesh is not in the picture, None where the adapter cannot make it."""
    from . import face_tags, focus, rows
    native = rows._native()
    draw = getattr(native, 'MR_outline', None) if native is not None else None
    vertices, faces = mesh.get('vertices'), mesh.get('faces')
    if draw is None or not vertices or not faces:
        return None
    if draw.argtypes is None:
        draw.argtypes = ([ctypes.c_void_p, ctypes.c_longlong] * 3 + [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                                                   ctypes.c_uint32, ctypes.c_void_p, ctypes.c_int])
        draw.restype = ctypes.c_longlong
    try:
        points, corners, counts = focus.runs_of(vertices, faces)
    except (TypeError, ValueError, OverflowError):
        return None
    view = [value for row in _view(scene, mesh, number, size) for value in row]
    w, h = int(size[0]), int(size[1])
    held, out = (ctypes.c_double * len(view))(*view), (ctypes.c_uint32 * (w * h))()
    filled = draw(rows._address(points), len(points) // 3, rows._address(corners), len(corners), rows._address(counts), len(counts),
                  face_tags.gone(mesh), ctypes.addressof(held), w, h, int(width), 0xff000000 | colour[0] << 16 | colour[1] << 8 | colour[2], ctypes.addressof(out), 0)
    return None if filled < 0 else out if filled else ()


def picture(scene, mesh, number=0, size=(640, 360)):
    """The outline around a mesh's placement in the picture shown at size (width, height in screen pixels), to lay over it: a
    QImage, or None where there is nothing to draw. By the adapter a hull of 2.5 million faces takes a tenth of a second
    beside a render; too heavy for Python, it had no outline, and nothing said so (the user, 2026-12-29)."""
    made = pixels(scene, mesh, number, size)
    if made is not None:
        return image_of(made, int(size[0]), int(size[1])) if len(made) else None
    found = screen_mesh(scene, mesh, number, size)
    return outline_image(found[1], size, points=found[0]) if found else None


def image_of(pixels, w, h):
    """A picture of its own of these pixels, 32 bits each (premultiplied ARGB). A QImage only points at what it is made of and keeps
    no hold of it: the bytes need a name until the copy is made. Without one a large picture was copied from memory already given
    back, which ends Modo."""
    from PySide2 import QtGui
    held = bytes(pixels)
    made = QtGui.QImage(held, w, h, 4 * w, QtGui.QImage.Format_ARGB32_Premultiplied).copy()
    del held
    return made


def outline_image(polygons, size, width=WIDTH, colour=ORANGE, points=None):
    """The outline of the filled polygons (screen pixels, size (w, h)): a QImage, transparent but for a band width pixels
    wide around them, in colour. points: the polygons are lists of indices into these (screen_mesh), each point made
    once for Qt however many faces share it: 0.69 s to fill 76,000 faces on the user's scene, 0.28 s so, the same pixels."""
    from PySide2 import QtCore, QtGui
    w, h = int(size[0]), int(size[1])
    mask = QtGui.QImage(w, h, QtGui.QImage.Format_ARGB32_Premultiplied)
    mask.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(mask)
    painter.setPen(QtCore.Qt.NoPen)
    painter.setBrush(QtGui.QColor(255, 255, 255))
    if points is None:
        for corners in polygons:
            painter.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in corners]))
    else:
        point = QtCore.QPointF
        shared = [None if p is None else point(p[0], p[1]) for p in points]
        # A triangle is always convex, for Qt's quicker fill; any other face may not be.
        convex, any_shape = painter.drawConvexPolygon, painter.drawPolygon
        for face in polygons:
            corners = [shared[i] for i in face]
            if len(corners) == 3:
                convex(corners)
            else:
                any_shape(corners)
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


def tinted(image, corners, colour=ORANGE, alpha=34):
    """An outline's picture with the inside of the polygon faintly in its colour, for what is not seen there itself (a light the camera does
    not see)."""
    from PySide2 import QtCore, QtGui
    painter = QtGui.QPainter(image)
    painter.setCompositionMode(QtGui.QPainter.CompositionMode_DestinationOver)
    painter.setPen(QtCore.Qt.NoPen)
    painter.setBrush(QtGui.QColor(*colour[:3], alpha))
    painter.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in corners]))
    painter.end()
    return image


def later(shown, seconds):
    """How long an outline has been shown that was shown for that long, so many seconds on: no more of them than one STEP."""
    return shown + min(STEP, max(0.0, seconds))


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


def outline_class():
    """Outline, made where Qt is at hand (the module is read by tests without it)."""
    import time
    from PySide2 import QtCore

    class Outline(QtCore.QObject):
        """An outline over the preview's picture, painted by the preview itself after all else (viewer.paintGL), at the picture's place as it
        was then (rect), fading in and out (opacity_at). Its time goes on only as it is drawn: Modo, busy showing a selection for a second
        or more in a heavy scene, would else come back to an outline already gone.

        It was a widget of its own over the picture: at each of its fifty steps a second Modo's whole window was painted anew beneath it,
        and the preview flickered (the user, 2026-12-30: "selecting lights make the preview window flicker")."""
        def __init__(self, preview):
            super().__init__(preview)
            self.preview, self.image, self.rect_at, self.shown, self.last = preview, None, None, 0.0, 0.0
            self.timer = QtCore.QTimer(self)
            self.timer.setInterval(16)
            self.timer.timeout.connect(self._tick)

        def isVisible(self):
            return self.image is not None

        def show_outline(self, image, rect):
            """image: the outline at the picture's size then; rect: the picture's place in the preview then. Half faded in,
            and drawn at once: a click is answered before Modo is busy with the selection."""
            self.image, self.rect_at, self.shown, self.last = image, QtCore.QRectF(rect), FADE_IN / 2.0, time.monotonic()
            self.preview.outline = self
            self.timer.start()
            self.preview.repaint()

        def _tick(self):
            now = time.monotonic()
            self.shown, self.last = later(self.shown, now - self.last), now
            if self.shown >= FADE_IN + HOLD + FADE_OUT:
                self.timer.stop()
                self.image = None
            self.preview.update()

        def paint(self, painter):
            if self.image is None:
                return
            painter.save()
            painter.setOpacity(opacity_at(self.shown))
            painter.drawImage(self.rect_at, self.image)
            painter.restore()
    return Outline

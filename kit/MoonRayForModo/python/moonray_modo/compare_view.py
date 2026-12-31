# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Two pictures in the preview window: either of them alone, both with a line between them that is dragged and turned, or how
they differ.

A is the one kept to compare with, B the one looked at: the window's own picture as it comes on, or a take put in its place
(takes_view chooses both). Both are drawn where the window's picture is, at its zoom, with its viewing gamma and channel, so
that a point of the scene stays where it is from one to the other."""
import math
from PySide2 import QtCore, QtGui, QtWidgets

# 'one': a picture put in the place of the window's own (as b) to be looked at by itself, whatever is compared; 'diagnostic': one of the
# Diagnostics likewise (diagnostic_images.Image).
MODES = ('a', 'b', 'split', 'difference', 'one', 'diagnostic')
# How many times over a difference may be shown.
GAINS = (1, 2, 4, 8, 16)
# How near the line a press takes hold of it, in pixels, and how near one of its ends, which turns it; where an end's knob stands
# from the picture's edge, and how far from the line's middle an end has to be to be one.
NEAR, END = 7, 14
KNOB, APART = 10, 34
# Turned to within so many degrees of upright, level or halfway between, the line settles there; with Shift held it goes in steps.
SETTLES, STEP = 2.5, 15
ACCENT, ON_ACCENT = '#f5a623', '#15171a'
PLATE = (20, 22, 26, 205)


def bytes_of(image):
    """A picture's own bytes, rows top to bottom."""
    return bytes(image.constBits())[:image.bytesPerLine() * image.height()]


def curved(image, gamma):
    """A picture (four bytes a pixel) with a viewing gamma on it: (its bytes, which have to be kept as long as it, the picture)."""
    # Every byte of the picture through one table: its colours, and a spare byte that stays as it is.
    table = bytes(min(255, int(round(255.0 * (value / 255.0) ** (1.0 / gamma)))) for value in range(256))
    data = bytes_of(image).translate(table)
    return data, QtGui.QImage(data, image.width(), image.height(), image.bytesPerLine(), image.format())


def single(image, channel):
    """One of a picture's red, green and blue as greys, likewise."""
    # A pixel is held as blue, green, red and a spare byte, or as red, green and blue where it came ready to draw (picture_room): every
    # fourth byte from the channel's place.
    data = bytes_of(image)[('rgb' if image.format() == QtGui.QImage.Format_RGBX8888 else 'bgr').index(channel)::4]
    return data, QtGui.QImage(data, image.width(), image.height(), image.width(), QtGui.QImage.Format_Grayscale8)


_turning = []


def turning():
    """The pointer over an end of the line, which Qt has none for: an arc with an arrow at either end."""
    if not _turning:
        drawn = QtGui.QPixmap(48, 48)
        drawn.fill(QtCore.Qt.transparent)
        painter = QtGui.QPainter(drawn)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        arc, reach, heads = QtCore.QRectF(8, 12, 32, 32), 16, QtGui.QPainterPath()
        for degrees, way in ((25, 1), (155, -1)):
            turn = math.radians(degrees)
            at = QtCore.QPointF(arc.center().x() + reach * math.cos(turn), arc.center().y() - reach * math.sin(turn))
            ahead = QtCore.QPointF(way * math.sin(turn), way * math.cos(turn))
            beside = QtCore.QPointF(-ahead.y(), ahead.x())
            heads.addPolygon(QtGui.QPolygonF([at + ahead * 11, at + beside * 7 - ahead * 2, at - beside * 7 - ahead * 2, at + ahead * 11]))
        for colour, width in (('#101010', 9), ('#ffffff', 4)):
            pen = QtGui.QPen(QtGui.QColor(colour), width)
            painter.setPen(pen)
            painter.setBrush(QtCore.Qt.NoBrush)
            painter.drawArc(arc, 25 * 16, 130 * 16)
            painter.setPen(QtGui.QPen(QtGui.QColor(colour), 5) if colour == '#101010' else QtCore.Qt.NoPen)
            painter.setBrush(QtGui.QColor(colour))
            painter.drawPath(heads)
        painter.end()
        drawn.setDevicePixelRatio(2.0)
        _turning.append(QtGui.QCursor(drawn, 12, 9))
    return _turning[0]


class Compare:
    def __init__(self, view):
        self.view = view
        self.mode = None            # one of MODES; None: the window's picture alone, as ever
        self.a = self.b = None      # b None: the window's own picture
        self.diagnostic = None
        self.names = ('', '')
        # The line: the point it goes through and turns about, as shares of the part of the picture in view, and how far it is
        # turned, in degrees clockwise from upright. A is on its left while it stands upright, above it once it is turned level.
        self.place, self.angle = (0.5, 0.5), 0.0
        self.gain = 4
        self.dragging = ''          # what of the line is held: 'line', 'upper' or 'lower' (an end)
        self._held = None           # where it was taken hold of, and what stood where then
        self.under = 'b'            # which of the two the pointer was last over
        self._hinting = False
        self._looks = {}            # a picture with the gamma and channel on it, by which picture
        self._difference = None

    # ---- what is shown

    def set(self, mode, a=None, b=None, names=('', ''), diagnostic=None):
        """a, b: pictures (QImage), or None: nothing to show as A, the window's own as B. names: what each is called on the
        picture, '' for no word of it. diagnostic: the picture of that mode."""
        self.mode = mode if mode in MODES else None
        before, self.diagnostic = self.diagnostic, diagnostic if self.mode == 'diagnostic' else None
        self.a, self.b, self.names = (a, b, tuple(names)) if self.mode else (None, None, ('', ''))
        kept = {image.cacheKey() for image in (self.a, self.b) if image is not None}
        self._looks = {key: held for key, held in self._looks.items() if key in kept}
        if self.mode != 'difference':
            self._difference = None
        if self.mode != 'split':
            self.dragging = ''
            self._hint('')
        self.under = 'a' if self.mode == 'a' else 'b'
        if before is not None or self.diagnostic is not None:
            self.view.rest()
        self.view.update()

    def set_gain(self, gain):
        self.gain = gain if gain in GAINS else 4
        self.view.update()

    def picture(self, side):
        """The picture on a side, or None where there is none (yet)."""
        image = self.a if side == 'a' else self.b if self.b is not None else self.view.image
        return None if image is None or image.isNull() else image

    def frame(self):
        """The picture the view is fitted to (of one of the Diagnostics no more than its width, its height and isNull)."""
        if self.mode is None:
            return self.view.image
        if self.diagnostic is not None:
            return self.diagnostic
        first, second = ('a', 'b') if self.mode == 'a' else ('b', 'a')
        return self.picture(first) or self.picture(second) or self.view.image

    def own(self):
        """Whether the window's own picture is among what is seen, which a render's tiles are drawn over."""
        return self.mode in (None, 'b', 'split') and self.b is None

    def pointed(self):
        """The picture under the pointer, and whether it is the window's own."""
        if self.mode == 'difference' and self.difference() is not None:
            return self.difference(), False
        side = 'b' if self.mode is None or self.mode == 'difference' else self.under
        image = self.picture(side)
        return (image, side == 'b' and self.b is None) if image is not None else (self.view.image, True)

    def told(self, x, y):
        """What a picture of the Diagnostics says of a pixel of the render, None where another picture is shown."""
        held = self.diagnostic
        return None if held is None else held.said((x + .5) / held.width(), (y + .5) / held.height())

    # ---- drawing

    def look(self, image):
        """A picture as it is looked at, with the view's gamma, and one channel of it where one is chosen."""
        view = self.view
        if image is view.image:
            return view.shown()
        if abs(view.gamma - 1.0) < 1e-6 and view.channel == 'rgb':
            return image
        key, how = image.cacheKey(), (view.gamma, view.channel)
        held = self._looks.get(key)
        if held is None or held[0] != how:
            made = image if abs(view.gamma - 1.0) < 1e-6 else None
            data = None
            if made is None:
                data, made = curved(image, view.gamma)
            if view.channel != 'rgb':
                data, made = single(made, view.channel)
            held = self._looks[key] = (how, data, made)
        return held[2]

    def difference(self):
        """How far the two pictures are apart as they are looked at, as many times over as is asked for; None where one is
        missing."""
        a, b = self.picture('a'), self.picture('b')
        if a is None or b is None:
            return None
        key = (a.cacheKey(), b.cacheKey(), self.view.gamma, self.view.channel)
        if self._difference is None or self._difference[0] != key:
            apart = QtGui.QImage(b.size(), QtGui.QImage.Format_RGB32)
            painter = QtGui.QPainter(apart)
            try:
                painter.drawImage(0, 0, self.look(b))
                painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
                painter.setCompositionMode(QtGui.QPainter.CompositionMode_Difference)
                painter.drawImage(QtCore.QRect(QtCore.QPoint(), b.size()), self.look(a))
            finally:
                painter.end()
            self._difference = [key, apart, None, None, None]
        held = self._difference
        if held[2] != self.gain:
            # (A picture made over bytes needs them for as long as it is drawn.)
            data = bytes_of(held[1]).translate(bytes(min(255, value * self.gain) for value in range(256)))
            held[2:] = [self.gain, data, QtGui.QImage(data, held[1].width(), held[1].height(), held[1].bytesPerLine(), QtGui.QImage.Format_RGB32)]
        return held[4]

    def seen(self):
        """The part of the picture that is in view."""
        return self.view.image_rect().intersected(QtCore.QRectF(self.view.rect()))

    def line(self):
        """The point of the view the line goes through and turns about, or None where there is no line."""
        seen = self.seen()
        if self.mode != 'split' or seen.isEmpty():
            return None
        return QtCore.QPointF(round(seen.left() + self.place[0] * seen.width()), round(seen.top() + self.place[1] * seen.height()))

    def ways(self):
        """Along the line, up while it stands upright, and across it, to B's side: each one long."""
        turn = math.radians(self.angle)
        return QtCore.QPointF(math.sin(turn), -math.cos(turn)), QtCore.QPointF(math.cos(turn), math.sin(turn))

    def side_of(self, point):
        """The side of the line a point of the view is on."""
        at, across = self.line(), self.ways()[1]
        return 'b' if at is None or QtCore.QPointF.dotProduct(QtCore.QPointF(point) - at, across) >= 0 else 'a'

    def ends(self, inset=0):
        """How far the line reaches from its point to its two ends in the picture in view: (upper, lower), the upper one above it
        while it stands upright. inset: so many pixels short of them."""
        at, along, seen = self.line(), self.ways()[0], self.seen()
        least, most = -1e9, 1e9
        for place, way, first, last in ((at.x(), along.x(), seen.left(), seen.right()), (at.y(), along.y(), seen.top(), seen.bottom())):
            if abs(way) > 1e-9:
                one, two = sorted(((first - place) / way, (last - place) / way))
                least, most = max(least, one), min(most, two)
        return max(0.0, most - inset), max(0.0, -least - inset)

    @staticmethod
    def half(at, ways, side, reach):
        """What lies on one side of a line, as far as reach from its point."""
        along, across = ways
        out = across * (reach if side == 'b' else -reach)
        path = QtGui.QPainterPath()
        path.addPolygon(QtGui.QPolygonF([at + along * reach, at - along * reach, at - along * reach + out, at + along * reach + out, at + along * reach]))
        return path

    def clip(self, painter, side):
        """Nothing drawn from now on but on one side of the line."""
        at = self.line()
        if at is None:
            return
        view = QtCore.QRectF(self.view.rect())
        if self.angle == 0:
            painter.setClipRect(QtCore.QRectF(0, 0, at.x(), view.height()) if side == 'a' else QtCore.QRectF(at.x(), 0, view.width() - at.x(), view.height()))
        else:
            painter.setClipPath(self.half(at, self.ways(), side, 2 * (view.width() + view.height())))

    def paint(self, painter):
        """The pictures, in place of the window's own."""
        area = self.view.image_rect()
        if self.diagnostic is not None:
            # (Its colours stand for numbers: the viewing gamma and channel leave them alone.)
            self.diagnostic.draw(painter, area)
            return
        if self.mode == 'difference':
            apart = self.difference()
            if apart is not None:
                painter.drawImage(area, apart)
                return
        for side in ('a', 'b') if self.mode == 'split' else ('a',) if self.mode == 'a' else ('b',):
            image = self.picture(side)
            if image is None:
                continue
            painter.save()
            if self.mode == 'split':
                self.clip(painter, side)
            painter.drawImage(area, self.look(image))
            painter.restore()

    def paint_over(self, painter):
        """The line between them and what each is, over everything else."""
        seen = self.seen()
        if seen.isEmpty():
            return
        at = self.line()
        painter.save()
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        if at is not None:
            accent = QtGui.QColor(ACCENT)
            upper, lower = self.ends()
            painter.save()
            painter.translate(at)
            painter.rotate(self.angle)
            painter.fillRect(QtCore.QRectF(-1, -upper, 2, upper + lower), accent)
            painter.setPen(QtCore.Qt.NoPen)
            painter.setBrush(accent)
            painter.drawEllipse(QtCore.QPointF(), 9, 9)
            for side in (-3, 1):
                painter.fillRect(QtCore.QRectF(side, -4, 2, 8), QtGui.QColor(ON_ACCENT))
            # Its ends, by which it is turned.
            painter.setPen(QtGui.QPen(QtGui.QColor(ON_ACCENT), 1.5))
            for way, reach in zip((-1, 1), self.ends(KNOB)):
                if reach >= APART:
                    painter.drawEllipse(QtCore.QPointF(0, way * reach), 5, 5)
            painter.restore()
        left = self.names[0] if self.mode in ('a', 'split', 'difference') else ''
        right = self.names[1] if self.mode != 'a' else ''
        width = self._tag(painter, seen, 'A', left, False)
        width += self._tag(painter, seen, '' if self.mode in ('one', 'diagnostic') else 'B', right, True)
        if self.mode == 'difference' and width < seen.width() - 130:
            self._tag(painter, seen, '', 'Difference x%d' % self.gain, None)
        painter.restore()

    def _corner(self, plate, seen, right):
        """A side's plate in the first of the picture's corners where all of it is on its own side of the line: a top one, A's at
        the left and B's at the right, unless the line is turned."""
        first, second = (seen.right() - plate.width() - 8, seen.left() + 8) if right else (seen.left() + 8, seen.right() - plate.width() - 8)
        above, below = seen.top() + 8, seen.bottom() - plate.height() - 8
        corners = [self._free(plate.translated(QtCore.QPointF(round(x), round(y)) - plate.topLeft()), y == below)
                   for x, y in ((first, above), (first, below), (second, above), (second, below))]
        if self.line() is None:
            return corners[0]
        own = 'b' if right else 'a'
        return next((corner for corner in corners if all(self.side_of(point) == own for point in (corner.topLeft(), corner.topRight(), corner.bottomLeft(), corner.bottomRight()))),
                    corners[0])

    def _free(self, plate, below):
        """A plate in a corner, out of the way of what the window shows there already (the memory readout): over it at the foot of
        the picture (below), else under it."""
        for held in self.view.children():
            if isinstance(held, QtWidgets.QWidget) and held.isVisible() and plate.intersects(QtCore.QRectF(held.geometry())):
                place = held.geometry()
                plate = plate.translated(0, place.top() - 4 - plate.bottom() if below else place.top() + place.height() + 4 - plate.top())
        return plate

    def _tag(self, painter, seen, letter, name, right):
        """A side's letter and what it is, on a dark plate in a corner of the picture (right: B's; None: in the middle). Returns
        its width."""
        if not name:
            return 0
        plain, bold = QtGui.QFont(painter.font()), QtGui.QFont(painter.font())
        bold.setBold(True)
        first, second = QtGui.QFontMetrics(bold), QtGui.QFontMetrics(plain)
        gap = 8 if letter else 0
        head = first.horizontalAdvance(letter) if letter else 0
        plate = QtCore.QRectF(0, 0, head + gap + second.horizontalAdvance(name) + 16, second.height() + 8)
        if right is None:
            plate.moveTopLeft(QtCore.QPointF(round(seen.center().x() - plate.width() / 2), round(seen.top() + 8)))
        else:
            plate = self._corner(plate, seen, right)
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor(*PLATE))
        painter.drawRoundedRect(plate, 3, 3)
        painter.setPen(QtGui.QColor('#ffffff'))
        inside = plate.adjusted(8, 0, -8, 0)
        painter.setFont(bold)
        painter.drawText(inside, int(QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft), letter)
        painter.setFont(plain)
        painter.drawText(inside.adjusted(head + gap, 0, 0, 0), int(QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft), name)
        painter.setFont(plain)
        return plate.width() + 16

    def flat(self):
        """What is compared as one picture, at its own size and without the words on it: what Copy Image and Save Image take."""
        if self.diagnostic is not None:
            return self.diagnostic.whole()
        if self.mode != 'split':
            return self.pointed()[0]
        image, a = self.picture('b'), self.picture('a')
        if image is None or a is None:
            return self.frame()
        area, at = self.view.image_rect(), self.line()
        made = image.convertToFormat(QtGui.QImage.Format_RGB32)
        painter = QtGui.QPainter(made)
        try:
            painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
            if at is not None:
                scale = image.width() / area.width()
                at = (at - area.topLeft()) * scale
                if self.angle == 0:
                    painter.setClipRect(QtCore.QRect(0, 0, int(round(min(made.width(), max(0.0, at.x())))), made.height()))
                else:
                    painter.setClipPath(self.half(at, self.ways(), 'a', 2 * (made.width() + made.height())))
            painter.drawImage(QtCore.QRect(QtCore.QPoint(), made.size()), a)
        finally:
            painter.end()
        return made

    # ---- the line under the mouse

    def grip(self, point):
        """What of the line is under a point of the view: 'upper' or 'lower', the end that turns it, 'line', which moves it, or ''."""
        at = self.line()
        if at is None:
            return ''
        along, across = self.ways()
        off = QtCore.QPointF(point) - at
        up, beside = QtCore.QPointF.dotProduct(off, along), abs(QtCore.QPointF.dotProduct(off, across))
        upper, lower = self.ends()
        for end, reach, way in (('upper', upper, up), ('lower', lower, -up)):
            if reach - KNOB >= APART and beside <= END and reach - KNOB - END <= way <= reach + NEAR:
                return end
        return 'line' if beside <= NEAR and -lower - NEAR <= up <= upper + NEAR else ''

    def _pointer(self, grip):
        """The pointer that says what a drag from here does."""
        if grip != 'line':
            return turning()
        # Across the line, whichever way it is turned.
        return (QtCore.Qt.SplitHCursor, QtCore.Qt.SizeFDiagCursor, QtCore.Qt.SplitVCursor, QtCore.Qt.SizeBDiagCursor)[int(round((self.angle % 180) / 45.0)) % 4]

    def _hint(self, grip):
        """That pointer while the line is under the mouse, where no tool has one of its own."""
        if grip and (self._hinting or self.view.cursor().shape() == QtCore.Qt.ArrowCursor):
            self._hinting = True
            self.view.setCursor(self._pointer(grip))
        elif not grip and self._hinting:
            self._hinting = False
            self.view.unsetCursor()

    def _angle_to(self, point):
        """How far a line from its point through this one is turned, taken hold of by the end that is held."""
        off = QtCore.QPointF(point) - self.line()
        if self.dragging == 'lower':
            off = -off
        return math.degrees(math.atan2(off.x(), -off.y()))

    def press(self, event):
        """Whether a press took hold of the line."""
        grip = self.grip(event.pos()) if event.button() == QtCore.Qt.LeftButton else ''
        if not grip:
            return False
        self.dragging = grip
        # From where it is held, so that nothing jumps as it is taken hold of.
        self._held = QtCore.QPointF(event.pos()) - self.line() if grip == 'line' else self.angle - self._angle_to(event.pos())
        self._hint(grip)
        return True

    def move(self, event):
        """The pointer moved: the line with it, where it is held. Returns whether it was."""
        if self.mode == 'split' and self.line() is not None:
            self.under = self.side_of(event.pos())
        if not self.dragging:
            if self.mode == 'split':
                self._hint('' if event.buttons() else self.grip(event.pos()))
            return False
        seen = self.seen()
        if not seen.isEmpty():
            if self.dragging == 'line':
                at = QtCore.QPointF(event.pos()) - self._held
                self.place = tuple(min(1.0, max(0.0, share)) for share in ((at.x() - seen.left()) / seen.width(), (at.y() - seen.top()) / seen.height()))
            elif QtCore.QLineF(self.line(), QtCore.QPointF(event.pos())).length() >= NEAR:
                angle = self._angle_to(event.pos()) + self._held
                step = STEP if event.modifiers() & QtCore.Qt.ShiftModifier else 45
                near = step * round(angle / step)
                self.angle = float(near if step == STEP or abs(angle - near) <= SETTLES else angle) % 360
            self.view.update()
        return True

    def release(self, event):
        held, self.dragging = self.dragging, ''
        if held:
            self._hint(self.grip(event.pos()))
        return bool(held)

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Two pictures in the preview window: either of them alone, both with a line between them that is dragged, or how they differ.

A is the one kept to compare with, B the one looked at: the window's own picture as it comes on, or a take put in its place
(takes_view chooses both). Both are drawn where the window's picture is, at its zoom, with its viewing gamma and channel, so
that a point of the scene stays where it is from one to the other."""
from PySide2 import QtCore, QtGui

MODES = ('a', 'b', 'split', 'difference')
# How many times over a difference may be shown.
GAINS = (1, 2, 4, 8, 16)
# How near the line a press takes hold of it, in pixels.
NEAR = 7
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
    # A pixel is held as blue, green, red and a spare byte: every fourth byte from the channel's place.
    data = bytes_of(image)['bgr'.index(channel)::4]
    return data, QtGui.QImage(data, image.width(), image.height(), image.width(), QtGui.QImage.Format_Grayscale8)


class Compare:
    def __init__(self, view):
        self.view = view
        self.mode = None            # one of MODES; None: the window's picture alone, as ever
        self.a = self.b = None      # b None: the window's own picture
        self.names = ('', '')
        self.place = 0.5            # the line, as a share of the part of the picture in view
        self.gain = 4
        self.dragging = False
        self.under = 'b'            # which of the two the pointer was last over
        self._hinting = False
        self._looks = {}            # a picture with the gamma and channel on it, by which picture
        self._difference = None

    # ---- what is shown

    def set(self, mode, a=None, b=None, names=('', '')):
        """a, b: pictures (QImage), or None: nothing to show as A, the window's own as B. names: what each is called on the
        picture, '' for no word of it."""
        self.mode = mode if mode in MODES else None
        self.a, self.b, self.names = (a, b, tuple(names)) if self.mode else (None, None, ('', ''))
        kept = {image.cacheKey() for image in (self.a, self.b) if image is not None}
        self._looks = {key: held for key, held in self._looks.items() if key in kept}
        if self.mode != 'difference':
            self._difference = None
        if self.mode != 'split':
            self.dragging = False
            self._hint(False)
        self.under = 'a' if self.mode == 'a' else 'b'
        self.view.update()

    def set_gain(self, gain):
        self.gain = gain if gain in GAINS else 4
        self.view.update()

    def picture(self, side):
        """The picture on a side, or None where there is none (yet)."""
        image = self.a if side == 'a' else self.b if self.b is not None else self.view.image
        return None if image is None or image.isNull() else image

    def frame(self):
        """The picture the view is fitted to."""
        if self.mode is None:
            return self.view.image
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
        """Where the line stands across the view, or None where there is none."""
        if self.mode != 'split':
            return None
        seen = self.seen()
        return None if seen.isEmpty() else seen.left() + self.place * seen.width()

    def part(self, side):
        """The part of the view that shows a side."""
        whole = QtCore.QRectF(self.view.rect())
        at = self.line()
        if at is None:
            return whole
        at = round(at)
        return QtCore.QRectF(0, 0, at, whole.height()) if side == 'a' else QtCore.QRectF(at, 0, whole.width() - at, whole.height())

    def paint(self, painter):
        """The pictures, in place of the window's own."""
        area = self.view.image_rect()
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
                painter.setClipRect(self.part(side))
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
            painter.fillRect(QtCore.QRectF(round(at) - 1, seen.top(), 2, seen.height()), accent)
            middle = QtCore.QPointF(round(at), round(seen.center().y()))
            painter.setPen(QtCore.Qt.NoPen)
            painter.setBrush(accent)
            painter.drawEllipse(middle, 9, 9)
            for side in (-3, 1):
                painter.fillRect(QtCore.QRectF(middle.x() + side, middle.y() - 4, 2, 8), QtGui.QColor(ON_ACCENT))
        left = self.names[0] if self.mode in ('a', 'split', 'difference') else ''
        right = self.names[1] if self.mode in ('b', 'split', 'difference') else ''
        width = self._tag(painter, seen, 'A', left, False)
        width += self._tag(painter, seen, 'B', right, True)
        if self.mode == 'difference' and width < seen.width() - 130:
            self._tag(painter, seen, '', 'Difference x%d' % self.gain, None)
        painter.restore()

    def _tag(self, painter, seen, letter, name, right):
        """A side's letter and what it is, on a dark plate in a corner of the picture (right: which; None: in the middle). Returns
        its width."""
        if not name:
            return 0
        plain, bold = QtGui.QFont(painter.font()), QtGui.QFont(painter.font())
        bold.setBold(True)
        first, second = QtGui.QFontMetrics(bold), QtGui.QFontMetrics(plain)
        gap = 8 if letter else 0
        head = first.horizontalAdvance(letter) if letter else 0
        plate = QtCore.QRectF(0, 0, head + gap + second.horizontalAdvance(name) + 16, second.height() + 8)
        left = seen.right() - plate.width() - 8 if right else seen.left() + 8 if right is not None else seen.center().x() - plate.width() / 2
        plate.moveTopLeft(QtCore.QPointF(round(left), round(seen.top() + 8)))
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
        if self.mode != 'split':
            return self.pointed()[0]
        image, a = self.picture('b'), self.picture('a')
        if image is None or a is None:
            return self.frame()
        area, at = self.view.image_rect(), self.line()
        cut = image.width() if at is None else int(round(min(1.0, max(0.0, (at - area.left()) / area.width())) * image.width()))
        made = image.convertToFormat(QtGui.QImage.Format_RGB32)
        painter = QtGui.QPainter(made)
        try:
            painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
            painter.setClipRect(QtCore.QRect(0, 0, cut, made.height()))
            painter.drawImage(QtCore.QRect(QtCore.QPoint(), made.size()), a)
        finally:
            painter.end()
        return made

    # ---- the line under the mouse

    def near(self, point):
        at = self.line()
        return at is not None and abs(point.x() - at) <= NEAR and self.seen().adjusted(-NEAR, 0, NEAR, 0).contains(QtCore.QPointF(point))

    def _hint(self, on):
        """The pointer that says the line can be dragged, where no tool has one of its own."""
        if on and not self._hinting and self.view.cursor().shape() == QtCore.Qt.ArrowCursor:
            self._hinting = True
            self.view.setCursor(QtCore.Qt.SplitHCursor)
        elif not on and self._hinting:
            self._hinting = False
            self.view.unsetCursor()

    def press(self, event):
        """Whether a press took hold of the line."""
        if event.button() != QtCore.Qt.LeftButton or not self.near(event.pos()):
            return False
        self.dragging = True
        self._hint(True)
        return True

    def move(self, event):
        """The pointer moved: the line with it, where it is held. Returns whether it was."""
        at = self.line()
        if self.mode in ('split',) and at is not None:
            self.under = 'a' if event.pos().x() < at else 'b'
        if not self.dragging:
            if self.mode == 'split':
                self._hint(not event.buttons() and self.near(event.pos()))
            return False
        seen = self.seen()
        if seen.width() > 0:
            self.place = min(1.0, max(0.0, (event.pos().x() - seen.left()) / seen.width()))
            self.view.update()
        return True

    def release(self, event):
        held, self.dragging = self.dragging, False
        if held:
            self._hint(self.near(event.pos()))
        return held

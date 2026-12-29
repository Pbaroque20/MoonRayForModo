# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The pictures of the Diagnostics (the user, 2026-12-28): where a render is noisy, where its samples went, and where the light comes by way
of each kind of bounce, of each light and of the volumes, or is cut off by a limit.

Each is a thumbnail beside the picture. Clicked, it fills the preview window in the place of the render, and clicked again the render is
back (takes_view.Board.show_image). They are made for a pane that is open, and shown for as long as it is.

They are coarse, a dot for 8 by 8 pixels of a render, or for 2 by 2 of the small one its light was measured with (light_shares), and so
stay in memory: a few kilobytes each."""
import array
from PySide2 import QtCore, QtGui, QtWidgets
from . import editor_style as style, facts, takes

# How much of what there should be little of, over the least that matters: what is fine stays in the greys of the panel, what is not is the
# brighter the more there is, up to four times as much. One hue, darker to lighter all the way.
TROUBLE = ((0.0, '#1d1f23'), (1.0, '#59616b'), (1.0, '#8a5a14'), (2.2, '#f5a623'), (4.0, '#ffe9c4'))
# How much of something there is, of all there could be: another hue, likewise. The first of it is told from none at a glance.
AMOUNT = ((0.0, '#1d1f23'), (0.04, '#0e3d7e'), (0.2, '#2370cd'), (0.5, '#6aabf1'), (1.0, '#e3effe'))
# What nothing is known of: outside a render region.
UNKNOWN = 0xff131518
SHADES = 256
# How much of the light at a place has to be cut off to be told by its colour, and the least of the picture's light that a kind, a light or
# a limit has to have a picture of its own for.
LOST, LEAST = 0.05, facts.NOTHING
# So many lights have a picture, those that give the most.
LIGHTS = 6
# The room of a thumbnail, by how many stand in a row.
ROOMS = {2: QtCore.QSize(134, 116), 3: QtCore.QSize(86, 86)}


def colour(value, ramp):
    """The colour a value has on a ramp, as (red, green, blue)."""
    value = min(ramp[-1][0], max(0.0, value))
    for (one, first), (other, second) in zip(ramp, ramp[1:]):
        if value <= other and other > one:
            part = (value - one) / (other - one)
            return tuple(round(a + part * (b - a)) for a, b in zip(*(bytes.fromhex(held[1:]) for held in (first, second))))
    return tuple(bytes.fromhex(ramp[-1][1][1:]))


def drawn(values, across, up, ramp):
    """Numbers as a small picture, a pixel for each: the bottom row first, not a number where nothing is known."""
    known = [0xff000000 | red << 16 | green << 8 | blue for red, green, blue in (colour(ramp[-1][0] * shade / SHADES, ramp) for shade in range(SHADES + 1))]
    scale = SHADES / ramp[-1][0]
    numbers = array.array('I', (known[max(0, min(SHADES, int(value * scale)))] if value == value else UNKNOWN for value in values))
    held = numbers.tobytes()
    # (A copy, as the bytes are let go of here.)
    return QtGui.QImage(held, across, up, across * 4, QtGui.QImage.Format_RGB32).mirrored(False, True).copy()


class Image:
    """One of them. key: (what, its render, ...), what tells it from the others; title: what it is called in the window; name, beside:
    under its thumbnail, at the left and at the right; letter: on it; size: the render's, which the window fits it to as it does the
    render; told: its words for a dot, by its place among the numbers."""

    def __init__(self, key, title, size, across, up, values, ramp, told, name='', beside='', letter='', part=None):
        self.key, self.title, self.name, self.beside, self.letter = key, title, name, beside, letter
        self.size, self.across, self.up, self.told = tuple(size), across, up, told
        # The part of it that is the render's frame, in dots from its top left.
        self.part = part or QtCore.QRectF(0, 0, across, up)
        self.image = drawn(values, across, up, ramp)

    def width(self):
        return self.size[0]

    def height(self):
        return self.size[1]

    def isNull(self):
        return False

    def draw(self, painter, area):
        painter.drawImage(QtCore.QRectF(area), self.image, self.part)

    def whole(self):
        """The picture as large as its render."""
        made = QtGui.QImage(self.width(), self.height(), QtGui.QImage.Format_RGB32)
        painter = QtGui.QPainter(made)
        try:
            painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
            self.draw(painter, made.rect())
        finally:
            painter.end()
        return made

    def said(self, x, y):
        """What is known of a place, as shares of the frame from its top left; '' outside it."""
        if not (0 <= x < 1 and 0 <= y < 1):
            return ''
        across = min(self.across - 1, int(self.part.x() + x * self.part.width()))
        up = self.up - 1 - min(self.up - 1, int(self.part.y() + y * self.part.height()))
        return self.told(up * self.across + across)


# ---- which there are

def _spotted(take, what, letter, values, ramp, told):
    """A picture of a render's spots, which are counted from its lower left corner and reach past its other edges."""
    from .render_noise import SPOT
    spots = take.spots
    size = take.size or (spots.across * SPOT, spots.up * SPOT)
    high = size[1] / SPOT
    return Image((what, take), 'Render %d: %s' % (take.number, what), size, spots.across, spots.up, values, ramp, told, letter=letter,
                 part=QtCore.QRectF(0, spots.up - high, size[0] / SPOT, high))


def _spot_words(take):
    spots = take.spots

    def told(place):
        noise, samples = spots.noise[place], spots.samples[place]
        return 'Noise %s, %s samples a pixel' % (takes.number_words(noise) if noise == noise else 'not known', takes.number_words(samples))
    return told


def noise(take, letter, aim):
    """Where a render is noisy, over the noise aimed at."""
    return _spotted(take, 'noise', letter, (spot / aim for spot in take.spots.noise), TROUBLE, _spot_words(take))


def samples(take, letter, most):
    """Where its samples went, of the most a pixel has."""
    return _spotted(take, 'samples', letter, (spot / most if spot > 0 else float('nan') for spot in take.spots.samples), AMOUNT, _spot_words(take))


def most_samples(shown):
    """The most samples a pixel of these takes had, or None where each had as many at every pixel: there is nothing to see in that."""
    found = None
    for take in shown:
        had = [spot for spot in take.spots.samples if spot > 0]
        if had and max(had) > 1.05 * min(had):
            found = True
    return max(max(take.spots.samples) for take in shown) if found else None


_WAYS = {'total': 'light that has bounced', 'diffuse': 'light from diffuse bounces', 'glossy': 'light from glossy bounces', 'mirror': 'light from mirror bounces',
         'volume': 'light by way of volumes', 'presence': 'light through see-through surfaces'}


def _about(dot):
    """A dot's share in words, as finely as it is known: a byte."""
    return 'none' if not dot else 'under 1 %' if dot < 2 else '%d %%' % max(1, round(dot / 2.55))


def light(take, what, name, share):
    """A picture of what was measured of a render's light: 'adds <kind>', 'past <kind>' or 'light <identity>' (light_shares.Shares).
    name: what the kind or the light is called; share: how much it is over the picture."""
    held = take.shares.pictures[what]
    sort, _, which = what.partition(' ')
    title, words = {'adds': (_WAYS.get(which, name), '%s: %%s of the light here' % name), 'past': ('light cut off by %s' % name, '%s cuts off %%s of the light here' % name),
                    'light': ('light from %s' % name, '%s: %%s of the light that falls here' % name)}[sort]
    trouble = sort == 'past'
    return Image((what, take), 'Render %d: %s' % (take.number, title), take.size or (take.shares.across, take.shares.up), take.shares.across, take.shares.up,
                 (dot / (255.0 * LOST) for dot in held) if trouble else (dot / 255.0 for dot in held), TROUBLE if trouble else AMOUNT,
                 lambda place: words % _about(held[place]), name=name, beside=facts.percent(share))


# ---- beside the picture

class Thumbnail(QtWidgets.QWidget):
    """One of them, small."""

    def __init__(self, board, image, room):
        super().__init__()
        self.board, self.image, self.shown = board, image, False
        self.place = QtCore.QRect(QtCore.QPoint(), QtCore.QSize(*image.size).scaled(room, QtCore.Qt.KeepAspectRatio).expandedTo(QtCore.QSize(16, 16)))
        self.setFixedSize(room.width() if image.name else self.place.width(), self.place.height() + (self.fontMetrics().height() + 2 if image.name else 0))
        self.setMouseTracking(True)
        self.setAttribute(QtCore.Qt.WA_Hover)
        self.setCursor(QtCore.Qt.PointingHandCursor)

    def show_as(self, shown):
        """Whether it is what the window shows."""
        if shown != self.shown:
            self.shown = shown
            self.update()

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
        self.image.draw(painter, self.place)
        edge = 2 if self.shown else 1
        painter.setPen(QtCore.Qt.NoPen)
        frame = QtGui.QPainterPath()
        frame.addRect(QtCore.QRectF(self.place))
        frame.addRect(QtCore.QRectF(self.place.adjusted(edge, edge, -edge, -edge)))
        painter.fillPath(frame, QtGui.QColor(style.ACCENT if self.shown else style.TEXT_DIM if self.underMouse() else style.EDGE))
        if self.image.letter:
            box = QtCore.QRect(3, 3, 15, 15)
            painter.fillRect(box, QtGui.QColor(style.CANVAS))
            painter.setPen(QtGui.QColor(style.TEXT))
            painter.drawText(box, QtCore.Qt.AlignCenter, self.image.letter)
        if self.image.name:
            below = QtCore.QRect(0, self.place.height() + 2, self.width(), self.height() - self.place.height() - 2)
            metrics = self.fontMetrics()
            name = metrics.elidedText(self.image.name, QtCore.Qt.ElideRight, below.width() - metrics.horizontalAdvance(self.image.beside) - 5)
            painter.setPen(QtGui.QColor(style.ACCENT if self.shown else style.TEXT))
            painter.drawText(below, QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, name)
            painter.setPen(QtGui.QColor(style.TEXT_DIM))
            painter.drawText(below.adjusted(metrics.horizontalAdvance(name) + 5, 0, 0, 0), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, self.image.beside)
        painter.end()

    def said(self, position):
        """What is known of the place under the pointer, and what a click does."""
        words = self.image.said(position.x() / max(1, self.place.width()), position.y() / max(1, self.place.height()))
        return '\n'.join(part for part in (words or self.image.name, 'Click to go back to the render.' if self.shown else 'Click to see it in the window.') if part)

    def mouseMoveEvent(self, event):
        QtWidgets.QToolTip.showText(event.globalPos(), self.said(event.pos()), self)

    def mousePressEvent(self, event):
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton and self.rect().contains(event.pos()):
            self.board.show_image(self.image.key)


class Scale(QtWidgets.QWidget):
    """What the colours of a ramp stand for: words, [(where on it, what stands there)]."""

    def __init__(self, ramp, words):
        super().__init__()
        self.ramp, self.words = ramp, words
        self.setFixedHeight(self.fontMetrics().height() + 11)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        across, most, metrics = self.width(), self.ramp[-1][0], self.fontMetrics()
        for x in range(across):
            painter.fillRect(x, 0, 1, 7, QtGui.QColor(*colour(most * x / max(1.0, across - 1.0), self.ramp)))
        painter.setPen(QtGui.QColor(style.TEXT_DIM))
        for value, words in self.words:
            wide = metrics.horizontalAdvance(words)
            painter.drawText(int(min(across - wide, max(0, across * value / most - wide / 2))), 9 + metrics.ascent(), words)
        painter.end()


def group(board, title, tip, images, scale, each=2, right=0):
    """Some of them, so many in a row, with a heading over them and what their colours stand for under them."""
    from .advice_view import label
    whole = QtWidgets.QWidget()
    column = QtWidgets.QVBoxLayout(whole)
    column.setContentsMargins(0, 0, right, 0)
    column.setSpacing(5)
    column.addWidget(label(title, 'head', tip, wrapped=False))
    grid = QtWidgets.QGridLayout()
    grid.setHorizontalSpacing(8)
    grid.setVerticalSpacing(6)
    whole.thumbnails = []
    for place, image in enumerate(images):
        made = Thumbnail(board, image, ROOMS[each])
        grid.addWidget(made, place // each, place % each, QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft)
        whole.thumbnails.append(made)
    grid.setColumnStretch(each, 1)
    column.addLayout(grid)
    column.addWidget(Scale(*scale))
    return whole


def of_samples(board, shown, aim):
    """The noise of one render or two, side by side on one scale, and their samples where not every pixel had as many. shown: [(the letter
    it has, its take)], those with a reading. As groups."""
    words = takes.number_words
    made = [group(board, 'Where the noise is', 'Grey is as clean as it needs to be, for the choice of a denoiser above; the brighter, the noisier.',
                  [noise(take, letter, aim) for letter, take in shown], (TROUBLE, [(0, 'Clean'), (1, words(aim)), (4, '%s and more' % words(aim * 4))]), right=6)]
    most = most_samples([take for _, take in shown])
    if most:
        made.append(group(board, 'Where the samples went', 'The brighter, the more samples a pixel had.', [samples(take, letter, most) for letter, take in shown],
                          (AMOUNT, [(0, 'None'), (1, '%s samples a pixel' % words(most))]), right=6))
    return made


_PART = (AMOUNT, [(0, 'None'), (0.5, '50 %'), (1, 'All the light there')])


def of_light(board, take, section):
    """What was measured of a render's light, for one of its sections (facts.Section): groups, none where nothing was."""
    shares = take.shares
    if shares is None or not shares.pictures:
        return []
    # (Mirror / Refraction by the first of its two names: there is room for no more.)
    names = {row.key: row.name.split(' / ')[0] if section.key == 'bounces' else row.name for table in section.tables for row in table.rows}

    def some(sort, given):
        """Those of a sort that have enough to be seen, in the order of the lines above them."""
        return [light(take, '%s %s' % (sort, key), name, given[key]) for key, name in names.items() if given.get(key, 0) >= LEAST and '%s %s' % (sort, key) in shares.pictures]
    made = []
    if section.key == 'bounces':
        found = some('adds', shares.adds)
        if found:
            made.append(group(board, 'Where bounces bring light', 'How much of the light at each place came by way of a bounce of the kind, or more than one. '
                              'The brighter, the more.', found, _PART, 3))
        # (Where a limit takes next to nothing anywhere its picture is black.)
        found = some('past', {kind: past[0] for kind, past in shares.past.items() if past[1] >= LOST})
        if found:
            made.append(group(board, 'Where light is cut off', 'How much of the light at each place a limit cuts off. Grey is too little to be seen.', found,
                              (TROUBLE, [(0, 'Nothing'), (1, facts.percent(LOST)), (4, '%s and more' % facts.percent(4 * LOST))]), 3))
    elif section.key == 'lights':
        found = some('light', shares.lights)[:LIGHTS]
        if found:
            made.append(group(board, 'Where each light falls', 'How much of the light that falls on each place comes from this light. The brighter, the more.', found, _PART))
    elif section.key == 'volumes' and shares.adds.get('volume', 0) >= LEAST and 'adds volume' in shares.pictures:
        made.append(group(board, 'Where volumes bring light', 'How much of the light at each place came by way of a volume. The brighter, the more.',
                          [light(take, 'adds volume', 'Volumes', shares.adds['volume'])], _PART))
    return made

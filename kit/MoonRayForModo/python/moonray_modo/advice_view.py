# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What is recommended for a render, and where its noise is, for the Diagnostics beside the preview window's picture (takes_view).

What is said is worked out by advice, what is done is the board's: these only show it."""
import array
import functools
from PySide2 import QtCore, QtGui, QtWidgets
from . import advice, editor_style as style, takes

SHEET = '''
QFrame#advice { background-color: %(CANVAS)s; border: 1px solid %(EDGE)s; border-radius: 4px; }
QFrame#advice QLabel { background: transparent; }
QToolButton#aim { color: %(TEXT)s; background-color: %(BUTTON)s; border: 1px solid %(EDGE)s; padding: 2px 8px; }
QToolButton#aim:hover { background-color: %(HELD)s; }
QToolButton#aim:checked { color: %(ON_LIGHT)s; background-color: %(ACCENT)s; border-color: %(ACCENT)s; }
QToolButton#aim[moonray_state="first"] { border-top-left-radius: 3px; border-bottom-left-radius: 3px; border-top-right-radius: 0px; border-bottom-right-radius: 0px; }
QToolButton#aim[moonray_state="last"] { border-top-right-radius: 3px; border-bottom-right-radius: 3px; border-top-left-radius: 0px; border-bottom-left-radius: 0px; }
'''
AIMS = ((False, 'No Denoiser', 'What to set for a picture that is clean as it renders.'),
        (True, 'Denoised', 'What to set for a picture that a denoiser cleans up: it needs far fewer samples.'))


def label(words, name='', tip='', wrapped=True):
    made = QtWidgets.QLabel(words)
    made.setObjectName(name)
    made.setWordWrap(wrapped)
    made.setToolTip(tip)
    made.setAlignment(QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft)
    return made


def _card(board, take, found, refused):
    """One thing to change: its settings, why, what is expected of it, and the button that tries it."""
    card = QtWidgets.QFrame()
    card.setObjectName('advice')
    column = QtWidgets.QVBoxLayout(card)
    column.setContentsMargins(8, 6, 8, 7)
    column.setSpacing(5)
    grid = QtWidgets.QGridLayout()
    grid.setHorizontalSpacing(8)
    grid.setVerticalSpacing(2)
    grid.setColumnStretch(0, 1)
    for row, (name, now, then) in enumerate(advice.lines(take, found)):
        grid.addWidget(label(name), row, 0)
        grid.addWidget(label(then, 'other', '%s in this render' % now, wrapped=False), row, 1)
    column.addLayout(grid)
    column.addWidget(label(found.reason, 'hint'))
    said = advice.expected(take, found)
    if said:
        column.addWidget(label(said, 'first', 'Foretold from the noise of this render, part by part. Light that is seldom found, such as a caustic, can take longer.'))
    foot = QtWidgets.QHBoxLayout()
    foot.addStretch(1)
    button = QtWidgets.QPushButton('Try It')
    button.setFocusPolicy(QtCore.Qt.NoFocus)
    button.setEnabled(not refused)
    button.setToolTip(refused or 'Put this into the scene and render it, to compare with this render: Undo, or Use A\'s Settings, takes it out again.')
    button.clicked.connect(lambda checked=False: board.try_it(take, found))
    foot.addWidget(button)
    column.addLayout(foot)
    return card


def recommended(board, state):
    """The part of the list that says what to change. state: Board.advised()."""
    take, denoised, found, note, refused, tried = state
    whole = QtWidgets.QWidget()
    column = QtWidgets.QVBoxLayout(whole)
    column.setContentsMargins(0, 0, 6, 0)
    column.setSpacing(6)
    column.addWidget(label('Recommended for render %d' % take.number if take is not None else 'Recommended', 'head', wrapped=False))
    row = QtWidgets.QHBoxLayout()
    row.setSpacing(0)
    group = QtWidgets.QButtonGroup(whole)
    whole.aims = []
    for aim, name, tip in AIMS:
        button = QtWidgets.QToolButton()
        button.setObjectName('aim')
        button.setProperty('moonray_state', 'last' if aim else 'first')
        button.setText(name)
        button.setToolTip(tip)
        button.setCheckable(True)
        button.setChecked(take is not None and aim == denoised)
        button.setEnabled(take is not None)
        button.setFocusPolicy(QtCore.Qt.NoFocus)
        button.clicked.connect(functools.partial(board.aim_at, aim))
        group.addButton(button)
        row.addWidget(button)
        whole.aims.append(button)
    row.addStretch(1)
    column.addLayout(row)
    if tried:
        column.addWidget(label('<b>Tried.</b> ' + tried, 'first'))
    for one in found:
        column.addWidget(_card(board, take, one, refused))
    if note:
        column.addWidget(label(note, 'hint'))
    return whole


# ---- where the noise is

# How noisy a spot is, over the noise aimed at: what is clean stays in the greys of the panel, what is not is the brighter the
# noisier it is, up to four times as noisy. One hue, darker to lighter all the way.
STEPS = ((0.0, '#1d1f23'), (1.0, '#59616b'), (1.0, '#8a5a14'), (2.2, '#f5a623'), (4.0, '#ffe9c4'))
MOST = STEPS[-1][0]


def colour(share):
    """The colour of a spot this many times as noisy as is aimed at, as (red, green, blue)."""
    share = min(MOST, max(0.0, share))
    for (one, first), (other, second) in zip(STEPS, STEPS[1:]):
        if share <= other and other > one:
            part = (share - one) / (other - one)
            return tuple(round(a + part * (b - a)) for a, b in zip(*(bytes.fromhex(held[1:]) for held in (first, second))))
    return tuple(bytes.fromhex(STEPS[-1][1][1:]))


def picture(spots, aim):
    """A render's noise as a small picture, a pixel for each spot."""
    known = [0xff000000 | red << 16 | green << 8 | blue for red, green, blue in (colour(step / 64.0) for step in range(int(MOST * 64) + 1))]
    scale, last = 64.0 / aim, len(known) - 1
    numbers = array.array('I', (known[min(last, int(noise * scale))] if noise == noise else 0xff131518 for noise in spots.noise))
    held = numbers.tobytes()
    # (Its rows come from the bottom. A copy, as the bytes are let go of here.)
    return QtGui.QImage(held, spots.across, spots.up, spots.across * 4, QtGui.QImage.Format_RGB32).mirrored(False, True).copy()


class Map(QtWidgets.QWidget):
    """Where a render is noisy."""
    ROOM = QtCore.QSize(134, 104)

    def __init__(self, side, take, aim):
        super().__init__()
        self.side, self.spots, self.image = side, take.spots, picture(take.spots, aim)
        self.setFixedSize(self.image.size().scaled(self.ROOM, QtCore.Qt.KeepAspectRatio).expandedTo(QtCore.QSize(16, 16)))
        self.setMouseTracking(True)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
        painter.drawImage(self.rect(), self.image)
        painter.setPen(QtGui.QColor(style.EDGE))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        if self.side:
            box = QtCore.QRect(3, 3, 15, 15)
            painter.fillRect(box, QtGui.QColor(style.CANVAS))
            painter.setPen(QtGui.QColor(style.TEXT))
            painter.drawText(box, QtCore.Qt.AlignCenter, self.side)
        painter.end()

    def said(self, position):
        """What is known of the spot under the pointer."""
        across, up = self.spots.across, self.spots.up
        x, y = position.x() * across // max(1, self.width()), up - 1 - position.y() * up // max(1, self.height())
        if not (0 <= x < across and 0 <= y < up):
            return ''
        noise, samples = self.spots.noise[y * across + x], self.spots.samples[y * across + x]
        return 'Noise %s, %s samples a pixel' % (takes.number_words(noise) if noise == noise else 'not known', takes.number_words(samples))

    def mouseMoveEvent(self, event):
        QtWidgets.QToolTip.showText(event.globalPos(), self.said(event.pos()), self)


class Scale(QtWidgets.QWidget):
    """What the colours of the maps stand for."""

    def __init__(self, aim):
        super().__init__()
        self.aim = aim
        self.setFixedHeight(24)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        across = self.width()
        for x in range(across):
            painter.fillRect(x, 0, 1, 7, QtGui.QColor(*colour(MOST * x / max(1.0, across - 1.0))))
        painter.setPen(QtGui.QColor(style.TEXT_DIM))
        below = QtCore.QRect(0, 9, across, 15)
        painter.drawText(below, QtCore.Qt.AlignLeft, 'Clean')
        painter.drawText(below.adjusted(int(across / MOST) - 10, 0, 0, 0), QtCore.Qt.AlignLeft, takes.number_words(self.aim))
        painter.drawText(below, QtCore.Qt.AlignRight, '%s and more' % takes.number_words(self.aim * MOST))
        painter.end()


def maps(shown, aim):
    """The noise of one render or two, side by side. shown: [(the letter it has, its take)], those with a reading."""
    whole = QtWidgets.QWidget()
    column = QtWidgets.QVBoxLayout(whole)
    column.setContentsMargins(0, 0, 6, 0)
    column.setSpacing(5)
    column.addWidget(label('Where the noise is', 'head', 'Each dot is 8 by 8 pixels of the picture. Grey is as clean as it needs to be, for the choice of a denoiser above; the brighter, the noisier.'))
    row = QtWidgets.QHBoxLayout()
    row.setSpacing(8)
    whole.maps = []
    for side, take in shown:
        made = Map(side, take, aim)
        row.addWidget(made, 0, QtCore.Qt.AlignTop)
        whole.maps.append(made)
    row.addStretch(1)
    column.addLayout(row)
    column.addWidget(Scale(aim))
    return whole

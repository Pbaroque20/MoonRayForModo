# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What is recommended for a render, for the Diagnostics beside the preview window's picture (takes_view).

What is said is worked out by advice, what is done is the board's: these only show it."""
import functools
from PySide2 import QtCore, QtGui, QtWidgets
from . import advice, editor_style as style, takes

SHEET = '''
QFrame#advice { background-color: %(CANVAS)s; border: 1px solid %(EDGE)s; border-radius: 4px; }
QFrame#advice[moonray_state="set"] { border-color: %(ACCENT)s; }
QFrame#advice QLabel { background: transparent; }
QToolButton#pane { color: %(TEXT_DIM)s; background: transparent; border: none; border-bottom: 2px solid %(EDGE)s; padding: 3px 4px 4px 4px; }
QToolButton#pane:hover { color: %(TEXT)s; }
QToolButton#pane:checked { color: %(TEXT)s; border-bottom-color: %(ACCENT)s; font-weight: bold; }
QToolButton#set { color: %(TEXT)s; background-color: %(BUTTON)s; border: 1px solid %(EDGE)s; border-radius: 3px; padding: 3px 14px; }
QToolButton#set:hover { background-color: %(HELD)s; }
QToolButton#set:checked, QPushButton#again:enabled { color: %(ON_LIGHT)s; background-color: %(ACCENT)s; border-color: %(ACCENT)s; }
QToolButton#aim { color: %(TEXT)s; background-color: %(BUTTON)s; border: 1px solid %(EDGE)s; padding: 2px 8px; }
QToolButton#aim:hover { background-color: %(HELD)s; }
QToolButton#aim:checked { color: %(ON_LIGHT)s; background-color: %(ACCENT)s; border-color: %(ACCENT)s; }
QToolButton#aim[moonray_state="first"] { border-top-left-radius: 3px; border-bottom-left-radius: 3px; border-top-right-radius: 0px; border-bottom-right-radius: 0px; }
QToolButton#aim[moonray_state="last"] { border-top-right-radius: 3px; border-bottom-right-radius: 3px; border-top-left-radius: 0px; border-bottom-left-radius: 0px; }
'''
# The panes (advice.PANES): what each is called, and what is in it.
PANES = (('samples', 'Samples && Bounces', 'What to set for a clean picture, what A and B differ in, where the noise is, and what each bounce limit gives.'),
         ('scene', 'Scene', 'The geometry, the lights and the volumes in this render.'))
# The button at the top of the Diagnostics that renders with all that is set.
AGAIN = 'Re-render with Recommended'
AIMS = ((False, 'No Denoiser', 'What to set for a picture that is clean as it renders.'),
        (True, 'Denoised', 'What to set for a picture that a denoiser cleans up: it needs far fewer samples.'))


def label(words, name='', tip='', wrapped=True):
    made = QtWidgets.QLabel(words)
    made.setObjectName(name)
    made.setWordWrap(wrapped)
    made.setToolTip(tip)
    made.setAlignment(QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft)
    return made


class Panes(QtWidgets.QWidget):
    """The names of the panes, over the one that is shown: a click shows the other. Each says how much is recommended in it."""

    def __init__(self, board):
        super().__init__()
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        group = QtWidgets.QButtonGroup(self)
        self.buttons = {}
        for pane, _, _ in PANES:
            button = self.buttons[pane] = QtWidgets.QToolButton()
            button.setObjectName('pane')
            button.setCheckable(True)
            button.setFocusPolicy(QtCore.Qt.NoFocus)
            button.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
            button.clicked.connect(functools.partial(board.turn_to, pane))
            group.addButton(button)
            row.addWidget(button, 1)

    def show_pane(self, shown, found):
        for pane, name, tip in PANES:
            button, count = self.buttons[pane], len(advice.of(pane, found))
            button.setChecked(pane == shown)
            button.setText('%s (%d)' % (name, count) if count else name)
            button.setToolTip('%s\n%d recommended here.' % (tip, count) if count else tip)


def _card(board, take, found, on):
    """One thing to change: its settings, why, what is expected of it, and the button that sets it for the next render (on: it is)."""
    card = QtWidgets.QFrame()
    card.setObjectName('advice')
    card.setProperty('moonray_state', 'set' if on else '')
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
    button = QtWidgets.QToolButton()
    button.setObjectName('set')
    button.setText('Set')
    button.setCheckable(True)
    button.setChecked(on)
    button.setFocusPolicy(QtCore.Qt.NoFocus)
    button.setToolTip('Set for %s, at the top. Press again to leave it out.' % AGAIN if on else
                      'Set this for %s, at the top. Nothing changes in the scene before that.' % AGAIN)
    button.clicked.connect(functools.partial(board.set_for_next, take, found))
    foot.addWidget(button)
    column.addLayout(foot)
    return card


def recommended(board, state, pane='samples'):
    """The part of a pane that says what to change, None for the scene's where there is nothing. state: Board.advised()."""
    take, denoised, found, note, refused, came, chosen = state
    found = advice.of(pane, found)
    if pane != 'samples' and not found:
        return None
    whole = QtWidgets.QWidget()
    column = QtWidgets.QVBoxLayout(whole)
    column.setContentsMargins(0, 0, 6, 0)
    column.setSpacing(6)
    column.addWidget(label('Recommended for render %d' % take.number if take is not None else 'Recommended', 'head', wrapped=False))
    if pane != 'samples':
        for one in found:
            column.addWidget(_card(board, take, one, one in chosen))
        return whole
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
    if came:
        column.addWidget(label('<b>As recommended.</b> ' + came, 'first'))
    for one in found:
        column.addWidget(_card(board, take, one, one in chosen))
    if note:
        column.addWidget(label(note, 'hint'))
    return whole

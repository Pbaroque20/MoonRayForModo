# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The Diagnostics' sections on a render's scene, beside the preview window's picture: Bounces, Geometry, Lights and Volumes (takes_view).

What they say is worked out by facts, what is measured by light_shares: these only show it."""
import functools
import shutil
import threading
from pathlib import Path
from PySide2 import QtCore, QtGui, QtWidgets
from . import advice, diagnostic_images, editor_style as style, facts, light_shares
from .advice_view import label

SHEET = '''
QToolButton#section { color: %(TEXT)s; background: transparent; border: none; padding: 1px 0px; font-weight: bold; text-align: left; }
QToolButton#section:hover { color: %(ACCENT)s; }
QLabel#cut { color: #f08a75; }
QLabel#quiet { color: %(TEXT_DIM)s; }
QLabel[item="true"]:hover, QLabel#cut[item="true"]:hover, QLabel#quiet[item="true"]:hover { color: %(ACCENT)s; }
'''
# How a line's name and its first cell are drawn, by what it is (facts.Row.state).
_NAMED = {'cut': 'cut', 'quiet': 'quiet'}
_CELL = {'cut': 'cut', 'changed': 'other', 'quiet': 'quiet'}
# The room a column has of the panel's, at the least: a name's, and a number's.
_CELL_ROOM = 38


class Reading(QtCore.QObject):
    """The light of a finished render being measured (light_shares): the changes of its scene worked out on a thread, the small renders
    made one after another by the session that has the scene loaded, their pictures read on a thread again. shares: what was found, None
    for nothing; trouble: what went wrong, '' where nothing did or something else was asked for meanwhile."""
    ended = QtCore.Signal()

    def __init__(self, take, session, parent=None):
        super().__init__(parent)
        self.take, self.session, self.runtime = take, session, take.frame['runtime']
        self.folder = Path(take.frame['folder']) / 'light'
        self.shares, self.trouble, self.made, self.closed, self.processes, self.left = None, '', None, False, [], []
        self.poll = QtCore.QTimer(self)
        self.poll.setInterval(40)
        self.poll.timeout.connect(self._look)
        text, kinds = session.applied['text'], take.facts['bounces']['kinds']

        def plan():
            self.folder.mkdir(parents=True, exist_ok=True)
            self.made = light_shares.plan(text, kinds, self.folder, take.engine)
            self.left = [delta for delta, _, _ in self.made.passes]
        self._work(plan, self._ask)

    def _work(self, work, then):
        def run():
            try:
                work()
            except Exception as exc:
                self.trouble = 'The light could not be measured: %s' % exc
        self.then, self.thread = then, threading.Thread(target=run, name='MoonRay light', daemon=True)
        self.thread.start()
        self.poll.start()

    def _look(self):
        if self.thread.is_alive():
            return
        self.poll.stop()
        if self.trouble or self.closed:
            self._end()
        else:
            self.then()

    def _ask(self):
        first = len(self.left) == len(self.made.passes)
        # (Not where something newer has been asked of the session since.)
        if not (self.session.measurable(self.take.serial) and self.session.measure(self.left.pop(0), self.made.undo, self._rendered, first)):
            self._end()

    def _rendered(self, whole):
        if self.closed:
            return
        if whole and self.left:
            # (Once the session has done with this one: it tells of it as it reads its words.)
            QtCore.QTimer.singleShot(0, lambda: None if self.closed else self._ask())
            return
        if whole:
            self._work(self._read, self._end)
            return
        if whole is None:
            self.trouble = 'The light could not be measured: the renderer gave the small render up. The Render Log says why.'
        self._end()

    def _read(self):
        self.shares = light_shares.read(self.runtime, self.made, self.folder, started=self.processes.append)
        if self.shares is None:
            self.trouble = 'The light could not be measured: the small render is black.'

    def _end(self):
        from . import disk_work
        disk_work.later(shutil.rmtree, str(self.folder), True)
        if not self.closed:
            self.ended.emit()

    def close(self):
        """The window closes: what is under way is let go of."""
        self.closed = True
        self.poll.stop()
        for process in self.processes:
            if process.poll() is None:
                try:
                    process.kill()
                except OSError:
                    pass
        self._end()


class Name(QtWidgets.QLabel):
    """A name on one line, cut short where it has no room, and whole in its tip. pick: what a click on it calls where it is an item's
    of the scene, which lights up under the pointer: given 'set' (it alone selected), 'add' (Shift) or 'remove' (Ctrl), as a click on
    a mesh in the picture is."""
    PICK = 'Click to select it in Modo. Shift adds it to what is selected, Ctrl takes it out.'

    def __init__(self, words, name='', tip='', pick=None):
        super().__init__(words)
        self.setTextFormat(QtCore.Qt.PlainText)
        self.setObjectName(name)
        self.words, self.told, self.pick, self.pressed = str(words), tip, pick, False
        if pick is not None:
            self.setProperty('item', True)
            self.setCursor(QtCore.Qt.PointingHandCursor)
            self.told = '\n'.join(part for part in (tip, self.PICK) if part)
        self.setToolTip(self.told)
        self.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        self.setMinimumWidth(40)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        short = self.fontMetrics().elidedText(self.words, QtCore.Qt.ElideRight, self.width())
        if short != self.text():
            self.setText(short)
        self.setToolTip('\n'.join(part for part in (self.words if short != self.words else '', self.told) if part))

    def mousePressEvent(self, event):
        self.pressed = self.pick is not None and event.button() == QtCore.Qt.LeftButton
        if not self.pressed:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        pressed, self.pressed = self.pressed, False
        if not pressed:
            super().mouseReleaseEvent(event)
        elif self.rect().contains(event.pos()):
            held = event.modifiers()
            # (Once this event is over: Modo, busy with the selection, may have the panel made anew, and this name with it.)
            QtCore.QTimer.singleShot(0, functools.partial(self.pick, 'add' if held & QtCore.Qt.ShiftModifier else 'remove' if held & QtCore.Qt.ControlModifier else 'set'))


def _table(grid, place, table, pick):
    """A table's lines put into the grid from this line on; returns the line after them. pick: what a click on an item's name calls
    (Board.pick)."""
    if any(table.heads):
        for column, head in enumerate(table.heads):
            grid.addWidget(_right(head, 'hint'), place, column + 1)
        place += 1
    for row in table.rows:
        grid.addWidget(Name(row.name, _NAMED.get(row.state, ''), row.tip, functools.partial(pick, row.item, row.name) if row.item else None), place, 0)
        for column, words in enumerate(row.cells):
            # (What is off the kit's default is the value itself, not the default beside it.)
            named = _CELL.get(row.state, 'first') if column == 0 or row.state in ('cut', 'quiet') and column != 1 else 'first' if len(table.heads) < 2 or table.heads[column] != 'Default' else 'quiet'
            grid.addWidget(_right(words, named, row.tip), place, column + 1)
        place += 1
    return place


def _right(words, name='', tip=''):
    made = label(words, name, tip, wrapped=False)
    made.setAlignment(QtCore.Qt.AlignTop | QtCore.Qt.AlignRight)
    return made


def _section(board, take, section, button=None):
    """One section on a render: its heading, which folds it, and what is under it. button: one that stands at the heading's right."""
    whole = QtWidgets.QWidget()
    column = QtWidgets.QVBoxLayout(whole)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(4)
    folded = section.key in board.folded
    head = QtWidgets.QToolButton()
    head.setObjectName('section')
    head.setText(section.title)
    head.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
    head.setIcon(QtGui.QIcon(str(style.IMAGES / ('chevron-right.svg' if folded else 'chevron-down.svg'))))
    head.setIconSize(QtCore.QSize(9, 9))
    head.setFocusPolicy(QtCore.Qt.NoFocus)
    head.setToolTip('Show it' if folded else 'Fold it away')
    head.clicked.connect(functools.partial(board.fold, section.key))
    row = QtWidgets.QHBoxLayout()
    row.addWidget(head, 0, QtCore.Qt.AlignLeft)
    row.addStretch(1)
    if button is not None:
        row.addWidget(button)
    column.addLayout(row)
    whole.head, whole.body = head, None
    if folded:
        return whole
    body = whole.body = QtWidgets.QWidget()
    inside = QtWidgets.QVBoxLayout(body)
    inside.setContentsMargins(0, 0, 0, 0)
    inside.setSpacing(6)
    for table in section.tables:
        held = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(held)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(3)
        grid.setColumnStretch(0, 1)
        for place in range(max((len(row.cells) for row in table.rows), default=0)):
            grid.setColumnMinimumWidth(place + 1, _CELL_ROOM)
        _table(grid, 0, table, board.pick)
        inside.addWidget(held)
    for pictures in diagnostic_images.of_light(board, take, section):
        inside.addWidget(pictures)
    for words, state in section.notes:
        inside.addWidget(label(words, 'cut' if state == 'cut' else 'hint'))
    column.addWidget(body)
    return whole


def sections(board, state, pane):
    """The part of a pane that says what is in the scene. state: Board.scene_facts(): (the render, its sections, whether its light is
    being measured, why it cannot be now or '', whether it was, what went wrong or '')."""
    take, shown, measuring, refused, measured, trouble = state
    shown = [section for section in shown if section.key in advice.PANES[pane]]
    whole = QtWidgets.QWidget()
    column = QtWidgets.QVBoxLayout(whole)
    column.setContentsMargins(0, 0, 6, 0)
    column.setSpacing(9)
    whole.sections, whole.button = {}, None
    if facts.measured_by(take.engine):
        button = whole.button = QtWidgets.QPushButton('Measuring...' if measuring else 'Measure Again' if measured else 'Measure Light')
        button.setFocusPolicy(QtCore.Qt.NoFocus)
        button.setEnabled(not measuring and not refused)
        button.setToolTip(refused or 'Find out what each light gives, what each kind of bounce adds and what the limits cut off, by a small render of this scene. '
                          'It takes some seconds, and changes neither the picture nor the scene.')
        button.clicked.connect(lambda checked=False: board.measure_light(take))
    if len(shown) > 1:
        head = QtWidgets.QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(label('The scene of render %d' % take.number, 'head', wrapped=False), 1)
        if whole.button is not None:
            head.addWidget(whole.button)
        column.addLayout(head)
    if trouble:
        column.addWidget(label(trouble, 'cut'))
    for section in shown:
        # (A section by itself has the button in its own heading.)
        made = whole.sections[section.key] = _section(board, take, section, whole.button if len(shown) == 1 else None)
        column.addWidget(made)
    return whole

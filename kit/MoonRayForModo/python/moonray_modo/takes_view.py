# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The History strip under the preview window's picture, and the Diagnostics beside it.

Every finished render is a card at the left of the strip, with its samples, its time and its noise (takes); a click looks at it.
At the right, in a section of their own, stand the two that are compared: B, the window's own picture as it comes on unless a
render is set in its place, and A, the render before it unless another is set (a card's right-click menu). The picture shows
either, both with a line between them, or how they differ (compare_view); the panel at its right says what to set for a clean
picture (advice), lists the settings that differ and what came of them, and brings a render's settings back.

Board holds the choice and hears of the window's renders (panel); Pictures makes a take's picture as the window shows its own."""
import functools
import json
import subprocess
import threading
import uuid
from collections import OrderedDict
from pathlib import Path
from PySide2 import QtCore, QtGui, QtWidgets
from . import advice, advice_view, editor_style as style, takes
from .compare_view import GAINS
from .memory_display import Worker
from .threads import forgotten, outlive

THUMBNAIL = QtCore.QSize(74, 58)
# What the pictures of takes may hold in memory, but for the two compared.
HELD_BYTES = 160 * 1024 * 1024
# A window narrower than this has no room for the settings beside its picture.
ROOM = 640
# Between the picture and what stands at its right (panel).
SPACING = 4
_SHEET = '''
QToolButton#compare { color: %(TEXT)s; background-color: %(BUTTON)s; border: 1px solid %(EDGE)s; border-radius: 3px; padding: 2px 9px; }
QToolButton#compare:hover { background-color: %(HELD)s; }
QToolButton#compare:checked { color: %(ON_LIGHT)s; background-color: %(ACCENT)s; border-color: %(ACCENT)s; }
QToolButton#compare:disabled { color: %(TEXT_OFF)s; background-color: %(PANEL)s; }
QToolButton#compare[popupMode="1"] { padding-right: 22px; }
QToolButton#compare::menu-button { border: none; border-left: 1px solid %(EDGE)s; width: 15px; }
QToolButton#compare[moonray_state="lit"]::menu-button { border-left: 1px solid #c98412; }
QToolButton#compare::menu-arrow { image: url("%(IMAGES)s/chevron-down.svg"); width: 9px; height: 9px; }
QToolButton#compare[moonray_state="lit"]::menu-arrow { image: url("%(IMAGES)s/chevron-down-dark.svg"); }
QFrame#card { background-color: %(CANVAS)s; border: 1px solid %(EDGE)s; border-radius: 4px; }
QFrame#card:hover { border-color: #69717c; }
QFrame#card[moonray_state="chosen"] { border-color: %(ACCENT)s; }
QFrame#card QLabel { color: %(TEXT_PORT)s; }
QFrame#card QLabel#title { color: %(TEXT)s; font-weight: bold; }
QFrame#card QLabel#side { color: %(ON_LIGHT)s; background-color: %(ACCENT)s; border-radius: 3px; padding: 0px 5px; font-weight: bold; }
QFrame#card QLabel#side[moonray_state="empty"] { color: %(TEXT_DIM)s; background-color: %(BUTTON)s; }
QLabel#hint { color: %(TEXT_DIM)s; }
QLabel#head { color: %(TEXT)s; font-weight: bold; }
QLabel#first { color: %(TEXT)s; }
QLabel#other { color: %(EDITED)s; }
QLabel#better { color: #89ce94; font-weight: bold; }
QFrame#line { background-color: %(EDGE)s; }
'''


def dress(widget):
    """The editors' look on a part of the preview window, and what its cards and buttons have of their own."""
    named = {name: value for name, value in vars(style).items() if isinstance(value, str) and value.startswith('#')}
    widget.setAttribute(QtCore.Qt.WA_StyledBackground)
    widget.setStyleSheet(style.sheet() + (_SHEET + advice_view.SHEET) % dict(named, IMAGES=style.IMAGES.as_posix()))


class _Kept(Worker):
    """A take's picture converted for the screen: from its file, or from its numbers in a file of theirs."""
    numbers = None

    @forgotten
    def run(self):
        if self.numbers is not None:
            try:
                self.pixels = Path(self.numbers).read_bytes()
            except OSError as exc:
                self.outcome = (None, 0, 0, str(exc))
                return
        Worker.run.__wrapped__(self)


class Pictures(QtCore.QObject):
    """The pictures of takes as the window shows its own: its buffer, through its view and exposure. Made one after another on a
    thread, and the last few kept."""
    ready = QtCore.Signal()

    def __init__(self, cache):
        super().__init__(cache)
        self.cache = cache
        self.held = OrderedDict()       # what of which take, shown how -> its picture
        self.failed = {}
        self.wanted = []
        self.worker = self.job = None
        self.closed = False
        self.poll = QtCore.QTimer(self)
        self.poll.setSingleShot(True)
        self.poll.setInterval(10)
        self.poll.timeout.connect(self._ended)

    @staticmethod
    def buffer_of(take, key):
        """The buffer of a take that stands for the one looked at: itself, else the picture it is made over, else the beauty, or what
        it has alone: the denoised one, or a film that came drawn."""
        from .entities import filter_buffer
        for other in (key, filter_buffer(key), 'beauty', 'denoised_beauty', take.drawn[0] if take.drawn else None):
            if other and take.has(other):
                return other
        return None

    def signature(self, take, key):
        frame = take.frame
        made = frame.get('denoise_engine') if key == 'denoised_beauty' else frame.get('composite_signature') if key == 'composite' else frame.get('denoised_filters')
        return json.dumps([take.scene, take.number, key, self.cache._display_of(frame['snapshot'], key), made], sort_keys=True, default=str)

    def get(self, take, key):
        """A take's picture of a buffer, or None where it has to be made first (want) or cannot be."""
        key = self.buffer_of(take, key)
        if key is None:
            return None
        if take.drawn and take.drawn[0] == key:
            return take.drawn[1]
        name = self.signature(take, key)
        if name in self.held:
            self.held.move_to_end(name)
        return self.held.get(name)

    def trouble(self, take, key):
        """Why a take's picture cannot be shown, or ''."""
        key = self.buffer_of(take, key)
        return 'It has no picture any more' if key is None else self.failed.get(self.signature(take, key), '')

    def want(self, take, key, first=True):
        """Has a take's picture made, before the others that are waiting or after them. Returns whether it is on its way."""
        key = self.buffer_of(take, key)
        if key is None or self.closed:
            return False
        name = self.signature(take, key)
        if name in self.failed:
            return False
        if self.job is not None and self.job[0] == name:
            return True
        # (Asked for with another exposure meanwhile: as it is asked for now.)
        self.wanted = [held for held in self.wanted if held[1] is not take or held[2] != key]
        self.wanted.insert(0 if first else len(self.wanted), (name, take, key))
        self._next()
        return True

    def _next(self):
        from . import outputs
        while self.wanted and self.worker is None and not self.closed:
            name, take, key = self.wanted.pop(0)
            frame = take.frame
            if frame is None or name in self.held:
                continue
            try:
                width, height, pixels = (frame.get('linear') or {}).get(key) or (0, 0, None)
                stored = (frame.get('stored') or {}).get(key) if pixels is None and key not in frame['files'] else None
                if stored:
                    width, height = stored[:2]
                snapshot = frame['snapshot']
                worker = _Kept(pixels, width, height, outputs.display_kind(snapshot, key), self.cache._display_of(snapshot, key), frame['runtime'], self,
                               source=frame['files'].get(key) if pixels is None and not stored else None)
                worker.numbers = stored[2] if stored else None
            except Exception as exc:
                self.failed[name] = str(exc)
                continue
            self.worker, self.job = worker, (name, take, key)
            worker.finished.connect(self._ended)
            worker.start()

    @QtCore.Slot()
    def _ended(self):
        worker = self.worker
        if worker is None:
            return
        if not worker.wait(0):
            self.poll.start()
            return
        self.worker, job, self.job = None, self.job, None
        data, width, height, error = getattr(worker, 'outcome', (None, 0, 0, 'It could not be read'))
        worker.deleteLater()
        if self.closed:
            return
        name, take, key = job
        if data is None:
            self.failed[name] = error
        else:
            image = QtGui.QImage(data, width, height, width * 4, QtGui.QImage.Format_RGBA8888).convertToFormat(QtGui.QImage.Format_RGB32)
            self.held[name] = image
            if take.thumbnail is None and key == self.buffer_of(take, 'beauty'):
                take.thumbnail = thumbnail(image)
            while len(self.held) > 2 and sum(held.sizeInBytes() for held in self.held.values()) > HELD_BYTES:
                self.held.popitem(last=False)
        self._next()
        self.ready.emit()

    def close(self):
        self.closed = True
        self.wanted = []
        self.poll.stop()
        if self.worker is not None:
            outlive(self.worker, 2000)
            self.worker = None


def thumbnail(image):
    """A picture as a card shows it, at twice the size for a finer screen."""
    return image.scaled(THUMBNAIL * 2, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)


def quick(image):
    """The same of a picture that is another in a moment: a realtime one costs Modo's thread a fraction of a millisecond."""
    return thumbnail(image.scaled(THUMBNAIL * 4, QtCore.Qt.KeepAspectRatio, QtCore.Qt.FastTransformation))


class Plate(QtWidgets.QFrame):
    """A small picture with its letter, A or B, and a few words beside it."""
    WIDTH, HEIGHT = 176, 68

    def __init__(self):
        super().__init__()
        self.setObjectName('card')
        self.setFixedHeight(self.HEIGHT)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(5, 4, 5, 4)
        row.setSpacing(7)
        self.picture = QtWidgets.QLabel()
        self.picture.setFixedSize(THUMBNAIL)
        self.picture.setAlignment(QtCore.Qt.AlignCenter)
        row.addWidget(self.picture)
        self.side = QtWidgets.QLabel(self.picture)
        self.side.setObjectName('side')
        self.side.move(1, 1)
        self.side.hide()
        self.told = QtWidgets.QWidget()
        self.told.setAttribute(QtCore.Qt.WA_TranslucentBackground)
        self.told.setStyleSheet('background: transparent;')
        words = QtWidgets.QVBoxLayout(self.told)
        words.setContentsMargins(0, 0, 0, 0)
        words.setSpacing(0)
        self.title = QtWidgets.QLabel()
        self.title.setObjectName('title')
        words.addWidget(self.title)
        self.lines = [QtWidgets.QLabel() for _ in range(3)]
        for line in self.lines:
            words.addWidget(line)
        row.addWidget(self.told, 1)
        self._thumbnail = None

    def tell(self, title, lines, tip):
        for label, words in zip([self.title] + self.lines, [title] + (list(lines) + ['', '', ''])[:3]):
            if label.text() != words:
                label.setText(words)
        self.setToolTip(tip)

    def letter(self, side, empty=False):
        """'a', 'b' or '' for neither. empty: there is no picture for it yet."""
        self.side.setVisible(bool(side))
        if side:
            self.side.setText(side.upper())
            style.restate(self.side, 'empty' if empty else '')
            self.side.adjustSize()

    def show_picture(self, image):
        """A thumbnail (thumbnail, quick), or None for none."""
        if image is self._thumbnail:
            return
        self._thumbnail = image
        if image is None:
            self.picture.clear()
            return
        seen = QtGui.QPixmap.fromImage(image)
        seen.setDevicePixelRatio(2.0)
        self.picture.setPixmap(seen)


class Card(Plate):
    """One render in the history: a click looks at it, the right-click menu sets it as A or as B."""

    def __init__(self, board, take):
        super().__init__()
        self.board, self.take = board, take
        self.setFixedWidth(self.WIDTH)

    def show_as(self, side, seen):
        """What there is to say of the render now. side: 'a', 'b' or '' for neither. seen: whether the picture shows it."""
        self.letter(side)
        style.restate(self, 'chosen' if seen else '')
        self.tell(str(self.take.number), self.take.lines(), self.take.tip() + '\nClick to look at it. Right-click to set it as A or B.')
        if self.take.thumbnail is not None:
            self.show_picture(self.take.thumbnail)

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self.board.look(self.take)
            event.accept()

    def contextMenuEvent(self, event):
        self.board.card_menu(self.take).exec_(event.globalPos())


class Slot(Plate):
    """A or B, in the section of what is compared: a click looks at it."""
    TIPS = {'a': 'A, the render compared with: the one before B, unless you set another. Right-click a render in the history to set it.\n'
                 'Click to look at it, and again for B. Key: A, with the pointer over the picture.',
            'b': 'B: the newest picture, unless you set another. Right-click a render in the history to set it.\n'
                 'Click to look at it. Key: B, with the pointer over the picture.'}

    def __init__(self, board, side):
        super().__init__()
        self.board, self.which = board, side
        # In a narrow window its words go before the history does.
        self.setMinimumWidth(THUMBNAIL.width() + 12)
        self.setMaximumWidth(self.WIDTH)
        self.told.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        self.letter(side, True)

    def sizeHint(self):
        return QtCore.QSize(self.WIDTH, self.HEIGHT)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.told.setVisible(self.width() >= THUMBNAIL.width() + 70)

    def show_as(self, take, name, seen, image=None, lines=()):
        """take: the render that stands here, or None, with the window's own picture (image) and what there is to say of it."""
        there = take is not None or image is not None
        self.letter(self.which, not there)
        style.restate(self, 'chosen' if seen and there else '')
        self.tell(name[:1].upper() + name[1:], take.lines() if take is not None else lines, (take.tip() + '\n\n' if take is not None else '') + self.TIPS[self.which])
        self.show_picture(take.thumbnail if take is not None else image)

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self.board.slot_clicked(self.which)
            event.accept()

    def contextMenuEvent(self, event):
        take = self.board.side(self.which)
        if take is not None:
            self.board.card_menu(take).exec_(event.globalPos())


class Cards(QtWidgets.QScrollArea):
    """The cards, oldest first, moved along with the wheel."""

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.setFixedHeight(Plate.HEIGHT + 12)
        self.setMinimumWidth(Plate.WIDTH // 2)
        inside = QtWidgets.QWidget()
        self.row = QtWidgets.QHBoxLayout(inside)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(6)
        self.row.setAlignment(QtCore.Qt.AlignTop)
        self.empty = QtWidgets.QLabel('Each render you finish is kept here, to compare with the next.')
        self.empty.setObjectName('hint')
        self.empty.setFixedHeight(Plate.HEIGHT)
        self.row.addWidget(self.empty)
        self.row.addStretch(1)
        self.setWidget(inside)
        self.cards = []
        self.horizontalScrollBar().rangeChanged.connect(self._widened)
        self._follow = False

    def show_takes(self, board, kept, sides, seen):
        """kept: the takes there are, oldest first. sides: {'a': take, 'b': take}. seen: those the picture shows."""
        for card in [card for card in self.cards if card.take not in kept]:
            self.cards.remove(card)
            self.row.removeWidget(card)
            card.hide()
            card.deleteLater()
        known = [card.take for card in self.cards]
        for take in kept:
            if take not in known:
                card = Card(board, take)
                self.cards.append(card)
                self.row.insertWidget(self.row.count() - 1, card)
                self._follow = True
        self.empty.setVisible(not kept)
        for card in self.cards:
            card.show_as(next((side for side in 'ab' if sides.get(side) is card.take), ''), any(take is card.take for take in seen))

    def _widened(self, least, most):
        if self._follow:
            # The newest in view, once there is room for it.
            self._follow = False
            self.horizontalScrollBar().setValue(most)

    def wheelEvent(self, event):
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - (event.angleDelta().y() or event.angleDelta().x()))
        event.accept()


class Differences(QtWidgets.QWidget):
    """What is recommended for a render, and what A and B differ in, at the right of the picture."""
    WIDTH = 306

    def __init__(self, board):
        super().__init__()
        self.board = board
        self.listed = None
        self.setFixedWidth(self.WIDTH)
        dress(self)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 6, 8)
        layout.setSpacing(6)
        title = QtWidgets.QLabel('Diagnostics')
        title.setObjectName('title')
        layout.addWidget(title)
        self.area = QtWidgets.QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        layout.addWidget(self.area, 1)
        foot = QtWidgets.QHBoxLayout()
        foot.setSpacing(6)
        self.back = {}
        for side in 'ab':
            button = QtWidgets.QPushButton('Use %s\'s Settings' % side.upper())
            button.setFocusPolicy(QtCore.Qt.NoFocus)
            button.clicked.connect(functools.partial(self._bring, side))
            self.back[side] = button
            foot.addWidget(button)
        layout.addLayout(foot)

    def _bring(self, side, checked=False):
        self.board.bring_back(self.board.side(side))

    def _label(self, words, name='', tip='', right=False):
        label = QtWidgets.QLabel(words)
        label.setObjectName(name)
        label.setWordWrap(True)
        label.setToolTip(tip)
        label.setAlignment(QtCore.Qt.AlignTop | (QtCore.Qt.AlignRight if right else QtCore.Qt.AlignLeft))
        return label

    def show_two(self, one, other, names, advised):
        """one, other: the takes on the two sides, or None. names: what each is called. advised: what is recommended
        (Board.advised)."""
        self.offer(one, other)
        two = one is not None and other is not None
        settings, results = takes.rows(one, other) if two else ((), ())
        changed = takes.changed_parts(one, other) if two else ()
        trouble = [take.trouble for take in (one, other) if take.trouble][:1] if two else ()
        # Where they are noisy, one scale for both.
        spotted = [(side, take) for side, take in (('A', one), ('B', other)) if take is not None and take.spots is not None]
        subject, denoised = advised[:2]
        if subject is not None and subject.spots is not None and all(take is not subject for _, take in spotted):
            spotted = [('', subject)]
        noise = advice.aim(subject, denoised) if spotted and subject is not None and subject.engine in ('xpu2', 'moonray') else advice.DENOISED if denoised else advice.CLEAN
        listed = (two, settings, results, changed, trouble, names, advised, spotted, noise)
        if listed == self.listed:
            return
        self.listed = listed
        whole = QtWidgets.QWidget()
        parts = QtWidgets.QVBoxLayout(whole)
        parts.setContentsMargins(0, 0, 0, 0)
        parts.setSpacing(9)
        self.advised = advice_view.recommended(self.board, advised)
        parts.addWidget(self.advised)
        inside = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(inside)
        grid.setContentsMargins(0, 0, 6, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(5)
        grid.setColumnStretch(0, 1)
        for column, least in enumerate((104, 74, 74)):
            grid.setColumnMinimumWidth(column, least)
        place = 0

        def line():
            rule = QtWidgets.QFrame()
            rule.setObjectName('line')
            rule.setFixedHeight(1)
            return rule
        parts.addWidget(line())
        parts.addWidget(inside)
        self.maps = None
        if spotted:
            parts.addWidget(line())
            self.maps = advice_view.maps(spotted, noise)
            parts.addWidget(self.maps)
        parts.addStretch(1)
        if not two:
            grid.addWidget(self._label('Two pictures are compared here: finish a render, change something and render again.', 'hint'), 0, 0, 1, 3)
            place = 1
        else:
            for column, (side, name) in enumerate(zip('AB', names)):
                grid.addWidget(self._label('<b>%s</b>&nbsp; %s' % (side, name), 'head'), 0, column + 1)
            grid.addWidget(line(), 1, 0, 1, 3)
            place = 2
            for part in (settings, results):
                for name, first, second, better, tip in part:
                    grid.addWidget(self._label(name, '', tip), place, 0)
                    for column, words in enumerate((first, second)):
                        named = 'better' if better == column else 'other' if part is settings and column else 'first'
                        grid.addWidget(self._label(words, named, tip), place, column + 1)
                    place += 1
                if part is settings:
                    if not settings:
                        grid.addWidget(self._label('The same render settings.', 'hint'), place, 0, 1, 3)
                        place += 1
                    grid.addWidget(line(), place, 0, 1, 3)
                    place += 1
            if changed:
                grid.addWidget(self._label('Changed in the scene as well: %s.' % takes.listed(changed), 'hint'), place, 0, 1, 3)
                place += 1
            if trouble:
                grid.addWidget(self._label(trouble[0], 'hint'), place, 0, 1, 3)
                place += 1
        held = self.area.verticalScrollBar().value()
        self.area.setWidget(whole)
        self.area.verticalScrollBar().setValue(held)

    def offer(self, one, other):
        """The two buttons, each where its take's settings are not the scene's already."""
        stored = self.board.panel._settings_values_stored()
        chosen = self.board.panel.preview_engine.currentData()
        for side, take in (('a', one), ('b', other)):
            button, changed = self.back[side], self.board.would_change(take, stored)
            button.setEnabled(bool(changed))
            if changed:
                said = ['%s: %s, now %s' % (name, then, now) for name, now, then in changed]
                if len(said) > 14:
                    said[14:] = ['and %d more' % (len(said) - 14)]
                engine = 'moonray' if take.engine == 'xpu2' else take.engine
                if engine != chosen:
                    said.append('The renderer stays as it is chosen above: this one was rendered by %s.' % take.name)
                button.setToolTip('Put the settings of this render into the scene:\n' + '\n'.join(said))
            else:
                button.setToolTip('The scene has these settings already.' if take is not None and take.settings else 'There is no render here yet.')

    def enterEvent(self, event):
        # The scene's settings, or the renderer, may have been changed since.
        self.board.refresh()


# Those of the preview windows that are open.
BOARDS = []


class Board(QtCore.QObject):
    """The takes of one preview window: what is compared, how, and what its renders add."""

    def __init__(self, panel):
        super().__init__(panel)
        BOARDS.append(self)
        self.panel = panel
        self.preview = panel.preview
        self.scene = None
        self.opened = False
        self.mode = 'b'
        self.a = self.b = None          # the takes set as them; None: the one before B, and the window's own picture
        self.looked = None              # one of the history looked at by itself, whatever is compared
        self.own = None                 # the take whose picture the window holds
        self.aim = None                 # whether settings are recommended for a denoised picture; None: as the render is
        self.trial = None               # what is being tried: (the take it was recommended for, the advice)
        self.begun = None               # what the render under way was begun with
        self.spent = (0.0, 0.0)         # how long it took until it was stopped by hand, as Renderer.took
        self.collecting = None
        self.folders = set()            # where the takes' pictures were, when last looked
        self.measured = []              # (take, thread, processes) of the noise being worked out
        self.pictures = Pictures(panel.renderer.buffers)
        self.pictures.ready.connect(self.refresh)
        self.strip = self._strip()
        self.differences = Differences(self)
        self.strip.hide()
        self.differences.hide()
        self.later = QtCore.QTimer(self)
        self.later.setSingleShot(True)
        self.later.setInterval(0)
        self.later.timeout.connect(self.refresh)
        # The window's own picture small, as B, while it is another from one moment to the next.
        self.fresh = QtCore.QTimer(self)
        self.fresh.setSingleShot(True)
        self.fresh.setInterval(400)
        self.fresh.timeout.connect(self._show_slots)
        self.watch = QtCore.QTimer(self)
        self.watch.setInterval(120)
        self.watch.timeout.connect(self._look)
        takes.STORE.listeners.append(self._told)
        buffers = panel.renderer.buffers
        buffers.selected.connect(self._told)
        buffers.image_object.connect(self._own_seen)
        buffers.image_ready.connect(self._own_seen)
        panel.installEventFilter(self)
        try:
            self.preview.compare.set_gain(int(panel.preferences.get('takes/gain')))
        except (TypeError, ValueError):
            pass
        _start()

    # ---- the strip

    def _strip(self):
        strip = QtWidgets.QWidget()
        dress(strip)
        whole = QtWidgets.QHBoxLayout(strip)
        whole.setContentsMargins(8, 6, 8, 2)
        whole.setSpacing(10)

        def part(name, stretch):
            """A part of the strip: its heading's row, and what is under it."""
            column = QtWidgets.QVBoxLayout()
            column.setSpacing(6)
            whole.addLayout(column, stretch)
            row = QtWidgets.QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(4)
            column.addLayout(row)
            title = QtWidgets.QLabel(name)
            title.setObjectName('title')
            row.addWidget(title)
            row.addSpacing(8)
            return column, row
        # The renders, at the left.
        column, row = part('History', 1)
        self.note = QtWidgets.QLabel()
        self.note.setObjectName('hint')
        self.note.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        row.addWidget(self.note, 1)
        self.keep_button = QtWidgets.QPushButton('Keep Picture')
        self.keep_button.setFocusPolicy(QtCore.Qt.NoFocus)
        self.keep_button.setToolTip('Finished renders are kept by themselves. This keeps the picture as it is now: of realtime, or of a render that is under way or was stopped.')
        self.keep_button.clicked.connect(lambda checked=False: self.keep())
        row.addWidget(self.keep_button)
        self.clear_button = QtWidgets.QPushButton('Remove Others')
        self.clear_button.setFocusPolicy(QtCore.Qt.NoFocus)
        self.clear_button.setToolTip('Remove every render from the History but A and B. This cannot be undone.')
        self.clear_button.clicked.connect(lambda checked=False: self.remove(*self.others()))
        row.addWidget(self.clear_button)
        self.cards = Cards()
        column.addWidget(self.cards)
        rule = QtWidgets.QFrame()
        rule.setObjectName('line')
        rule.setFixedWidth(1)
        whole.addWidget(rule)
        # The two compared, at the right, in a section of their own.
        column, row = part('Compare', 0)
        self.modes = {}
        for mode, words, tip in (('split', 'Split', 'A and B with a line between them. Drag the line to move it, or either of its ends to turn it (with Shift, in steps of 15 degrees).'),
                                 ('difference', 'Difference', 'How far A and B are apart: black where they are the same. The arrow chooses how many times over it is shown.')):
            button = QtWidgets.QToolButton()
            button.setObjectName('compare')
            button.setText(words)
            button.setCheckable(True)
            button.setFocusPolicy(QtCore.Qt.NoFocus)
            button.setToolTip(tip)
            button.setProperty('tip', tip)
            button.clicked.connect(functools.partial(self._mode_clicked, mode))
            self.modes[mode] = button
            row.addWidget(button)
        menu = self.gains = QtWidgets.QMenu(strip)
        group = self.gain_group = QtWidgets.QActionGroup(self)
        self.gain_actions = []
        for gain in GAINS:
            action = QtWidgets.QAction('x%d' % gain if gain > 1 else 'x1, as it is', self)
            action.setCheckable(True)
            action.setData(gain)
            group.addAction(action)
            menu.addAction(action)
            self.gain_actions.append(action)
        group.triggered.connect(self._gain_chosen)
        menu.aboutToShow.connect(lambda: [action.setChecked(action.data() == self.preview.compare.gain) for action in self.gain_actions])
        self.modes['difference'].setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        self.modes['difference'].setMenu(menu)
        row.addStretch(1)
        self.settings_button = QtWidgets.QToolButton()
        self.settings_button.setObjectName('compare')
        self.settings_button.setText('Diagnostics')
        self.settings_button.setCheckable(True)
        self.settings_button.setFocusPolicy(QtCore.Qt.NoFocus)
        self.settings_button.setToolTip('List beside the picture what A and B differ in: their settings, time and noise.')
        self.settings_button.setChecked(bool(self.panel.preferences.get('takes/settings')))
        self.settings_button.toggled.connect(self._settings_toggled)
        row.addWidget(self.settings_button)
        both = QtWidgets.QHBoxLayout()
        both.setSpacing(6)
        self.slots = {}
        for side in 'ab':
            slot = self.slots[side] = Slot(self, side)
            both.addWidget(slot, 1)
        column.addLayout(both)
        column.addStretch(1)
        return strip

    def room(self):
        """What the strip and the list beside the picture take of the window, as (across, down). A picture made to fit the window
        (panel._fit_width) is rendered as if they were put away: the renders of a history are all of one size."""
        across = 0 if self.differences.isHidden() else self.differences.width() + SPACING
        layout = self.panel.layout()
        return across, 0 if self.strip.isHidden() else self.strip.height() + (layout.spacing() if layout is not None else 0)

    def open(self, on):
        """The strip shown or put away, and with it whatever is compared."""
        self.opened = bool(on)
        if bool(self.panel.preferences.get('takes/open')) != self.opened:
            self.panel.preferences.set('takes/open', self.opened)
        self.strip.setVisible(self.opened)
        if not self.opened:
            self.mode, self.b, self.looked = 'b', None, None
        self.refresh()

    def _settings_toggled(self, on):
        self.panel.preferences.set('takes/settings', bool(on))
        self.refresh()

    def _gain_chosen(self, action):
        self.preview.compare.set_gain(action.data())
        self.panel.preferences.set('takes/gain', action.data())
        self.set_mode('difference')

    def _mode_clicked(self, mode, checked=False):
        # Clicked again: B, as it was before.
        self.set_mode('b' if mode == self.mode and self.looked is None else mode)

    def slot_clicked(self, side):
        if side == 'b' or self.side('a') is not None:
            self._mode_clicked(side)

    def set_mode(self, mode):
        self.mode, self.looked = mode, None
        self.refresh()

    def comparing(self):
        """Whether there are two pictures here to look at in turn."""
        return self.opened and self.side('a') is not None

    def key(self, event):
        """The keys A and B in the picture, taken before any shortcut of Modo's. Returns whether it was one of them."""
        if event.key() not in (QtCore.Qt.Key_A, QtCore.Qt.Key_B) or event.modifiers() != QtCore.Qt.NoModifier or not self.comparing():
            return False
        event.accept()
        if event.type() == QtCore.QEvent.KeyPress and not event.isAutoRepeat():
            self._mode_clicked('a' if event.key() == QtCore.Qt.Key_A else 'b')
        return True

    # ---- which two

    def sides(self):
        """(A, B): the takes on the two sides, None for none. B is None as well where the window's own picture is no take: a render
        under way, or realtime."""
        kept = takes.STORE.of(self.scene)
        other = self.b if self.b in kept else self.own if self.own in kept else None
        one = self.a if self.a in kept and self.a is not other else None
        if one is None and kept:
            before = kept[:kept.index(other)] if other is not None else kept
            one = before[-1] if before else next((take for take in kept if take is not other), None)
        return one, other

    def side(self, side):
        return self.sides()['ab'.index(side)]

    def others(self):
        """The renders that are neither A nor B."""
        sides = self.sides()
        return [take for take in takes.STORE.of(self.scene) if take not in sides]

    def look(self, take):
        """A card clicked: its render in the picture, and clicked again what was there before, B. What is compared stays."""
        self.looked = None if take is self.looked or take is self.side('b') else take
        self.mode = 'b'
        self.refresh()

    def choose(self, side, take):
        """A render set as A or as B; one that was set there is no longer. One that is on the other side changes places with what
        is on this one."""
        one, other = self.sides()
        if side == 'a':
            if take is other and take is not self.a:
                self.b = one if one is not self.own else None
            self.a = None if take is self.a else take
        else:
            if take is one:
                self.a = other
            self.b = None if take is self.b or take is self.own else take
        self.looked = None
        self.refresh()

    def seen(self):
        """The renders the picture shows now."""
        one, other = self.sides()
        if self.looked is not None:
            return [self.looked]
        mode = self.mode if one is not None else 'b'
        return [take for take in ((one,) if mode == 'a' else (other,) if mode == 'b' else (one, other)) if take is not None]

    def names(self):
        """What the two sides are called."""
        one, other = self.sides()
        begun, going = self.begun, self.panel._rendering
        now = 'this picture' if begun is None else 'realtime' if begun['following'] else 'draft' if begun['draft'] else 'rendering' if going else 'not kept' if begun.get('gone') else 'stopped'
        return ('render %d' % one.number if one is not None else '', 'render %d' % other.number if other is not None else now)

    # ---- shown

    def _told(self, *args):
        """Something is another now: a take, the window's buffer or view. Shown once what tells of it is done."""
        self.later.start()

    def refresh(self):
        """Everything as it now stands: the picture, the strip and the settings beside it."""
        panel = self.panel
        if panel.disposed:
            return
        folders = takes.STORE.folders()
        if self.folders - folders:
            # One let go of: its pictures go with it.
            panel.renderer.buffers._prune()
        self.folders = folders
        for take in takes.STORE.of(self.scene):
            take.held = take is self.a
            if take.thumbnail is None and take.frame is not None and take is not self.own:
                self.pictures.want(take, 'beauty', first=False)
        if not self.opened:
            self.preview.compare.set(None)
            self.differences.hide()
            return
        one, other = self.sides()
        kept = takes.STORE.of(self.scene)
        if self.looked not in kept:
            self.looked = None
        self._show_picture(one)
        self.cards.show_takes(self, kept, {'a': one, 'b': other}, self.seen())
        self._show_slots()
        for mode, button in self.modes.items():
            button.setEnabled(one is not None)
            button.setChecked(one is not None and self.looked is None and mode == self.mode)
            button.setToolTip(button.property('tip') if one is not None else 'There is one picture so far: render again to compare the two.')
        style.restate(self.modes['difference'], 'lit' if self.modes['difference'].isChecked() else '')
        self.keep_button.setEnabled(self.own is None and not self.preview.image.isNull())
        self.clear_button.setEnabled(bool(self.others()))
        shown = self.settings_shown()
        self.differences.setVisible(shown)
        if shown:
            self.differences.show_two(one, other if other is not None else self.pending(), self.names(), self.advised())

    def settings_shown(self):
        return self.opened and self.settings_button.isChecked() and self.panel.width() >= ROOM

    def _show_slots(self):
        """A and B in their section, small, the window's own picture as it is by now."""
        if self.panel.disposed or not self.opened:
            return
        one, other = self.sides()
        names, own = self.names(), self.preview.image
        mode = '' if self.looked is not None else self.mode if one is not None else 'b'
        self.slots['a'].show_as(one, names[0] or 'none yet', mode not in ('', 'b'))
        now = self.pending() if other is None else None
        self.slots['b'].show_as(other, names[1], mode not in ('', 'a'), None if other is not None or own.isNull() else quick(own), now.lines() if now is not None else ())

    def _show_picture(self, one):
        compare, other = self.preview.compare, self.side('b')
        if self.looked is not None:
            mode, names = 'one', ('', 'render %d' % self.looked.number)
            needed = {'b': self.looked if self.looked is not self.own else None}
        else:
            mode, names = self.mode if one is not None else 'b', self.names()
            needed = {'a': one if mode != 'b' else None, 'b': other if mode != 'a' and other is not self.own else None}
        put = needed['b']
        if mode in ('b', 'one') and put is None:
            compare.set(None)
            self.note.setText('')
            return
        key = self.panel.buffer.currentData()
        pictures, notes, waiting = {}, [], False
        for side, take in needed.items():
            if take is None:
                continue
            pictures[side] = self.pictures.get(take, key)
            if pictures[side] is None:
                if self.pictures.want(take, key):
                    waiting = True
                else:
                    notes.append('Render %d cannot be shown: %s' % (take.number, self.pictures.trouble(take, key)))
            elif self.pictures.buffer_of(take, key) != key:
                notes.append('Render %d has no %s: its %s is shown.' % (take.number, self.panel.buffer.currentText(), self._buffer_name(self.pictures.buffer_of(take, key))))
        self.note.setText('  '.join(notes))
        self.note.setToolTip('\n'.join(notes))
        if waiting:
            # What is shown stays until the other is made.
            return
        if put is not None and pictures.get('b') is None:
            compare.set(None)
            return
        if mode not in ('b', 'one') and pictures.get('a') is None:
            compare.set('b' if put is not None else None, None, pictures.get('b'), names)
            return
        compare.set(mode, pictures.get('a'), pictures.get('b'), names)

    def _buffer_name(self, key):
        buffers = self.panel.buffer
        place = buffers.findData(key)
        return buffers.itemText(place) if place >= 0 else str(key)

    def flat(self):
        """What the picture shows while something is compared, as one picture; None where it is the window's own."""
        return None if self.preview.compare.mode is None else self.preview.compare.flat()

    def _own_seen(self, *args):
        """The window's own picture came: its take's thumbnail, where it is the beauty."""
        take = self.own
        if take is None:
            if self.opened:
                self.keep_button.setEnabled(True)
                if not self.fresh.isActive():
                    self.fresh.start()
        elif take.thumbnail is None and take.frame is not None:
            if not take.frame['files']:
                # (Kept from memory: made from its own numbers.)
                self.pictures.want(take, 'beauty', first=False)
                return
            shown = self.panel.renderer.buffers.displayed or {}
            if shown.get('folder') != take.frame.get('folder'):
                return      # (not this one yet)
            if shown.get('key') == 'beauty':
                # (Once it is in the view: this hears of it in turn with the window.)
                QtCore.QTimer.singleShot(0, functools.partial(self._thumbnail_of_own, take))
            else:
                self.pictures.want(take, 'beauty', first=False)

    def _thumbnail_of_own(self, take):
        if self.panel.disposed or take.thumbnail is not None or take is not self.own or self.preview.image.isNull():
            return
        take.thumbnail = thumbnail(self.preview.image)
        self._told()

    # ---- a take's settings

    def would_change(self, take, stored=None):
        """What putting a take's settings into the scene (stored: its settings, where they are read already) would change,
        [(name, now, then)]."""
        if take is None or not take.settings:
            return []
        try:
            return takes.put_back(self.panel._settings_values_stored() if stored is None else stored, take)[1]
        except Exception:
            return []

    def bring_back(self, take):
        """A take's render settings put into the scene, as one step to undo."""
        if take is None or not take.settings:
            return
        changes, changed = takes.put_back(self.panel._settings_values_stored(), take)
        if not changes:
            self.panel.status.setText('The scene has these settings already.')
            return
        if self.panel._store(**changes):
            named = 'Render %d\'s settings' % take.number if take.number else 'These render settings'
            self.panel.status.setText('%s are in the scene (%d changed). Undo takes them out again.' % (named, len(changed)))
        self.refresh()

    # ---- what is recommended

    def subject(self):
        """The render that settings are recommended for: the one in the picture, or A while another is on its way."""
        one, other = self.sides()
        return self.looked or (one if self.mode == 'a' or other is None else other)

    def aim_at(self, denoised, checked=False):
        self.aim = denoised
        self.refresh()

    def advised(self):
        """What is recommended: (the render it is for, whether with a denoiser, [Advice], a sentence where there is none, why
        none can be tried now or '', what came of one that was tried or '')."""
        take = self.subject()
        if take is None:
            return None, False, [], 'What to set for a clean picture is said here once a render is finished.', '', ''
        denoised = self.aim if self.aim is not None else advice.denoises(take)
        found, note = take.advised[denoised] if take.advised else ([], 'The noise of this render is being worked out.')
        return take, denoised, found, note, self.refused(take) if found else '', advice.outcome(take.tried[0], take, take.tried[1]) if take.tried else ''

    def refused(self, take):
        """Why what is recommended for a render cannot be tried now, '' where it can."""
        panel = self.panel
        if panel.ipr_mode.isChecked() or panel._following:
            return 'Turn RT off to try this: finished renders are compared here.'
        if panel._rendering or getattr(panel, '_stopping', False) or panel._output_busy():
            return 'This can be tried once nothing is rendering.'
        chosen, name = self.rendered_by({'engine': panel.preview_engine.currentData() or 'moonray', 'following': False, 'values': take.settings}, False)
        return '' if chosen == take.engine else 'This was rendered by %s: choose it above to try this. %s is chosen now.' % (take.name, name)

    def try_it(self, take, found):
        """What is recommended for a render put into the scene with that render's settings, as one step to undo, and rendered."""
        panel, refused, kept = self.panel, self.refused(take), takes.STORE.of(self.scene)
        if refused or take not in kept:
            panel.status.setText(refused or 'This render is no longer in the History.')
            return
        stored = panel._settings_values_stored()
        held = advice.apply(dict(stored, **takes.put_back(stored, take)[0]), found)
        changes = {name: value for name, value in held.items() if name not in stored or stored[name] != value}
        if changes and not panel._store(**changes):
            return
        # A is what it is compared with: by itself, where that is the last one.
        self.trial, self.a = (take, found), None if take is kept[-1] else take
        panel.start_render()

    def card_menu(self, take):
        """A card's right-click menu."""
        menu = self.menu = QtWidgets.QMenu(self.strip)
        menu.setToolTipsVisible(True)
        self.menu_actions = []

        def entry(words, do, enabled=True, tip='', on=None):
            action = QtWidgets.QAction(words, menu)
            if on is not None:
                action.setCheckable(True)
                action.setChecked(on)
            action.triggered.connect(lambda checked=False: do())
            action.setEnabled(enabled)
            action.setToolTip(tip)
            menu.addAction(action)
            self.menu_actions.append(action)
        one, other = self.sides()
        entry('Set as A', lambda: self.choose('a', take), tip='The render the other is compared with: at the left of the line with Split.', on=take is one)
        entry('Set as B', lambda: self.choose('b', take), tip='The render that is compared with A: at the right of the line with Split.', on=take is other)
        menu.addSeparator()
        entry('Use Its Render Settings', lambda: self.bring_back(take), bool(self.would_change(take)), 'Put the settings of this render into the scene.')
        menu.addSeparator()
        entry('Remove from History', lambda: self.remove(take), tip='Let go of this render and its pictures.')
        entry('Remove All but A and B', lambda: self.remove(*self.others()), bool(self.others()), 'Let go of every other render and its pictures.')
        return menu

    def remove(self, *gone):
        """Renders taken out of the History, with their pictures. The window's own picture stays in it."""
        if self.own in gone and self.begun is not None:
            self.begun['gone'] = True
        self.own, self.a, self.b, self.looked = (None if held in gone else held for held in (self.own, self.a, self.b, self.looked))
        takes.STORE.remove(*gone)
        self.refresh()

    # ---- the window's renders

    def look_at_scene(self, identity):
        """The scene open in Modo now (scene_watch.identity): the takes shown are its own."""
        if identity != self.scene:
            self.scene, self.a, self.b, self.looked, self.mode = identity, None, None, None, 'b'
            if self.own is not None and self.own.scene != identity:
                self.own = None
            self._told()

    def began(self, scene, values, output=None, by_itself=False, resumed=False):
        """A render was handed to the renderer: the window's own picture is no take's from now on. by_itself: the same scene again,
        for finer meshes or textures, with nobody asking for it. resumed: one that was stopped goes on."""
        panel, was = self.panel, self.begun
        if not resumed:
            self.spent = (0.0, 0.0)
        self.collecting = None
        if output:
            self.begun = self.own = None
            self._told()
            return
        following = bool(panel._following)
        self.begun = {'scene': scene, 'values': values, 'following': following, 'draft': panel.draft.isChecked(), 'engine': panel.preview_engine.currentData() or 'moonray'}
        if (following and was is not None and was['following'] and self.own is None and (by_itself or (self.b is None and self.looked is None and self.mode != 'a'))
                and (not self.settings_shown() or (was['values'] == values and was['engine'] == self.begun['engine']))):
            # Realtime goes on, step by step: nothing here is another for it.
            return
        self.own = None
        self.look_at_scene(panel._scene_key())
        if not by_itself:
            # What is looked at is the new render, beside whatever it is being compared with.
            self.b = self.looked = None
            if self.mode == 'a':
                self.mode = 'b'
        takes.STORE.lighten(*_current())
        self._told()

    def turned(self):
        """Something renders now, or nothing any more: the picture under way is called by another name."""
        if self.begun is not None and not self.begun['following']:
            self._told()

    def rendered_by(self, begun, done):
        """The renderer of a render: (which, for its settings; its name). done: the one that made it, as XPU2 may have left the
        scene to MoonRay, and MoonRay's XPU to its processor path; else the one it is asked of."""
        from . import native
        panel, renderer, low = self.panel, self.panel.renderer, begun['engine'] == 'moonray_ls'
        if begun['engine'] == 'moonlightipr':
            return 'moonlightipr', 'MoonLightIPR'
        session = getattr(renderer, 'session', None)
        if done:
            xpu2 = bool(getattr(renderer, 'using_session', False) and getattr(session, 'xpu2_active', False))
        else:
            xpu2 = panel._xpu2_previews() and not getattr(session, 'xpu2_refused', None)
        if xpu2:
            rhea = begun['following'] and native.xpu2_rt_engine() == 'rhea' and not getattr(panel, '_through_glass', False)
            return 'xpu2', ('MoonRay LS, ' if low else '') + ('Rhea' if rhea else 'XPU2')
        if done:
            path = str(getattr(renderer, 'backend_known', '')).split(' ')[0]
        else:
            path = {'xpu': 'XPU', 'vectorized': 'Vector', 'scalar': 'Scalar'}.get(begun['values'].get('execution_mode'))
        return 'moonray_ls' if low else 'moonray', ('MoonRay LS' if low else 'MoonRay') + ((', ' if low else ' ') + path if path in ('XPU', 'Vector', 'Scalar') else '')

    def _facts(self, begun, snapshot, done):
        """What a take says of how its picture was made."""
        engine, name = self.rendered_by(begun, done)
        renderer = self.panel.renderer
        given = getattr(renderer, 'moonlightipr_gathering', None) if engine == 'moonlightipr' else None
        # (MoonRay LS samples as it was cut down to, whichever renders it.)
        how = takes.sampling('moonray' if engine == 'xpu2' and snapshot.get('_ipr') else engine, begun['values'], snapshot, given, begun['following'])
        if name == 'Rhea':
            # (It has no samples of a render's kind: a light cache, and one path a pixel.)
            how = ('Realtime', takes.UNKNOWN, takes.UNKNOWN)
        return engine, {'name': name, 'sampling': how}

    def pending(self):
        """What the render under way, or realtime, is made with: a take that is none yet, for its settings to be listed."""
        if self.begun is None or self.own is not None:
            return None
        engine, facts = self._facts(self.begun, self.begun['scene'], False)
        return takes.Take(0, self.scene, None, engine, self.begun['values'], size=self._size(None), **facts)

    def finished(self, stopped=False):
        """A render ended with its picture whole: it is a take. Not one that was stopped by hand, nor realtime, a draft, an
        animation or a playblast."""
        panel, begun = self.panel, self.begun
        if stopped:
            self.spent = tuple(before + (more or 0.0) for before, more in zip(self.spent, panel.renderer.took))
        if (stopped or begun is None or begun['following'] or begun['draft'] or panel._following or panel._playblasting() is not None
                or (panel.sequence is not None and panel.sequence.running)):
            self._told()
            return
        renderer = panel.renderer
        if getattr(renderer, 'using_moonlightipr', False):
            # Its last picture may still be on its way to the screen, and its numbers are in memory alone.
            self.collecting = [renderer.moonlightipr_serial, 0]
            self.watch.start()
            return
        frame = renderer.buffers.frame
        if frame is None or frame.get('partial') or takes.STORE.holds(frame):
            return
        self._take(frame)

    def settle(self):
        """The next render is about to begin: one of MoonLightIPR's that ended a moment ago is kept as it stands, before its pictures
        go."""
        if self.collecting is not None:
            self._collect(now=True)

    def _collect(self, now=False):
        """MoonLightIPR's last picture, taken once the screen has it (now: whether it has or not)."""
        renderer, cache = self.panel.renderer, self.panel.renderer.buffers
        serial, looked = self.collecting
        if serial != renderer.moonlightipr_serial or self.begun is None:
            self.collecting = None
            return
        self.collecting[1] += 1
        if (cache.busy() or cache.held_memory is not None or renderer.moonlightipr_frame is not None) and looked < 50 and not now:
            return
        self.collecting = None
        frame, drawn = self._in_memory()
        if frame is not None:
            said = getattr(getattr(renderer, 'moonlightipr', None), 'samples_now', None)
            self._take(frame, drawn=drawn, samples=float(said[1]) if said and said[0] == serial else None)

    def _in_memory(self):
        """The pictures the window holds in memory, as frames of their own: (frame, the picture that came drawn)."""
        renderer, cache = self.panel.renderer, self.panel.renderer.buffers
        numbers, last = {}, None
        for key, held in list(cache.progressive_frames.items()):
            last = held
            for name, picture in held.get('linear', {}).items():
                if name == key or name not in cache.progressive_frames:
                    numbers[name] = tuple(picture)
        if (getattr(renderer, 'using_moonlightipr', False) and 'beauty' in numbers and getattr(renderer, 'moonlightipr_denoises', False)
                and getattr(renderer, 'moonlightipr_beauty_denoised', False)):
            # Its denoised picture comes under the beauty's name.
            numbers['denoised_beauty'] = numbers.pop('beauty')
        snapshot = (last or cache.displayed or {}).get('snapshot') or (renderer.active or {}).get('snapshot')
        drawn = (cache.key, self.preview.image.copy()) if cache.ready_shown and cache.key not in numbers and not self.preview.image.isNull() else None
        if snapshot is None or (not numbers and drawn is None):
            return None, None
        runtime = (last or {}).get('runtime') or renderer.active['runtime']
        return {'folder': takes.STORE.root() / uuid.uuid4().hex, 'files': {}, 'linear': numbers, 'runtime': Path(runtime), 'snapshot': snapshot,
                'backend': renderer.backend_status, 'partial': False}, drawn

    def keep(self):
        """The picture as it is now, kept as a take."""
        panel, cache = self.panel, self.panel.renderer.buffers
        if self.preview.image.isNull():
            panel.status.setText('Render a preview first.')
            return
        if self.own is not None and not panel._rendering:
            panel.status.setText('This picture is in the History already, as render %d.' % self.own.number)
            return
        if self.begun is None or self.begun['draft']:
            panel.status.setText('A draft or an output render is not kept in the History.')
            return
        shown, frame, drawn, samples = cache.displayed or {}, cache.frame, None, None
        if not cache.progressive_frames and not cache.ready_shown and frame is not None and shown.get('folder') == frame.get('folder'):
            if takes.STORE.holds(frame):
                panel.status.setText('This picture is kept already.')
                return
        else:
            frame, drawn = self._in_memory()
        if frame is None:
            panel.status.setText('This picture cannot be kept: it is still on its way.')
            return
        renderer = panel.renderer
        if getattr(renderer, 'using_moonlightipr', False):
            said = getattr(getattr(renderer, 'moonlightipr', None), 'samples_now', None)
            samples = float(said[1]) if said and said[0] == renderer.moonlightipr_serial else None
        take = self._take(frame, drawn=drawn, samples=samples, by_hand=True)
        if not self.opened:
            panel.status.setText('Kept as render %d: History shows it.' % take.number)

    def _size(self, frame):
        """The size of a render's pictures, or None: as they are in memory, else as they were asked for."""
        active = self.panel.renderer.active or {}
        size = next((tuple(held[:2]) for held in ((frame or {}).get('linear') or {}).values()), None) or (active.get('width'), active.get('height'))
        return size if all(size) else None

    def _take(self, frame, drawn=None, samples=None, by_hand=False):
        panel, begun, renderer = self.panel, self.begun, self.panel.renderer
        snapshot = frame['snapshot']
        engine, facts = self._facts(begun, snapshot, True)
        seconds, whole = (None, None) if by_hand or renderer.took[0] is None else (before + more for before, more in zip(self.spent, renderer.took))
        if by_hand and not panel._rendering and not begun['following'] and self.spent[0]:
            # (One that was stopped: until then.)
            seconds, whole = self.spent
        from . import scene_watch
        try:
            import modo
            key = scene_watch.key(modo.Scene().scene)
        except Exception:
            key = None
        take = takes.STORE.add(self.scene, frame, engine, begun['values'], key=key, size=self._size(frame), seconds=seconds, whole=whole, samples=samples,
                               drawn=drawn, by_hand=by_hand, **facts)
        trial, self.trial = self.trial, None
        if trial is not None and not begun['following'] and trial[0] in takes.STORE.of(self.scene) and advice.made_with(take, trial[1]):
            take.tried = trial
        if not frame['files'] and (panel.buffer.currentData() == 'beauty' or not frame['linear']) and not self.preview.image.isNull():
            # (Kept from memory: what the window shows is it.)
            take.thumbnail = thumbnail(self.preview.image)
        if not (by_hand and (panel._rendering or panel._following)):
            # (Else the picture goes on, and is this take's no longer than now.)
            self.own = take
            self._own_seen()
        self._measure(take)
        self.refresh()
        return take

    # ---- what is worked out of a take, on a thread

    def _measure(self, take):
        take.measuring = bool(take.frame.get('readings'))
        processes = []
        current = any(take.frame is frame for frame in _current())
        thread = threading.Thread(target=_work_out, args=(take, dict(take.frame), take.frame, current, processes), name='MoonRay take', daemon=True)
        self.measured.append((take, thread, processes))
        thread.start()
        self.watch.start()

    def _look(self):
        """Whether MoonLightIPR's last picture is there, and what the threads have worked out."""
        if self.collecting is not None:
            self._collect()
        done = [held for held in self.measured if not held[1].is_alive()]
        if done:
            self.measured = [held for held in self.measured if held not in done]
            takes.STORE.weigh(next((take.free for take, _, _ in reversed(done) if take.free is not None), None))
            takes.STORE.tell()
        if not self.measured and self.collecting is None:
            self.watch.stop()

    def eventFilter(self, watched, event):
        if watched is self.panel and event.type() == QtCore.QEvent.Resize and self.opened and self.differences.isVisible() != self.settings_shown():
            self._told()
        return False

    def close(self):
        """The window closes: what is being worked out is given up, and its takes go on without it."""
        if self in BOARDS:
            BOARDS.remove(self)
        if self._told in takes.STORE.listeners:
            takes.STORE.listeners.remove(self._told)
        self.later.stop()
        self.fresh.stop()
        self.watch.stop()
        self.pictures.close()
        for take, thread, processes in self.measured:
            for process in processes:
                if process.poll() is None:
                    try:
                        process.kill()
                    except OSError:
                        pass
        for take, thread, processes in self.measured:
            thread.join(2)
        self.measured = []


def _current():
    """The frames the open preview windows show."""
    return [board.panel.renderer.buffers.frame for board in BOARDS if board.panel.renderer.buffers.frame is not None]


def _work_out(take, frame, kept, current, processes):
    """A take's noise and samples, what is recommended for it, what tells its scene from another's, and what it takes on the disk.
    Its frame is a copy: the window may let go of parts of the one kept."""
    from . import disk_room, hardware, native, render_noise
    import os
    import shutil
    readings = frame.get('readings')
    folder = Path(frame['folder'])
    if readings:
        made = folder / 'noise'
        try:
            made.mkdir()
            width, height = take.size
            found = render_noise.measure(frame['runtime'], frame['files']['beauty'], readings['file'], width, height, made,
                                         environment=native.environment(frame['runtime']), started=processes.append)
            take.samples = found['samples']
            if render_noise.tells_noise(readings['how'], frame['snapshot'], take.engine == 'xpu2'):
                take.noise, take.worst, take.spots = found['noise'], found['worst'], found['spots']
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            take.trouble = str(exc)
        finally:
            shutil.rmtree(str(made), ignore_errors=True)
            try:
                Path(readings['file']).unlink()
            except OSError:
                pass
            kept.pop('readings', None)
            take.measuring = False
    try:
        take.lights = takes.lights(frame['snapshot'])
        take.advised = {aim: advice.recommend(take, aim, hardware.denoiser(), os.cpu_count() or 0) for aim in (False, True)}
    except Exception as exc:
        take.advised = dict.fromkeys((False, True), ([], 'Nothing can be recommended for this render: %s' % exc))
    try:
        take.parts = takes.scene_parts(frame['snapshot'])
    except Exception:
        take.parts = {}
    try:
        if not current:
            takes.STORE.put_down(kept)
        take.bytes = sum(path.stat().st_size for path in folder.iterdir() if path.is_file()) if folder.is_dir() else 0
        take.free = disk_room.free(str(folder))
    except OSError:
        pass


def erase():
    """Every render of the History let go of, of all scenes, and the pictures of each window but the one it shows (Preview Preferences >
    Erase Images). Returns the threads that delete them."""
    from .panel import live_panels
    panels = live_panels()
    for panel in panels:
        panel.takes.remove(*takes.STORE.of(panel.takes.scene))
    takes.STORE.remove(*list(takes.STORE.takes))
    for panel in panels:
        panel.renderer.buffers._prune()
    return [panel.renderer.buffers.removing for panel in panels if panel.renderer.buffers.removing is not None]


_started = []


def _start():
    """What the first window of this Modo sets going: what a Modo that ended badly left is cleared, a scene that is closed takes
    its takes with it, and so does Modo."""
    if _started:
        return
    _started.append(True)
    from . import disk_work, rdla, scene_watch
    disk_work.later(takes.clear_left)
    disk_work.later(rdla.clear_filter_inputs)

    def closed(key):
        # (Told while Modo destroys the scene: nothing of the window is touched until that is over.)
        QtCore.QTimer.singleShot(0, functools.partial(takes.STORE.closed, key))
    _started.append(closed)
    try:
        scene_watch.watch(closed)
    except Exception:
        pass
    application = QtCore.QCoreApplication.instance()
    if application is not None:
        application.aboutToQuit.connect(takes.STORE.clear)

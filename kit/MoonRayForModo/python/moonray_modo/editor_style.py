# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""How the kit's windows look: the MoonShine graph editor and the Compositor (dress), and the dialogs, questions and progress bars that
the MoonRay menu and those windows open (window, and box, prompt and progress for Qt's own): their colours, in one place, and the style
sheet they wear. Modo's own sheet gives every field and list a pale grey-blue ground with black text, whatever a widget's palette
says; one set on a window of ours is nearer its widgets than Modo's, and Qt takes the nearer one's word.

Nothing here needs Qt to be read: tests/test_editor_style.py measures how well each text stands out from what it is on.
tools/check_editor_look.py draws both editors without Modo, tools/check_dialog_look.py the dialogs."""
from pathlib import Path

IMAGES = Path(__file__).resolve().parents[2] / 'assets' / 'ui'

# ---- grounds, from the deepest up
CANVAS = '#1d1f23'          # the graph's own, with its grid
GRID_MINOR, GRID_MAJOR = '#24272c', '#2d3138'
GRID = 20                   # between two of its lines, which nodes settle on; every fifth is the stronger
CLOSEST = 8                 # pixels: with the view zoomed out until they would be nearer, only every fifth is drawn
FIELD = '#1b1d21'           # what a value is typed or chosen in
NODE_BODY = '#2a2d32'
PANEL = '#2b2e33'           # the bars, the lists and the settings round the canvas
BAND = '#383d44'            # a group's heading among the settings
BUTTON, HOVER, HELD = '#3a3f46', '#3f454d', '#4a515a'
LINE = '#17191c'            # between one part of a window and the next
NODE_EDGE = '#131518'
EDGE = '#434951'            # round a field

# ---- text, from the most to the least looked at
TEXT = '#eceef1'            # titles, and a value as it starts
TEXT_PORT = '#c9ced5'       # names: of a setting, an input, a node in the list
TEXT_DIM = '#a2a9b3'        # help and hints
TEXT_OFF = '#747b85'        # what cannot be used now
ACCENT = '#f5a623'          # what is selected or on
CHOSEN = '#4b4230'          # the ground of a chosen line
ON_LIGHT = '#15171a'        # text on the accent, and on a light colour
DONE = '#7d5a20'            # how far a bar has come, with its words on it

# ---- what became of something, in words
GOOD, WAITING, BAD = '#89ce94', '#e8c26a', '#f08a75'

# ---- a value's state (parameter_state)
EDITED = '#6fd3ea'          # changed from what it starts as
CONNECTED = '#a0a6af'       # not used: a wire gives the value
WIRED = '#8cc4ea'           # the name of an input with a wire

# ---- nodes: the heading, and the wire and dot, of each kind
HEADERS = {'map': '#335f7c', 'material': '#386b44', 'normal': '#615189', 'displacement': '#7a5c27', 'output': '#7a3f3f', 'matte': '#545e69', 'note': '#6d6230'}
COLORS = {'map': '#77bce8', 'material': '#89ce94', 'normal': '#c6a0e9', 'displacement': '#e4b367', 'output': '#e89a9a', 'matte': '#c8d2dc', 'note': '#d8c86a'}

_SHEET = '''
QWidget { color: %(TEXT_PORT)s; background-color: %(PANEL)s; }
QWidget:disabled { color: %(TEXT_OFF)s; }
QWidget:item:hover { color: %(TEXT)s; background-color: %(HOVER)s; }
QWidget:item:selected { color: %(TEXT)s; background-color: %(CHOSEN)s; }
QFrame { border: none; }

QLabel { background: transparent; padding: 0px; }
QLabel:disabled { color: %(TEXT_DIM)s; }
QLabel#title { color: %(TEXT)s; font-weight: bold; }
QLabel#help { border-top: 1px solid %(LINE)s; padding-top: 6px; }

QWidget#bar { border-bottom: 1px solid %(LINE)s; }
QWidget#foot { border-top: 1px solid %(LINE)s; }
QFrame#rule { background-color: %(EDGE)s; }
QSplitter::handle { background-color: %(LINE)s; image: none; margin: 0px; }
QSplitter::handle:horizontal { width: 1px; }
QSplitter::handle:vertical { height: 1px; }
QSplitter::handle:hover { background-color: %(ACCENT)s; }

QLineEdit, QAbstractSpinBox, QComboBox, QPlainTextEdit, QTextEdit {
    color: %(TEXT)s; background-color: %(FIELD)s; border: 1px solid %(EDGE)s; border-radius: 4px; margin: 0px;
    selection-color: %(ON_LIGHT)s; selection-background-color: %(ACCENT)s; }
QLineEdit { padding: 3px 6px; }
QAbstractSpinBox { padding: 2px 18px 2px 5px; }
QAbstractSpinBox[buttonSymbols="2"], QAbstractSpinBox[buttonSymbols="NoButtons"] { padding: 2px 2px 2px 4px; }
QComboBox { padding: 2px 4px 2px 6px; combobox-popup: 0; }
QLineEdit:hover, QAbstractSpinBox:hover, QComboBox:hover, QPlainTextEdit:hover { background-color: %(FIELD)s; border-color: #626a75; }
QLineEdit:focus, QAbstractSpinBox:focus, QComboBox:focus, QComboBox:on, QPlainTextEdit:focus { border-color: %(ACCENT)s; }
QLineEdit:disabled, QAbstractSpinBox:disabled, QComboBox:disabled { color: %(TEXT_OFF)s; background-color: %(PANEL)s; }
QLineEdit[frame="false"] { border: 1px solid %(EDGE)s; border-radius: 4px; }
QLineEdit[frame="false"]:hover { border-color: #626a75; }
QLineEdit[frame="false"]:focus { border-color: %(ACCENT)s; }

QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {
    subcontrol-origin: border; subcontrol-position: center right; width: 7px; height: 16px; border: none; background: transparent; }
QAbstractSpinBox::up-button { left: -3px; }
QAbstractSpinBox::down-button { left: -10px; }
QAbstractSpinBox::up-arrow { image: url("%(IMAGES)s/step-right.svg"); width: 7px; height: 9px; }
QAbstractSpinBox::down-arrow { image: url("%(IMAGES)s/step-left.svg"); width: 7px; height: 9px; }

QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: center right; width: 18px; border: none; background: transparent; }
QComboBox::down-arrow { image: url("%(IMAGES)s/chevron-down.svg"); width: 10px; height: 10px; }
QComboBox QAbstractItemView { color: %(TEXT_PORT)s; background-color: %(FIELD)s; border: 1px solid %(EDGE)s; border-radius: 0px; padding: 2px; outline: none; }
QComboBox QAbstractItemView::item { min-height: 20px; padding: 0px 6px; }
QComboBox::item:selected, QComboBox QAbstractItemView::item:selected { color: %(TEXT)s; background-color: %(CHOSEN)s; }

QAbstractSpinBox[moonray_state="edited"], QLineEdit[moonray_state="edited"], QComboBox[moonray_state="edited"], QCheckBox[moonray_state="edited"] {
    color: %(EDITED)s; }
QAbstractSpinBox[moonray_state="connected"], QLineEdit[moonray_state="connected"], QComboBox[moonray_state="connected"] {
    color: %(CONNECTED)s; background-color: %(PANEL)s; border-color: %(BUTTON)s; }
QCheckBox[moonray_state="connected"] { color: %(CONNECTED)s; }

QToolButton, QToolButton[autoRaise="true"] {
    color: %(TEXT_PORT)s; background-color: transparent; border: 1px solid transparent; border-radius: 4px; padding: 3px 8px; margin: 0px; }
QToolButton:hover { color: %(TEXT)s; background-color: %(HOVER)s; }
QToolButton:pressed, QToolButton:open, QToolButton:focus:pressed { color: %(TEXT)s; background-color: %(HELD)s; }
QToolButton:checked { color: %(ACCENT)s; background-color: %(CHOSEN)s; border-color: #7d5f28; }
QToolButton:disabled { color: %(TEXT_OFF)s; background-color: transparent; }
QToolButton#menu { padding-right: 20px; }
QToolButton#browse { background-color: %(BUTTON)s; border-color: %(EDGE)s; padding: 1px 6px; margin: 2px 0px; }
QToolButton#browse:hover { background-color: %(HELD)s; }
QToolButton#heading { color: %(TEXT)s; background-color: %(BAND)s; border: none; border-radius: 3px; padding: 0px 5px; margin: 4px 0px 2px 0px; font-weight: bold; }
QToolButton::menu-indicator, QPushButton::menu-indicator { image: url("%(IMAGES)s/chevron-down.svg"); subcontrol-origin: padding; subcontrol-position: center right; right: 7px; width: 9px; height: 9px; }

QPushButton { color: %(TEXT)s; background-color: %(BUTTON)s; border: 1px solid %(EDGE)s; border-radius: 4px; padding: 4px 14px; }
QPushButton:hover { background-color: %(HELD)s; }
QPushButton:pressed, QPushButton:focus:pressed { color: %(ON_LIGHT)s; background-color: %(ACCENT)s; }
QPushButton:disabled { color: %(TEXT_OFF)s; background-color: %(PANEL)s; }

QPushButton#menu { padding-right: 24px; }
/* The answer that Enter gives. */
QMessageBox QPushButton:default, QInputDialog QPushButton:default { border-color: %(ACCENT)s; }
QPushButton#lead:enabled { color: %(ON_LIGHT)s; background-color: %(ACCENT)s; border-color: %(ACCENT)s; }
QPushButton#lead:hover { background-color: #ffb84d; }
QPushButton#lead:pressed { background-color: #d98f16; }

QCheckBox { background: transparent; spacing: 6px; }
QCheckBox::indicator { width: 14px; height: 14px; background-color: %(FIELD)s; border: 1px solid %(EDGE)s; border-radius: 3px; image: none; }
QCheckBox::indicator:hover { background-color: %(FIELD)s; border-color: #626a75; }
QCheckBox::indicator:checked { background-color: %(ACCENT)s; border-color: %(ACCENT)s; image: url("%(IMAGES)s/tick.svg"); }
QCheckBox::indicator:disabled { background-color: %(PANEL)s; border-color: %(BUTTON)s; }

QRadioButton { background: transparent; spacing: 6px; }
QRadioButton::indicator, QRadioButton::indicator:unchecked {
    width: 14px; height: 14px; background-color: %(FIELD)s; border: 1px solid %(EDGE)s; border-radius: 8px; image: none; }
QRadioButton::indicator:hover { border-color: #626a75; }
QRadioButton::indicator:checked { border-color: %(ACCENT)s; background-color: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
    stop:0 %(ON_LIGHT)s, stop:0.38 %(ON_LIGHT)s, stop:0.5 %(ACCENT)s, stop:1 %(ACCENT)s); }
QRadioButton::indicator:disabled { background-color: %(PANEL)s; border-color: %(BUTTON)s; }

QProgressBar { color: %(TEXT)s; background-color: %(FIELD)s; border: 1px solid %(EDGE)s; border-radius: 4px; padding: 0px; min-height: 18px; text-align: center; }
QProgressBar::chunk { background-color: %(DONE)s; border-radius: 3px; margin: 0px; }

QTabWidget::pane { position: static; top: 0px; border-image: none; border: none; border-top: 1px solid %(LINE)s; padding: 0px; margin: 0px; }
QTabWidget::tab-bar { left: 0px; }
QTabBar { background: transparent; }
QTabBar::tab, QTabBar::tab:selected { border-image: none; background: transparent; border: none; border-bottom: 2px solid transparent; padding: 6px 12px; min-width: 24px; }
QTabBar::tab { color: %(TEXT_DIM)s; }
QTabBar::tab:hover { color: %(TEXT)s; }
QTabBar::tab:selected { color: %(TEXT)s; border-bottom-color: %(ACCENT)s; }

QSlider { background: transparent; }
QSlider:horizontal { height: 16px; }
QSlider::groove:horizontal { height: 4px; background: %(FIELD)s; border: none; border-radius: 2px; margin: 0px; }
QSlider::sub-page:horizontal { height: 4px; background: #9c7128; border: none; border-radius: 2px; margin: 0px; }
QSlider::handle:horizontal { width: 10px; height: 10px; background: %(TEXT_PORT)s; border: none; border-radius: 5px; margin: -3px 0px; padding: 0px; }
QSlider::handle:horizontal:hover { background: %(TEXT)s; }

QTreeView, QListView, QTableView { color: %(TEXT_PORT)s; background: %(PANEL)s; background-color: %(PANEL)s; alternate-background-color: %(PANEL)s;
    selection-color: %(TEXT)s; selection-background-color: %(CHOSEN)s; border: none; border-radius: 0px; outline: none; gridline-color: transparent; }
QTreeView::item { border: none; padding: 0px; }
QListView::item { border: none; padding: 2px 6px; min-height: 16px; }
QTreeView::branch { background: transparent; border-image: none; image: none; }
QTreeView::branch:has-children:closed { border-image: none; image: url("%(IMAGES)s/chevron-right.svg"); }
QTreeView::branch:has-children:open { border-image: none; image: url("%(IMAGES)s/chevron-down.svg"); }
QTableView::item { padding: 0px 4px; background-color: none; }
QTableView::item:hover { color: %(TEXT)s; background-color: none; }
QTableView::item:selected { color: %(TEXT)s; background-color: %(CHOSEN)s; }
QTableView QAbstractSpinBox, QTableView QComboBox, QTableView QLineEdit { margin: 2px 0px; }
QTreeView::indicator, QListView::indicator, QTableView::indicator {
    width: 14px; height: 14px; background-color: %(FIELD)s; border: 1px solid #626a75; border-radius: 3px; image: none; }
QTreeView::indicator:checked, QListView::indicator:checked, QTableView::indicator:checked {
    background-color: %(ACCENT)s; border-color: %(ACCENT)s; image: url("%(IMAGES)s/tick.svg"); }

QHeaderView { background-color: %(PANEL)s; border: none; }
QHeaderView::section { color: %(TEXT_DIM)s; background-color: %(BAND)s; border: none; border-right: 1px solid %(PANEL)s; padding: 4px 6px; }

QTableCornerButton::section { background-color: %(BAND)s; border: none; }

QScrollBar:vertical { width: 10px; background: transparent; border: none; margin: 0px; }
QScrollBar:horizontal { height: 10px; background: transparent; border: none; margin: 0px; }
QScrollBar::handle:vertical { width: 6px; min-height: 28px; background: %(HELD)s; border: none; border-radius: 3px; margin: 1px 2px; image: none; }
QScrollBar::handle:horizontal { height: 6px; min-width: 28px; background: %(HELD)s; border: none; border-radius: 3px; margin: 2px 1px; image: none; }
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover { background: #69717c; image: none; }

QMenu { color: %(TEXT_PORT)s; background-color: %(PANEL)s; border: 1px solid %(EDGE)s; padding: 4px; }
QMenu::item { background: transparent; border-radius: 3px; padding: 5px 26px 5px 24px; }
QMenu::item:exclusive, QMenu::item:non-exclusive { padding-left: 12px; }
QMenu::item:selected { color: %(TEXT)s; background-color: %(CHOSEN)s; }
QMenu::item:disabled { color: %(TEXT_OFF)s; }
QMenu::indicator { width: 12px; height: 12px; left: 5px; image: none; }
QMenu::indicator:checked { image: url("%(IMAGES)s/tick-menu.svg"); }
QMenu::right-arrow { image: url("%(IMAGES)s/chevron-right.svg"); width: 9px; height: 9px; right: 6px; }
QMenu::separator { height: 1px; background-color: %(EDGE)s; margin: 4px 8px; }

QToolTip { color: %(TEXT)s; background-color: %(BUTTON)s; border: 1px solid %(LINE)s; border-radius: 0px; padding: 3px 5px; }
QFrame#popup, QDialog#MoonRayColourPopup { border: 1px solid %(EDGE)s; }
QRubberBand { background-color: %(ACCENT)s; border: 1px solid %(ACCENT)s; }
'''
# What a dialog has besides: its lists stand by themselves, in a field of their own, and it says things in words.
_WINDOW = '''
QTreeView, QListView, QTableView { background: %(FIELD)s; background-color: %(FIELD)s; alternate-background-color: #212429; border: 1px solid %(EDGE)s; border-radius: 4px; }
QListView::item { padding: 3px 6px; }
QTreeView::item { padding: 3px 2px; }
QTabWidget QWidget#page { background: transparent; }
QScrollArea, QScrollArea > QWidget > QWidget#page { background: transparent; }
QLabel#note { color: %(TEXT_DIM)s; }
QLabel#section { color: %(TEXT)s; background-color: %(BAND)s; border-radius: 3px; padding: 4px 7px; font-weight: bold; }
QLabel#notice { color: #e9dcb4; background-color: #3a3426; border: 1px solid #5d512f; border-radius: 4px; padding: 7px 9px; }
QLabel#wrong { color: %(BAD)s; }
QLabel#good { color: %(GOOD)s; }
QPlainTextEdit#log { background-color: %(CANVAS)s; }
QMessageBox QLabel#qt_msgbox_label { color: %(TEXT)s; }
'''
_made = {}


def even_zoom(zoom, settle=round):
    """The zoom nearest to one (settle: math.floor for the one under it) at which the grid's lines fall on whole pixels, evenly:
    in steps of a twentieth for a grid of 20, and of a hundredth where only every fifth line is drawn."""
    steps = GRID if zoom * GRID >= CLOSEST else GRID * 5
    return settle(round(zoom * steps, 6)) / float(steps) or zoom


def sheet(dialog=False):
    """The style sheet, with the colours above and the images it names by their paths: an editor's, or a dialog's."""
    if dialog not in _made:
        named = {name: value for name, value in globals().items() if isinstance(value, str) and value.startswith('#')}
        _made[dialog] = (_SHEET + (_WINDOW if dialog else '')) % dict(named, IMAGES=IMAGES.as_posix())
    return _made[dialog]


def dress(widget):
    """Give a window, or a widget in one of Modo's, this look: itself and all that is made in it."""
    from PySide2 import QtCore
    # (A plain widget made in Python draws no ground of its own unless told to.)
    widget.setAttribute(QtCore.Qt.WA_StyledBackground)
    widget.setStyleSheet(sheet())


_FILTER = []


def _filter():
    """The class that lays a dialog's lists out again each time it is shown. One filled before it stood in the dialog has the lines as far
    apart as Modo's sheet has them, and Qt does not look again."""
    if not _FILTER:
        from PySide2 import QtCore, QtWidgets

        class Shown(QtCore.QObject):
            def eventFilter(self, shown, event):
                if event.type() == QtCore.QEvent.Show:
                    for view in shown.findChildren(QtWidgets.QAbstractItemView):
                        view.ensurePolished()
                        view.doItemsLayout()
                return False
        _FILTER.append(Shown)
    return _FILTER[0]


def window(widget, title=None, size=None):
    """Give a dialog of the kit's this look, and all that is made in it or opened from it."""
    from PySide2 import QtCore
    widget.setAttribute(QtCore.Qt.WA_StyledBackground)
    widget.setStyleSheet(sheet(True))
    widget.installEventFilter(_filter()(widget))
    if title is not None:
        widget.setWindowTitle(title)
    if size is not None:
        widget.resize(*size)
    return widget


def laid(widget, margins=(12, 12, 12, 12), spacing=8):
    """A dialog laid out as the editors are: the layout of its body, and the row of its foot, under a line, for its buttons."""
    from PySide2 import QtWidgets
    outer = QtWidgets.QVBoxLayout(widget)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    body = QtWidgets.QVBoxLayout()
    body.setContentsMargins(*margins)
    body.setSpacing(spacing)
    outer.addLayout(body, 1)
    held, foot = part('foot', (12, 8, 12, 8), 6)
    outer.addWidget(held)
    return body, foot


def page(margins=(12, 12, 12, 12), spacing=8):
    """A page of a dialog's that scrolls where the window is too low for it: (the scroll area, the layout of what is on it)."""
    from PySide2 import QtWidgets
    held, area = QtWidgets.QWidget(), QtWidgets.QScrollArea()
    held.setObjectName('page')
    body = QtWidgets.QVBoxLayout(held)
    body.setContentsMargins(*margins)
    body.setSpacing(spacing)
    area.setWidgetResizable(True)
    area.setWidget(held)
    return area, body


def form(layout=None):
    """Rows of a name and its field, in a dialog."""
    from PySide2 import QtCore, QtWidgets
    made = QtWidgets.QFormLayout()
    made.setContentsMargins(0, 0, 0, 0)
    made.setHorizontalSpacing(14)
    made.setVerticalSpacing(7)
    made.setLabelAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
    made.setFieldGrowthPolicy(QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
    if layout is not None:
        layout.addLayout(made)
    return made


def even(*forms):
    """The names in forms that stand under one another made as wide as the widest, so that all their fields start in one line."""
    from PySide2 import QtWidgets
    form, names = QtWidgets.QFormLayout, []
    for made in forms:
        held = [made.itemAt(at, form.LabelRole) for at in range(made.rowCount())]
        here = [item.widget() for item in held if item is not None and item.widget() is not None]
        if not here and made.rowCount() and made.itemAt(0, form.SpanningRole) is None:
            # (A form of boxes to tick alone has no names, and no column for them: an empty one keeps it.)
            here = [QtWidgets.QLabel()]
            made.setWidget(0, form.LabelRole, here[0])
        names += here
    wide = max((name.sizeHint().width() for name in names), default=0)
    for name in names:
        name.setMinimumWidth(wide)


def row(*parts):
    """A line of widgets side by side, for a form or a body: a word is a label, a number a stretch of that share."""
    from PySide2 import QtWidgets
    made = QtWidgets.QHBoxLayout()
    made.setContentsMargins(0, 0, 0, 0)
    made.setSpacing(6)
    for held in parts:
        if isinstance(held, int):
            made.addStretch(held)
        elif isinstance(held, tuple):
            made.addWidget(*held)
        else:
            made.addWidget(QtWidgets.QLabel(held) if isinstance(held, str) else held)
    return made


def words(text, kind='note'):
    """Words of a dialog's: 'note', what it is for or how something is used; 'section', the name of a group of its rows; 'notice',
    what is to be read before going on; 'good', 'wrong' or neither, 'said', what became of something. With a label in the place of the
    text, what that label's words are from now on."""
    from PySide2 import QtWidgets
    label = text if isinstance(text, QtWidgets.QLabel) else QtWidgets.QLabel(text)
    if label.objectName() != kind:
        label.setObjectName(kind)
        label.style().unpolish(label)
        label.style().polish(label)
    if kind != 'section':
        label.setWordWrap(True)
    return label


def leaf(margins=(12, 12, 12, 12), spacing=10):
    """A page of a dialog's that is as high as the window, for one with a list or a log on it that takes what room there is: (the
    page, the layout of what is on it)."""
    from PySide2 import QtWidgets
    held = QtWidgets.QWidget()
    held.setObjectName('page')
    body = QtWidgets.QVBoxLayout(held)
    body.setContentsMargins(*margins)
    body.setSpacing(spacing)
    return held, body


def table(held):
    """A table whose rows are things: chosen by the row, the names over its columns at the left, no numbers before the rows."""
    from PySide2 import QtCore, QtWidgets
    held.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
    held.verticalHeader().setVisible(False)
    held.horizontalHeader().setDefaultAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
    held.horizontalHeader().setHighlightSections(False)
    return held


def log(text=''):
    """A field of lines that are read, not written: a report or a renderer's log."""
    from PySide2 import QtWidgets
    held = QtWidgets.QPlainTextEdit(text)
    held.setObjectName('log')
    held.setReadOnly(True)
    return held


def closing(dialog, foot):
    """Close, at the right of the foot of a dialog that asks nothing."""
    from PySide2 import QtWidgets
    button = QtWidgets.QPushButton('Close')
    button.clicked.connect(dialog.accept)
    foot.addStretch(1)
    foot.addWidget(button)
    return button


def lead(button):
    """The button a dialog is there for: OK, Save, Render."""
    button.setObjectName('lead')
    return button


def answers(dialog, foot, called=None, accept=None):
    """A dialog's own two buttons at the right of its foot, as QDialogButtonBox has them: OK, called what it does, and Cancel.
    accept: what OK does, where that is not the dialog's own."""
    from PySide2 import QtWidgets
    made = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
    if called:
        made.button(QtWidgets.QDialogButtonBox.Ok).setText(called)
    lead(made.button(QtWidgets.QDialogButtonBox.Ok))
    made.accepted.connect(accept or dialog.accept)
    made.rejected.connect(dialog.reject)
    foot.addWidget(made, 1)
    return made


def box(icon, title, text, buttons=None, parent=None):
    """A question or a notice of Qt's in this look, for one opened from Modo or from the preview window: a QMessageBox, to be given
    more and executed. icon: 'Question', 'Information', 'Warning' or 'Critical'. (One whose parent wears the look has it by that.)"""
    from PySide2 import QtWidgets
    made = QtWidgets.QMessageBox(getattr(QtWidgets.QMessageBox, icon), title, text, QtWidgets.QMessageBox.NoButton if buttons is None else buttons, parent)
    return window(made)


def _shown():
    """Whether there are windows at all: not in Modo's command line."""
    try:
        from PySide2 import QtWidgets
    except ImportError:
        return False
    return QtWidgets.QApplication.instance() is not None


def say(title, text, icon='Information', parent=None):
    """Something said, with OK under it. Modo's command line has no window: there it goes into the log."""
    if not _shown():
        import lx
        lx.out('MoonRay: %s: %s' % (title, text))
        return
    from PySide2 import QtWidgets
    made = box(icon, title, text, QtWidgets.QMessageBox.Ok, parent)
    made.exec_()
    made.deleteLater()


def ask(title, text, yes='Yes', no='Cancel', icon='Question', parent=None, careful=False):
    """Whether the first of two answers was chosen, each called what it does. careful: Enter gives the second, for what cannot be
    taken back. Modo's command line has nobody to ask: no."""
    if not _shown():
        return False
    from PySide2 import QtWidgets
    made = box(icon, title, text, None, parent)
    chosen = made.addButton(yes, QtWidgets.QMessageBox.AcceptRole)
    kept = made.addButton(no, QtWidgets.QMessageBox.RejectRole)
    made.setDefaultButton(kept if careful else chosen)
    made.exec_()
    answer = made.clickedButton() is chosen
    made.deleteLater()
    return answer


def prompt(title, label, text='', parent=None):
    """A line of text asked for in this look: (the text, whether it was given), as QInputDialog.getText answers."""
    from PySide2 import QtWidgets
    asked = window(QtWidgets.QInputDialog(parent), title)
    asked.setLabelText(label)
    asked.setTextValue(text)
    given = asked.exec_() == QtWidgets.QDialog.Accepted
    return asked.textValue(), given


def progress(title, label, cancel='Cancel', most=0, parent=None):
    """A progress bar of Qt's in this look (a QProgressDialog), not shown yet."""
    from PySide2 import QtWidgets
    made = window(QtWidgets.QProgressDialog(label, cancel, 0, most, parent), title)
    made.setMinimumWidth(460)
    return made


def roomy(choices):
    """A list of choices (a QComboBox) that opens with the room the style sheet gives its lines, which Qt's own way of drawing
    one does not ask it for. Returns it."""
    from PySide2 import QtWidgets
    choices.setItemDelegate(QtWidgets.QStyledItemDelegate(choices))
    return choices


def restate(widget, state):
    """A field's text in the colour of its value's state, 'edited' or 'connected', '' for one as it starts. A field that has not
    been drawn yet takes it as it is first drawn."""
    from PySide2 import QtCore
    if (widget.property('moonray_state') or '') == state:
        return
    widget.setProperty('moonray_state', state)
    if widget.testAttribute(QtCore.Qt.WA_WState_Polished):
        style = widget.style()
        style.unpolish(widget)
        style.polish(widget)


def over(colour):
    """The colour of text that reads on a ground of this colour, '#rrggbb': the dark one or the light, whichever stands out more."""
    r, g, b = ((int(colour[i:i + 2], 16) / 255.0) ** 2.2 for i in (1, 3, 5))
    return ON_LIGHT if 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.18 else TEXT


def swatch(ground):
    """The style sheet of a button that shows a colour, '#rrggbb', or a ramp of them, as a style sheet writes it."""
    return 'QPushButton { background: %s; border: 1px solid %s; border-radius: 4px; padding: 0px; } QPushButton:hover { border-color: %s; }' % (ground, EDGE, TEXT_PORT)


def part(name, margins=(8, 5, 8, 5), spacing=4):
    """One of a window's bars: (the widget, its row). name: 'bar' over the canvas, 'foot' under it."""
    from PySide2 import QtWidgets
    held = QtWidgets.QWidget()
    held.setObjectName(name)
    row = QtWidgets.QHBoxLayout(held)
    row.setContentsMargins(*margins)
    row.setSpacing(spacing)
    return held, row


def rule():
    """An upright line between two groups of a bar's buttons."""
    from PySide2 import QtWidgets
    line = QtWidgets.QFrame()
    line.setObjectName('rule')
    line.setFixedSize(1, 16)
    return line


_pictures = {}


def heading(words):
    """A band that names a group among a table's rows, for the first cell of its row. (A widget of its own: Modo's sheet gives a
    table's cells a border, if only of no width, and Qt then draws none of the ground a cell is given.) Clicks go through it to
    the table."""
    from PySide2 import QtCore, QtWidgets
    band = QtWidgets.QToolButton()
    band.setObjectName('heading')
    band.setText(words)
    band.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
    band.setIconSize(QtCore.QSize(DOT, DOT))
    band.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
    band.setFocusPolicy(QtCore.Qt.NoFocus)
    unfold(band, True)
    return band


def unfold(band, opened):
    """A group's band, with its arrow down over the rows it has open, or to the right with them put away."""
    from PySide2 import QtGui
    name = 'chevron-down' if opened else 'chevron-right'
    if name not in _pictures:
        _pictures[name] = QtGui.QIcon(str(IMAGES / (name + '.svg')))
    band.setIcon(_pictures[name])


_dots = {}
DOT = 10


def dot(colour):
    """A node's kind as a small dot of its wires' colour, for a list of nodes."""
    from PySide2 import QtCore, QtGui
    if colour not in _dots:
        picture = QtGui.QPixmap(2 * DOT, 2 * DOT)
        picture.fill(QtCore.Qt.transparent)
        painter = QtGui.QPainter(picture)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor(colour))
        painter.drawEllipse(QtCore.QRectF(3, 3, 14, 14))
        painter.end()
        picture.setDevicePixelRatio(2.0)
        _dots[colour] = QtGui.QIcon(picture)
    return _dots[colour]


def node_list(tree):
    """The list of the nodes there are to add, down the left of a window, before it is filled."""
    from PySide2 import QtCore
    tree.setHeaderHidden(True)
    tree.setIndentation(14)
    tree.setIconSize(QtCore.QSize(DOT, DOT))
    tree.setUniformRowHeights(True)


def entry(parent, words, colour=None):
    """A line of that list: a node's, a dot of its wires' colour before it, or without a colour a group's heading."""
    from PySide2 import QtCore, QtGui, QtWidgets
    item = QtWidgets.QTreeWidgetItem(parent, [words])
    if colour is None:
        item.setForeground(0, QtGui.QBrush(QtGui.QColor(TEXT)))
    else:
        item.setIcon(0, dot(colour))
    # (Said, not left to be worked out: that is done for some lines before the window's style is on, and they came out lower.)
    item.setSizeHint(0, QtCore.QSize(0, QtWidgets.QApplication.fontMetrics().height() + 7))
    return item

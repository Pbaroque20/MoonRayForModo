# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""How long the render in the Diagnostics would take at another size: a scale to type or to drag, and the time it comes to (takes_view).

What is said is worked out by prediction; this only shows it."""
from PySide2 import QtCore, QtWidgets

from . import prediction
from .advice_view import label
from .scrub_field import ScrubSpinBox

SHEET = '''
QLabel#foretold { color: %(TEXT)s; font-size: 14px; font-weight: bold; }
'''
TIP = ('The size of the picture to ask for, by its width and height: 200 % is twice as wide and twice as high, four times the pixels. Type it, or drag it '
       'left and right. Nothing changes in the scene.')


class Another(QtWidgets.QWidget):
    """The scale, and what it comes to. held: where the scale is kept while the pane is made anew (Board.percent)."""

    def __init__(self, board, take, others):
        super().__init__()
        self.board, self.take, self.others = board, take, others
        column = QtWidgets.QVBoxLayout(self)
        column.setContentsMargins(0, 0, 6, 0)
        column.setSpacing(5)
        column.addWidget(label('Time at another size', 'head', wrapped=False))
        refused = prediction.refused(take)
        self.field = None
        if refused:
            column.addWidget(label(refused, 'hint'))
            return
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(8)
        field = self.field = ScrubSpinBox()
        field.setDecimals(0)
        field.setRange(prediction.LEAST, prediction.MOST)
        field.setSingleStep(5)
        field.setSuffix(' %')
        field.setKeyboardTracking(False)
        field.setValue(board.percent)
        field.setToolTip(TIP)
        field.setMinimumWidth(84)
        row.addWidget(field)
        self.size = label('', 'first', wrapped=False)
        self.size.setAlignment(QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft)
        row.addWidget(self.size, 1)
        column.addLayout(row)
        self.time = label('', 'foretold')
        self.between, self.source = label('', 'first'), label('', 'hint')
        for one in (self.time, self.between, self.source):
            column.addWidget(one)
        field.valueChanged.connect(self._asked)
        self._show()

    def _asked(self, percent):
        self.board.percent = percent
        self._show()

    def _show(self):
        found = prediction.at(self.take, self.field.value(), self.others)
        time, between, source = prediction.said(self.take, found)
        self.size.setText('%d x %d' % found.size)
        self.time.setText(time)
        self.between.setText(between)
        self.between.setVisible(bool(between))
        self.source.setText(source)


def told_by(take, others):
    """What the pane goes by to know whether this is as it was: the renders told from, and what is known of each."""
    if prediction.refused(take):
        return prediction.refused(take)
    return tuple((one.number, one.seconds, one.whole, one.size) for one in [take] + prediction.alike(take, others))

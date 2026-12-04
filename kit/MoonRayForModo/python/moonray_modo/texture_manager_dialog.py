# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR's Texture Manager window (moonlightipr_textures): each image of the scene, its size, and how large
MoonLightIPR's realtime preview is given it, one texture or many selected rows at once, with what the choices take of the
graphics card."""
import re
import subprocess
from pathlib import Path

from PySide2 import QtCore, QtWidgets

from . import moonlightipr_textures as mt

HDR = ('.exr', '.hdr', '.tx', '.pfm', '.tif', '.tiff')


def image_size(path, runtime=None):
    """(width, height, float) of an image file, read from its header by oiiotool; None where it cannot be read."""
    try:
        from . import native
        tool = native.tool('oiiotool.exe', runtime)
        out = subprocess.run([str(tool), '--info', str(path)], env=native.environment(tool.parent), stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, timeout=30,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout
        found = re.search(r'(\d+)\s*x\s*(\d+),\s*\d+\s+channel,\s*(\w+)', out)
        if not found:
            return None
        return int(found.group(1)), int(found.group(2)), found.group(3) in ('float', 'half', 'double')
    except Exception:
        return None


class TextureManager(QtWidgets.QDialog):
    """The scene's images (entries: [{'path', 'files'}]) and the sizes chosen for them (settings: moonlightipr's
    texture_sizes and texture_default). Accepted, .sizes and .default hold what was chosen."""
    COLUMNS = ('Texture', 'Image size', 'Preview size', 'Given at', 'Card memory')

    def __init__(self, entries, settings, preview_width, parent=None, runtime=None):
        super().__init__(parent)
        self.setWindowTitle('MoonLightIPR Texture Manager')
        self.resize(860, 520)
        self.preview_width = int(preview_width or 0)
        self.sizes = dict((settings or {}).get('texture_sizes') or {})
        self.default = (settings or {}).get('texture_default', 1024)
        self.rows = []
        for entry in entries:
            files = list(entry.get('files') or [])
            measured = image_size(files[0], runtime) if files else None
            self.rows.append({'key': mt.texture_key(entry['path']), 'path': entry['path'], 'tiles': max(1, len(files)),
                              'size': measured, 'missing': not files})
        layout = QtWidgets.QVBoxLayout(self)
        intro = QtWidgets.QLabel("How large each image is in MoonLightIPR's realtime preview. Larger is sharper up close and "
                                 "takes more of the graphics card. Render and Render Animation always use each image at its full size.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        top = QtWidgets.QHBoxLayout()
        top.addWidget(QtWidgets.QLabel('Default for all textures:'))
        self.default_box = QtWidgets.QComboBox()
        for value, label in mt.DEFAULTS:
            self.default_box.addItem(label, value)
        self.default_box.setCurrentIndex(max(0, self.default_box.findData(self.default)))
        self.default_box.setToolTip('1024 pixels on the longer side, or Fit to preview: the next power of two at least as '
                                    'wide as the preview (1024 to 4096). Textures set to Default follow it.')
        self.default_box.currentIndexChanged.connect(self._default_changed)
        top.addWidget(self.default_box)
        top.addStretch(1)
        layout.addLayout(top)
        self.table = QtWidgets.QTableWidget(len(self.rows), len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        # The image entries in black, the one under the pointer in yellow (the user, 2026-12-02): Modo's theme drew them
        # pale grey on the pale table, hard to read.
        self.table.setMouseTracking(True)
        self.table.setStyleSheet('QTableWidget::item { color: black; } QTableWidget::item:hover { color: #ffd400; }')
        self.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        for column in range(1, len(self.COLUMNS)):
            self.table.horizontalHeader().setSectionResizeMode(column, QtWidgets.QHeaderView.ResizeToContents)
        self.choices = []
        for i, row in enumerate(self.rows):
            name = QtWidgets.QTableWidgetItem(Path(row['path']).name + ('  (missing)' if row['missing'] else ''))
            name.setToolTip(row['path'])
            self.table.setItem(i, 0, name)
            size = row['size']
            text = '%d x %d' % size[:2] if size else '-'
            if row['tiles'] > 1:
                text += '  (%d tiles)' % row['tiles']
            self.table.setItem(i, 1, QtWidgets.QTableWidgetItem(text))
            box = QtWidgets.QComboBox()
            for value, label in mt.SIZES:
                box.addItem(label, value)
            box.setCurrentIndex(max(0, box.findData(self.sizes.get(row['key'], mt.DEFAULT))))
            box.currentIndexChanged.connect(lambda _=None, i=i: self._row_changed(i))
            self.table.setCellWidget(i, 2, box)
            self.choices.append(box)
            self.table.setItem(i, 3, QtWidgets.QTableWidgetItem(''))
            self.table.setItem(i, 4, QtWidgets.QTableWidgetItem(''))
        layout.addWidget(self.table, 1)
        batch = QtWidgets.QHBoxLayout()
        batch.addWidget(QtWidgets.QLabel('Set the selected rows to:'))
        self.batch_box = QtWidgets.QComboBox()
        for value, label in mt.SIZES:
            self.batch_box.addItem(label, value)
        batch.addWidget(self.batch_box)
        apply = QtWidgets.QPushButton('Apply to Selected')
        apply.clicked.connect(self._apply_selected)
        batch.addWidget(apply)
        batch.addStretch(1)
        self.total = QtWidgets.QLabel('')
        batch.addWidget(self.total)
        layout.addLayout(batch)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._refresh()

    def _default_changed(self):
        self.default = self.default_box.currentData()
        self._refresh()

    def _row_changed(self, i):
        # A change on a row that is among several selected sets them all (the user, 2026-12-01: "select several texture
        # rows and batch set an option").
        chosen = self.choices[i].currentData()
        selected = sorted({index.row() for index in self.table.selectionModel().selectedRows()})
        if i in selected and len(selected) > 1:
            self._set_rows(selected, chosen)
        self._refresh()

    def _apply_selected(self):
        selected = sorted({index.row() for index in self.table.selectionModel().selectedRows()})
        self._set_rows(selected, self.batch_box.currentData())
        self._refresh()

    def _set_rows(self, rows, value):
        for r in rows:
            box = self.choices[r]
            blocker = QtCore.QSignalBlocker(box)
            box.setCurrentIndex(max(0, box.findData(value)))
            del blocker

    def _side(self, choice, key=None):
        if choice == mt.DEFAULT:
            choice = self.default
        # On demand: as large as the camera has read it so far this session (1024 until it has).
        return mt.resolve(choice, self.preview_width, mt.FIT_LEAST, key)

    def _refresh(self):
        total = 0
        for i, row in enumerate(self.rows):
            side = self._side(self.choices[i].currentData(), row['key'])
            size = row['size']
            given = 'full size' if side == 0 else '%d' % side
            if size and side and max(size[:2]) <= side:
                given = 'full size (%d)' % max(size[:2])
            self.table.item(i, 3).setText(given)
            if size:
                memory = mt.memory_bytes(size[0], size[1], side, size[2]) * row['tiles']
                total += memory
                self.table.item(i, 4).setText('%.0f MB' % (memory / 1048576.0))
            else:
                self.table.item(i, 4).setText('-')
        self.total.setText('About %.2f GB on the graphics card' % (total / 1073741824.0))

    def _accept(self):
        self.sizes = {}
        for i, row in enumerate(self.rows):
            choice = self.choices[i].currentData()
            if choice != mt.DEFAULT:
                self.sizes[row['key']] = choice
        self.default = self.default_box.currentData()
        self.accept()

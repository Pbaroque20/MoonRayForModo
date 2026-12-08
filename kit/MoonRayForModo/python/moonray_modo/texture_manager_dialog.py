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


# The manager's two sections: (relief, heading, the default's tooltip). Normal and bump maps have a default of their own
# (moonlightipr_textures.RELIEF_DEFAULT, On demand): made smaller they show weaker and blurrier, not only softer.
SECTIONS = ((False, 'Colour and other maps',
             '1024 pixels on the longer side, Fit to preview (the next power of two at least as wide as the preview, 1024 to '
             '4096), or On demand (as large as the camera reads each image). Textures here set to Default follow it.'),
            (True, 'Normal and bump maps',
             'For normal and bump maps, which made smaller show weaker and blurrier bumps, not only softer ones. On demand '
             'gives each the size the camera reads it at. Textures here set to Default follow it.'))


class TextureManager(QtWidgets.QDialog):
    """The scene's images (entries: [{'path', 'files', 'relief'}]) and the sizes chosen for them (settings: moonlightipr's
    texture_sizes, texture_default and texture_default_relief), in two sections: colour and other maps, and normal and
    bump maps, each with its own default. Accepted, .sizes, .default and .default_relief hold what was chosen."""
    COLUMNS = ('Texture', 'Image size', 'Preview size', 'Given at', 'Card memory')

    def __init__(self, entries, settings, preview_width, parent=None, runtime=None):
        super().__init__(parent)
        self.setWindowTitle('MoonLightIPR Texture Manager')
        self.resize(860, 640)
        self.preview_width = int(preview_width or 0)
        self.sizes = dict((settings or {}).get('texture_sizes') or {})
        self.default = mt.default_for(settings, False)
        self.default_relief = mt.default_for(settings, True)
        rows = []
        for entry in entries:
            files = list(entry.get('files') or [])
            measured = image_size(files[0], runtime) if files else None
            rows.append({'key': mt.texture_key(entry['path']), 'path': entry['path'], 'tiles': max(1, len(files)),
                         'size': measured, 'missing': not files, 'relief': bool(entry.get('relief'))})
        layout = QtWidgets.QVBoxLayout(self)
        intro = QtWidgets.QLabel("How large each image is in MoonLightIPR's realtime preview. Larger is sharper up close and "
                                 "takes more of the graphics card. Render and Render Animation always use each image at its full size.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        # Each section: its rows, default box, table and the rows' size boxes.
        self.sections = []
        for relief, heading, tip in SECTIONS:
            section = {'relief': relief, 'rows': [row for row in rows if row['relief'] == relief], 'choices': []}
            title = QtWidgets.QLabel('<b>%s</b>  (%d)' % (heading, len(section['rows'])))
            layout.addWidget(title)
            top = QtWidgets.QHBoxLayout()
            top.addWidget(QtWidgets.QLabel('Default for these textures:'))
            box = QtWidgets.QComboBox()
            for value, label in mt.DEFAULTS:
                box.addItem(label, value)
            box.setCurrentIndex(max(0, box.findData(self.default_relief if relief else self.default)))
            box.setToolTip(tip)
            box.currentIndexChanged.connect(self._default_changed)
            top.addWidget(box)
            top.addStretch(1)
            layout.addLayout(top)
            section['default_box'] = box
            section['table'] = self._table(section)
            layout.addWidget(section['table'], 1)
            self.sections.append(section)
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

    def _table(self, section):
        table = QtWidgets.QTableWidget(len(section['rows']), len(self.COLUMNS))
        table.setHorizontalHeaderLabels(self.COLUMNS)
        table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        table.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        # The image entries in black, the one under the pointer in yellow (the user, 2026-12-02): Modo's theme drew them
        # pale grey on the pale table, hard to read.
        table.setMouseTracking(True)
        table.setStyleSheet('QTableWidget::item { color: black; } QTableWidget::item:hover { color: #ffd400; }')
        table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        for column in range(1, len(self.COLUMNS)):
            table.horizontalHeader().setSectionResizeMode(column, QtWidgets.QHeaderView.ResizeToContents)
        for i, row in enumerate(section['rows']):
            name = QtWidgets.QTableWidgetItem(Path(row['path']).name + ('  (missing)' if row['missing'] else ''))
            name.setToolTip(row['path'])
            table.setItem(i, 0, name)
            size = row['size']
            text = '%d x %d' % size[:2] if size else '-'
            if row['tiles'] > 1:
                text += '  (%d tiles)' % row['tiles']
            table.setItem(i, 1, QtWidgets.QTableWidgetItem(text))
            box = QtWidgets.QComboBox()
            for value, label in mt.SIZES:
                box.addItem(label, value)
            box.setCurrentIndex(max(0, box.findData(self.sizes.get(row['key'], mt.DEFAULT))))
            box.currentIndexChanged.connect(lambda _=None, i=i, section=section: self._row_changed(section, i))
            table.setCellWidget(i, 2, box)
            section['choices'].append(box)
            table.setItem(i, 3, QtWidgets.QTableWidgetItem(''))
            table.setItem(i, 4, QtWidgets.QTableWidgetItem(''))
        return table

    def _default_changed(self):
        self.default = self.sections[0]['default_box'].currentData()
        self.default_relief = self.sections[1]['default_box'].currentData()
        self._refresh()

    @staticmethod
    def _selected(section):
        return sorted({index.row() for index in section['table'].selectionModel().selectedRows()})

    def _row_changed(self, section, i):
        # A change on a row that is among several selected sets them all (the user, 2026-12-01: "select several texture
        # rows and batch set an option").
        chosen = section['choices'][i].currentData()
        selected = self._selected(section)
        if i in selected and len(selected) > 1:
            self._set_rows(section, selected, chosen)
        self._refresh()

    def _apply_selected(self):
        for section in self.sections:
            self._set_rows(section, self._selected(section), self.batch_box.currentData())
        self._refresh()

    @staticmethod
    def _set_rows(section, rows, value):
        for r in rows:
            box = section['choices'][r]
            blocker = QtCore.QSignalBlocker(box)
            box.setCurrentIndex(max(0, box.findData(value)))
            del blocker

    def _side(self, choice, relief, key=None):
        if choice == mt.DEFAULT:
            choice = self.default_relief if relief else self.default
        # On demand: as large as the camera has read it so far this session (1024 until it has).
        return mt.resolve(choice, self.preview_width, mt.FIT_LEAST, key)

    def _refresh(self):
        total = 0
        for section in self.sections:
            table = section['table']
            for i, row in enumerate(section['rows']):
                side = self._side(section['choices'][i].currentData(), section['relief'], row['key'])
                size = row['size']
                given = 'full size' if side == 0 else '%d' % side
                if size and side and max(size[:2]) <= side:
                    given = 'full size (%d)' % max(size[:2])
                table.item(i, 3).setText(given)
                if size:
                    memory = mt.memory_bytes(size[0], size[1], side, size[2]) * row['tiles']
                    total += memory
                    table.item(i, 4).setText('%.0f MB' % (memory / 1048576.0))
                else:
                    table.item(i, 4).setText('-')
        self.total.setText('About %.2f GB on the graphics card' % (total / 1073741824.0))

    def _accept(self):
        self.sizes = {}
        for section in self.sections:
            for i, row in enumerate(section['rows']):
                choice = section['choices'][i].currentData()
                if choice != mt.DEFAULT:
                    self.sizes[row['key']] = choice
        self.default = self.sections[0]['default_box'].currentData()
        self.default_relief = self.sections[1]['default_box'].currentData()
        self.accept()

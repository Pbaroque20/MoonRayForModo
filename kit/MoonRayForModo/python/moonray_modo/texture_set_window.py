# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonShine's Texture Set window (Node > Texture Set; the user, 2026-12-30): a list of images and what each is for, made into nodes and
wired to a material at one go. The guesses are texture_set's, the nodes the graph editor's (node_editor.Editor.add_texture_set)."""
import os

from PySide2 import QtCore, QtGui, QtWidgets

from . import editor_style, nodes, texture_set
from .file_inputs import dropped, image_filter

THUMB = 40


class TextureSet(QtWidgets.QDialog):
    """rows: [texture_set.Row]. chosen by hand: those whose use the artist has set, which no new image changes."""

    def __init__(self, editor, paths=(), target=None):
        super().__init__(editor)
        self.editor, self.rows, self.by_hand = editor, [], set()
        editor_style.window(self, 'Texture Set', (720, 520))
        body, foot = editor_style.laid(self)
        lead = QtWidgets.QLabel('Each image goes to the input its name says. Choose another in the list if it is not the right one.')
        lead.setWordWrap(True)
        body.addWidget(lead)
        self.table = QtWidgets.QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(['Image', 'Goes to'])
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setIconSize(QtCore.QSize(THUMB, THUMB))
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        head.setSectionResizeMode(1, QtWidgets.QHeaderView.Fixed)
        head.resizeSection(1, 280)
        body.addWidget(self.table, 1)
        self.empty = QtWidgets.QLabel('Drop images here, or press Add Images.', self.table)
        self.empty.setAlignment(QtCore.Qt.AlignCenter)
        self.empty.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
        line = QtWidgets.QHBoxLayout()
        self.add_button, self.remove_button = QtWidgets.QPushButton('Add Images...'), QtWidgets.QPushButton('Remove')
        self.add_button.clicked.connect(self.browse)
        self.remove_button.clicked.connect(self.remove)
        line.addWidget(self.add_button)
        line.addWidget(self.remove_button)
        line.addStretch(1)
        self.connects = QtWidgets.QCheckBox('Connect to')
        self.connects.setChecked(True)
        self.connects.setToolTip('Off: the image nodes are made and left for you to connect.')
        self.targets = editor_style.roomy(QtWidgets.QComboBox())
        self.targets.setMinimumWidth(200)
        self.fill_targets(target)
        line.addWidget(self.connects)
        line.addWidget(self.targets)
        body.addLayout(line)
        self.note = QtWidgets.QLabel()
        self.note.setWordWrap(True)
        self.note.setMinimumHeight(32)
        body.addWidget(self.note)
        foot.addStretch(1)
        self.cancel, self.make = QtWidgets.QPushButton('Cancel'), QtWidgets.QPushButton('Create Nodes')
        self.make.setDefault(True)
        self.cancel.clicked.connect(self.reject)
        self.make.clicked.connect(self.accept)
        foot.addWidget(self.cancel)
        foot.addWidget(self.make)
        self.connects.toggled.connect(self.told)
        self.targets.currentIndexChanged.connect(self.retarget)
        self.table.itemSelectionChanged.connect(self.told)
        self.setAcceptDrops(True)
        self.add(paths)

    # What they can go to --------------------------------------------------------------------------------------------------------
    def fill_targets(self, target=None):
        """The graph's nodes with inputs for images, its material first; the one asked for chosen."""
        graph = self.editor.graph
        materials = [identity for identity, node in graph['nodes'].items() if nodes.category(node['type']) == 'material' and texture_set.inputs(node['type'])]
        materials.sort(key=lambda identity: identity != graph['root'])
        if target in graph['nodes'] and target not in materials and texture_set.inputs(graph['nodes'][target]['type']):
            materials.append(target)
        for identity in materials:
            node = graph['nodes'][identity]
            self.targets.addItem(node.get('label') or nodes.title(node['type']), identity)
        chosen = self.targets.findData(target if target in materials else graph['root'])
        self.targets.setCurrentIndex(max(0, chosen))
        if not materials:
            self.connects.setChecked(False)
            self.connects.setEnabled(False)
            self.targets.setEnabled(False)

    def target(self):
        return self.targets.currentData()

    def kind(self):
        identity = self.target()
        return self.editor.graph['nodes'][identity]['type'] if identity in self.editor.graph['nodes'] else 'DwaBaseMaterial'

    def choices(self, row):
        """What an image can go to: [(words, takers)], a None between the common ones and the rest."""
        kind = self.kind()
        listed = texture_set.inputs(kind)
        one = lambda key: (texture_set.title(key), ((key, 0, False),))
        out = [(texture_set.title(texture_set.NOTHING), ()), None] + [one(key) for key, common in listed if common]
        out += [one(texture_set.DISPLACEMENT)] + ([one(texture_set.BUMP)] if texture_set.takers('Bump', kind) else [])
        packed, turned = texture_set.takers('Occlusion, roughness, metallic', kind), texture_set.takers('Glossiness', kind)
        if turned:
            out.append(('Roughness, from a glossiness map', tuple(turned)))
        if len(packed) > 1:
            out.append(('Roughness and metallic, packed in one', tuple(packed)))
        rest = [one(key) for key, common in listed if not common]
        return out + ([None] + rest if rest else [])

    # The list -------------------------------------------------------------------------------------------------------------------
    def add(self, paths):
        """Images added to the list, a set of tiles as one; what is no image is left out."""
        from .textures import is_tile
        held, fresh = [row.path for row in self.rows], []
        for path in dropped(paths)[0]:
            if any(is_tile(path, other) for other in held + fresh):
                continue
            path, _ = self.editor.whole_set(path)
            if path not in held + fresh:
                fresh.append(path)
        if fresh:
            self.guess(fresh)
        self.fill()

    def guess(self, fresh=()):
        """Each image to the input its name says, the ones set by hand kept, and none given to two."""
        kind, kept = self.kind(), {row.path: row for row in self.rows if row.path in self.by_hand}
        paths = [row.path for row in self.rows] + list(fresh)
        taken = {key for row in kept.values() for key, _, _ in row.takers}
        guessed = {row.path: row for row in texture_set.rows([path for path in paths if path not in kept], kind)}
        for row in guessed.values():
            row.takers = [taker for taker in row.takers if taker[0] not in taken]
        self.rows = [kept.get(path) or guessed[path] for path in paths]

    def fill(self):
        self.table.setRowCount(len(self.rows))
        for index, row in enumerate(self.rows):
            name = QtWidgets.QTableWidgetItem(os.path.basename(row.path))
            name.setToolTip(row.path)
            name.setIcon(self.thumb(row.path))
            self.table.setItem(index, 0, name)
            held = QtWidgets.QWidget()
            layout = QtWidgets.QHBoxLayout(held)
            layout.setContentsMargins(4, 0, 8, 0)
            field = editor_style.roomy(QtWidgets.QComboBox())
            for choice in self.choices(row):
                if choice is None:
                    field.insertSeparator(field.count())
                else:
                    field.addItem(choice[0], choice[1])
            wanted = tuple(row.takers)
            at = next((k for k in range(field.count()) if tuple(field.itemData(k) or ()) == wanted and field.itemText(k)), 0)
            field.setCurrentIndex(at)
            field.activated.connect(lambda _=0, index=index, field=field: self.choose(index, field.currentData()))
            layout.addWidget(field)
            self.table.setCellWidget(index, 1, held)
            self.table.setRowHeight(index, THUMB + 8)
        self.empty.setVisible(not self.rows)
        self.told()

    def thumb(self, path):
        """The image small, where Qt reads it; one tile of a set for the whole of it."""
        from .textures import source_tiles
        try:
            tiles = source_tiles(path)
            file = str(next(iter(tiles.values()))) if isinstance(tiles, dict) and tiles else path
        except (OSError, ValueError, TypeError):
            file = path
        reader = QtGui.QImageReader(file)
        size = reader.size()
        if size.isValid():
            reader.setScaledSize(size.scaled(THUMB, THUMB, QtCore.Qt.KeepAspectRatio))
        image = reader.read()
        return QtGui.QIcon(QtGui.QPixmap.fromImage(image)) if not image.isNull() else QtGui.QIcon()

    def field(self, index):
        held = self.table.cellWidget(index, 1)
        return held.findChild(QtWidgets.QComboBox) if held is not None else None

    def choose(self, index, takers):
        self.rows[index].takers = [tuple(taker) for taker in takers or ()]
        self.by_hand.add(self.rows[index].path)
        self.told()

    def remove(self):
        gone = {index.row() for index in self.table.selectionModel().selectedRows()}
        self.by_hand -= {self.rows[index].path for index in gone}
        self.rows = [row for index, row in enumerate(self.rows) if index not in gone]
        self.fill()

    def retarget(self, *_):
        """Another node to go to: the inputs are its own."""
        self.by_hand.clear()
        self.guess()
        self.fill()

    def browse(self):
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(self, 'Images', getattr(self.editor, 'last_asset_directory', ''), image_filter())
        if paths:
            self.editor.last_asset_directory = os.path.dirname(paths[0])
            self.add(paths)

    # What is said of it ---------------------------------------------------------------------------------------------------------
    def twice(self):
        """The inputs that more than one image goes to."""
        seen, again = set(), []
        for row in self.rows:
            for key, _, _ in row.takers:
                if key in seen and key not in again:
                    again.append(key)
                seen.add(key)
        return again

    def told(self, *_):
        """The line under the list: an input asked for twice, else what is worth knowing of the image chosen; and the buttons."""
        connects = self.connects.isChecked()
        self.targets.setEnabled(connects and self.targets.count() > 0)
        for field in filter(None, (self.field(index) for index in range(self.table.rowCount()))):
            field.setEnabled(connects)
        self.remove_button.setEnabled(bool(self.table.selectionModel().selectedRows()))
        self.make.setEnabled(bool(self.rows) and not (connects and self.twice()))
        self.make.setText('Create Nodes')
        chosen = [index.row() for index in self.table.selectionModel().selectedRows()]
        notes = [row.note for row in ([self.rows[k] for k in chosen if k < len(self.rows)] or self.rows) if row.note]
        self.note.setText('Two images go to %s: choose another place for one of them.' % ' and '.join(texture_set.title(key) for key in self.twice())
                          if connects and self.twice() else notes[0] if notes else '')

    # Files let go on it ---------------------------------------------------------------------------------------------------------
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.setDropAction(QtCore.Qt.CopyAction)
            event.accept()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, event):
        event.setDropAction(QtCore.Qt.CopyAction)
        event.accept()
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        QtCore.QTimer.singleShot(0, lambda: self.add(paths))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.empty.setGeometry(self.table.viewport().geometry())

    def result(self):
        """[(image, its takers)], and the node they go to, or None where they are left unconnected."""
        identity = self.target() if self.connects.isChecked() else None
        return [(row.path, list(row.takers) if identity else []) for row in self.rows], identity

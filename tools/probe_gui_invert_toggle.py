# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test (tools/launch_gui_probe.py): the node editor shows an Image node's Invert as a box to tick (the
user, 2026-12-15: "let's have invert for image nodes into a toggle instead of a drop-down"), and ticking it sets the
graph's value (a stand-in material, nothing written to the scene); another node's switch keeps its Off/On list. Writes
test-results/invert-toggle/report.json, then Modo quits."""
import gc
import json
import pathlib
import traceback
import lx
import modo
from PySide2 import QtCore, QtWidgets

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\invert-toggle')
out.mkdir(parents=True, exist_ok=True)
result = {}


def row_widget(editor, key):
    from moonray_modo.node_widgets import key_of
    for row in range(editor.table.rowCount()):
        if key_of(editor.table, row) == key:
            return editor.table.cellWidget(row, 1)
    return None


def added(editor, kind):
    editor.kinds.setCurrentText(kind)
    editor.add()
    QtWidgets.QApplication.processEvents()
    return editor.selected()


class Fixture:
    """A material stood in for, as tools/check_node_editor_interaction.py has it: Modo refuses scene edits made from a
    timer outside a command, and the editor's widgets are what is checked."""
    name = 'Invert toggle check'
    id = 'invert-toggle-check'
    type = 'advancedMaterial'
    parent = None


def run():
    import copy
    from moonray_modo import nodes, properties
    from moonray_modo.node_editor import Editor
    graph = nodes.new()
    read = properties.read
    properties.read = lambda item: {'node_graph': copy.deepcopy(graph)} if isinstance(item, Fixture) else read(item)
    editor = Editor(Fixture())
    editor.show()
    QtWidgets.QApplication.processEvents()
    try:
        for kind in ('image', 'modo_environment_image'):
            identity = added(editor, kind)
            field = row_widget(editor, 'invert')
            entry = {'node': identity, 'widget': type(field).__name__, 'checkbox': isinstance(field, QtWidgets.QCheckBox)}
            if isinstance(field, QtWidgets.QCheckBox):
                entry['before'] = field.isChecked()
                field.click()
                QtWidgets.QApplication.processEvents()
                entry['graph_after_tick'] = editor.graph['nodes'][identity]['parameters'].get('invert')
                field = row_widget(editor, 'invert')
                entry['shown_after_tick'] = field.isChecked() if field is not None else None
                field.click()
                QtWidgets.QApplication.processEvents()
                entry['graph_after_untick'] = editor.graph['nodes'][identity]['parameters'].get('invert')
            result[kind] = entry
        identity = added(editor, 'modo_texture')
        result['modo_texture'] = {'widget': type(row_widget(editor, 'invert')).__name__}
    finally:
        editor.close()
        editor.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
        properties.read = read
        gc.collect()


def begin():
    try:
        run()
    except Exception:
        result['error'] = traceback.format_exc()
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
    lx.eval('!app.quit')


QtCore.QTimer.singleShot(8000, begin)

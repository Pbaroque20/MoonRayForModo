# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test: double-clicking an image node's preview in the graph editor opens the picture chooser (the user,
2026-12-03: "double-clicking on an image preview in a node opens the file explorer to select a picture"). A material with
an ImageMap node; the press, release, double-click and release sent to the canvas over the preview square, then over the
node's title (no chooser there). The chooser itself is replaced by a recorder. Writes
test-results/graph-image-double-click/report.json."""
import json
import pathlib
import traceback
import lx
import modo
from PySide2 import QtCore, QtGui, QtWidgets

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results/graph-image-double-click'
out.mkdir(parents=True, exist_ok=True)
result = {}
held = {}


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str))


def send(view, kind, point, button=QtCore.Qt.LeftButton, buttons=QtCore.Qt.LeftButton):
    place = QtCore.QPointF(point)
    target = view.viewport()
    event = QtGui.QMouseEvent(kind, place, place, QtCore.QPointF(target.mapToGlobal(point)), button, buttons, QtCore.Qt.NoModifier)
    QtWidgets.QApplication.sendEvent(target, event)


def double_click(view, point, app):
    send(view, QtCore.QEvent.MouseButtonPress, point)
    send(view, QtCore.QEvent.MouseButtonRelease, point, QtCore.Qt.LeftButton, QtCore.Qt.NoButton)
    send(view, QtCore.QEvent.MouseButtonDblClick, point)
    send(view, QtCore.QEvent.MouseButtonRelease, point, QtCore.Qt.LeftButton, QtCore.Qt.NoButton)
    for _ in range(20):
        app.processEvents()


def run():
    try:
        editor = held['editor']
        view = editor.view
        app = QtWidgets.QApplication.instance()
        app.processEvents()
        asked = []
        editor.choose_node_file = lambda identity, key: asked.append([identity, key])
        node = editor.items['picture']
        result['previewed'] = node.previewed
        from moonray_modo.node_previews import SIZE
        from moonray_modo.node_editor import WIDTH
        centre = node.mapToScene(QtCore.QPointF(WIDTH / 2, node.preview_top + SIZE / 2))
        view.centerOn(centre)
        app.processEvents()
        double_click(view, view.mapFromScene(centre), app)
        result['asked on the preview'] = list(asked)
        del asked[:]
        title = node.mapToScene(QtCore.QPointF(WIDTH / 2, 8))
        double_click(view, view.mapFromScene(title), app)
        result['asked on the title'] = list(asked)
        result['ok'] = result['asked on the preview'] == [['picture', 'texture']] and result['asked on the title'] == []
    except Exception:
        result['error'] = traceback.format_exc()
    save()
    QtCore.QTimer.singleShot(200, lambda: lx.eval('!app.quit'))


try:
    from moonray_modo import nodes, properties
    from moonray_modo.node_editor import Editor
    item = modo.Scene().addMaterial(name='Image double-click test')
    graph = nodes.new()
    picture = str(root / 'kit/MoonRayForModo/assets/test-picture.png')
    graph['nodes']['picture'] = {'type': 'ImageMap', 'parameters': {'texture': picture}, 'inputs': {}}
    graph['nodes'][graph['root']].setdefault('inputs', {})['albedo'] = 'picture'
    properties.write(item, {'node_graph': graph, 'node_override': True})
    editor = Editor(item)
    held['editor'] = editor
    editor.show()
    QtCore.QTimer.singleShot(1500, run)
except Exception:
    result['error'] = traceback.format_exc()
    save()

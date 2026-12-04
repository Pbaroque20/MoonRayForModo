# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test: the MoonShine graph editor's View > Show Support For. A graph with a node MoonLightIPR does not draw
(AxisAngleMap) and one XPU2 hands to MoonRay (ProjectTriplanarMap) is opened in a temporary editor; for each engine the
marks are counted on the canvas and a picture of it saved; the graph must be the same throughout. report.json and
support_<engine>.png in MOONRAY_PROBE_OUT (else test-results/graph-support)."""
import copy
import json
import os
import pathlib
import traceback
import lx
from PySide2 import QtCore, QtWidgets

out = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\graph-support')
out.mkdir(parents=True, exist_ok=True)
result = {'errors': [], 'engines': {}, 'steps': []}


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str))


def finish():
    save()
    QtCore.QTimer.singleShot(1500, lambda: lx.eval('!app.quit'))


def step(name):
    """Where the probe has got to, saved as it goes: a Modo that stops partway leaves the step it stopped on."""
    result['steps'].append(name)
    save()


def run():
    step('started')
    import modo
    from moonray_modo import nodes, properties
    from moonray_modo.node_editor import Editor
    # A material of the scene's own (the editor reads its name, id and mask), its graph given through properties.read.
    material = modo.Scene().addMaterial(name='Show Support For check')
    step('material made')
    graph = nodes.new()
    graph['nodes']['turn'] = {'type': 'AxisAngleMap', 'parameters': {}, 'inputs': {}, 'position': [-300, 0]}
    graph['nodes']['tri'] = {'type': 'ProjectTriplanarMap', 'parameters': {}, 'inputs': {}, 'position': [-300, 200]}
    graph['nodes']['surface']['inputs']['albedo'] = 'tri'
    before = json.dumps(graph, sort_keys=True)
    old_read = properties.read
    properties.read = lambda item: {'node_graph': copy.deepcopy(graph)} if getattr(item, 'id', None) == material.id else old_read(item)
    editor = None
    try:
        editor = Editor(material)
        step('editor made')
        editor.resize(1200, 700)
        editor.show()
        QtWidgets.QApplication.processEvents()
        start = json.dumps(editor.graph, sort_keys=True)
        for action in editor.support_group.actions():
            action.trigger()
            step('engine %s' % (action.data() or 'nothing'))
            QtWidgets.QApplication.processEvents()
            engine = str(action.data() or '')
            marks = {}
            for identity, node in editor.items.items():
                corner = [c for c in node.childItems() if isinstance(c, QtWidgets.QGraphicsEllipseItem) and c.toolTip()]
                ports = [c.toolTip() for c in node.childItems() if isinstance(c, QtWidgets.QGraphicsSimpleTextItem)
                         and '\n' in (c.toolTip() or '')]
                marks[identity] = {'node': [c.toolTip() for c in corner], 'inputs': ports}
            result['engines'][engine or 'nothing'] = marks
            editor.frame(everything=True)
            QtWidgets.QApplication.processEvents()
            editor.grab().save(str(out / ('support_%s.png' % (engine or 'nothing'))))
            if json.dumps(editor.graph, sort_keys=True) != start:
                result['errors'].append('the graph changed with %s' % (engine or 'nothing'))
        result['graph_same_as_given'] = json.dumps({k: v for k, v in editor.graph.items()}, sort_keys=True) == start
        result['given'] = before == start
    except Exception:
        result['errors'].append(traceback.format_exc())
    finally:
        properties.read = old_read
        if editor:
            editor.reject()
            editor.deleteLater()
    finish()


def guarded():
    """run, any error before its own try (the material, the imports) saved and Modo left: else it stayed open."""
    try:
        run()
    except Exception:
        result['errors'].append(traceback.format_exc())
        finish()


QtCore.QTimer.singleShot(4000, guarded)

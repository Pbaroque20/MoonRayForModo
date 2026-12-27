# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI (tools/launch_gui_probe.py): pictures of the MoonShine graph editor and the Compositor as Modo draws them, to judge their
look by: the editor in its own window with a material, a pattern, a ramp and an image node chosen in turn, docked as in a
viewport, its Add Node popup and a menu; the Compositor with a Grade, a Merge and nothing chosen, its popup and a menu. A graph
with values as they start, edited ones and connected ones. How long each window took to come up and the material's settings
to fill, too. MOONRAY_PROBE_OUT/*.png, look.json; and Modo's own style sheet, font and colours (modo.qss, modo.json), which
tools/check_editor_look.py draws the same with outside Modo. Nothing is rendered; Modo then quits."""
import json
import os
import pathlib
import time
import traceback

import lx
import modo
from PySide2 import QtCore, QtGui, QtWidgets

OUT = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\editor-look')
OUT.mkdir(parents=True, exist_ok=True)
result = {'errors': [], 'seconds': {}}
held = {}


def save():
    (OUT / 'look.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def later(ms, step):
    def run():
        try:
            step()
        except Exception:
            result['errors'].append(getattr(step, '__name__', 'step') + ': ' + traceback.format_exc())
            finish()
        save()
    QtCore.QTimer.singleShot(int(ms), run)


def finish():
    save()
    QtCore.QTimer.singleShot(1000, lambda: lx.eval('!app.quit'))


def grab(widget, name):
    QtWidgets.QApplication.processEvents()
    widget.grab().save(str(OUT / (name + '.png')))


def modos_look():
    app = QtWidgets.QApplication.instance()
    (OUT / 'modo.qss').write_text(app.styleSheet(), encoding='utf-8')
    roles = {name: int(getattr(QtGui.QPalette, name)) for name in ('Window', 'WindowText', 'Base', 'AlternateBase', 'Text', 'Button', 'ButtonText', 'Highlight', 'HighlightedText',
                                                                 'Light', 'Midlight', 'Mid', 'Dark', 'Shadow', 'ToolTipBase', 'ToolTipText')}
    colours = {name: {group: app.palette().color(getattr(QtGui.QPalette, group), QtGui.QPalette.ColorRole(role)).name() for group in ('Active', 'Disabled', 'Inactive')}
               for name, role in roles.items()}
    (OUT / 'modo.json').write_text(json.dumps({'font': app.font().toString(), 'style': app.style().objectName(), 'metaObject': app.style().metaObject().className(),
                                               'palette': colours, 'screen': QtWidgets.QApplication.primaryScreen().logicalDotsPerInch()}, indent=1), encoding='utf-8')


def material():
    """A material whose graph has a pattern, a ramp and an image, some of their values edited and some connected."""
    from moonray_modo import nodes, properties
    scene = modo.Scene()
    mesh = scene.addMesh('Ball')
    lx.eval('select.item {%s} set' % mesh.id)
    lx.eval('poly.setMaterial Copper')
    mask = [i for i in scene.items('mask') if i.name.startswith('Copper')][0]
    lx.eval('select.item {%s} set' % mask.id)
    lx.eval('shader.create advancedMaterial')
    item = [i for i in scene.selected if i.type == 'advancedMaterial'][-1]
    item.name = 'Copper'
    settings = properties.read(item)
    graph = nodes.new()
    root = graph['root']
    graph['nodes'][root]['position'] = [560, 0]
    kind = graph['nodes'][root]['type']
    specs = nodes.specs(kind)
    result['material'] = kind

    def node(name, wanted, x, y, parameters=None, inputs=None):
        kinds = nodes.kinds()
        found = next((k for w in wanted for k in kinds if k == w), None) or next(k for w in wanted for k in kinds if w.lower() in k.lower())
        graph['nodes'][name] = {'type': found, 'parameters': dict(parameters or {}), 'inputs': dict(inputs or {}), 'position': [x, y]}
        return found
    result['nodes'] = [node('pattern', ('NoiseMap', 'noise'), -120, -60), node('ramp', ('RampMap', 'ramp'), 200, -60), node('picture', ('image',), 200, 220)]
    first = next(key for key in nodes.specs(graph['nodes']['ramp']['type']) if nodes.connectable(graph['nodes']['ramp']['type'], key))
    graph['nodes']['ramp']['inputs'][first] = 'pattern'
    wired = [key for key in ('albedo', 'roughness', 'specular_roughness', 'base_color', 'specular') if key in specs][:2]
    for key, source in zip(wired, ('ramp', 'picture')):
        graph['nodes'][root].setdefault('inputs', {})[key] = source
    numbers = [key for key, spec in specs.items() if spec['type'] == 'Float' and not spec.get('enum') and key not in wired][:14]
    for key, value in zip(numbers[2::5], (0.35, 0.8, 0.15)):
        graph['nodes'][root].setdefault('parameters', {})[key] = value
    settings.update(moonshine_override=True, node_graph=nodes.validate(graph) if hasattr(nodes, 'validate') else graph)
    properties.write(item, settings)
    return item


def open_graph():
    from moonray_modo.node_editor import open_editor
    began = time.perf_counter()
    editor = held['editor'] = open_editor(held['item'])
    editor.show()
    QtWidgets.QApplication.processEvents()
    result['seconds']['graph window'] = round(time.perf_counter() - began, 3)
    later(2500, choose_first)


def chosen(identity):
    editor = held['editor']
    editor.canvas.clearSelection()
    if identity:
        editor.items[identity].setSelected(True)
    editor.inspect()


def choose_first():
    editor = held['editor']
    began = time.perf_counter()
    chosen(editor.graph['root'])
    while editor.fill_job is not None and time.perf_counter() - began < 10:
        QtWidgets.QApplication.processEvents()
    result['seconds']['the material\'s settings filled'] = round(time.perf_counter() - began, 3)
    later(800, lambda: (grab(editor, '1 graph, the material'), through(['pattern', 'ramp', 'picture'])))


def through(names):
    editor = held['editor']
    if not names:
        chosen(None)
        later(400, graph_popups)
        return
    chosen(names[0])
    later(700, lambda: (grab(editor, '%d graph, %s' % (5 - len(names), names[0])), through(names[1:])))


def graph_popups():
    editor = held['editor']
    grab(editor, '5 graph, nothing chosen')
    menu = editor.menus[1]
    menu.popup(editor.mapToGlobal(QtCore.QPoint(40, 40)))
    grab(menu, '6 graph, a menu')
    menu.hide()
    editor.quick_add()
    popup = next((w for w in QtWidgets.QApplication.topLevelWidgets() if type(w).__name__ == 'QuickAdd' and w.isVisible()), None)
    if popup is None:
        popup = next((w for w in editor.findChildren(QtWidgets.QFrame) if type(w).__name__ == 'QuickAdd'), None)
    if popup is not None:
        grab(popup, '7 graph, Add Node')
        popup.close()
    chosen(editor.graph['root'])
    later(900, graph_boxes)


def graph_boxes():
    """What opens over the window: a list of choices, a question, the transform's and a ramp's own windows."""
    from moonray_modo.node_widgets import MatrixDialog
    from moonray_modo.ramp_editor import RampDialog
    editor = held['editor']
    choice = max(editor.table.findChildren(QtWidgets.QComboBox), key=lambda field: field.count(), default=None)
    if choice is not None:
        choice.showPopup()
        grab(choice.view().window(), '17 graph, a list opened')
        choice.hidePopup()
    asked = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Question, 'Remove Network', 'Remove this network and go back to the material\'s own settings?',
                                  QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.Cancel, editor)
    for number, name, window in ((18, 'a question', asked),
                                 (19, 'a transform', MatrixDialog('Transform', [[0.0, 0.5, 0.0], [0.0, 45.0, 0.0], [1.0, 1.0, 1.0]], editor)),
                                 (13, 'the ramp', RampDialog('RampMap: Ramp', [0.0, 0.4, 1.0], [[0.1, 0.02, 0.01], [0.8, 0.3, 0.1], [1.0, 0.9, 0.7]], [1, 1, 1], True, editor))):
        window.setAttribute(QtCore.Qt.WA_ShowWithoutActivating)
        window.show()
        QtWidgets.QApplication.processEvents()
        grab(window, '%d graph, %s' % (number, name))
        window.close()
    editor.close()
    later(800, docked)


def docked():
    from moonray_modo import graph_dock
    window = held['window'] = QtWidgets.QWidget()
    box = QtWidgets.QVBoxLayout(window)
    box.setContentsMargins(0, 0, 0, 0)
    dock = held['dock'] = graph_dock.GraphDock(window)
    box.addWidget(dock)
    window.resize(1100, 560)
    window.show()
    dock.show_material(held['item'])
    later(1500, docked_seen)


def docked_seen():
    dock = held['dock']
    if dock.editor is not None and hasattr(dock.editor, 'show_inputs'):
        held['properties'] = dock.editor.show_inputs.isChecked()
        dock.editor.show_inputs.setChecked(True)
        dock.editor.items[dock.editor.graph['root']].setSelected(True)
    later(1200, docked_grabbed)


def docked_grabbed():
    dock = held['dock']
    grab(held['window'], '8 graph, docked')
    if 'properties' in held:
        dock.editor.show_inputs.setChecked(held['properties'])      # (kept for the next dock)
    dock.dispose()
    held['window'].close()
    lx.eval('moonray.open')
    later(3000, compositor_open)


def compositor_open():
    from moonray_modo import compositor, compositor_editor
    from moonray_modo.panel import live_panels
    panel = next(iter(live_panels()))
    began = time.perf_counter()
    editor = held['compositor'] = compositor_editor.open_editor(panel)
    QtWidgets.QApplication.processEvents()
    result['seconds']['compositor window'] = round(time.perf_counter() - began, 3)

    def node(kind, parameters, inputs, x, y=0):
        return {'type': kind, 'parameters': parameters, 'inputs': inputs, 'position': [x, y]}
    editor.graph = compositor.validate({'nodes': {
        'in': node('input', {'buffer': 'beauty'}, {}, 0), 'spec': node('input', {'buffer': 'glossy'}, {}, 0, 100),
        'grade': node('grade', {'exposure': 0.5, 'saturation': 0.8, 'tint': [1.0, 0.9, 0.6]}, {'image': 'in'}, 220),
        'colour': node('constant', {'color': [0.02, 0.05, 0.1]}, {}, 0, 200),
        'glow': node('glow', {}, {'image': 'spec'}, 220, 120),
        'add': node('sum', {}, dict(zip(compositor.SUM_INPUTS, ('grade', 'glow', 'colour'))), 440),
        'vignette': node('vignette', {'amount': 0.2, 'falloff': 1.0}, {'image': 'add'}, 660), 'out': node('output', {}, {'image': 'vignette'}, 880)}, 'root': 'out'})
    editor.rebuild()
    editor.frame(everything=True)
    later(800, lambda: compositor_through(['grade', 'vignette', None]))


def compositor_through(names):
    editor = held['compositor']
    if not names:
        later(200, compositor_popups)
        return
    for identity, item in editor.items.items():
        item.setSelected(identity == names[0])
    later(500, lambda: (grab(editor, '%s compositor, %s' % (12 - len(names), names[0] or 'nothing chosen')), compositor_through(names[1:])))


def compositor_popups():
    editor = held['compositor']
    menu = editor.menus[2]
    menu.popup(editor.mapToGlobal(QtCore.QPoint(40, 40)))
    grab(menu, '12 compositor, a menu')
    menu.hide()
    # The graph is not written to the scene: nothing of the test is kept.
    editor.write_timer.stop()
    editor.pending = None
    finish()


try:
    lx.eval('!scene.new')
    modos_look()
    held['item'] = material()
    later(1500, open_graph)
except Exception:
    result['errors'].append('begin: ' + traceback.format_exc())
    finish()
save()

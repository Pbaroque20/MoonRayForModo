# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Pictures of the MoonShine graph editor and the Compositor, drawn outside Modo in Modo's own style sheet, font and colours, to
judge their look by while it is worked on (moonray_modo/editor_style.py). The material, a pattern, a ramp and an image chosen
in turn, nothing chosen, the Add Node popup, a menu, the colour popup, the ramp's window; docked; the Compositor with a
Grade, a Vignette, a Cryptomatte and nothing chosen. PNGs in test-results/editor-look/offscreen, or the folder named first; a
second word draws only those whose name holds it. Prints how long the windows and the material's settings took.

What Modo itself makes of it is seen by tools/probe_gui_editor_look.py, whose modo.json says what is set here. Nothing is
rendered, and the settings and the cache are this script's own.

Run with Modo's Python (PySide2) as tools/check_colour_popup.py says."""
import atexit
import copy
import json
import os
import pathlib
import shutil
import sys
import tempfile
import time
import types
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODO = pathlib.Path(r'C:\Program Files\Modo16.1v9\modo')
OUT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'test-results/editor-look/offscreen'
ONLY = sys.argv[2] if len(sys.argv) > 2 else ''
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QPA_PLATFORM_PLUGIN_PATH', str(MODO / 'qtplugins/platforms'))
# (Without it the offscreen platform finds no font, and draws no letters.)
os.environ.setdefault('QT_QPA_FONTDIR', 'C:/Windows/Fonts')
for folder in (MODO, MODO / 'resrc/python3kit/extra64'):
    if folder.is_dir() and hasattr(os, 'add_dll_directory'):
        os.add_dll_directory(str(folder))
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for name in ('lx', 'lxu', 'lxu.command', 'lxu.object', 'lxu.select', 'modo', 'modo.constants'):
    sys.modules.setdefault(name, mock.MagicMock())


class Interfaces(types.ModuleType):
    """Modo's lxifc: a class of each name, for the kit's own to be made from."""
    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        return type(name, (), {})


sys.modules.setdefault('lxifc', Interfaces('lxifc'))
WORK = pathlib.Path(tempfile.mkdtemp(prefix='editor-look-')).resolve()
os.environ['LOCALAPPDATA'] = str(WORK)

from PySide2 import QtCore, QtGui, QtWidgets  # noqa: E402

QtCore.QCoreApplication.addLibraryPath(str(MODO / 'qtplugins'))
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
app.setFont(QtGui.QFont('Tahoma', 8))
app.setStyleSheet('file:///' + (MODO / 'resrc/style/style.css').as_posix())


class Settings:
    """QSettings, kept in this script: the real ones are the user's."""
    held = {}

    def __init__(self, *args):
        pass

    def value(self, key, default=None, *args):
        return self.held.get(key, default)

    def contains(self, key):
        return key in self.held

    def setValue(self, key, value):
        self.held[key] = value


QtCore.QSettings = Settings
import lx  # noqa: E402
from moonray_modo import (cache_folder, compositor, compositor_editor, graph_dock, native, node_editor, nodes, persistent,  # noqa: E402
                          preview_diagnostics, properties)

assert WORK in cache_folder.root().parents, cache_folder.root()
native.tool = lambda name, *args, **kwargs: WORK / 'no-runtime' / name
persistent.supported = lambda *args, **kwargs: False
node_editor.modo_images = lambda: []
node_editor.graph_materials = lambda: [('Copper (Material)  /  Copper', material)]


@atexit.register
def tidy():
    """The folder goes, once the log in it is let go."""
    import faulthandler
    stream, preview_diagnostics._stream = preview_diagnostics._stream, None
    if stream is not None:
        faulthandler.disable()
        stream.close()
    shutil.rmtree(str(WORK), ignore_errors=True)


class Material:
    """A material with a graph, read and written as Modo's is: by its MRAY tag."""
    id, name, type, parent = 'advancedMaterial007', 'Copper', 'advancedMaterial', None

    def __init__(self, graph):
        self.tag = json.dumps({'moonshine_override': True, 'node_graph': graph})

    def readTag(self, name):
        return self.tag


def evaluated(command):
    if command.startswith('moonray.material.applyGraph'):
        material.tag = json.dumps(properties.decode(command.split(' ')[-1]))
    return mock.MagicMock()


lx.eval = evaluated
lx.out = lambda *words: None


def not_opened(item, exc, *args):
    raise exc


node_editor.open_failed = not_opened


def wait(milliseconds):
    end = QtCore.QElapsedTimer(); end.start()
    while end.elapsed() < milliseconds:
        app.processEvents(QtCore.QEventLoop.AllEvents, 10)


def grab(widget, name):
    if ONLY in name:
        app.processEvents()
        widget.grab().save(str(OUT / (name + '.png')))


def wanted(*names):
    return any(ONLY in name for name in names)


def material_graph():
    """A graph with values as they start, edited ones and wired ones, as the probe in Modo makes it."""
    graph = nodes.new()
    root = graph['root']
    graph['nodes'][root]['position'] = [560, 0]
    kind, specs = graph['nodes'][root]['type'], nodes.specs(graph['nodes'][root]['type'])

    def node(name, kind, x, y, parameters=None, inputs=None):
        graph['nodes'][name] = {'type': kind, 'parameters': dict(parameters or {}), 'inputs': dict(inputs or {}), 'position': [x, y]}
    kinds = nodes.kinds()
    node('pattern', next(k for k in kinds if 'noise' in k.lower()), -120, -60)
    node('ramp', next(k for k in kinds if 'ramp' in k.lower()), 200, -60)
    node('picture', 'image', 200, 220, {'image_file': 'D:/textures/copper_scratches_<UDIM>.exr'} if 'image_file' in nodes.specs('image') else {})
    first = next(key for key in nodes.specs(graph['nodes']['ramp']['type']) if nodes.connectable(graph['nodes']['ramp']['type'], key))
    graph['nodes']['ramp']['inputs'][first] = 'pattern'
    wired = [key for key in ('albedo', 'roughness', 'specular_roughness', 'base_color', 'specular') if key in specs][:2]
    for key, source in zip(wired, ('ramp', 'picture')):
        graph['nodes'][root].setdefault('inputs', {})[key] = source
    numbers = [key for key, spec in specs.items() if spec['type'] == 'Float' and not spec.get('enum') and key not in wired][:14]
    for key, value in list(zip(numbers[2::5], (0.35, 0.8, 0.15))) + [(numbers[1], 0.65)]:
        graph['nodes'][root].setdefault('parameters', {})[key] = value
    return nodes.validate(graph) if hasattr(nodes, 'validate') else graph


# ---- the MoonShine graph editor
OUT.mkdir(parents=True, exist_ok=True)
material = Material(material_graph())
took = {}
if wanted('1 graph', '2 graph', '3 graph', '4 graph', '5 graph', '6 graph', '7 graph', 'graph, the colour popup', 'graph, the ramp', 'graph, a list opened', 'graph, a question',
          'graph, a transform'):
    began = time.perf_counter()
    editor = node_editor.Editor(material)
    editor.show(); app.processEvents()
    took['graph window'] = time.perf_counter() - began

    def chosen(identity):
        editor.canvas.clearSelection()
        if identity:
            editor.items[identity].setSelected(True)
        editor.inspect()
        wait(60)
    began = time.perf_counter()
    chosen(editor.graph['root'])
    took["the material's settings filled"] = time.perf_counter() - began
    grab(editor, '1 graph, the material')
    for number, name in enumerate(('pattern', 'ramp', 'picture'), 2):
        if wanted('%d graph' % number, 'graph, ' + name):
            chosen(name); grab(editor, '%d graph, %s' % (number, name))
    chosen(None); grab(editor, '5 graph, nothing chosen')
    for number, menu in enumerate(editor.menus):
        if wanted('6 graph, menu'):
            menu.popup(editor.mapToGlobal(QtCore.QPoint(40, 40))); grab(menu, '6 graph, menu %d' % number); menu.hide()
    if wanted('7 graph, Add Node'):
        editor.quick_add()
        popup = next((w for w in app.topLevelWidgets() + editor.findChildren(QtWidgets.QFrame) if type(w).__name__ == 'QuickAdd'), None)
        popup.search.setText('noi'); grab(popup, '7 graph, Add Node'); popup.close()
    if wanted('graph, the ramp'):
        from moonray_modo.ramp_editor import RampDialog
        window = RampDialog('RampMap: Ramp', [0.0, 0.4, 1.0], [[0.1, 0.02, 0.01], [0.8, 0.3, 0.1], [1.0, 0.9, 0.7]], [1, 1, 1], True, editor)
        window.show(); wait(60); grab(window, '13 graph, the ramp'); window.close()
    if wanted('graph, the colour popup'):
        from moonray_modo import colour_popup
        made = [value for value in vars(colour_popup).values() if isinstance(value, type) and issubclass(value, QtWidgets.QWidget) and 'opup' in value.__name__]
        print('colour popup:', [each.__name__ for each in made])
        QtCore.QTimer.singleShot(150, lambda: [(grab(w, '14 graph, the colour popup'), w.close()) for w in app.topLevelWidgets() if w.objectName() == 'MoonRayColourPopup'])
        colour_popup.pick([0.8, 0.45, 0.2], editor, editor.property_title, lambda rgb: None, 'Albedo')
    if wanted('17 graph, a list opened'):
        editor.canvas.clearSelection(); editor.items[editor.graph['root']].setSelected(True); wait(700)
        choice = max(editor.table.findChildren(QtWidgets.QComboBox), key=lambda field: field.count())
        choice.showPopup(); wait(120); grab(choice.view().window(), '17 graph, a list opened'); choice.hidePopup()
    if wanted('18 graph, a question', '19 graph, a transform'):
        # (A message box ends the process here: Qt asks Windows for its window's menu, and there is no such window. The probe in
        # Modo has one, tools/probe_gui_editor_look.py.)
        asked = QtWidgets.QInputDialog(editor)
        asked.setWindowTitle('Save Preset'); asked.setLabelText('Name of the preset'); asked.setTextValue('Copper')
        asked.show(); wait(60); grab(asked, '18 graph, a question'); asked.close()
        from moonray_modo.node_widgets import MatrixDialog
        turned = MatrixDialog('Transform', [[0.0, 0.5, 0.0], [0.0, 45.0, 0.0], [1.0, 1.0, 1.0]], editor)
        turned.show(); wait(60); grab(turned, '19 graph, a transform'); turned.close()
    editor.reject()

# ---- docked, as in one of Modo's viewports
if wanted('8 graph, docked', '15 graph, an empty dock'):
    window = QtWidgets.QWidget(); box = QtWidgets.QVBoxLayout(window); box.setContentsMargins(0, 0, 0, 0)
    dock = graph_dock.GraphDock(window); box.addWidget(dock)
    window.resize(1100, 560); window.show(); wait(60)
    grab(window, '15 graph, an empty dock')
    dock.show_material(material); wait(200)
    if dock.editor is not None:
        dock.editor.show_inputs.setChecked(True)
        dock.editor.items[dock.editor.graph['root']].setSelected(True); wait(700)
    grab(window, '8 graph, docked')
    dock.dispose(); window.close()


# ---- the Compositor
class Told(QtCore.QObject):
    notice = QtCore.Signal(str)
    image_object = QtCore.Signal(QtGui.QImage)


class Composite:
    def __init__(self):
        self.followers, self.viewers, self.drawers = [], [], []

    def edited(self, graph):
        pass

    def written(self):
        pass


class Panel:
    def __init__(self):
        self.told, self.scene = Told(), {}
        buffers = mock.Mock(notice=self.told.notice, compositor=Composite(), frame=None, key='beauty', displayed=None)
        self.renderer, self.preview = mock.Mock(buffers=buffers, image_object=self.told.image_object), mock.Mock()
        self.buffer = QtWidgets.QComboBox()
        for words, key in (('Beauty', 'beauty'), ('Denoised Beauty', 'denoised'), ('Diffuse', 'diffuse'), ('Glossy', 'glossy'), ('Albedo', 'albedo'), ('Shadow', 'shadow'),
                           ('Emission', 'emission'), ('Camera depth', 'depth'), ('Shading normal', 'normal'), ('Motion vectors', 'motion')):
            self.buffer.addItem(words, key)

    def _settings_values_stored(self):
        return {'compositor': copy.deepcopy(self.scene)}

    _settings_values = _settings_values_stored

    def _store(self, compositor):
        self.scene = copy.deepcopy(compositor)
        return True


if wanted('9 compositor', '10 compositor', '11 compositor', '12 compositor', '16 compositor'):
    panel = Panel()
    began = time.perf_counter()
    editor = compositor_editor.Editor(panel)
    editor.show(); app.processEvents()
    took['compositor window'] = time.perf_counter() - began

    def node(kind, parameters, inputs, x, y=0):
        return {'type': kind, 'parameters': parameters, 'inputs': inputs, 'position': [x, y]}
    editor.graph = compositor.validate({'nodes': {
        'in': node('input', {'buffer': 'beauty'}, {}, 0), 'spec': node('input', {'buffer': 'glossy'}, {}, 0, 100),
        'grade': node('grade', {'exposure': 0.5, 'saturation': 0.8, 'tint': [1.0, 0.9, 0.6]}, {'image': 'in'}, 220),
        'colour': node('constant', {'color': [0.02, 0.05, 0.1]}, {}, 0, 200),
        'glow': node('glow', {}, {'image': 'spec'}, 220, 120),
        'add': node('sum', {}, dict(zip(compositor.SUM_INPUTS, ('grade', 'glow', 'colour'))), 440),
        'matte': node('cryptomatte', {}, {}, 220, 260),
        'vignette': node('vignette', {'amount': 0.2, 'falloff': 1.0}, {'image': 'add'}, 660), 'out': node('output', {}, {'image': 'vignette'}, 880)}, 'root': 'out'})
    editor.rebuild(); editor.frame(everything=True)
    for number, name in ((9, 'grade'), (10, 'vignette'), (16, 'matte'), (11, None)):
        for identity, item in editor.items.items():
            item.setSelected(identity == name)
        wait(60); grab(editor, '%d compositor, %s' % (number, name or 'nothing chosen'))
    for number, menu in enumerate(editor.menus):
        if wanted('12 compositor, menu'):
            menu.popup(editor.mapToGlobal(QtCore.QPoint(40, 40))); grab(menu, '12 compositor, menu %d' % number); menu.hide()
    editor.write_timer.stop(); editor.reject()
print(', '.join('%s %.2f s' % (name, seconds) for name, seconds in took.items()))
print('pictures in', OUT)

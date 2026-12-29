# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Pictures of the kit's dialogs, those the MoonRay menu opens and the questions, prompts and progress bars between them, drawn outside
Modo in Modo's own style sheet and font, to judge their look by while it is worked on (moonray_modo/editor_style.py). Everything in
them is made up here: no scene, no renderer, and settings and a cache folder of this script's own.

PNGs in test-results/dialog-look, or the folder named first; a second word draws only those whose name holds it. A window that could not
be made is named with its reason, and the script ends with 1; so it does where one of them does not wear the look.

Run with Modo's Python (PySide2) as tools/check_colour_popup.py says. (A message box is drawn without being shown: shown, Qt asks Windows
for its window's menu, and there is no such window here.)"""
import atexit
import json
import os
import pathlib
import shutil
import sys
import tempfile
import time
import traceback
import types
from types import SimpleNamespace
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODO = pathlib.Path(r'C:\Program Files\Modo16.1v9\modo')
OUT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'test-results/dialog-look'
ONLY = sys.argv[2].lower() if len(sys.argv) > 2 else ''
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QPA_PLATFORM_PLUGIN_PATH', str(MODO / 'qtplugins/platforms'))
os.environ.setdefault('QT_QPA_FONTDIR', 'C:/Windows/Fonts')
for folder in (MODO, MODO / 'resrc/python3kit/extra64'):
    if folder.is_dir() and hasattr(os, 'add_dll_directory'):
        os.add_dll_directory(str(folder))
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for name in ('lx', 'lxu', 'lxu.attributes', 'lxu.command', 'lxu.object', 'lxu.select', 'lxu.utils', 'modo', 'modo.constants'):
    sys.modules.setdefault(name, mock.MagicMock())


class Interfaces(types.ModuleType):
    """Modo's lxifc: a class of each name, for the kit's own to be made from."""
    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        return type(name, (), {})


sys.modules.setdefault('lxifc', Interfaces('lxifc'))
WORK = pathlib.Path(tempfile.mkdtemp(prefix='dialog-look-')).resolve()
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

    def remove(self, key):
        self.held.pop(key, None)

    def sync(self):
        pass


QtCore.QSettings = Settings
import modo  # noqa: E402
from moonray_modo import cache_folder, editor_style, native  # noqa: E402

assert WORK in cache_folder.root().parents, cache_folder.root()
native.tool = lambda name, *args, **kwargs: WORK / 'no-runtime' / name


@atexit.register
def tidy():
    shutil.rmtree(str(WORK), ignore_errors=True)


# ---- a scene made up
class Item:
    def __init__(self, name, kind, identity=None, parent=None):
        self.name, self.type, self.id, self.parent = name, kind, identity or '%s%03d' % (kind, len(name)), parent

    def channel(self, name):
        return mock.Mock(get=lambda *a: 0, set=lambda *a: None)

    def readTag(self, name):
        raise LookupError(name)


MESHES = [Item(name, 'mesh', 'mesh%03d' % at) for at, name in enumerate(('Body', 'Bonnet', 'Seat Left', 'Seat Right', 'Wheel Front', 'Wheel Rear', 'Windscreen'))]
LIGHTS = [Item(name, 'areaLight', 'light%03d' % at) for at, name in enumerate(('Key', 'Fill', 'Rim'))]
CAMERAS = [Item('Camera', 'camera', 'camera001'), Item('Close Up', 'camera', 'camera002')]


class Scene:
    name, filename, fps, currentRange = 'coffee_maker.lxo', 'D:/scenes/coffee_maker.lxo', 24.0, (1, 120)
    selected = MESHES[:1]
    renderItem = Item('Render', 'polyRender')

    def items(self, kind=None, superType=True, **named):
        return {'light': LIGHTS, 'locator': MESHES + LIGHTS + CAMERAS, 'mesh': MESHES, 'camera': CAMERAS, 'environment': [Item('Environment', 'environment')]}.get(kind, [])


modo.Scene = Scene
EXPRESSIONS = [{'name': 'diffuse_light', 'kind': 'lpe', 'expression': 'C<RD>.*L'}, {'name': 'key_light', 'kind': 'lpe', 'expression': "C.*<L.'key'>"},
               {'name': 'wrong', 'kind': 'lpe', 'expression': 'C<RD.*L'}, {'name': 'visibility', 'kind': 'visibility', 'expression': ''}]

# ---- drawing
failures, drawn = [], []
now = ['']


def wait(milliseconds=40):
    end = QtCore.QElapsedTimer()
    end.start()
    while end.elapsed() < milliseconds:
        app.processEvents(QtCore.QEventLoop.AllEvents, 10)


def grab(window, name):
    if not any(held.styleSheet() in (editor_style.sheet(), editor_style.sheet(True)) for held in lineage(window)):
        failures.append('%s: not in the look' % name)
    window.grab().save(str(OUT / (name + '.png')))
    drawn.append(name)


def lineage(widget):
    """A widget and what it stands in, up to the window a dialog was opened from."""
    while widget is not None:
        yield widget
        widget = widget.parentWidget()


def picture(window, name=None):
    window.show()
    wait()
    grab(window, name or now[0])


def executed(dialog):
    """In the place of a dialog's own exec_: drawn, and closed."""
    picture(dialog)
    dialog.close()
    return QtWidgets.QDialog.Rejected


def box_executed(box):
    # (Its size is made up as it is shown, which it cannot be: what its words need.)
    label = box.findChild(QtWidgets.QLabel, 'qt_msgbox_label')
    if label is not None and len(label.text()) > 60:
        label.setWordWrap(True)
        label.setMinimumWidth(420)
    box.adjustSize()
    grab(box, now[0])
    return QtWidgets.QMessageBox.Cancel


def asked(kind):
    def ask(parent, title, text, *args, **named):
        box = QtWidgets.QMessageBox(kind, title, text, parent=parent)
        if args:
            box.setStandardButtons(args[0])
        return box_executed(box)
    return staticmethod(ask)


QtWidgets.QDialog.exec_ = executed
QtWidgets.QMessageBox.exec_ = box_executed
for word, kind in (('question', QtWidgets.QMessageBox.Question), ('information', QtWidgets.QMessageBox.Information), ('warning', QtWidgets.QMessageBox.Warning)):
    setattr(QtWidgets.QMessageBox, word, asked(kind))
WINDOWS = []


def window(name):
    def held(make):
        WINDOWS.append((name, make))
        return make
    return held


# ---- the windows, in the menu's order
@window('01 render animation')
def _():
    from moonray_modo.output_dialog import AnimationDialog
    picture(AnimationDialog(Settings(), None, {'folder': 'D:/renders/coffee', 'last': 120}, lambda *a, **k: 'Camera: motion blur on, 0.5 of a frame; depth of field off.',
                            [('Render camera', ''), ('Close Up', 'camera002')]))


def sequence_window():
    from moonray_modo import animation_progress
    sequence = SimpleNamespace(panel=None, frame=34, directory='D:/renders/coffee', running=True, total=120, completed=list(range(33)))
    held = animation_progress.watched(sequence)
    held.label = 'MoonRay XPU2: 61 %, 12 s left of this frame'
    return animation_progress._window_class()(sequence)


@window('02 animation progress')
def _():
    made = sequence_window()
    made.refresh()
    picture(made)
    made.over = True


@window('02 animation progress, cancel')
def _():
    sequence_window().ask_cancel()


@window('03 camera sequence')
def _():
    from moonray_modo import camera_sequence_dialog as module
    module.cameras = lambda scene: [('Modo camera: Camera', 'camera001'), ('Modo camera: Close Up', 'camera002')]
    picture(module.CameraSequence(None, {'enabled': True, 'keys': [{'camera': 'camera001', 'first': 1, 'last': 60}, {'camera': 'camera002', 'first': 61, 'last': 100}]},
                                  Scene(), (1, 120), 1))


@window('04 playblast')
def _():
    from moonray_modo.playblast import PlayblastDialog
    picture(PlayblastDialog(Settings(), 960, 1920, True))


@window('04 playblast, player')
def _():
    from moonray_modo.playblast import Player
    files = []
    for at in range(3):
        image = QtGui.QImage(640, 360, QtGui.QImage.Format_RGB32)
        image.fill(QtGui.QColor(60 + 30 * at, 90, 120))
        files.append(str(WORK / ('playblast.%04d.png' % at)))
        image.save(files[-1])
    made = Player(files, 24)
    made.timer.stop()
    picture(made)


class Panel(QtWidgets.QWidget):
    """The preview window, as far as its dialogs need it: made from the kit's own class of them."""
    def __new__(cls):
        from moonray_modo.panel_tools import Tools
        made = type('Panel', (Tools, QtWidgets.QWidget), {})()
        made.status, made.settings = QtWidgets.QLabel(), Settings()
        made._output_busy = lambda: False
        made._settings_values = lambda: {'denoising': {}}
        made._failed = lambda words: failures.append('%s: %s' % (now[0], words))
        made._save_path = lambda *a: ''
        made.renderer = SimpleNamespace(log='\n'.join('00:00:%02d  Rendering pass %d of 32' % (at, at) for at in range(30)), buffers=SimpleNamespace(frame=None))
        made._capture = lambda: {'warnings': ['One image could not be found.']}
        return made


@window('05 bake')
def _():
    Panel().bake_texture()


@window('06 light links')
def _():
    from moonray_modo.production_dialog import Controls
    made = Controls({'objects': {}, 'lights': {}})
    picture(made)
    # The two pages as they are when scrolled through: all of each at once.
    made.resize(made.width(), 1560)
    picture(made, now[0] + ', whole')
    made.findChild(QtWidgets.QTabWidget).setCurrentIndex(1)
    made.resize(made.width(), 1900)
    picture(made, now[0] + ', lights, whole')


@window('07 light path expressions')
def _():
    from moonray_modo.outputs_dialog import OutputsDialog
    picture(OutputsDialog(EXPRESSIONS))


@window('08 color spaces')
def _():
    from moonray_modo.assets_dialog import AssetsDialog
    picture(AssetsDialog({'rules': [{'path': 'D:/textures/wood_<UDIM>.exr', 'space': 'raw'}, {'path': 'D:/textures/label.png', 'space': 'sRGB'}]}))


@window('09 preview preferences')
def _():
    from moonray_modo import preferences, temporary_images
    temporary_images.room = lambda: (3 * 1024 ** 2, 5 * 1024 ** 2)
    made = preferences.Dialog(preferences.Preferences())
    made.show()
    wait(350)
    grab(made, now[0])
    now[0] += ', clear cache'
    made._clear_cache()


@window('10 assign material')
def _():
    from moonray_modo import material_editor
    material_editor.choose('the 2 meshes selected', ['Brick', 'Copper'], lambda name: {'shader': 'DwaMetalMaterial', 'color': [0.6, 0.2, 0.1]} if name == 'Copper' else None)


@window('11 edit material')
def _():
    from moonray_modo import material_editor, properties
    properties.read, held = lambda item: {'native_shader': 'DwaMetalMaterial', 'native_parameters': {}}, properties.read
    try:
        material_editor.edit(Item('Copper', 'advancedMaterial'), Scene())
    finally:
        properties.read = held


@window('12 shader tree')
def _():
    from moonray_modo import shader_tree_dialog as module
    module.has_layers = lambda: False
    module.choose()
    now[0] = '12 shader tree, summary'
    module.summary(['12 materials converted.', '34 image layers moved into graphs.', 'Two layers were left as they are.'])
    now[0] = '12 shader tree, progress'
    held = module.Progress('Reading the scene...')
    held.step('Material 12 of 40: Copper', 12, 40)
    wait()
    grab(held.dialog, now[0])
    held.close()


@window('13 rounded edges')
def _():
    from moonray_modo import round_transfer as module
    module.run = lambda mode, *a: [SimpleNamespace(width=0.002, tab_width=0.0), SimpleNamespace(width=0.0, tab_width=0.001)]
    module.selected_meshes = lambda: ['mesh001']
    module.dialog()


@window('14 asset library')
def _():
    from moonray_modo import asset_browser as module
    rows = [{'name': name, 'category': category, 'path': 'D:/assets/%s%s' % (name, ending), 'description': ''} for name, category, ending in (
        ('Copper', 'Saved materials', '.moonmat.json'), ('Studio', 'Scenes', '.rdla'), ('Smoke', 'Volumes', '.vdb'), ('Chair', 'Models', '.obj'), ('Wood', 'Images', '.exr'))]
    module.library.scan = lambda roots: iter([rows])
    made = module.Browser()
    made.show()
    wait(250)
    made.list.setCurrentRow(1)
    picture(made)


@window('15 import rdl')
def _():
    from moonray_modo.rdl_import_dialog import Dialog
    made = Dialog()
    made.report.setPlainText('12 meshes, 3 lights and 8 materials ready.')
    made.stage.setText('Describing the scene: 1,200 of 4,800 objects (0:12)')
    made.stage.setVisible(True)
    made.bar.setValue(250)
    made.bar.setVisible(True)
    picture(made)


@window('16 convert lxo')
def _():
    from moonray_modo.lxo_convert_window import Window
    made = Window()
    for name, state in (('coffee_maker.lxo', 'Done'), ('cloister.lxo', 'Converting...'), ('spheres.lxo', 'Waiting')):
        made.scenes.addTopLevelItem(QtWidgets.QTreeWidgetItem([name, state, 'D:/scenes/' + name.replace('.lxo', '.rdla')]))
    picture(made)


@window('17 report assets')
def _():
    from moonray_modo import assets
    assets.inventory = lambda scene: [{'missing': False, 'tiles': 1, 'bytes': 3 * 1024 ** 2, 'path': 'D:/textures/label.png'}, {'missing': True, 'tiles': 0, 'bytes': 0, 'path': 'D:/textures/wood.exr'}]
    Panel()._report_assets()


@window('18 relink images')
def _():
    from moonray_modo import asset_relink as module
    module.missing_clips = lambda scene: [(Item('wood', 'videoStill'), 'D:/old/wood.exr')]
    module.missing_graph_images = lambda scene: []
    module.show()
    now[0] = '18 relink images, none missing'
    module.missing_clips = lambda scene: []
    module.show()


@window('19 links')
def _():
    from moonray_modo import links, links_window
    links.rows = lambda embedded=True: [
        {'id': 'mesh001', 'name': 'Body', 'state': links.LINKED, 'status': links.OK, 'file': 'D:/scenes/coffee_links/Body.lxo', 'standin': 'Box'},
        {'id': 'mesh002', 'name': 'Seat Left', 'state': links.EDITING, 'status': links.EDITED, 'file': 'D:/scenes/coffee_links/Seat Left.lxo', 'standin': ''},
        {'id': 'mesh003', 'name': 'Wheel Front', 'state': links.LINKED, 'status': links.MISSING, 'file': 'D:/scenes/coffee_links/Wheel Front.lxo', 'standin': 'Tyre'},
        {'id': 'mesh004', 'name': 'Bonnet', 'state': links.EMBEDDED, 'status': links.OK, 'file': '', 'standin': ''}]
    made = links_window.Window()
    made.tree.topLevelItem(0).setSelected(True)
    picture(made)


@window('20 package for render')
def _():
    from moonray_modo import render_package
    from moonray_modo.render_package_dialog import RenderPackageDialog
    render_package.folder_size = lambda *a: 780 * 1024 ** 2
    made = RenderPackageDialog(None, WORK, (1, 120), '0.6.5.3')
    made.view.setPlainText('Found\n  D:/textures/label.png  3.0 MB\n\nMissing\n  D:/textures/wood.exr')
    made.status.setText('Checked: 1 file found, 1 missing.')
    picture(made)


@window('21 render log')
def _():
    Panel().show_log()


@window('22 terminal')
def _():
    from moonray_modo import terminal, terminal_window
    lines = [(1, time.time(), 'command', 'MoonRay', 'moonray.exe -in scene.rdla -out beauty.exr'), (2, time.time(), 'out', 'MoonRay', 'Loading scene...'),
             (3, time.time(), 'status', 'MoonRay', 'Rendering, 40 %'), (4, time.time(), 'fail', 'XPU2', 'ended with 1')]
    terminal.entries = lambda after=0: [line for line in lines if line[0] > after]
    picture(terminal_window.TerminalWindow())


@window('23 rhizome')
def _():
    from moonray_modo import rhizome_window as module
    module.available = lambda: True
    module.running_pid = lambda role: None
    module.hash_of = lambda role: '0123456789abcdef' * 4
    module.run_verb = lambda *a, **k: (0, 'MoonRay XPU2 Rhizome: no rule yet')
    members = [{'hash': 'a1b2c3d4e5f6a7b8', 'self': True, 'address': '192.0.2.4:7100', 'role': 'master', 'state': 'rendering', 'rate': 4.2e6, 'chunks': 12}]
    module.read_status = lambda role: {'members': members, 'job': 'coffee', 'frame': {'chunks': 40, 'back': 12}}
    module.log_tail = lambda role: 'Waiting for nodes...'
    made = module.Window()
    for at in range(made.tabs.count()):
        made.tabs.setCurrentIndex(at)
        made.refresh()
        picture(made, '%s, %s' % (now[0], made.tabs.tabText(at).lower()))
    made.timer.stop()


@window('24 report a problem')
def _():
    from moonray_modo import engine_report as module
    module.gather = lambda panel: ('MoonRay ended with 1', [('Kit', '0.6.5.3'), ('Preview', 'MoonRay XPU2, RT')], 'Render log', 'Terminal')
    module.scene_summary = lambda: [('Meshes', '7')]
    module.show(None)


@window('25 about')
def _():
    from moonray_modo import about
    about.show(None)


@window('26 check installed files')
def _():
    from moonray_modo import about, install_audit
    install_audit.audit = lambda **named: {'found': True}
    install_audit.mend = lambda *a: False
    install_audit.remember = lambda *a, **k: None
    install_audit.told = lambda found: '4,812 files compared. 3 are left over from an older version.'
    install_audit.leftovers = lambda found: ['a', 'b', 'c']

    def looked(dialog):
        dialog.show()
        wait(400)
        grab(dialog, now[0])
        now[0] += ', remove leftovers'
        next(button for button in dialog.findChildren(QtWidgets.QPushButton) if button.text().startswith('Remove')).click()
        dialog.close()
    QtWidgets.QDialog.exec_, held = looked, QtWidgets.QDialog.exec_
    try:
        about.check_files(None)
    finally:
        QtWidgets.QDialog.exec_ = held


@window('27 texture manager')
def _():
    from moonray_modo import texture_manager_dialog as module
    module.image_size = lambda path, runtime=None: (4096, 2048, str(path).endswith('.exr'))
    picture(module.TextureManager([{'path': 'D:/textures/label.png', 'files': ['a']}, {'path': 'D:/textures/wood_<UDIM>.exr', 'files': ['a', 'b']}, {'path': 'D:/textures/gone.png', 'files': []},
                                   {'path': 'D:/textures/wood_normal.png', 'files': ['a'], 'relief': True}], {}, 960))


@window('28 export aovs')
def _():
    from moonray_modo.export_dialog import ExportAOVs
    picture(ExportAOVs(None, [('beauty', 'Beauty', 'Pictures', ''), ('denoised', 'Denoised Beauty', 'Pictures', ''), ('diffuse', 'Diffuse', 'Light', ''), ('glossy', 'Glossy', 'Light', ''),
                              ('depth', 'Camera depth', 'Surface data', ''), ('crypto', 'Cryptomatte', 'Surface data', 'cryptomatte')], Settings(), 'The outputs of render 4, 1920 x 1080.'))


@window('29 image viewer')
def _():
    from moonray_modo.image_viewer import ImageViewer
    image = QtGui.QImage(640, 360, QtGui.QImage.Format_RGB32)
    image.fill(QtGui.QColor(70, 100, 130))
    image.save(str(WORK / 'label.png'))
    picture(ImageViewer([str(WORK / 'label.png'), str(WORK / 'label.png')]))


@window('30 save image, alpha')
def _():
    Panel()._ask_png_alpha()


@window('31 questions and prompts')
def _():
    """What the kit's commands say and ask, opened from Modo with no window of the kit's behind them."""
    name = now[0]
    now[0] = name + ', ask'
    editor_style.ask('Restart Render', 'Are you sure you want to restart render? Current progress will be lost.', 'Restart', careful=True)
    now[0] = name + ', say'
    editor_style.say('Import MaterialX Material', 'This MaterialX file could not be imported.\n\nD:/textures/wood.mtlx: no material in it.', 'Warning')
    now[0] = name + ', prompt'
    editor_style.prompt('New Weight Map', 'Letters, numbers and underscores:', 'density')


@window('32 subsurface neighbours')
def _():
    source = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_material_forms.py').read_text(encoding='utf-8')
    assert "editor_style.window(QtWidgets.QDialog(),'Subsurface neighbours'" in source
    made = editor_style.window(QtWidgets.QDialog(), 'Subsurface neighbours', (400, 460))
    layout, foot = editor_style.laid(made)
    layout.addWidget(editor_style.words("Light that scatters inside this material also crosses into the meshes ticked here, the one wearing the material and those it meets."))
    held = QtWidgets.QListWidget()
    layout.addWidget(held, 1)
    for at, mesh in enumerate(MESHES):
        row = QtWidgets.QListWidgetItem(mesh.name, held)
        row.setFlags(row.flags() | QtCore.Qt.ItemIsUserCheckable)
        row.setCheckState(QtCore.Qt.Checked if at < 2 else QtCore.Qt.Unchecked)
    editor_style.answers(made, foot)
    picture(made)


@window('33 the preview\'s menus')
def _():
    from moonray_modo import panel

    class Preview(QtWidgets.QWidget):
        """As much of the preview window as its menus ask of it."""
        preferences = SimpleNamespace(get=lambda key: key in ('show_buckets', 'rt_motion_blur'), set=lambda *a: None)
        preview = SimpleNamespace(fit=lambda: None, actual_size=lambda: None)
        _continuable, _rendering = object(), False
        _options_menu, _image_menu, _solo_menu = panel.Panel._options_menu, panel.Panel._image_menu, panel.Panel._solo_menu
        _settings_values = staticmethod(lambda: {'denoising': {'engine': 'optix', 'safe': True, 'smart': 'off'}})
        _denoise_switches_away = _xpu2_previews = staticmethod(lambda: None)

        def __getattr__(self, name):
            return lambda *a, **k: None

    held, name = Preview(), now[0]
    menus = [('options', held._options_menu()), ('right click', held._image_menu(QtCore.QPoint(3, 4)))]
    menus += [('preview material', held.clay_menu), ('smart render', held._smart_menu), ('safe denoising', held._safe_menu)]
    for title, menu in menus:
        menu.ensurePolished()
        menu.adjustSize()
        grab(menu, '%s, %s' % (name, title))
    kept.append(held)


# ---- drawn
OUT.mkdir(parents=True, exist_ok=True)
began = time.perf_counter()
kept = []
for name, make in WINDOWS:
    if ONLY not in name:
        continue
    now[0] = name
    try:
        make()
    except Exception:
        failures.append('%s: %s' % (now[0], traceback.format_exc(limit=-3)))
    kept.extend(app.topLevelWidgets())
    for left in app.topLevelWidgets():
        left.hide()
print('%d pictures in %s, %.0f s' % (len(drawn), OUT, time.perf_counter() - began))
for words in failures:
    print('FAILED', words)
print(json.dumps({'drawn': len(drawn), 'failed': len(failures)}))
sys.stdout.flush()
tidy()
# (Without Qt's own end: windows made of Python's classes are taken down in no particular order at the interpreter's.)
os._exit(1 if failures else 0)

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Image files dragged from Explorer onto the MoonShine graph, offscreen: on empty canvas each is an image node, on an image
node its file, on an input a node wired to it, each as one step to undo and one write to the material. The docked editor
stands in a window that takes every drop, as Modo's does: what reaches it is what Modo would have loaded as well.

The drags are sent to the window as Qt's Windows side sends them (an enter, moves, then a drop, or a leave where the last
move was refused), so it is Qt that finds the widget each goes to. Explorer, the pointer's picture and Modo itself are not
in it. Nothing is rendered, and the settings and the cache are this script's own.

And the right-click menu of an image field on a node with several (a triplanar projection's sides): its image in the others; and the
Texture Set window (Node > Texture Set): a list of images made into nodes and wired by their names. And wires: one let go in open
space opens the list of the nodes that take it, a node put on one goes in between, a double-click on one offers what can.
CHECK_PICTURES=<folder> keeps pictures.

Run with Modo's Python (PySide2) as tools/check_colour_popup.py says."""
import atexit
import copy
import json
import os
import pathlib
import shutil
import sys
import tempfile
import types
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODO = pathlib.Path(r'C:\Program Files\Modo16.1v9\modo')
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QPA_PLATFORM_PLUGIN_PATH', str(MODO / 'qtplugins/platforms'))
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
# The kit's cache folder is made here (cache_folder.root), and goes with the script.
WORK = pathlib.Path(tempfile.mkdtemp(prefix='graph-drop-')).resolve()
os.environ['LOCALAPPDATA'] = str(WORK)

from PySide2 import QtCore, QtGui, QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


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
from moonray_modo import (cache_folder, compositor_editor, file_inputs, graph_dock, graph_images, native, node_editor,  # noqa: E402
                          nodes, persistent, preview_diagnostics, properties)

assert WORK in cache_folder.root().parents, cache_folder.root()
# No MoonRay for the nodes' pictures: an image's is made by Qt.
native.tool = lambda name, *args, **kwargs: WORK / 'no-runtime' / name
persistent.supported = lambda *args, **kwargs: False
node_editor.modo_images = lambda: []


@atexit.register
def tidy():
    """The folder goes, once the log in it is let go."""
    import faulthandler
    stream, preview_diagnostics._stream = preview_diagnostics._stream, None
    if stream is not None:
        faulthandler.disable()
        stream.close()
    shutil.rmtree(str(WORK), ignore_errors=True)


failures, checked = [], [0]
said, written, refused = [], [], []


def check(ok, what):
    checked[0] += 1
    if not ok:
        failures.append(what)
        print('FAILED:', what)


class Material:
    """A material with a graph, read and written as Modo's is: by its MRAY tag."""
    id, name, type, parent = 'advancedMaterial007', 'Paint', 'advancedMaterial', None

    def __init__(self, graph):
        self.tag = json.dumps({'moonshine_override': True, 'node_graph': graph})

    def readTag(self, name):
        return self.tag


def evaluated(command):
    if command.startswith('moonray.material.applyGraph'):
        material.tag = json.dumps(properties.decode(command.split(' ')[-1]))
        written.append(command)
    return mock.MagicMock()


lx.eval = evaluated
lx.out = lambda *words: said.append(' '.join(str(word) for word in words))
# What the editor says in a box, which would wait for an answer.
node_editor.Editor.error = lambda self, exc: refused.append(str(exc))


def not_opened(item, exc, *args):
    raise exc


node_editor.open_failed = not_opened

# The files: images (all of them PNG inside, whatever their names say, which Qt reads), and what is no image.
FILES = WORK / 'images'
FILES.mkdir()


def picture(name, colour):
    image = QtGui.QImage(32, 32, QtGui.QImage.Format_RGB32)
    image.fill(QtGui.QColor(colour))
    assert image.save(str(FILES / name), 'PNG'), name
    return (FILES / name).as_posix()


wood, wood_2, wood_10 = picture('wood.png', '#885522'), picture('wood_2.png', '#aa7733'), picture('wood_10.jpg', '#663311')
bump, old = picture('bump.PNG', '#8080ff'), picture('old.png', '#224488')
tiles = [picture('body.%d.png' % number, '#44aa66') for number in (1001, 1002, 1011)]
notes = (FILES / 'notes.txt').as_posix()
pathlib.Path(notes).write_text('not an image')
folder, named_folder = (FILES / 'textures').as_posix(), (FILES / 'folder.png').as_posix()
for made in (folder, named_folder):
    pathlib.Path(made).mkdir()


# Empty canvas, with room for a node about it, under the image node of the graph below.
SPOT = QtCore.QPointF(35, 420)


def start_graph():
    graph = nodes.new()
    root = graph['root']
    graph['nodes'][root]['position'] = [300, 0]
    graph['nodes']['held'] = {'type': 'image', 'parameters': {'file': old, 'srgb': True}, 'inputs': {}, 'position': [-60, 0]}
    graph['nodes'][root].setdefault('inputs', {})['albedo'] = 'held'
    return graph


class Host(QtWidgets.QWidget):
    """Modo's window: it takes any drop that comes to it, and would load the file."""
    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.came = []

    def dragEnterEvent(self, event):
        self.came.append('enter')
        event.acceptProposedAction()

    def dragMoveEvent(self, event):
        event.acceptProposedAction()

    def dropEvent(self, event):
        self.came.append('drop')
        event.acceptProposedAction()


ALL = QtCore.Qt.CopyAction | QtCore.Qt.MoveAction | QtCore.Qt.LinkAction
REFUSED, COPY, LINK = QtCore.Qt.IgnoreAction, QtCore.Qt.CopyAction, QtCore.Qt.LinkAction


class Drag:
    """Files held over a window, as QGuiApplicationPrivate::processDrag and processDrop hand them on from Windows."""
    def __init__(self, window, files=(), actions=ALL, keys=QtCore.Qt.NoModifier, mime=None):
        self.window, self.actions, self.keys, self.inside, self.answer = window, actions, keys, False, REFUSED
        self.mime = mime or QtCore.QMimeData()
        if files:
            self.mime.setUrls([QtCore.QUrl.fromLocalFile(path) for path in files])

    def event(self, kind, point):
        return kind(point, self.actions, self.mime, QtCore.Qt.LeftButton, self.keys)

    def over(self, widget, point):
        """Held over a point of a widget: what the source is answered, which is the pointer's picture."""
        self.at = widget.mapTo(self.window, point)
        handle = self.window.windowHandle()
        if not self.inside:
            self.inside = True
            enter = self.event(QtGui.QDragEnterEvent, self.at)
            app.sendEvent(handle, enter)
            self.answer = enter.dropAction() if enter.isAccepted() else REFUSED
        move = self.event(QtGui.QDragMoveEvent, self.at)
        if self.answer != REFUSED and self.actions & self.answer:
            move.setDropAction(self.answer)
            move.accept()
        app.sendEvent(handle, move)
        self.answer = move.dropAction() if move.isAccepted() else REFUSED
        return self.answer

    def leave(self):
        self.inside = False
        app.sendEvent(self.window.windowHandle(), QtGui.QDragLeaveEvent())

    def let_go(self):
        """The button up where it was last held: Windows drops only where the last answer took the files."""
        if self.answer == REFUSED:
            self.leave()
            return REFUSED
        drop = self.event(QtGui.QDropEvent, self.at)
        app.sendEvent(self.window.windowHandle(), drop)
        self.inside = False
        return drop.dropAction() if drop.isAccepted() else REFUSED


def settle(milliseconds=0):
    """The events and timers of the next while (a drop loads once it has returned; what it says comes 200 ms after)."""
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(milliseconds, loop.quit)
    loop.exec_()
    app.processEvents()


def drop(editor, files, at, **how):
    """Files dropped at a point of the scene, and what came of it."""
    del said[:], written[:], refused[:]
    before, steps = copy.deepcopy(editor.graph), len(editor.undo_states)
    window = editor.window()
    if not editor.view.viewport().rect().contains(editor.view.mapFromScene(at)):
        editor.view.centerOn(at)
    drag = Drag(window, files, **how)
    point = editor.view.mapFromScene(at)
    drag.over(editor.view.viewport(), point)
    held = drag.over(editor.view.viewport(), point + QtCore.QPoint(1, 0))
    outlined = editor.view.outlined
    answer = drag.let_go()
    unchanged = editor.graph == before
    settle()
    return types.SimpleNamespace(before=before, held=held, answer=answer, outlined=outlined, waited=unchanged,
                                 made=[key for key in editor.graph['nodes'] if key not in before['nodes']],
                                 steps=len(editor.undo_states) - steps, written=len(written))


def centre_of(editor, identity):
    return editor.items[identity].sceneBoundingRect().center()


def on_input(editor, key):
    """The middle of an input's row on the material."""
    item = editor.items[editor.graph['root']]
    return QtCore.QPointF(item.pos().x() + 90, item.sockets[key].scenePos().y())


def one_step(editor, result, what):
    """One undo gives back the graph as it was, and the material is written once each way."""
    check(result.answer == COPY and result.held == COPY, what + ': taken as a copy')
    check(result.waited, what + ': loaded only once the drop has returned')
    check(not refused, what + ': no error (%s)' % refused)
    check(result.steps == 1, what + ': one step to undo, not %d' % result.steps)
    settle(node_editor.PUBLISH_EVERY + 100)
    check(len(written) == 1, what + ': the material written once, not %d times' % len(written))
    check(sorted(properties.read(material)['node_graph']['nodes']) == sorted(editor.graph['nodes']), what + ': the material has it')
    after = copy.deepcopy(editor.graph)
    editor.undo()
    check(editor.graph == result.before, what + ': one undo takes it off')
    editor.redo()
    check(editor.graph == after, what + ': redo puts it back')
    editor.undo()


def overlaps(editor, identities):
    rects = [(identity, editor.items[identity].sceneBoundingRect()) for identity in editor.items]
    return [(a, b) for a, first in rects for b, second in rects if a < b and (a in identities or b in identities) and first.intersects(second)]


def clear(editor):
    """The graph as it began, with nothing to undo."""
    editor.graph = start_graph()
    editor.undo_states, editor.redo_states = [], []
    editor.selected_input = None
    editor.rebuild()
    editor.view.resetTransform()
    editor.view.centerOn(200, 260)
    app.processEvents()


SIDES = ['%s_%s_texture' % (side, axis) for side in ('negative', 'positive') for axis in 'xyz']


def check_spread(editor, where):
    """A file field's menu, by its label and in the field itself: the image in the node's other fields, one step to undo."""
    asked = []

    def chosen(what):
        """A menu that is opened, and the action chosen in it."""
        def shown(menu, at):
            asked.append([(action.text(), action.isEnabled()) for action in menu.actions() if action.data() in ('all', 'empty')])
            return next((action for action in menu.actions() if action.data() == what), None)
        return mock.patch.object(editor, 'chosen', shown)

    def row_of(key):
        return next(row for row in range(editor.table.rowCount()) if key in (node_editor.key_of(editor.table, row),))

    def by_field(key, what):
        field = editor.table.cellWidget(row_of(key), 1)
        with chosen(what):
            field.line.customContextMenuRequested.emit(QtCore.QPoint(3, 3))
        settle()

    def by_label(key, what):
        with chosen(what):
            editor.property_menu(editor.table.visualItemRect(editor.table.item(row_of(key), 0)).center())
        settle()

    def files():
        held = editor.graph['nodes']['sides']['parameters']
        return {key: held.get(key, '') for key in SIDES}

    for way, ask in (('its field', by_field), ('its label', by_label)):
        clear(editor)
        editor.graph['nodes']['sides'] = {'type': 'ProjectTriplanarMap_v2', 'parameters': {'positive_x_texture': wood, 'negative_y_texture': bump}, 'inputs': {}, 'position': [-60, 200]}
        editor.rebuild()
        editor.canvas.clearSelection()
        editor.items['sides'].setSelected(True)
        app.processEvents()
        editor.table.scrollToItem(editor.table.item(row_of('positive_x_texture'), 0))
        before, steps = copy.deepcopy(editor.graph), len(editor.undo_states)
        del asked[:], refused[:]
        ask('positive_x_texture', None)
        check(asked == [[('Use This Image in All Image Fields', True), ('Use This Image in the 4 Empty Fields', True)]], '%s, %s: what the menu has (%s)' % (where, way, asked))
        check(editor.graph == before, '%s, %s: the menu closed changes nothing' % (where, way))
        ask('positive_x_texture', 'empty')
        check(files() == dict({key: wood for key in SIDES}, negative_y_texture=bump), '%s, %s: the empty fields have it, the other keeps its own (%s)' % (where, way, files()))
        check(len(editor.undo_states) == steps + 1, '%s, %s: one step to undo' % (where, way))
        editor.undo()
        check(editor.graph == before, '%s, %s: undone' % (where, way))
        ask('positive_x_texture', 'all')
        check(set(files().values()) == {wood}, '%s, %s: every image field has it (%s)' % (where, way, files()))
        check(len(editor.undo_states) == steps + 1, '%s, %s: one step to undo' % (where, way))
        check('4 more' not in editor.info.text() and '5 more image fields' in editor.info.text(), '%s, %s: said (%s)' % (where, way, editor.info.text()))
        del asked[:]
        ask('positive_x_texture', None)
        check(asked == [[('Use This Image in All Image Fields', False)]], '%s, %s: nothing left to do (%s)' % (where, way, asked))
        editor.undo()
        # From a field with none, and a path typed there that Enter has not taken yet.
        del asked[:]
        ask('positive_z_texture', None)
        check(all(not on for _, on in asked[0]), '%s, %s: no image, nothing to use (%s)' % (where, way, asked))
        if way == 'its field':
            editor.table.cellWidget(row_of('positive_z_texture'), 1).line.setText(old)
            ask('positive_z_texture', 'all')
            check(set(files().values()) == {old}, '%s: a path just typed is the one used (%s)' % (where, files()))
        check(not refused, '%s, %s: no error (%s)' % (where, way, refused))
    # A node with one image has no such actions.
    clear(editor)
    editor.graph['nodes']['one'] = {'type': 'ImageMap', 'parameters': {'texture': wood}, 'inputs': {}, 'position': [-60, 200]}
    editor.rebuild()
    editor.canvas.clearSelection()
    editor.items['one'].setSelected(True)
    app.processEvents()
    del asked[:]
    by_field('texture', None)
    check(asked == [[]], where + ': one image field alone has none of it (%s)' % asked)
    clear(editor)


def rock(name, kind, side=96):
    """An image of a made-up rock: its colour, roughness, metallic, normal, height or shade."""
    import math
    import random
    grids = [[[random.Random('%d %d %d' % (octave, x % (4 << octave), y % (4 << octave))).random() for x in range((4 << octave) + 1)] for y in range((4 << octave) + 1)] for octave in range(4)]

    def high(u, v):
        total = 0.0
        for octave, grid in enumerate(grids):
            cells = 4 << octave
            x, y = u % 1.0 * cells, v % 1.0 * cells
            i, j = int(x), int(y)
            fx, fy = (t * t * (3.0 - 2.0 * t) for t in (x - i, y - j))
            total += ((grid[j][i] * (1 - fx) + grid[j][i + 1] * fx) * (1 - fy) + (grid[j + 1][i] * (1 - fx) + grid[j + 1][i + 1] * fx) * fy) / 2.0 ** (octave + 1)
        return total / 0.9375
    image = QtGui.QImage(side, side, QtGui.QImage.Format_RGB32)
    for y in range(side):
        for x in range(side):
            u, v = x / side, y / side
            h = high(u, v)
            if kind == 'normal':
                dx, dy = (high(u + 0.01, v) - high(u - 0.01, v)) * 8.0, (high(u, v + 0.01) - high(u, v - 0.01)) * 8.0
                long = math.sqrt(dx * dx + dy * dy + 1.0)
                colour = [127 - 127 * dx / long, 127 + 127 * dy / long, 127 + 127 / long]
            elif kind == 'colour':
                colour = [60 + 150 * h, 48 + 125 * h, 40 + 100 * h]
            else:
                colour = [{'rough': 150 + 90 * h, 'metal': 12, 'height': 255 * h, 'shade': 150 + 105 * min(1.0, 1.6 * h)}[kind]] * 3
            image.setPixelColor(x, y, QtGui.QColor(*[max(0, min(255, int(c))) for c in colour]))
    assert image.save(str(FILES / name), 'PNG'), name
    return (FILES / name).as_posix()


def check_texture_set(editor, where):
    """The images of a set to a material's inputs at one go: what each goes to, the nodes made, one step to undo."""
    from moonray_modo import texture_set, texture_set_window
    names = ('rock_diff_2k.png', 'rock_rough_2k.png', 'rock_metal_2k.png', 'rock_nor_gl_2k.png', 'rock_disp_2k.png', 'rock_ao_2k.png')
    files = [rock(name, kind) for name, kind in zip(names, ('colour', 'rough', 'metal', 'normal', 'height', 'shade'))]
    pictures = os.environ.get('CHECK_PICTURES')
    clear(editor)
    root = editor.graph['root']
    editor.graph['nodes'][root]['inputs'] = {}
    editor.graph['nodes'].pop('held')
    editor.rebuild()
    window = texture_set_window.TextureSet(editor, files + [notes, bump])
    window.show()
    app.processEvents()
    window.rows.sort(key=lambda row: (files + [bump]).index(row.path))     # (the window has them by their names)
    window.fill()
    goes = {os.path.basename(row.path): [key for key, _, _ in row.takers] for row in window.rows}
    check(goes == {'rock_diff_2k.png': ['albedo'], 'rock_rough_2k.png': ['roughness'], 'rock_metal_2k.png': ['metallic'], 'rock_nor_gl_2k.png': ['input_normal'],
                   'rock_disp_2k.png': [texture_set.DISPLACEMENT], 'rock_ao_2k.png': [], 'bump.PNG': []}, '%s, a set: where each goes (%s)' % (where, goes))
    shown = [window.field(row).currentText() for row in range(window.table.rowCount())]
    check(shown == ['Albedo (base color)', 'Roughness', 'Metallic', 'Normal', 'Displacement', 'Not connected', 'Not connected'], '%s, a set: as the list says it (%s)' % (where, shown))
    check(window.make.isEnabled() and not window.twice(), where + ', a set: ready')
    # Two for one input are not made; the one set by hand keeps its place as another image comes.
    field = window.field(5)
    field.setCurrentIndex(next(k for k in range(field.count()) if field.itemText(k) == 'Roughness'))
    field.activated.emit(field.currentIndex())
    check(window.twice() == ['roughness'] and not window.make.isEnabled() and 'Roughness' in window.note.text(), '%s, a set: two for one input (%s)' % (where, window.note.text()))
    window.choose(5, ())
    window.fill()
    if pictures:
        kept, window.rows = window.rows, window.rows[:5]
        window.resize(640, 500)
        window.fill()
        settle(50)      # (the fields there were before go once the events have come round)
        window.grab().toImage().save(os.path.join(pictures, 'texture-set-window.png'))
        window.rows = kept
        window.fill()
    window.table.selectRow(5)
    app.processEvents()
    check('not needed' in window.note.text(), '%s, a set: what is said of the one chosen (%s)' % (where, window.note.text()))
    window.table.clearSelection()
    window.table.selectRow(6)
    window.remove()
    check(len(window.rows) == 6 and window.make.isEnabled(), where + ', a set: one taken off the list')
    images, identity = window.result()
    window.close()
    before, steps = copy.deepcopy(editor.graph), len(editor.undo_states)
    del refused[:], written[:]
    made = editor.add_texture_set(images, identity)
    graph = editor.graph
    members, inputs = graph['nodes'], graph['nodes'][root]['inputs']
    check(not refused, '%s, a set: no error (%s)' % (where, refused))
    check(len(editor.undo_states) == steps + 1, where + ', a set: one step to undo')

    def fed(name):
        node = members[inputs[name]]
        return node['type'], {key: node['parameters'].get(key) for key in ('file', 'srgb')}
    check(fed('albedo') == ('image', {'file': files[0], 'srgb': True}), '%s, a set: the colour (%s)' % (where, fed('albedo')))
    check(fed('roughness') == ('image', {'file': files[1], 'srgb': False}), '%s, a set: the roughness, as data (%s)' % (where, fed('roughness')))
    normal = members[inputs['input_normal']]
    check(normal['type'] == 'normalmap' and members[normal['inputs']['in']]['parameters']['file'] == files[3], '%s, a set: the normal through its node' % where)
    moves = members.get(graph.get('displacement')) or {}
    check(moves.get('type') == 'NormalDisplacement' and members[moves['inputs']['height']]['parameters']['file'] == files[4], '%s, a set: the height moves the surface (%s)' % (where, moves))
    loose = [node for node in members.values() if node['type'] == 'image' and node['parameters']['file'] == files[5]]
    check(len(loose) == 1 and len(made) == 8, '%s, a set: the one for nothing is there, unconnected (%d made)' % (where, len(made)))
    check(not overlaps(editor, made), '%s, a set: no node covers another (%s)' % (where, overlaps(editor, made)))
    if pictures:
        editor.frame(everything=True)
        app.processEvents()
        editor.view.grab().toImage().save(os.path.join(pictures, 'texture-set-nodes.png'))
    settle(node_editor.PUBLISH_EVERY + 100)
    check(len(written) == 1, '%s, a set: the material written once, not %d times' % (where, len(written)))
    # Another set over it: the same nodes, their files the new ones.
    others = [picture(name.replace('rock', 'moss'), '#446633') for name in names[:5]]
    window = texture_set_window.TextureSet(editor, others)
    again = editor.add_texture_set(*window.result())
    window.close()
    check(sorted(editor.graph['nodes']) == sorted(members) and len(again) == 5, '%s, a set over another: no new nodes' % where)
    check(editor.graph['nodes'][inputs['albedo']]['parameters']['file'] == others[0], where + ', a set over another: the new files')
    editor.undo()
    editor.undo()
    check(editor.graph == before, where + ', a set: undone')
    # Roughness and metallic packed in one image, and glossiness turned about.
    packed = [picture('T_Rock_BC.png', '#8a6a4c'), picture('T_Rock_ORM.png', '#ff8000')]
    window = texture_set_window.TextureSet(editor, packed)
    editor.add_texture_set(*window.result())
    window.close()
    inputs = editor.graph['nodes'][root]['inputs']
    channels = {key: editor.graph['nodes'][inputs[key]]['parameters'].get('channel') for key in ('roughness', 'metallic')}
    check(channels == {'roughness': 2, 'metallic': 3}, '%s, a packed image: its green and its blue (%s)' % (where, channels))
    editor.undo()
    window = texture_set_window.TextureSet(editor, [picture('wood_GLOSS.png', '#c0c0c0')])
    editor.add_texture_set(*window.result())
    window.close()
    check(editor.graph['nodes'][editor.graph['nodes'][root]['inputs']['roughness']]['parameters'].get('invert') is True, where + ', glossiness: read turned about')
    editor.undo()
    # Left unconnected where that is asked for.
    window = texture_set_window.TextureSet(editor, files[:2])
    window.connects.setChecked(False)
    editor.add_texture_set(*window.result())
    window.close()
    check(not editor.graph['nodes'][root]['inputs'] and sum(node['type'] == 'image' for node in editor.graph['nodes'].values()) == 2, where + ', not connected: the nodes alone')
    check(not refused, '%s, a set: no error (%s)' % (where, refused))
    clear(editor)


def check_wires(editor, where):
    """Nodes added at a wire's end and into a wire, with the mouse."""
    view = editor.view

    def mouse(kind, at, button=QtCore.Qt.LeftButton, held=QtCore.Qt.LeftButton):
        point = QtCore.QPointF(view.mapFromScene(at))
        app.sendEvent(view.viewport(), QtGui.QMouseEvent(kind, point, view.viewport().mapToGlobal(point.toPoint()), button, held, QtCore.Qt.NoModifier))

    def drag(start, end, let_go=True):
        mouse(QtCore.QEvent.MouseButtonPress, start)
        for step in range(1, 7):
            mouse(QtCore.QEvent.MouseMove, start + (end - start) * step / 6.0, QtCore.Qt.NoButton)
        if let_go:
            mouse(QtCore.QEvent.MouseButtonRelease, end, held=QtCore.Qt.NoButton)

    def choose(kind):
        popup, listed = editor.popup, list(editor.popup.kinds)
        popup.search.setText(kind)
        popup.accept()
        app.processEvents()
        return listed

    def begin(*more):
        clear(editor)
        editor.graph['nodes']['held']['position'] = [-400, 0]
        editor.graph['nodes']['held']['parameters']['file'] = stone
        for identity, node in more:
            editor.graph['nodes'][identity] = node
        editor.rebuild()
        app.processEvents()
        editor.view.centerOn(40, 260)
        return editor.graph['root'], copy.deepcopy(editor.graph), len(editor.undo_states)

    def corrector(x, y, **inputs):
        return {'type': 'ColorCorrectMap', 'parameters': {}, 'inputs': inputs, 'position': [x, y]}

    stone = rock('rock_diff_2k.png', 'colour')
    wire = lambda: next(edge for edge in editor.links if edge.connection == (editor.graph['root'], 'albedo')).path()
    # An output's wire let go over empty canvas: the nodes that take it, and the one chosen fed by it.
    root, before, steps = begin()
    spot = QtCore.QPointF(20, 380)
    drag(editor.items['held'].sockets[None].scenePos(), spot)
    check(getattr(editor, 'popup', None) is not None and editor.popup.isVisible(), where + ', a wire let go in open space: the list opens')
    check(editor.graph == before, where + ', a wire let go in open space: nothing is made before one is chosen')
    listed = choose('ColorCorrectMap')
    check('ColorCorrectMap' in listed and 'normalmap' in listed and 'image' not in listed and 'texcoord' not in listed,
          '%s, a wire let go in open space: the nodes that take it (%d of %d)' % (where, len(listed), len(nodes.kinds())))
    made = [identity for identity in editor.graph['nodes'] if identity not in before['nodes']]
    check(len(made) == 1 and editor.graph['nodes'][made[0]]['inputs'] == {'input': 'held'}, '%s, a wire let go in open space: connected (%s)' % (where, [editor.graph['nodes'][k] for k in made]))
    check(editor.items[made[0]].sceneBoundingRect().adjusted(-60, -60, 60, 60).contains(spot), where + ', a wire let go in open space: the node is there')
    check(len(editor.undo_states) == steps + 1 and editor.selected_nodes() == made, where + ', a wire let go in open space: one step to undo, the node selected')
    editor.undo()
    check(editor.graph == before, where + ', a wire let go in open space: undone')
    # An input's, as before.
    drag(editor.items[root].sockets['scattering_color'].scenePos() if 'scattering_color' in editor.items[root].sockets else editor.items[root].sockets['albedo'].scenePos(), spot)
    if getattr(editor, 'popup', None) is not None and editor.popup.isVisible():
        editor.popup.close()
    # A node put on a wire goes into it.
    root, before, steps = begin(('cc', corrector(-60, 320)))
    settle(400 if os.environ.get('CHECK_PICTURES') else 0)      # (the images' small pictures)
    middle = wire().pointAtPercent(0.5)
    item = editor.items['cc']
    grip = item.scenePos() + QtCore.QPointF(60, 10)
    target = QtCore.QPointF(middle.x() - 35, middle.y() - 60)
    drag(grip, target, let_go=False)
    check(view.into == (root, 'albedo'), '%s, a node over a wire: it is the one it would go into (%s)' % (where, view.into))
    lit = [edge for edge in editor.links if edge.pen().widthF() > 3]
    check(len(lit) == 1 and lit[0].connection == (root, 'albedo'), where + ', a node over a wire: that one is lit')
    if os.environ.get('CHECK_PICTURES'):
        view.grab().toImage().copy(view.mapFromScene(-430, -100).x(), view.mapFromScene(-430, -100).y(), 940, 420).save(os.path.join(os.environ['CHECK_PICTURES'], 'node-on-wire.png'))
    mouse(QtCore.QEvent.MouseButtonRelease, target, held=QtCore.Qt.NoButton)
    members = editor.graph['nodes']
    check(members[root]['inputs']['albedo'] == 'cc' and members['cc']['inputs'] == {'input': 'held'}, '%s, a node put on a wire: in between (%s, %s)' % (where, members[root]['inputs'], members['cc']['inputs']))
    check(len(editor.undo_states) == steps + 1, '%s, a node put on a wire: one step to undo, with its move (%d)' % (where, len(editor.undo_states) - steps))
    check({edge.connection for edge in editor.links} == {(root, 'albedo'), ('cc', 'input')}, where + ', a node put on a wire: the wires drawn')
    if os.environ.get('CHECK_PICTURES'):
        settle(400)
        view.grab().toImage().copy(view.mapFromScene(-430, -100).x(), view.mapFromScene(-430, -100).y(), 940, 420).save(os.path.join(os.environ['CHECK_PICTURES'], 'node-in-wire.png'))
    editor.undo()
    check(editor.graph == before, where + ', a node put on a wire: undone, its place too')
    # Not one that feeds something already, one that takes nothing of it, or one let go beside the wire.
    root, before, steps = begin(('cc', corrector(-60, 320)), ('after', corrector(200, 420, input='cc')))
    drag(editor.items['cc'].scenePos() + QtCore.QPointF(60, 10), target)
    check(editor.graph['nodes'][root]['inputs']['albedo'] == 'held' and view.into is None, where + ', a node in use put on a wire: moved alone')
    root, before, steps = begin(('other', {'type': 'image', 'parameters': {'file': wood}, 'inputs': {}, 'position': [-60, 320]}))
    drag(editor.items['other'].scenePos() + QtCore.QPointF(60, 10), target)
    check(editor.graph['nodes'][root]['inputs']['albedo'] == 'held', where + ', an image put on a wire: moved alone')
    root, before, steps = begin(('cc', corrector(-60, 320)))
    drag(editor.items['cc'].scenePos() + QtCore.QPointF(60, 10), QtCore.QPointF(20, 480))
    check(not editor.graph['nodes']['cc']['inputs'] and len(editor.undo_states) == steps + 1, where + ', a node let go beside the wires: moved alone')
    # A double-click on a wire: what can go into it; beside it, any node, as before.
    root, before, steps = begin()
    middle = wire().pointAtPercent(0.5)
    mouse(QtCore.QEvent.MouseButtonDblClick, middle)
    check(editor.popup.isVisible(), where + ', a double-click on a wire: the list opens')
    listed = choose('ColorCorrectMap')
    check('normalmap' not in listed and 'multiply' in listed, where + ', a double-click on a wire: what can go into it')
    made = [identity for identity in editor.graph['nodes'] if identity not in before['nodes']]
    members = editor.graph['nodes']
    check(len(made) == 1 and members[root]['inputs']['albedo'] == made[0] and members[made[0]]['inputs'] == {'input': 'held'}, where + ', a double-click on a wire: the node goes in between')
    editor.undo()
    check(editor.graph == before, where + ', a double-click on a wire: undone')
    mouse(QtCore.QEvent.MouseButtonDblClick, QtCore.QPointF(middle.x(), middle.y() + 200))
    check(editor.popup.isVisible() and len(editor.popup.kinds) == len(nodes.kinds()), where + ', a double-click on empty canvas: every node')
    editor.popup.close()
    check(not refused, '%s, wires: no error (%s)' % (where, refused))
    clear(editor)


def check_editor(editor, host, where):
    """What a drop does in an editor, docked or in its own window."""
    view, root = editor.view, editor.graph['root']
    editor.show_all.setChecked(True)
    clear(editor)
    spot = SPOT

    # One image on empty canvas: a node there, with its file, selected.
    result = drop(editor, [wood], spot)
    check(len(result.made) == 1, where + ': one image makes one node')
    node = editor.graph['nodes'][result.made[0]]
    check(node['type'] == 'image' and node['parameters']['file'] == wood and not node['inputs'], where + ': the node is the image (%s)' % node)
    check(editor.selected_nodes() == result.made, where + ': the new node is selected')
    check(editor.items[result.made[0]].sceneBoundingRect().contains(spot), where + ': the new node is at the pointer')
    check(result.outlined is None, where + ': nothing is outlined on empty canvas')
    check(not overlaps(editor, result.made), where + ': the new node covers no other')
    check(editor.info.text() == 'Loaded wood.png', where + ': the foot of the window says what was loaded (%s)' % editor.info.text())
    check(app.focusWidget() is view, where + ': the canvas has the keys after a drop (%s)' % app.focusWidget())
    dropped, title = {key: value for key, value in node.items() if key != 'position'}, node_editor.image_title('image', node)
    one_step(editor, result, where + ', one image')

    # The same node by Add Node and Browse.
    clear(editor)
    editor.kinds.setCurrentText('image')
    editor.add()
    added = editor.selected()
    with mock.patch.object(QtWidgets.QFileDialog, 'getOpenFileName', return_value=(wood, '')) as asked:
        editor.choose_node_file(added, 'file')
    check(asked.call_args[0][3] == file_inputs.image_filter(), where + ': Browse offers the one list of image files')
    node = editor.graph['nodes'][added]
    check({key: value for key, value in node.items() if key != 'position'} == dropped and node_editor.image_title('image', node) == title,
          where + ': a dropped image is the node Add Node and Browse make: %s, not %s' % (dropped, node))

    # Several, with what is not an image among them.
    clear(editor)
    result = drop(editor, [wood_10, notes, wood, folder, wood_2], spot)
    files = [editor.graph['nodes'][key]['parameters']['file'] for key in result.made]
    check(files == [wood, wood_2, wood_10], where + ': a node for each image, in the order of their names (%s)' % files)
    check(sorted(editor.selected_nodes()) == sorted(result.made), where + ': all the new nodes are selected')
    check(not overlaps(editor, result.made), where + ': the new nodes cover nothing and not one another: %s' % overlaps(editor, result.made))
    in_view = view.mapToScene(view.viewport().rect()).boundingRect()
    check(all(in_view.contains(editor.items[key].sceneBoundingRect()) for key in result.made), where + ': the new nodes are in view')
    settle(260)
    words = 'Left out, not images: notes.txt, textures'
    check(said == ['MoonRay: ' + words], where + ': what was left out is in the Event Log (%s)' % said)
    check(editor.info.text() == words, where + ': and at the foot of the window (%s)' % editor.info.text())
    check(QtWidgets.QToolTip.text() == words, where + ': and beside the pointer (%r)' % QtWidgets.QToolTip.text())
    one_step(editor, result, where + ', several images')
    drop(editor, [wood, wood_2], spot)
    settle(260)
    check(editor.info.text() == 'Loaded 2 images' and not said, where + ': the next drop does not say it again (%s)' % editor.info.text())

    # Thirty of them, on a canvas zoomed out; and one on a canvas zoomed in on the material, with no room left in view.
    many = [picture('many_%d.png' % number, '#557799') for number in range(30)]
    clear(editor)
    view.scale(.4, .4)
    result = drop(editor, many, spot)
    check([editor.graph['nodes'][key]['parameters']['file'] for key in result.made] == many and not overlaps(editor, result.made),
          where + ': thirty images are thirty nodes, covering nothing')
    one_step(editor, result, where + ', thirty images')
    for at in (on_input(editor, 'roughness'), editor.items[root].pos() + QtCore.QPointF(90, 10)):
        clear(editor)
        view.scale(3, 3)
        view.centerOn(at + QtCore.QPointF(view.viewport().width() / 6 - 95, 0))
        in_view = view.mapToScene(view.viewport().rect()).boundingRect()
        result = drop(editor, [wood], at)
        check(not in_view.contains(editor.items[result.made[0]].sceneBoundingRect()) and not overlaps(editor, result.made),
              where + ': with no room in view, the node goes beside what is there')
        in_view = view.mapToScene(view.viewport().rect()).boundingRect()
        check(in_view.contains(editor.items[result.made[0]].sceneBoundingRect()), where + ': and the canvas goes to it')

    # A folder whose name ends as an image's does: known for a folder once it is let go.
    clear(editor)
    result = drop(editor, [named_folder], spot)
    settle(260)
    check(not result.made and not result.steps and not result.written and said == ['MoonRay: Left out, not an image: folder.png'],
          where + ': a folder named as an image is left out (%s)' % said)

    # Tiles of a UDIM set: one node for the set, whether one tile is dropped or several.
    pattern = tiles[0].replace('1001', '<UDIM>')
    for group in (tiles[1:2], tiles):
        clear(editor)
        result = drop(editor, group, spot)
        check([editor.graph['nodes'][key]['parameters']['file'] for key in result.made] == [pattern],
              where + ': %d tiles are one node of the set' % len(group))
        settle(260)
        words = '%s is one of 3 UDIM tiles (1001 to 1011): using body.<UDIM>.png' % os.path.basename(group[0])
        check(said == ['MoonRay: ' + words], where + ': the set is said once (%s)' % said)
        one_step(editor, result, where + ', %d tiles' % len(group))
    clear(editor)
    result = drop(editor, tiles + [wood], spot)
    check([editor.graph['nodes'][key]['parameters']['file'] for key in result.made] == [pattern, wood], where + ': a set and an image are two nodes')

    # On an image node: its file, and nothing else of it.
    clear(editor)
    result = drop(editor, [wood], centre_of(editor, 'held'))
    expected = copy.deepcopy(result.before)
    expected['nodes']['held']['parameters']['file'] = wood
    check(result.outlined == ('held', None), where + ': the image node is outlined (%s)' % (result.outlined,))
    check(editor.graph == expected, where + ': only the file of the image node is changed')
    check(editor.selected_nodes() == ['held'], where + ': the image node is selected')
    one_step(editor, result, where + ', on an image node')
    clear(editor)
    result = drop(editor, tiles, centre_of(editor, 'held'))
    check(not result.made and editor.graph['nodes']['held']['parameters']['file'] == pattern, where + ': tiles of one set are one image to a node')
    # Several over it: nodes of their own beside it.
    clear(editor)
    result = drop(editor, [wood, wood_2], centre_of(editor, 'held'))
    check(result.outlined is None and len(result.made) == 2 and editor.graph['nodes']['held'] == result.before['nodes']['held']
          and not overlaps(editor, result.made), where + ': several images leave the node they are let go over as it is')

    # On an input: a node wired to it, colour or data as the input is.
    for key, colour in (('emission', True), ('roughness', False), ('presence', False)):
        clear(editor)
        result = drop(editor, [wood], on_input(editor, key))
        check(result.outlined == (root, key), where + ': the input %s is outlined (%s)' % (key, result.outlined))
        check(len(result.made) == 1 and editor.graph['nodes'][root]['inputs'] == {'albedo': 'held', key: result.made[0]}, where + ': the image feeds ' + key)
        node = editor.graph['nodes'][result.made[0]]
        check(node['parameters']['file'] == wood and node['parameters']['srgb'] is colour, where + ': %s is read as %s' % (key, 'colour' if colour else 'data'))
        # The node by the form's own hand, for the same input.
        form = graph_images.set_image({'moonshine_override': True, 'node_graph': result.before}, key, wood)
        fed = form['nodes'][form['nodes'][form['root']]['inputs'][key]]
        check({name: node['parameters'].get(name) for name in fed['parameters']} == fed['parameters'], where + ': as the material\'s form reads it for ' + key)
        check(editor.items[result.made[0]].sceneBoundingRect().right() < editor.items[root].sceneBoundingRect().left()
              and not overlaps(editor, result.made), where + ': the image is to the left of the material, covering nothing')
        one_step(editor, result, where + ', on ' + key)
    # An input that is fed already: the new image takes its place, and the node that fed it stays.
    clear(editor)
    result = drop(editor, [wood], on_input(editor, 'albedo'))
    check(editor.graph['nodes'][root]['inputs']['albedo'] == result.made[0] and 'held' in editor.graph['nodes'], where + ': an input that is fed takes the new image')
    one_step(editor, result, where + ', on a fed input')
    # A normal, through a Normal Map node.
    clear(editor)
    result = drop(editor, [bump], on_input(editor, 'input_normal'))
    through = editor.graph['nodes'][root]['inputs'].get('input_normal')
    kinds = sorted(editor.graph['nodes'][key]['type'] for key in result.made)
    check(kinds == ['image', 'normalmap'] and editor.graph['nodes'][through]['type'] == 'normalmap', where + ': a normal goes through a Normal Map node (%s)' % kinds)
    image = editor.graph['nodes'][through]['inputs']['in']
    check(editor.graph['nodes'][image]['parameters']['srgb'] is False and editor.graph['nodes'][image]['parameters']['file'] == bump, where + ': a normal map is data')
    check(not overlaps(editor, result.made), where + ': the two nodes cover nothing')
    one_step(editor, result, where + ', on the normal')
    # The socket itself, half of it over the edge of the node.
    clear(editor)
    socket = editor.items[root].sockets['emission'].scenePos()
    result = drop(editor, [wood], socket - QtCore.QPointF(3, 0))
    check(result.outlined == (root, 'emission') and editor.graph['nodes'][root]['inputs'].get('emission') in result.made, where + ': a socket is its input')

    # The outline comes and goes with the pointer, over what would take the image; the selection is left alone.
    clear(editor)
    editor.items[root].setSelected(True)
    drag = Drag(editor.window(), [wood])
    viewport = view.viewport()
    drag.over(viewport, view.mapFromScene(centre_of(editor, 'held')))
    mark = view.drop_mark
    check(mark is not None and mark.parentItem() is editor.items['held'], where + ': the outline is on the node')
    drag.over(viewport, view.mapFromScene(centre_of(editor, 'held')) + QtCore.QPoint(2, 2))
    check(view.drop_mark is mark, where + ': and stays while the pointer moves over it')
    drag.over(viewport, view.mapFromScene(on_input(editor, 'roughness')))
    row = view.drop_mark
    check(row is not None and row.parentItem() is editor.items[root] and row.boundingRect().height() < 30 and mark.scene() is None,
          where + ': an input has its row outlined, and the node before it no longer')
    drag.over(viewport, view.mapFromScene(spot))
    check(view.drop_mark is None and row.scene() is None, where + ': nothing is outlined off the nodes')
    drag.over(viewport, view.mapFromScene(centre_of(editor, 'held')))
    drag.leave()
    check(view.drop_mark is None and view.dragged is None, where + ': the outline goes as the files leave')
    check(editor.selected_nodes() == [root] and not editor.undo_states, where + ': a drag that leaves changes nothing')
    # The graph drawn again under a drag (the material changed in its form).
    drag = Drag(editor.window(), [wood])
    drag.over(viewport, view.mapFromScene(centre_of(editor, 'held')))
    editor.rebuild()
    check(view.drop_mark is None, where + ': a graph drawn again has no old outline')
    drag.over(viewport, view.mapFromScene(centre_of(editor, 'held')))
    check(view.drop_mark is not None and view.drop_mark.parentItem() is editor.items['held'], where + ': and is outlined anew')
    drag.leave()

    # What is no image is refused, and does not go on to Modo; with Shift a copy is taken, never a move.
    clear(editor)
    del host.came[:]
    for files in ([notes], [folder], [notes, folder]):
        result = drop(editor, files, spot)
        check(result.held == REFUSED and result.answer == REFUSED and not result.made and not said, where + ': %s refused' % [os.path.basename(path) for path in files])
    result = drop(editor, [wood], spot, keys=QtCore.Qt.ShiftModifier)
    check(result.held == COPY and result.answer == COPY and len(result.made) == 1 and os.path.isfile(wood), where + ': with Shift, a copy')
    clear(editor)
    result = drop(editor, [wood], spot, actions=QtCore.Qt.LinkAction)
    check(result.answer == LINK and len(result.made) == 1, where + ': a source that offers a link alone')
    clear(editor)
    result = drop(editor, [wood], spot, actions=QtCore.Qt.MoveAction)
    check(result.answer == REFUSED and not result.made, where + ': a source that offers a move alone is refused')
    check(host.came == [], where + ': no file over the canvas goes on to Modo (%s)' % host.came)

    # The input chosen for new nodes is not fed by a drop on empty canvas.
    clear(editor)
    editor.focus_socket(root, 'albedo')
    result = drop(editor, [wood], spot)
    check(editor.auto_connect.isChecked() and editor.graph['nodes'][root]['inputs'] == {'albedo': 'held'}, where + ': a drop on empty canvas feeds no input')

    # A value still being typed is kept, as a step of its own before the drop's.
    clear(editor)
    editor.items[root].setSelected(True)
    field = next(field for field in editor.numeric_fields if field.key == 'roughness')
    field.lineEdit().setText('0.77')
    result = drop(editor, [wood], spot)
    check(abs(editor.graph['nodes'][root]['parameters'].get('roughness', 0) - .77) < 1e-6 and len(result.made) == 1, where + ': a value being typed is kept')
    editor.undo()
    check(abs(editor.graph['nodes'][root]['parameters'].get('roughness', 0) - .77) < 1e-6 and result.made[0] not in editor.graph['nodes'],
          where + ': and stays when the drop is undone')

    # Under an override layer of another node the editor says why not, and the graph is as it was.
    clear(editor)
    editor.graph['overrides'] = [{'name': 'Layer', 'node': 'held', 'enabled': True, 'parameters': {}, 'inputs': {}}]
    editor.rebuild()
    editor.layers.setCurrentIndex(1)
    result = drop(editor, [wood], on_input(editor, 'roughness'))
    check(len(refused) == 1 and editor.graph == result.before and not result.steps and not result.written, where + ': an override of another node is not written (%s)' % refused)
    result = drop(editor, [wood], centre_of(editor, 'held'))
    check(not refused and editor.graph['overrides'][0]['parameters'] == {'file': wood} and editor.graph['nodes'] == result.before['nodes'],
          where + ': the override of the node takes the file')

    # Another program's drag of something else is not this window's.
    clear(editor)
    del host.came[:]
    mime = QtCore.QMimeData()
    mime.setText('words')
    drag = Drag(editor.window(), mime=mime)
    drag.over(viewport, view.mapFromScene(spot))
    check(view.dragged is None and view.drop_mark is None, where + ': a drag of words is left to Qt')
    drag.leave()

    # The picture on the node, made from the file.
    clear(editor)
    result = drop(editor, [wood], spot)
    for _ in range(40):
        if isinstance(editor.items[result.made[0]].preview, QtWidgets.QGraphicsPixmapItem):
            break
        settle(100)
    check(isinstance(editor.items[result.made[0]].preview, QtWidgets.QGraphicsPixmapItem), where + ': the node shows its picture')

    # The material's scene closed: nothing is written to it.
    clear(editor)
    editor.scene_gone = True
    result = drop(editor, [wood], spot)
    check(not result.made and not result.written, where + ': nothing goes to a material whose scene is closed')
    editor.scene_gone = False
    clear(editor)


# Docked, in a window that takes every drop.
material = Material(start_graph())
host = Host()
host.resize(1500, 1100)
dock = graph_dock.GraphDock(host)
dock.timer.stop()
QtWidgets.QVBoxLayout(host).addWidget(dock)
host.show()
host.activateWindow()
app.processEvents()
# No graph open: an image is refused and goes no further; anything else is Modo's.
middle = dock.rect().center()
drag = Drag(host, [wood])
check(drag.over(dock, middle) == REFUSED and host.came == [], 'an image over the empty dock is refused, and not Modo\'s')
drag.let_go()
drag = Drag(host, [notes])
check(drag.over(dock, middle) != REFUSED and host.came == ['enter'], 'any other file over the empty dock is Modo\'s')
drag.let_go()
check(host.came == ['enter', 'drop'], 'and is dropped on Modo')

dock.show_material(material)
check(dock.editor is not None, 'the graph opens in the dock (%s)' % dock.placeholder.text())
app.processEvents()
dock.editor.show_library.setChecked(True)
check_editor(dock.editor, host, 'docked')
# Beside the canvas: the list of nodes.
del host.came[:]
library = dock.editor.library
drag = Drag(host, [wood])
check(drag.over(library, library.rect().center()) == REFUSED and host.came == [], 'an image beside the canvas is refused, and not Modo\'s')
view = dock.editor.view
check(drag.over(view.viewport(), view.mapFromScene(SPOT)) == COPY, 'and is taken once it is over the canvas')
check(drag.over(library, library.rect().center()) == REFUSED and view.dragged is None, 'and refused again off it')
drag.leave()
drag = Drag(host, [notes])
check(drag.over(library, library.rect().center()) != REFUSED and host.came == ['enter'], 'any other file beside the canvas is Modo\'s')
drag.leave()
# The editor closed between the drop and the loading of it.
drag = Drag(host, [wood])
drag.over(view.viewport(), view.mapFromScene(SPOT))
del written[:]
drag.let_go()
dock.close_editor()
settle(300)
check(not written, 'an editor closed as the files are let go loads nothing')
dock.dispose()
host.close()

# The window of MoonRay > Open MoonShine Graph Editor, a dock of its own: empty, and with a graph.
material = Material(start_graph())
window = graph_dock.GraphWindow()
window.dock.timer.stop()
window.show()
window.activateWindow()
app.processEvents()
drag = Drag(window, [wood])
check(drag.over(window.dock, window.dock.rect().center()) == REFUSED, 'an image over the empty window is refused')
drag.let_go()
window.dock.show_material(material)
editor = window.dock.editor
clear(editor)
result = drop(editor, [wood], SPOT)
check(len(result.made) == 1 and result.written == 1, 'an image loads in the window opened from the menu')
one_step(editor, result, 'the window opened from the menu')
window.close()
app.processEvents()

# In a window of its own (Edit Node Graph), without its MoonRay Widget, which would render.
from moonray_modo import material_preview  # noqa: E402


class Panel(QtWidgets.QWidget):
    def __init__(self, item, draft, parent, embedded=False):
        super().__init__(parent)

    def graph_changed(self, graph):
        pass

    def shutdown(self):
        pass


material_preview.Panel = Panel
material = Material(start_graph())
editor = node_editor.Editor(material)
editor.show()
editor.resize(1500, 1100)
editor.activateWindow()
app.processEvents()
check_editor(editor, types.SimpleNamespace(came=[]), 'its own window')
check_spread(editor, 'its own window')
check_texture_set(editor, 'its own window')
check_wires(editor, 'its own window')
editor.done(0)

# The compositor's canvas is the same class, and loads no files: a drag over it is what it is over any canvas of Qt's.
came = []
for canvas in (QtWidgets.QGraphicsView(QtWidgets.QGraphicsScene(app)), compositor_editor.View(types.SimpleNamespace(), QtWidgets.QGraphicsScene(app))):
    host = Host()
    host.resize(600, 400)
    QtWidgets.QVBoxLayout(host).addWidget(canvas)
    host.show()
    app.processEvents()
    drag = Drag(host, [wood])
    came.append([drag.over(canvas.viewport(), canvas.viewport().rect().center()), drag.let_go(), host.came])
    host.close()
check(came[0] == came[1], 'over the compositor\'s canvas a file is as over any canvas of Qt\'s: %s, not %s' % (came[1], came[0]))
print('%d checks, %d failed' % (checked[0], len(failures)))
sys.exit(1 if failures else 0)

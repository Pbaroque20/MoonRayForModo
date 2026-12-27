# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The compositor's settings dragged on as the MoonShine graph's are, offscreen: its own editor over a stand-in preview
window, with real mouse events. A number, a slider, a colour's number, its swatch and its chip on the canvas (Shift-drag) and
the colour popup each: every step is told to the Composite as it is made, the whole drag is one step to undo, and the scene
is written once, when it is let go. And MoonShine's own colour swatch, whose Shift-drag is the same code. Writes
test-results/compositor-scrub/editor.png, a picture of the editor.

Run with Modo's Python (PySide2):
  "C:\\Program Files\\Modo16.1v9\\modo\\resrc\\python3kit\\extra64\\python.exe" -S tools/check_compositor_scrub.py
with PYTHONHOME/PYTHONPATH as moonlight-dev-environment says (this script sets the Qt ones)."""
import copy
import os
import pathlib
import sys
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODO = pathlib.Path(r'C:\Program Files\Modo16.1v9\modo')
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QPA_PLATFORM_PLUGIN_PATH', str(MODO / 'qtplugins/platforms'))
for folder in (MODO, MODO / 'resrc/python3kit/extra64'):
    if folder.is_dir() and hasattr(os, 'add_dll_directory'):
        os.add_dll_directory(str(folder))
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for name in ('lx', 'lxu', 'lxu.command', 'lxu.object', 'lxu.select', 'lxifc', 'modo', 'modo.constants'):
    sys.modules.setdefault(name, mock.MagicMock())

from PySide2 import QtCore, QtGui, QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
from moonray_modo import colour_popup, compositor, compositor_editor, scrub_field  # noqa: E402
from moonray_modo.node_widgets import SliderRow, VectorField  # noqa: E402

failures = []
SHIFT, CTRL, NONE = QtCore.Qt.ShiftModifier, QtCore.Qt.ControlModifier, QtCore.Qt.NoModifier
P = QtCore.QPoint


def check(what, got, expected):
    if isinstance(expected, float) or (isinstance(expected, list) and expected and isinstance(expected[0], float)):
        a, b = (got, expected) if isinstance(expected, list) else ([got], [expected])
        same = len(a) == len(b) and all(abs(x - y) < 1e-6 for x, y in zip(a, b))
    else:
        same = got == expected
    if not same:
        failures.append('%s: %r, expected %r' % (what, got, expected))


def wait(milliseconds):
    end = QtCore.QElapsedTimer(); end.start()
    while end.elapsed() < milliseconds:
        app.processEvents(QtCore.QEventLoop.AllEvents, 10)
    app.processEvents()     # (what fell due while the computer was busy elsewhere)


# ---- the preview window, as much of it as the editor asks for
class Told(QtCore.QObject):
    notice = QtCore.Signal(str)
    image_object = QtCore.Signal(QtGui.QImage)


class Composite:
    """cached_composite.CachedComposite as the editor knows it: what it is told, and whether the scene has it."""
    def __init__(self):
        self.followers, self.viewers, self.drawers, self.seen, self.writes = [], [], [], [], 0

    def edited(self, graph):
        self.seen.append(copy.deepcopy(graph))

    def written(self):
        self.writes += 1


class Panel:
    def __init__(self):
        self.told = Told()
        self.composite = Composite()
        buffers = mock.Mock(notice=self.told.notice, compositor=self.composite, frame=None, key='beauty', displayed=None)
        self.renderer = mock.Mock(buffers=buffers, image_object=self.told.image_object)
        self.preview = mock.Mock()
        self.buffer = QtWidgets.QComboBox()
        for words, key in (('Beauty', 'beauty'), ('Depth', 'depth')):
            self.buffer.addItem(words, key)
        self.scene, self.stores = {}, 0

    def _settings_values_stored(self):
        return {'compositor': copy.deepcopy(self.scene)}

    _settings_values = _settings_values_stored

    def _store(self, compositor):
        self.scene, self.stores = copy.deepcopy(compositor), self.stores + 1
        return True


panel = Panel()
composite = panel.composite
editor = compositor_editor.Editor(panel)
editor.show()
wait(50)


# ---- the mouse
def send(widget, kind, point, down=True, modifiers=NONE):
    button = QtCore.Qt.NoButton if kind == QtCore.QEvent.MouseMove else QtCore.Qt.LeftButton
    held = QtCore.Qt.LeftButton if down else QtCore.Qt.NoButton
    app.sendEvent(widget, QtGui.QMouseEvent(kind, QtCore.QPointF(point), QtCore.QPointF(widget.mapToGlobal(point)), button, held, modifiers))


class Drag:
    """The button held on a widget and moved, let go at the end."""
    def __init__(self, widget, start, modifiers=NONE):
        self.widget, self.start, self.modifiers = widget, start, modifiers
        send(widget, QtCore.QEvent.MouseButtonPress, start, modifiers=modifiers)

    def to(self, dx, dy=0, steps=10, origin=(0, 0)):
        for step in range(1, steps + 1):
            send(self.widget, QtCore.QEvent.MouseMove, self.start + P(round(origin[0] + (dx - origin[0]) * step / steps),
                                                                     round(origin[1] + (dy - origin[1]) * step / steps)), modifiers=self.modifiers)
        self.at = P(dx, dy)
        return self

    def end(self):
        send(self.widget, QtCore.QEvent.MouseButtonRelease, self.start + self.at, False, self.modifiers)
        app.processEvents()


def number(field):
    return field.number if isinstance(field, SliderRow) else field


def scrub(field, dx, modifiers=NONE):
    edit = number(field).lineEdit()
    Drag(edit, P(8, 8), modifiers).to(dx).end()


def chosen(kind, **values):
    """A node of a kind wired before the Composite and selected: (its name, its fields by setting)."""
    editor.canvas.clearSelection()
    before = set(editor.graph['nodes'])
    editor.add(kind, QtCore.QPointF(0, 200), (editor.graph['root'], 'image'), values=values)
    app.processEvents()
    identity = next(name for name in editor.graph['nodes'] if name not in before)
    return identity, dict(zip(compositor.NODES[kind]['parameters'], editor.fields))


def held(identity, key):
    return compositor.parameters(editor.graph['nodes'][identity])[key]


def settled():
    """What was pending written; then what is counted from here: (steps told, steps to undo, writes of the scene)."""
    wait(320)
    return len(composite.seen), len(editor.undo_states), panel.stores


def one_drag(what, mark, least=8):
    """Since mark: the Composite was told step by step, all of it is one step to undo, and one write once let go."""
    told, undo, stores = mark
    if len(composite.seen) - told < least:
        failures.append('%s: the Composite was told %d times, expected %d at least' % (what, len(composite.seen) - told, least))
    check(what + ', steps to undo', len(editor.undo_states) - undo, 1)
    check(what + ', no drag left going on', scrub_field.scrub_in_progress(), None)
    wait(320)
    check(what + ', writes of the scene', panel.stores - stores, 1)
    check(what + ', the scene has it', panel.scene, compositor.validate(editor.graph))


# ---- a number: a hundredth a step, a thousandth with Ctrl and a tenth with Shift, as the MoonShine graph's
grade, fields = chosen('grade')
mark = settled()
scrub(fields['exposure'], 40)
check('exposure right 40 px', held(grade, 'exposure'), 0.1)
one_drag('a number', mark)
scrub(fields['exposure'], -40); check('exposure back left', held(grade, 'exposure'), 0.0)
scrub(fields['exposure'], 40, CTRL); check('exposure right 40 px with Ctrl', held(grade, 'exposure'), 0.01)
fields['exposure'].setValue(0.0); scrub(fields['exposure'], 40, SHIFT); check('exposure right 40 px with Shift', held(grade, 'exposure'), 1.0)
scrub(fields['gamma'], -4000, SHIFT); check('gamma as far down as it goes', held(grade, 'gamma'), 0.1)

# Held still for longer than the scene is looked at, and longer than an edit waits to be written: neither happens.
fields['exposure'].setValue(0.0)
mark = settled()
panel.scene = compositor.validate(editor.graph); panel.scene['nodes'][grade]['parameters']['gamma'] = 3.0       # (another's edit)
drag = Drag(fields['exposure'].lineEdit(), P(8, 8)).to(40)
wait(1500)
check('held still, writes', panel.stores - mark[2], 0)
check('held still, the graph is the hand\'s', (round(held(grade, 'exposure'), 6), held(grade, 'gamma')), (0.1, 0.1))
drag.end()
one_drag('a number held still', mark)
editor.undo(); check('undone, back where the drag began', held(grade, 'exposure'), 0.0)
editor.redo(); check('and done again', held(grade, 'exposure'), 0.1)

# A click on it is a click, and a value typed is a step to undo of its own.
fields = dict(zip(compositor.NODES['grade']['parameters'], editor.fields))
mark = settled()
edit = fields['saturation'].lineEdit()
send(edit, QtCore.QEvent.MouseButtonPress, P(8, 8)); send(edit, QtCore.QEvent.MouseButtonRelease, P(8, 8), False)
check('a click changes nothing', (len(composite.seen), len(editor.undo_states)), mark[:2])
fields['saturation'].setValue(2.0)
check('typed, steps to undo', len(editor.undo_states) - mark[1], 1)



def key(widget, which, text='', modifiers=CTRL):
    """A key as Qt gives it: whether a shortcut may have it first, then the press. True where a shortcut would have had it."""
    event = QtGui.QKeyEvent(QtCore.QEvent.ShortcutOverride, which, modifiers, text)
    event.ignore(); app.sendEvent(widget, event)
    app.sendEvent(widget, QtGui.QKeyEvent(QtCore.QEvent.KeyPress, which, modifiers, text))
    app.processEvents()
    return not event.isAccepted()


# Ctrl+Z with the keyboard still in the field that was dragged on undoes the drag, and Ctrl+Y does it again.
scrub(fields['saturation'], 40)
check('saturation right 40 px', held(grade, 'saturation'), 2.1)
check('Ctrl+Z in the field, a shortcut of Modo\'s has it', key(fields['saturation'], QtCore.Qt.Key_Z, '\x1a'), False)
check('Ctrl+Z in the field undoes the drag', held(grade, 'saturation'), 2.0)
fields = dict(zip(compositor.NODES['grade']['parameters'], editor.fields))
check('and Ctrl+Y does it again', (key(fields['saturation'], QtCore.Qt.Key_Y, '\x19'), round(held(grade, 'saturation'), 6)), (False, 2.1))
check('Ctrl+Z in the window itself', (key(editor, QtCore.Qt.Key_Z, '\x1a'), held(grade, 'saturation')), (False, 2.0))
# In the middle of typing it is the field's own.
fields = dict(zip(compositor.NODES['grade']['parameters'], editor.fields))
fields['saturation'].lineEdit().selectAll()
for digit in '3':
    app.sendEvent(fields['saturation'], QtGui.QKeyEvent(QtCore.QEvent.KeyPress, QtCore.Qt.Key_3, NONE, digit))
check('typed, not entered yet', (fields['saturation'].lineEdit().text(), held(grade, 'saturation')), ('3', 2.0))
key(fields['saturation'], QtCore.Qt.Key_Z, '\x1a')
check('Ctrl+Z while typing is the field\'s', (fields['saturation'].lineEdit().text(), held(grade, 'saturation')), ('2.000', 2.0))

# ---- numbers in pixels, whole numbers, a film's grain
blur, fields = chosen('blur')
scrub(fields['radius'], 40); check('blur radius right 40 px', held(blur, 'radius'), 5.0)
grow, fields = chosen('grow')
scrub(fields['pixels'], 40); check('grow right 40 px', held(grow, 'pixels'), 12.0)
check('grow shows a whole number', number(fields['pixels']).text(), '12')
median, fields = chosen('median')
scrub(fields['radius'], 12); check('median radius right 12 px', held(median, 'radius'), 4.0)
check('median radius shows a whole number', number(fields['radius']).text(), '4')
grain, fields = chosen('grain')
scrub(fields['amount'], 40); check('grain right 40 px', held(grain, 'amount'), 0.03)
scrub(fields['amount'], 40, CTRL); check('grain right 40 px with Ctrl', held(grain, 'amount'), 0.031)

# ---- a slider: the Composite follows it, and it stays where the hand has it
glow, fields = chosen('glow')
mark = settled()
slider = fields['radius'].slider


def handle():
    option = QtWidgets.QStyleOptionSlider(); slider.initStyleOption(option)
    return slider.style().subControlRect(QtWidgets.QStyle.CC_Slider, option, QtWidgets.QStyle.SC_SliderHandle, slider).center()


drag = Drag(slider, handle()).to(30)
check('the slider is held', slider.isSliderDown(), True)
moving = held(glow, 'radius')
if not moving > 12.5:
    failures.append('the slider dragged right told nothing on the way: radius %r' % moving)
check('the number beside it', fields['radius'].value(), moving)
wait(700); check('a slider held still, writes', panel.stores - mark[2], 0)
drag.end()
one_drag('a slider', mark, least=4)
check('the slider stands at its number', slider.value(), int(round(held(glow, 'radius') / 50.0 * SliderRow.STEPS)))
median, fields = chosen('median')
slider = fields['radius'].slider
Drag(slider, handle()).to(30).end()
if held(median, 'radius') != int(held(median, 'radius')) or held(median, 'radius') < 2:
    failures.append('a whole number by its slider: %r' % held(median, 'radius'))

# ---- a colour: one of its numbers, the others kept to the last digit
grade, fields = chosen('grade', tint=[0.123456, 0.654321, 1.5])
row = fields['tint']
mark = settled()
scrub(row.spins[0], 40)
check('red right 40 px', held(grade, 'tint'), [0.223, 0.654321, 1.5])
one_drag('a colour\'s number', mark)

# Its swatch, with Shift: brighter to the right, all parts as they are shown; back again, the colour it was; over white stays.
start = [0.2, 0.4, 0.6]
grade, fields = chosen('grade', tint=[round(scrub_shown, 6) for scrub_shown in map(compositor_editor.kept_colour, start)])
row = fields['tint']
kept = held(grade, 'tint')
mark = settled()
drag = Drag(row.swatch, P(10, 10), SHIFT).to(20)
check('Shift-drag right 20 px, as shown', [round(compositor_editor.shown_colour(v), 4) for v in held(grade, 'tint')], [0.3, 0.5, 0.7])
drag.to(400, origin=(20, 0)); check('up to white', held(grade, 'tint'), [1.0, 1.0, 1.0])
drag.to(0, origin=(400, 0)); check('and back: the colour it was', held(grade, 'tint'), kept)
drag.to(-20); check('the swatch and the numbers follow', [spin.value() for spin in row.spins], [round(v, 3) for v in held(grade, 'tint')])
drag.end()
one_drag('a swatch', mark)
grade, fields = chosen('grade', tint=[1.5, 1.0, 0.5])
Drag(fields['tint'].swatch, P(10, 10), SHIFT).to(100).end()
check('a tint over white goes no higher, nor falls to white', held(grade, 'tint')[:2], [1.5, 1.0])

# ---- the chip of a Colour node on the canvas, through the canvas itself
colour, fields = chosen('constant', color=[0.2, 0.2, 0.2])
editor.frame(everything=True); app.processEvents()
view = editor.view
chip = editor.items[colour].chip


def on_chip():
    return view.mapFromScene(chip.mapToScene(chip.rect().center()))


place = list(editor.graph['nodes'][colour]['position'])
mark = settled()
Drag(view.viewport(), on_chip(), SHIFT).to(20).end()
check('the chip dragged with Shift, as shown', round(compositor_editor.shown_colour(held(colour, 'color')[0]), 4), round(compositor_editor.shown_colour(0.2) + 0.1, 4))
check('the chip is the same one, and shows it', (editor.items[colour].chip is chip, chip.brush().color().red()),
      (True, round(255 * compositor_editor.shown(held(colour, 'color')[0]))))
check('the form follows it', round(editor.fields[0].spins[0].value(), 3), round(held(colour, 'color')[0], 3))
check('its node has not moved', list(editor.graph['nodes'][colour]['position']), place)
one_drag('the chip', mark)
# Without Shift it is a click, and moves nothing.
asked = []
with mock.patch.object(editor, 'choose_colour', lambda *a: asked.append(a)):
    Drag(view.viewport(), on_chip()).to(2, steps=2).end(); wait(20)
check('a click on the chip asks for a colour', asked, [(colour, 'color')])
editor.fields[0].spins[1].setValue(0.9)
check('a number typed shows on the chip', chip.brush().color().green(), round(255 * compositor_editor.shown(0.9)))


# ---- the popup, from the swatch: the graph follows it, one step to undo; Esc puts the colour back
def visit(moves, escape):
    def run(self):
        for saturation in moves:
            self._square_moved(saturation, 0.5)
            wait(5)
        if escape:
            app.sendEvent(self, QtGui.QKeyEvent(QtCore.QEvent.KeyPress, QtCore.Qt.Key_Escape, NONE))
        return 0
    return mock.patch.object(colour_popup.ColourPopup, 'exec_', run)


mark = settled()
with visit([0.2, 0.5, 0.9], False):
    editor.fields[0].swatch.click()
check('the popup\'s colour is kept', len(set(held(colour, 'color'))) > 1, True)
one_drag('the popup', mark, least=3)
grade, fields = chosen('grade', tint=[1.5, 0.123456, 0.5])
editor.undo_states.append({'nodes': {}, 'root': ''}); editor.undo_states = editor.undo_states[-50:]
states = list(editor.undo_states)
with visit([0.3, 0.7], True):
    fields['tint'].swatch.click()
check('Esc: the colour it was, to the last digit', held(grade, 'tint'), [1.5, 0.123456, 0.5])
check('Esc: nothing left to undo', editor.undo_states, states)
editor.undo_states.pop()

# ---- a probe note follows the graph, and its words have the canvas and the form made anew: not under a popup that is open
from shiboken2 import isValid  # noqa: E402
with mock.patch.object(editor, 'sampled_at', lambda x, y: {grade: tuple(held(grade, 'tint'))}):
    editor.graph['nodes']['note'] = {'type': 'note', 'inputs': {}, 'position': [-400.0, 0.0],
                                     'parameters': {'text': '', 'probe_x': 1.0, 'probe_y': 1.0}}
    editor.refresh_notes()
    first = held('note', 'text')
    swatch = editor.fields[-1].swatch
    kept = []

    def looked_at(self):
        self._square_moved(0.4, 0.5)
        editor.refresh_notes()
        kept.append((isValid(swatch), held('note', 'text') == first))
        return 0
    with mock.patch.object(colour_popup.ColourPopup, 'exec_', looked_at):
        swatch.click()
    check('the form stands while its popup is open', kept, [(True, True)])
    editor.refresh_notes()
    check('the note follows once it is closed', held('note', 'text') != first, True)
editor.graph['nodes'].pop('note'); editor.rebuild(); app.processEvents()
fields = dict(zip(compositor.NODES['grade']['parameters'], editor.fields))

# ---- another node chosen in the middle of a drag: the drag ends, and nothing waits for its release
drag = Drag(fields['exposure'].lineEdit(), P(8, 8)).to(40)
check('a drag is going on', scrub_field.scrub_in_progress() is not None, True)
editor.canvas.clearSelection(); editor.items[colour].setSelected(True)
check('it ended with its field', scrub_field.scrub_in_progress(), None)
app.processEvents()

# ---- MoonShine's own swatch: the same Shift-drag
seen = []
field = VectorField('n1', 'base_color', -1, {'type': 'Rgb', 'default': 'Rgb(0.18, 0.18, 0.18)'}, [compositor_editor.kept_colour(v) for v in start])
field.changed.connect(lambda i, k, l, v: seen.append(v))
field.resize(240, 22); field.show(); app.processEvents()
drag = Drag(field.swatch, P(10, 10), SHIFT).to(20)
check('MoonShine\'s Shift-drag', [round(spin.value(), 3) for spin in field.spins], [0.3, 0.5, 0.7])
check('MoonShine\'s Shift-drag is a drag', scrub_field.scrub_in_progress() is not None, True)
drag.end()
check('MoonShine\'s Shift-drag ends', scrub_field.scrub_in_progress(), None)
check('MoonShine\'s Shift-drag tells each step', len(seen) >= 8, True)
asked = []
with mock.patch.object(VectorField, 'choose', lambda self: asked.append(1)):
    Drag(field.swatch, P(10, 10), SHIFT).to(1, steps=1).end(); wait(20)
check('MoonShine\'s Shift-click asks for a colour', asked, [1])

# A picture of it, for a look.
editor.canvas.clearSelection(); editor.items[grade].setSelected(True); editor.frame(everything=True); app.processEvents()
folder = ROOT / 'test-results/compositor-scrub'
folder.mkdir(parents=True, exist_ok=True)
editor.grab().save(str(folder / 'editor.png'))
editor.close()

print('\n'.join(failures) if failures else 'compositor dragging: all checks passed')
sys.stdout.flush()
os._exit(1 if failures else 0)

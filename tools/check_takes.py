# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The History strip, offscreen: the real strip, cards, settings list, picture and buffers over a stand-in preview window, with
renders made here (flat pictures with a known noise) and real mouse and key events. A finished render becomes a take, with its
samples and its noise read from what the renderer hands over; two are looked at in turn, split by a line that is dragged and
turned, and subtracted; any of them is looked at, and set as A or as B from its menu; the settings of one are brought back in one
step; what is recommended for one is set, by itself or all at once, which changes nothing, then rendered with, what came of it said,
and the change taken back but for what was set by hand since; a render under way, realtime and MoonLightIPR's pictures in memory are
compared and kept; the eleventh render lets go of the first, a window made anew has the takes of the one before it, and a closed
scene takes its own with it. What is in a render's scene is listed in sections, which fold: the bounces with the samples, the rest in
a pane of its own; its light is measured by the session that has the scene loaded (a stand-in, whose pictures the real image tool
makes and reads), and what a limit takes from the picture is recommended first. Writes test-results/takes/strip.png, a picture of the
whole, advice.png, set.png, again.png of what is recommended, scene.png of the scene's pane, and measured.png, measured-scene.png, the
whole length of either pane.

Run with Modo's Python (PySide2):
  "C:\\Program Files\\Modo16.1v9\\modo\\resrc\\python3kit\\extra64\\python.exe" -S tools/check_takes.py [runtime folder]
with PYTHONHOME/PYTHONPATH as moonlight-dev-environment says (this script sets the Qt ones). The runtime, for its image tool and
display processor, is the personal kit's unless another is named."""
import array
import copy
import ctypes
import os
import pathlib
import re
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODO = pathlib.Path(r'C:\Program Files\Modo16.1v9\modo')
RUNTIME = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime'
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QPA_FONTDIR', 'C:/Windows/Fonts')
os.environ.setdefault('QT_QPA_PLATFORM_PLUGIN_PATH', str(MODO / 'qtplugins/platforms'))
for folder in (MODO, MODO / 'resrc/python3kit/extra64'):
    if folder.is_dir() and hasattr(os, 'add_dll_directory'):
        os.add_dll_directory(str(folder))
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for name in ('lx', 'lxu', 'lxu.command', 'lxu.object', 'lxu.select', 'lxifc', 'modo', 'modo.constants'):
    sys.modules.setdefault(name, mock.MagicMock())

import shiboken2  # noqa: E402
from PySide2 import QtCore, QtGui, QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
app.setFont(QtGui.QFont('Tahoma', 8))
SHEET = MODO / 'resrc/style/style.css'
if SHEET.is_file():
    app.setStyleSheet(SHEET.as_uri())
from moonray_modo import advice, editor_style as style, facts_view, native, scene_settings, selection_outline, takes, takes_view  # noqa: E402
from moonray_modo.buffer_cache import BufferCache  # noqa: E402
from moonray_modo.viewer import SoftwarePreview as Preview  # noqa: E402

failures = []
WIDTH, HEIGHT = 160, 90
WORK = pathlib.Path(tempfile.mkdtemp(prefix='check-takes-'))


def check(what, got, expected):
    if got != expected:
        failures.append('%s: %r, expected %r' % (what, got, expected))


def wait(done, seconds=20.0):
    """Until done(), or that long."""
    clock = QtCore.QElapsedTimer()
    clock.start()
    while clock.elapsed() < seconds * 1000:
        app.processEvents(QtCore.QEventLoop.AllEvents, 10)
        if done():
            app.processEvents()
            return True
    return False


def tool(*arguments):
    made = subprocess.run([str(RUNTIME / 'oiiotool.exe')] + [str(part) for part in arguments], env=native.environment(RUNTIME), stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, creationflags=0x08000000)
    if made.returncode:
        raise SystemExit(made.stdout.decode('utf-8', errors='replace'))


def numbers(colour):
    return array.array('f', list(colour) * (WIDTH * HEIGHT)).tobytes()


def render(name, colour, apart, samples):
    """A render's files: a flat picture, and its readings, where the mean of every second sample is so far from the picture."""
    size = '%dx%d' % (WIDTH, HEIGHT)
    beauty, readings = WORK / (name + '.exr'), WORK / (name + '.readings.exr')
    tool('--pattern', 'constant:color=%g,%g,%g' % colour, size, '3', '--chnames', 'R,G,B', '-d', 'half', '-o', beauty)
    tool('--pattern', 'constant:color=%g,%g,%g,%g' % ((samples,) + tuple((value + apart) / 2 for value in colour)), size, '4',
         '--chnames', 'weight,beauty_aux.R,beauty_aux.G,beauty_aux.B', '-d', 'float', '-o', readings)
    return beauty, readings


# ---- the preview window, as much of it as the strip asks for
class Preferences(dict):
    def set(self, key, value):
        self[key] = value


def idle_session():
    """A session with no scene of these loaded."""
    return SimpleNamespace(xpu2_active=False, xpu2_refused=None, applied=None, counted='', measurable=lambda serial: False)


class Renderer(QtCore.QObject):
    def __init__(self, panel):
        super().__init__(panel)
        self.buffers = BufferCache(self)
        self.backend_status, self.backend_known, self.using_moonlightipr, self.took = 'XPU requested', 'XPU active (test)', False, (4.0, 6.0)
        self.using_session, self.session = True, idle_session()
        self.active, self.moonlightipr_serial, self.moonlightipr_frame, self.moonlightipr_gathering = None, 0, None, 256
        self.moonlightipr = SimpleNamespace(samples_now=None)
        self.session_serial, self.log = 0, ''


class Window(QtWidgets.QWidget):
    def __init__(self, preferences):
        super().__init__()
        self.disposed, self.sequence, self._following, self._rendering, self.stores = False, None, False, False, []
        self.preferences, self.stored = preferences, {}
        self.scene, self.holds, self.picked = 7, {}, []
        self.renderer = Renderer(self)
        self.preview = Preview()
        self.status, self.draft, self.ipr_mode = QtWidgets.QLabel(), QtWidgets.QToolButton(), QtWidgets.QToolButton()
        for switch in (self.draft, self.ipr_mode):
            switch.setCheckable(True)
        self.buffer, self.preview_engine = QtWidgets.QComboBox(), QtWidgets.QComboBox()
        for label, key in (('Beauty', 'beauty'), ('Denoised Beauty', 'denoised_beauty'), ('Depth', 'depth')):
            self.buffer.addItem(label, key)
        for label, key in (('MoonRay', 'moonray'), ('MoonLightIPR', 'moonlightipr')):
            self.preview_engine.addItem(label, key)
        self.takes = takes_view.Board(self)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        middle = QtWidgets.QHBoxLayout()
        middle.addWidget(self.preview, 1)
        middle.addWidget(self.takes.differences)
        layout.addLayout(middle, 1)
        layout.addWidget(self.takes.strip)
        layout.addWidget(self.status)
        self.renderer.buffers.image_object.connect(self.preview.set_image)
        self.renderer.buffers.select('beauty', {'view': 'raw'})
        self.preview.installEventFilter(self)
        self.resize(1100, 640)
        self.show()
        self.takes.look_at_scene(self.scene)
        self.takes.open(True)

    def eventFilter(self, watched, event):
        if watched is self.preview and event.type() in (QtCore.QEvent.ShortcutOverride, QtCore.QEvent.KeyPress):
            return self.takes.key(event)
        return False

    def _scene_key(self):
        return self.scene

    def _playblasting(self):
        return None

    def _output_busy(self):
        return False

    def start_render(self):
        self.begin()

    def _xpu2_previews(self):
        return self.renderer.session.xpu2_active

    def select_item(self, *picked):
        self.picked.append(picked)

    def _settings_values_stored(self):
        return copy.deepcopy(self.stored)

    def _store(self, **changes):
        self.stores.append(changes)
        self.stored.update(copy.deepcopy(changes))
        return True

    # as panel._submit, _finished and the two switches do
    def begin(self, engine='moonray', output=None, resumed=False):
        self.takes.settle()
        self.preview_engine.setCurrentIndex(self.preview_engine.findData(engine))
        self._rendering = True
        values = scene_settings.complete(self._settings_values_stored())
        self.snapshot = {'render_settings': values['render'], '_pixel_samples': int(values['samples']) ** 2, 'width': WIDTH, 'height': HEIGHT, 'meshes': [],
                         'camera': {'focal': 50.0}, 'lights': [], 'asset_settings': {}, 'custom_aovs': []}
        self.snapshot.update(self.holds)
        self.renderer.active = {'snapshot': self.snapshot, 'width': WIDTH, 'height': HEIGHT, 'runtime': RUNTIME}
        self.renderer.using_moonlightipr = engine == 'moonlightipr'
        self.preview.clear()
        self.renderer.buffers.forget()
        self.takes.began(self.snapshot, values, output, resumed=resumed)

    def end(self, name, colour, apart=0.1, samples=16.0, how='resumable', stopped=False):
        beauty, readings = render(name, colour, apart, samples)
        self.renderer.buffers.publish({'beauty': beauty}, RUNTIME, self.snapshot, self.renderer.backend_status, readings={'file': readings, 'how': how})
        self._rendering = False
        self.takes.turned()
        self.takes.finished(stopped)

    def settled(self):
        """The picture shown, every noise worked out and every picture asked for made."""
        return wait(lambda: not self.takes.measured and self.renderer.buffers.worker is None and self.takes.pictures.worker is None
                    and not self.takes.later.isActive() and not self.takes.pictures.wanted)

    def close(self):
        self.disposed = True
        self.takes.close()
        self.renderer.buffers.close()
        super().close()


def kept():
    return takes.STORE.of(7)


def seen(window, share, down=.7):
    """The colour of the picture at a share of its width, a little below its middle, as it is drawn."""
    window.preview.repaint()
    area = window.preview.image_rect()
    drawn = window.preview.grab().toImage()
    scale = drawn.width() / window.preview.width()
    return QtGui.QColor(drawn.pixel(int((area.left() + share * area.width()) * scale), int((area.top() + down * area.height()) * scale))).getRgb()[:3]


def near(colour, expected):
    return all(abs(a - b) <= 3 for a, b in zip(colour, expected))


def mouse(widget, kind, point, button=QtCore.Qt.LeftButton, held=QtCore.Qt.LeftButton, keys=QtCore.Qt.NoModifier):
    event = QtGui.QMouseEvent(kind, QtCore.QPointF(point), button, held, keys)
    app.sendEvent(widget, event)


def drag(widget, start, end, keys=QtCore.Qt.NoModifier):
    mouse(widget, QtCore.QEvent.MouseButtonPress, start)
    mouse(widget, QtCore.QEvent.MouseMove, end, QtCore.Qt.NoButton, keys=keys)
    mouse(widget, QtCore.QEvent.MouseButtonRelease, end, held=QtCore.Qt.NoButton)


def click(widget, point=None):
    point = point or widget.rect().center()
    mouse(widget, QtCore.QEvent.MouseButtonPress, point)
    mouse(widget, QtCore.QEvent.MouseButtonRelease, point, held=QtCore.Qt.NoButton)


def card(window, number):
    return next(card for card in window.takes.cards.cards if card.take.number == number)


def menu(window, number, words):
    """An entry of a card's right-click menu, chosen."""
    window.takes.card_menu(card(window, number).take)
    next(action for action in window.takes.menu_actions if action.text() == words).trigger()


def lettered(window):
    """The letters on the cards, {number: letter}."""
    return {held.take.number: held.side.text() for held in window.takes.cards.cards if not held.side.isHidden()}


def outlined(window):
    """The renders whose cards say that the picture shows them, and the sides that do."""
    chosen = [held.take.number for held in window.takes.cards.cards if held.property('moonray_state') == 'chosen']
    return chosen, ''.join(side for side in 'ab' if window.takes.slots[side].property('moonray_state') == 'chosen')


RED, GREEN, BLUE = (.8, .1, .1), (.1, .7, .2), (.1, .2, .9)


def shown(colour):
    return tuple(int(round(255 * value)) for value in colour)


window = Window(Preferences({'takes/settings': True, 'takes/gain': 4, 'takes/open': False}))
board = window.takes
check('open is remembered', window.preferences['takes/open'], True)
check('nothing to compare yet', [name for name, button in board.modes.items() if button.isEnabled()], [])
check('its two places say so', [(slot.title.text(), slot.side.text(), slot.side.property('moonray_state')) for slot in board.slots.values()],
      [('None yet', 'A', 'empty'), ('This picture', 'B', 'empty')])

# ---- the first render: a take, its noise read
window.begin()
check('named while it renders', board.names(), ('', 'rendering'))
window.end('one', RED)
check('one take', [take.number for take in kept()], [1])
check('the first settles', window.settled(), True)
first = kept()[0]
check('its samples and time', (first.name, first.samples, first.seconds, first.whole), ('MoonRay XPU', 16.0, 4.0, 6.0))
# every spot is as noisy as the next: |even - odd| = 2 x apart, over the root of the picture's luma
luma = .299 * RED[0] + .587 * RED[1] + .114 * RED[2]
from moonray_modo import render_noise  # noqa: E402
expected = .2 / luma ** .5 * render_noise.UNIT
check('its noise', (round(first.noise / expected, 2), round(first.worst / expected, 2)), (1.0, 1.0))
check('its thumbnail', first.thumbnail is not None, True)
# Its pictures are finer than what is reckoned with, where the geometry adapter works them out.
from moonray_modo import dots  # noqa: E402
check('as fine as they are shown', (first.spots.across, first.spots.fine and (first.spots.fine.across, first.spots.fine.size)),
      ((WIDTH + 7) // 8, (2 * ((WIDTH + 7) // 8), 4) if dots.here() else None))
print('The geometry adapter: %s' % ('here' if dots.here() else 'not here, so Python alone is tried'))
check('the readings are gone', (first.frame['folder'] / 'readings.exr').exists() or 'readings' in first.frame, False)
check('still nothing to compare', board.modes['split'].isEnabled(), False)
check('it is B, and in the picture', (lettered(window), outlined(window), board.slots['b'].title.text()), ({1: 'B'}, ([1], 'b'), 'Render 1'))

# ---- a setting changed, the second render
values = scene_settings.complete({})
window._store(samples=8)
window.stores.clear()
window.renderer.took = (9.0, 12.0)
window.begin()
check('compared with the last while it renders', board.names(), ('render 1', 'rendering'))
window.end('two', GREEN, apart=.05, samples=64.0)
check('the second settles', window.settled(), True)
second = kept()[1]
check('A is the one before', board.sides(), (first, second))
settings, results = takes.rows(first, second)
check('what differs', [(name, one, two) for name, one, two, _, _ in settings], [('Samples a pixel', '16', '64')])
check('which is better', [(name, better) for name, _, _, better, _ in results],
      [('Render time', 0), ('Samples, average', None), ('Noise, average', 1), ('Noise, worst spot', 1)])
check('the window shows its own', (window.preview.compare.mode, near(seen(window, .5), shown(GREEN))), (None, True))
check('both in their section', ([slot.title.text() for slot in board.slots.values()], lettered(window), outlined(window)),
      (['Render 1', 'Render 2'], {1: 'A', 2: 'B'}, ([2], 'b')))
check('small as they are', [near(QtGui.QColor(slot.picture.pixmap().toImage().pixel(70, 80)).getRgb()[:3], shown(colour)) for slot, colour in zip(board.slots.values(), (RED, GREEN))],
      [True, True])

# ---- in turn, by their section and by keys
click(board.slots['a'])
window.settled()
check('A alone', (near(seen(window, .5), shown(RED)), outlined(window)), (True, ([1], 'a')))
click(board.slots['a'])
check('A again: B', (board.mode, near(seen(window, .5), shown(GREEN))), ('b', True))
for key, colour in ((QtCore.Qt.Key_A, RED), (QtCore.Qt.Key_B, GREEN)):
    app.sendEvent(window.preview, QtGui.QKeyEvent(QtCore.QEvent.KeyPress, key, QtCore.Qt.NoModifier))
    window.settled()
    check('key %d' % key, near(seen(window, .5), shown(colour)), True)

# ---- split, the line dragged, and flat for the clipboard
click(board.modes['split'])
window.settled()
check('split in the middle', (near(seen(window, .25), shown(RED)), near(seen(window, .75), shown(GREEN))), (True, True))
check('both in the picture', outlined(window), ([1, 2], 'ab'))
area, compare = window.preview.image_rect(), window.preview.compare


def point(across, down):
    return QtCore.QPoint(int(round(area.left() + across * area.width())), int(round(area.top() + down * area.height())))


def colours(*places):
    """What of these places of the picture ((across, down), as shares) shows A."""
    return [near(seen(window, *place), shown(RED)) for place in places]


drag(window.preview, compare.line().toPoint(), point(.8, .5))
check('the line dragged', (near(seen(window, .7), shown(RED)), near(seen(window, .9), shown(GREEN))), (True, True))
flat = board.flat()
check('as one picture', (flat.width(), near(QtGui.QColor(flat.pixel(100, 40)).getRgb()[:3], shown(RED)), near(QtGui.QColor(flat.pixel(150, 40)).getRgb()[:3], shown(GREEN))),
      (WIDTH, True, True))
folder = ROOT / 'test-results/takes'
folder.mkdir(parents=True, exist_ok=True)
window.grab().save(str(folder / 'strip.png'))

# ---- turned by its ends: about its middle, settling where it is nearly level or upright
drag(window.preview, compare.line().toPoint() + QtCore.QPoint(0, 60), point(.5, .5) + QtCore.QPoint(0, 60))
check('moved back by another part of it', (compare.line().toPoint(), compare.angle), (point(.5, .5), 0.0))
upper, middle = point(.5, 0) + QtCore.QPoint(0, 10), point(.5, .5)
check('an end, the line and neither', [compare.grip(place) for place in (upper, point(.5, 1) - QtCore.QPoint(0, 10), point(.5, .3), point(.6, .5))], ['upper', 'lower', 'line', ''])
drag(window.preview, upper, middle + QtCore.QPoint(200, 5))
check('level: A above, B below', (compare.angle, colours((.1, .3), (.9, .3), (.1, .8), (.9, .8))), (90.0, [True, True, False, False]))
flat = board.flat()
check('and as one picture', [near(QtGui.QColor(flat.pixel(*place)).getRgb()[:3], shown(colour)) for place, colour in (((10, 10), RED), ((150, 10), RED), ((10, 80), GREEN), ((150, 80), GREEN))],
      [True] * 4)
check('its right end is the one taken now', compare.grip(point(1, .5) - QtCore.QPoint(10, 0)), 'upper')
drag(window.preview, point(1, .5) - QtCore.QPoint(10, 0), middle + QtCore.QPoint(150, -150))
check('halfway', (compare.angle, colours((.15, .2), (.85, .8))), (45.0, [True, False]))
drag(window.preview, middle + QtCore.QPoint(-20, 20), middle + QtCore.QPoint(60, 20))
check('moved while it is turned', (compare.angle, compare.line().toPoint() - middle), (45.0, QtCore.QPoint(80, 0)))
# With the line level B's name is at the foot of the picture, where the memory readout stands: over it, not across it.
turned_so, compare.angle = compare.angle, 90.0
seen_now, name_plate = compare.seen(), QtCore.QRectF(0, 0, 90, 20)
plain_place = compare._corner(name_plate, seen_now, True)
meter = QtWidgets.QLabel('RAM', window.preview)
meter.setGeometry(int(seen_now.right()) - 120, int(seen_now.bottom()) - 30, 110, 20)
meter.show()
over_it = compare._corner(name_plate, seen_now, True)
check('its name over the memory readout', (plain_place.intersects(QtCore.QRectF(meter.geometry())), over_it.bottom(), over_it.left()), (True, meter.y() - 4.0, plain_place.left()))
meter.hide()
check('and in the corner without it', compare._corner(name_plate, seen_now, True), plain_place)
meter.setParent(None)
compare.angle = turned_so
drag(window.preview, compare.line().toPoint() - QtCore.QPoint(80, 0) + QtCore.QPoint(0, 0), compare.line().toPoint() - QtCore.QPoint(80, 0))
drag(window.preview, compare.line().toPoint(), middle)
end = compare.line() + compare.ways()[0] * compare.ends(10)[0]
drag(window.preview, end.toPoint(), middle + QtCore.QPoint(100, -180), QtCore.Qt.ShiftModifier)
check('in steps, with Shift', compare.angle, 30.0)
window.grab().save(str(folder / 'turned.png'))
end = compare.line() + compare.ways()[0] * compare.ends(10)[0]
drag(window.preview, end.toPoint(), middle + QtCore.QPoint(60, -200))
check('and freely without', 15 < compare.angle < 20, True)
end = compare.line() - compare.ways()[0] * compare.ends(10)[1]
drag(window.preview, end.toPoint(), middle + QtCore.QPoint(3, 200))
check('upright again, by the other end', compare.angle, 0.0)

# ---- how far apart
board.gain_actions[0].trigger()
window.settled()
check('the difference', near(seen(window, .5), shown(tuple(abs(a - b) for a, b in zip(RED, GREEN)))), True)
check('and how many times over', (window.preview.compare.gain, window.preferences['takes/gain'], board.mode), (1, 1, 'difference'))

# ---- another exposure: the take's picture made again by it
board.set_mode('a')
window.settled()
window.renderer.buffers.select('beauty', {'view': 'raw', 'exposure': -1.0})
window.settled()
check('exposure', near(seen(window, .5), shown(tuple(value / 2 for value in RED))), True)
window.renderer.buffers.select('beauty', {'view': 'raw'})
# a buffer the take has not: its beauty, and a word of it
window.buffer.setCurrentIndex(2)
board.refresh()
window.settled()
check('said so', board.note.text(), 'Render 1 has no Depth: its Beauty is shown.')
window.buffer.setCurrentIndex(0)
board.set_mode('b')
window.settled()

# ---- the settings of the first brought back
check('what would change', [change[1:] for change in board.would_change(first)], [('8', '4')])
check('B has them', (board.differences.back['a'].isEnabled(), board.differences.back['b'].isEnabled()), (True, False))
click(board.differences.back['a'])
check('stored once, that alone', window.stores, [{'samples': 4}])
check('and no more', board.differences.back['a'].isEnabled(), False)

# ---- what is recommended for a render: without a denoiser it goes on for longer, with one it is as clean as it needs to be


def words_in(widget):
    return [label.text() for label in widget.findChildren(QtWidgets.QLabel) if label.text()]


def sets():
    """The Set button of each thing recommended in the pane that is shown."""
    return board.differences.advised.findChildren(QtWidgets.QToolButton, 'set') if board.differences.advised is not None else []


def pane(name):
    """One of the Diagnostics' two panes, by a click on its name."""
    click(board.differences.panes.buttons[name])


def panes():
    return [button.text() for button in board.differences.panes.buttons.values()]


def small(what, place=0):
    """One of the Diagnostics' small pictures: 'noise', 'samples', 'adds glossy'..."""
    return [held for held in board.differences.thumbnails if held.image.key[0] == what][place]


def hover(point):
    """The pointer moved over the picture, with no button down."""
    mouse(window.preview, QtCore.QEvent.MouseMove, point, QtCore.Qt.NoButton, QtCore.Qt.NoButton)


def tip():
    """The note beside the pointer: its words and where it is; ('', None) where there is none."""
    held = [widget for widget in app.topLevelWidgets() if widget.objectName() == 'qtooltip_label' and widget.isVisible()]
    return (held[0].text(), held[0].pos()) if held else ('', None)


def large():
    """What of them is in the window: its title, '' for none."""
    window.settled()
    held = window.preview.compare.diagnostic
    return held.title if held is not None and window.preview.compare.mode == 'diagnostic' else ''


board.look(first)
window.settled()
subject, denoised, found, note, refused, came, chosen = board.advised()
check('for the one looked at', (subject, denoised, refused, came, chosen), (first, False, '', '', []))
check('goes on to the noise of a clean picture', [key for key, _ in found[0].changes], ['sampling_mode'])
said = words_in(board.differences.advised)
check('said so', (said[0], 'Uniform' in said or 'Adaptive' in said, any(words.startswith('Expected: ') for words in said), len(sets())),
      ('Recommended for render 1', True, True, 1))
check('and where the noise is', [held.image.letter for held in board.differences.thumbnails], ['A', 'B'])
another = board.differences.another
check('how long it would take at twice the size', (another.field.value(), another.size.text(), another.time.text(), another.between.text()),
      (200, '320 x 180', 'About 16 s', 'between 14 s and 18 s'))
another.field.setValue(50)
check('and at half of it, said in place', (board.differences.another is another, another.size.text(), another.time.text(), board.percent), (True, '80 x 45', 'About 1.0 s', 50))
another.field.setValue(100)
check('at its own size', (another.time.text(), another.between.isHidden(), another.source.text()), ('4.0 s', True, 'Render 1 is of this size, and took that long.'))
another.field.setValue(200)
check('in the first of two panes', (panes(), board.pane, board.differences.foot.isVisible()), (['Samples && Bounces (1)', 'Scene'], 'samples', True))
click(board.differences.advised.aims[1])
subject, denoised, found, *_ = board.advised()
check('with a denoiser', (denoised, [key for key, _ in found[0].changes][:1]), (True, ['denoiser']))
check('the choice is marked', [aim.isChecked() for aim in board.differences.advised.aims], [False, True])
click(board.differences.advised.aims[0])
window.grab().save(str(folder / 'advice.png'))
# A small picture clicked fills the window, and clicked again it goes.
click(small('noise', 1))
check('a click shows it in the window', (large(), small('noise', 1).shown, small('noise').shown), ('Render %d: noise' % board.side('b').number, True, False))
check('where the render was', (window.preview.looked().width(), window.preview.looked().height(), window.preview.pixel_at(QtCore.QPoint(int(window.preview.width() / 2), int(window.preview.height() / 2)))),
      (WIDTH, HEIGHT, (WIDTH // 2, HEIGHT // 2)))
check('and says what is under the pointer', window.preview.compare.told(3, 3).startswith('Noise ') and window.preview.compare.told(3, 3).endswith(' samples a pixel'), True)
# The pointer is a cross over it, and what it says of the place goes with the pointer in a note, as the Focus tool's distance.
view, cross = window.preview, QtCore.Qt.CrossCursor
frame = view.image_rect()
place = QtCore.QPoint(int(frame.left() + .2 * frame.width()), int(frame.top() + .2 * frame.height()))
check('the pointer is a cross over it', view.cursor().shape(), cross)
hover(place)
check('a note says what is there', tip()[0], view.compare.told(*view.pixel_at(place)))
tipped, stood = tip()
beside = place + QtCore.QPoint(1, 1)
hover(beside)
check('and goes with the pointer where the words are the same', (tip()[0], tip()[1] - stood), (tipped, QtCore.QPoint(1, 1)))
wait(lambda: False, .5)
check('and stays while the pointer does', tip()[0], tipped)
hover(QtCore.QPoint(int(frame.left() + .8 * frame.width()), int(frame.top() + .7 * frame.height())))
check('elsewhere it says what is there', tip()[0] == view.compare.told(int(.8 * WIDTH), int(.7 * HEIGHT)) != '', True)
view.aiming = True
view.rest()
check('the Focus tool has its own', (view.cursor().shape(), wait(lambda: not tip()[0])), (cross, True))
hover(place)
check('while it is on', tip()[0], '')
view.aiming = False
view.rest()
hover(place)
mouse(view, QtCore.QEvent.MouseButtonPress, place, QtCore.Qt.MiddleButton, QtCore.Qt.MiddleButton)
mouse(view, QtCore.QEvent.MouseMove, beside, QtCore.Qt.NoButton, QtCore.Qt.MiddleButton)
check('none while the picture is moved', (view.cursor().shape(), wait(lambda: not tip()[0])), (QtCore.Qt.ClosedHandCursor, True))
mouse(view, QtCore.QEvent.MouseButtonRelease, beside, QtCore.Qt.MiddleButton, QtCore.Qt.NoButton)
check('a cross again after it', view.cursor().shape(), cross)
view.fit()
hover(place)
app.sendEvent(view, QtCore.QEvent(QtCore.QEvent.Leave))
check('nor once the pointer has left', wait(lambda: not tip()[0]), True)
hover(place)
check('it is saved as large as the render', (board.flat().width(), board.flat().height()), (WIDTH, HEIGHT))
window.grab().save(str(folder / 'noise.png'))
click(small('noise'))
check('another one in its place', (large(), small('noise', 1).shown, small('noise').shown), ('Render 1: noise', False, True))
hover(place)
check('its note too', tip()[0], view.compare.told(*view.pixel_at(place)))
click(small('noise'))
check('clicked again it is off', (large(), board.imaged, board.looked, small('noise').shown, window.preview.compare.mode), ('', None, first, False, 'one'))
check('and so are the cross and the note', (view.cursor().shape(), wait(lambda: not tip()[0])), (QtCore.Qt.ArrowCursor, True))
hover(place)
check('with none over a render', tip()[0], '')
click(small('noise'))
large()
window.takes.settings_button.click()
check('it goes with the Diagnostics', (large(), board.imaged, board.differences.isVisible()), ('', None, False))
window.takes.settings_button.click()
window.settled()
check('and does not come back by itself', (large(), board.differences.isVisible()), ('', True))
click(small('noise'))
large()
click(card(window, 1).picture)
check('a render clicked is looked at', (large(), board.looked), ('', first))
click(small('noise'))
large()
click(board.modes['split'])
check('so are the two compared', (large(), window.preview.compare.mode), ('', 'split'))
# It turns a comparison off, and what a second click brings back is the render it is of.
for mode, place, side in (('split', 0, 'a'), ('difference', 1, 'b')):
    board.set_mode(mode)
    window.settled()
    of = board.side(side)
    click(small('noise', place))
    check('it turns %s off' % mode, (large(), [name for name, button in board.modes.items() if button.isChecked()]), ('Render %d: noise' % of.number, []))
    click(small('noise', place))
    check('and the render it is of comes back', (large(), board.mode, [name for name, button in board.modes.items() if button.isChecked()], board.seen()), ('', side, [], [of]))
board.look(first)
window.settled()
window.stores.clear()
again = board.differences.again
check('nothing is set yet', (again.text(), again.isVisible(), again.isEnabled(), again.toolTip().split(',')[0]),
      ('Re-render with Recommended', True, False, 'Press Set on what you want changed below'))
before = copy.deepcopy(window.stored)
click(sets()[0])
check('Set marks it, and changes nothing', (window.stores, window.stored == before, window._rendering, [one.isChecked() for one in sets()], again.isEnabled()), ([], True, False, [True], True))
check('what it would do is said', again.toolTip().startswith('Render again with the settings of render 1 and what is set below (Sampling'), True)
window.grab().save(str(folder / 'set.png'))
click(sets()[0])
check('pressed again, it is left out', ([one.isChecked() for one in sets()], again.isEnabled()), ([False], False))
check('nothing to take back either', (board.differences.revert.text(), board.differences.revert.isEnabled()), ('Revert Changes', False))
click(sets()[0])
click(board.differences.advised.aims[1])
check('what is set without a denoiser is not set with one', (board.advised()[6], again.isEnabled()), ([], False))
click(board.differences.advised.aims[0])
check('and is still there', ([one.isChecked() for one in sets()], again.isEnabled()), ([True], True))
click(again)
check('its settings and what is advised, stored at once', (len(window.stores), scene_settings.complete(window.stored)['render']['sampling_mode'], window.stored['samples']), (1, 2, 4))
check('and rendered, beside it', (window._rendering, [take.number if take else None for take in board.sides()], board.advised()[4]), (True, [1, None], 'This can be rendered again once nothing is rendering.'))
check('and cannot be pressed meanwhile', wait(lambda: not again.isEnabled()), True)
window.renderer.took = (21.0, 23.0)
window.end('tried', RED, apart=.02, samples=100.0, how='adaptive')
window.settled()
third = kept()[-1]
check('what came of it', (board.sides(), board.advised()[0], board.advised()[5].split(';')[0]), ((first, third), third, 'It took 21 s instead of 4.0 s'))
check('said at the top', any(words.startswith('<b>As recommended.</b> It took 21 s') for words in words_in(board.differences.advised)), True)
window.grab().save(str(folder / 'again.png'))
revert = board.differences.revert
check('what it changed is said', (revert.isEnabled(), revert.toolTip().splitlines()[1:]), (True, ['Sampling: Uniform, now Adaptive']))
window._store(render=dict(window.stored['render'], max_diffuse_depth=7))
window.stores.clear()
click(revert)
rendered = scene_settings.complete(window.stored)
check('taken back at once, but for what was set by hand since',
      (len(window.stores), rendered['render']['sampling_mode'], rendered['render']['max_diffuse_depth'], rendered['samples'], window._rendering), (1, 0, 7, 4, False))
check('and no more to take back', (revert.isEnabled(), revert.toolTip()), (False, 'Nothing that Re-render with Recommended changed is in the scene.'))
window._store(render=dict(window.stored['render'], max_diffuse_depth=2))
window.ipr_mode.setChecked(True)
board.look(first)
check('not while RT is on', (again.isEnabled(), again.toolTip(), [(one.isEnabled(), one.isChecked()) for one in sets()]),
      (False, 'Turn RT off to render with these: finished renders are compared here.', [(True, True)]))
window.ipr_mode.setChecked(False)
board.look(first)
check('it was set as A, being older than the last', board.a, first)
menu(window, 1, 'Set as A')
board.remove(third)
check('the picture that stays, finished and let go of', (board.names()[1], board.own), ('not kept', None))
takes.STORE.numbers[7] = 2
click(board.differences.back['b'])
window._store(render=dict(window.stored.get('render') or {}, sampling_mode=0), samples=4)
window.renderer.took = (9.0, 12.0)

# ---- a third; one of the history looked at, and what is compared stays
window.begin()
window.end('three', BLUE)
window.settled()
click(card(window, 1).picture)
window.settled()
check('the first looked at', (near(seen(window, .5), shown(RED)), window.preview.compare.mode, [take.number for take in board.sides()], outlined(window)),
      (True, 'one', [2, 3], ([1], '')))
click(card(window, 1).picture)
window.settled()
check('and again: B', (near(seen(window, .5), shown(BLUE)), window.preview.compare.mode, outlined(window)), (True, None, ([3], 'b')))
click(card(window, 1).picture)
click(board.modes['split'])
window.settled()
check('compared, whatever was looked at', (near(seen(window, .1), shown(GREEN)), near(seen(window, .9), shown(BLUE)), outlined(window)), (True, True, ([2, 3], 'ab')))
click(board.modes['split'])
check('and again: B alone', (board.mode, window.preview.compare.mode), ('b', None))

# ---- any two set as A and B, from a card's menu
board.card_menu(card(window, 2).take)
check('the menu', [(action.text(), action.isChecked()) for action in board.menu_actions],
      [('Set as A', True), ('Set as B', False), ('Use Its Render Settings', False), ('Remove from History', False), ('Remove All but A and B', False)])
menu(window, 1, 'Set as A')
check('A set', ([take.number for take in board.sides()], lettered(window), board.slots['a'].title.text()), ([1, 3], {1: 'A', 3: 'B'}, 'Render 1'))
menu(window, 2, 'Set as B')
window.settled()
check('and B, which is in the picture', ([take.number for take in board.sides()], near(seen(window, .5), shown(GREEN)), window.preview.compare.mode), ([1, 2], True, 'b'))
click(card(window, 3).picture)
window.settled()
check('the newest looked at beside them', (near(seen(window, .5), shown(BLUE)), [take.number for take in board.sides()]), (True, [1, 2]))
menu(window, 1, 'Set as B')
check('they change places', [take.number for take in board.sides()], [2, 1])
menu(window, 1, 'Set as B')
check('set no longer: the newest', [take.number for take in board.sides()], [2, 3])
menu(window, 2, 'Set as A')
menu(window, 3, 'Set as A')
check('B as A: they change places as well', [take.number for take in board.sides()], [3, 2])
window.settled()
menu(window, 3, 'Set as A')
menu(window, 2, 'Set as B')
check('as they come', ([take.number for take in board.sides()], board.a, board.b), ([2, 3], None, None))
window.settled()

# ---- stopped by hand: no take, but kept when asked
window.begin()
window.end('four', RED, stopped=True)
window.settled()
check('not a take', ([take.number for take in kept()], board.names()), ([1, 2, 3], ('render 3', 'stopped')))
check('it can be kept', board.keep_button.isEnabled(), True)
click(board.keep_button)
window.settled()
fourth = kept()[-1]
check('kept', (fourth.number, fourth.by_hand, fourth.seconds, fourth.lines()[1], board.keep_button.isEnabled()), (4, True, 9.0, '9.0 s, stopped', False))

# ---- realtime beside a take, step by step
window._following = True
window.renderer.session.xpu2_active = True
window.begin()
board.set_mode('split')
for colour in (GREEN, BLUE):
    window.renderer.buffers.publish_memory('beauty', WIDTH, HEIGHT, numbers(colour), RUNTIME, window.snapshot, 'XPU2 Rhea active (test)')
    window.settled()
    check('realtime at the right', (board.names(), near(seen(window, .1), shown(RED)), near(seen(window, .9), shown(colour))), (('render 4', 'realtime'), True, True))
check('and what it is made with', [row[:3] for row in board.differences.listed[1]],
      [('Rendered by', 'MoonRay XPU', 'Rhea'), ('Sampling', 'Uniform', 'Realtime'), ('Samples a pixel', '16', '-')])
# A small picture of the render beside it stays while realtime refines what it has; the next step brings realtime back.
click(small('noise'))
check('a picture while realtime goes on', large(), 'Render 4: noise')
window.renderer.buffers.publish_memory('beauty', WIDTH, HEIGHT, numbers(GREEN), RUNTIME, window.snapshot, 'XPU2 Rhea active (test)')
check('stays while it refines', large(), 'Render 4: noise')
window.begin()
window.renderer.buffers.publish_memory('beauty', WIDTH, HEIGHT, numbers(BLUE), RUNTIME, window.snapshot, 'XPU2 Rhea active (test)')
check('a step of realtime puts it away', (large(), board.imaged, board.names(), near(seen(window, .9), shown(BLUE))), ('', None, ('render 4', 'realtime'), True))
native.xpu2_rt_engine, held = (lambda: 'xpu2'), native.xpu2_rt_engine
board.differences.show_two(board.side('a'), board.pending(), board.names(), board.advised())
sampled = dict((row[0], row[1:3]) for row in board.differences.listed[1])
native.xpu2_rt_engine = held
check('XPU2 has a share of its samples', (sampled['Rendered by'][1], sampled['Samples a pixel'][1]), ('XPU2', '5 on average'))
window._rendering = False
click(board.keep_button)
window.settled()
fifth = kept()[-1]
check('realtime kept', (fifth.number, fifth.engine, fifth.name, fifth.by_hand, fifth.lines(), fifth.thumbnail is not None), (5, 'xpu2', 'Rhea', True, ['', 'kept by hand', ''], True))
check('its numbers in a file, not in memory', (list(fifth.frame['linear']), list(fifth.frame['stored'])), ([], ['beauty']))
check('and realtime goes on beside it', board.names(), ('render 5', 'realtime'))
window._following = False
board.set_mode('b')

# ---- MoonLightIPR: its picture is in memory alone
window.begin('moonlightipr')
window.renderer.moonlightipr_serial = 9
window.renderer.moonlightipr.samples_now = (9, 256)
window.renderer.buffers.publish_memory('beauty', WIDTH, HEIGHT, numbers(GREEN), RUNTIME, window.snapshot, 'MoonLightIPR active (test)')
window._rendering = False
board.turned()
board.finished()
check('waited for', wait(lambda: len(kept()) == 6), True)
window.settled()
sixth = kept()[-1]
check('MoonLightIPR', (sixth.name, sixth.samples, sixth.noise, sixth.lines()), ('MoonLightIPR', 256.0, None, ['256 samples', '9.0 s', '']))
click(card(window, 5).picture)
window.settled()
check('from its numbers', near(seen(window, .5), shown(BLUE)), True)
click(card(window, 5).picture)

# its denoised picture comes under the beauty's name
window.renderer.moonlightipr_denoises = window.renderer.moonlightipr_beauty_denoised = True
window.buffer.setCurrentIndex(1)
window.begin('moonlightipr')
window.renderer.buffers.publish_memory('beauty', WIDTH, HEIGHT, numbers(RED), RUNTIME, window.snapshot, 'MoonLightIPR active (test)')
board.finished()
check('denoised', wait(lambda: len(kept()) == 7), True)
window.settled()
check('kept as what it is', (kept()[-1].has('denoised_beauty'), kept()[-1].has('beauty'), kept()[-1].thumbnail is not None), (True, False, True))
# a film it draws itself comes drawn, with no numbers
window.renderer.moonlightipr_denoises = False
window.buffer.addItem('Film', 'displayfilter_film')
window.buffer.setCurrentIndex(3)
window.begin('moonlightipr')
window.renderer.buffers.key = 'displayfilter_film'
window.renderer.buffers.show_ready(WIDTH, HEIGHT, bytes(shown(BLUE) + (255,)) * (WIDTH * HEIGHT))
board.finished()
check('drawn', wait(lambda: len(kept()) == 8), True)
window.settled()
check('a take all the same', (kept()[-1].drawn[0], kept()[-1].thumbnail is not None), ('displayfilter_film', True))
window.buffer.setCurrentIndex(0)
window.renderer.buffers.select('beauty', {'view': 'raw'})
window.begin('moonlightipr')
for number, words, colour in ((7, 'Render 7 has no Beauty: its Denoised Beauty is shown.', RED), (8, 'Render 8 has no Beauty: its Film is shown.', BLUE)):
    click(card(window, number).picture)
    window.settled()
    check(words, (board.note.text(), near(seen(window, .5), shown(colour))), (words, True))
check('a render under way: its picture small, as B', (board.slots['b'].title.text(), board.slots['b'].picture.pixmap() is None or board.slots['b'].picture.pixmap().isNull()), ('Rendering', True))
window.renderer.buffers.publish_memory('beauty', WIDTH, HEIGHT, numbers(GREEN), RUNTIME, window.snapshot, 'MoonLightIPR active (test)')
check('as it comes on', wait(lambda: board.slots['b'].picture.pixmap() is not None and near(QtGui.QColor(board.slots['b'].picture.pixmap().toImage().pixel(70, 80)).getRgb()[:3], shown(GREEN))), True)
window._rendering = False

# ---- a scene XPU2 was asked for and MoonRay rendered: its samples, and no noise
window.renderer.session.xpu2_active = False
window.begin()
window.end('nine-stopped', RED, how='beside', stopped=True)
window.begin(resumed=True)
window.end('nine', RED, how='beside')
window.settled()
check('no noise that is not known', (kept()[-1].number, kept()[-1].samples, kept()[-1].noise, kept()[-1].lines()[2]), (9, 16.0, None, ''))
check('one stopped and continued took both its parts', (kept()[-1].seconds, kept()[-1].whole), (18.0, 24.0))

# ---- ten are kept; the one chosen as A outlives the others
menu(window, 2, 'Set as A')
folders = [take.frame['folder'] for take in kept()[:3]]
for number in range(10, 15):
    window.begin()
    window.end('more%d' % number, GREEN)
    window.settled()
check('ten, the second among them', [take.number for take in kept()], [2] + list(range(6, 15)))
check('the others\' pictures are deleted', wait(lambda: [folder.exists() for folder in folders] == [False, True, False]), True)

# ---- all but A and B removed, with the button and with a card's menu
menu(window, 7, 'Set as A')
click(card(window, 11).picture)
window.settled()
folders = [take.frame['folder'] for take in kept() if take.number not in (7, 14)]
check('there are others', (board.clear_button.isEnabled(), [take.number for take in board.others()]), (True, [2, 6, 8, 9, 10, 11, 12, 13]))
click(board.clear_button)
window.settled()
check('A and B alone', ([take.number for take in kept()], [take.number for take in board.sides()], lettered(window), outlined(window)),
      ([7, 14], [7, 14], {7: 'A', 14: 'B'}, ([14], 'b')))
check('the picture is B\'s again', near(seen(window, .5), shown(GREEN)), True)
check('nothing more to remove', board.clear_button.isEnabled(), False)
check('their pictures are deleted', wait(lambda: not any(folder.exists() for folder in folders)), True)
window.begin()
window.end('fifteen', RED)
window.settled()
menu(window, 7, 'Set as B')
menu(window, 14, 'Set as A')
check('chosen by hand', [take.number for take in board.sides()], [14, 7])
menu(window, 15, 'Remove All but A and B')
window.settled()
check('the newest goes as well, and stays in the window', ([take.number for take in kept()], [take.number for take in board.sides()], board.own, board.keep_button.isEnabled()),
      ([7, 14], [14, 7], None, True))
click(board.keep_button)
window.settled()
check('from where it can be kept', ([take.number for take in kept()], near(QtGui.QColor(card(window, 16).picture.pixmap().toImage().pixel(40, 20)).getRgb()[:3], shown(RED))), ([7, 14, 16], True))
menu(window, 7, 'Set as B')
menu(window, 14, 'Set as A')
for number in range(17, 25):
    window.begin()
    window.end('later%d' % number, GREEN)
    window.settled()
check('and on it goes', [take.number for take in kept()], [14] + list(range(16, 25)))

# ---- what is in the scene: four sections that fold, and its light, measured by the session that has it loaded
SCENE = '''SceneVariables {
  ["image_width"] = 160,
  ["image_height"] = 90,
  ["pixel_samples"] = 4,
  ["light_samples"] = 1,
  ["max_depth"] = 4,
  ["max_diffuse_depth"] = 2,
  ["max_glossy_depth"] = 2,
  ["max_mirror_depth"] = 4,
  ["max_presence_depth"] = 0,
}
RectLight("/modo/entity/lamp1") {
  ["intensity"] = 1,
}
EnvLight("/modo/environment/scene/0") {
  ["intensity"] = 1,
}
RenderOutput("/modo/preview/beauty") {
  ["file_name"] = "beauty.exr",
}
'''


class Session:
    """The session that has a render's scene loaded (persistent.Session), as much of it as measuring its light asks for: each small
    render's pictures are made of one colour, by the image tool."""
    LIGHT = {'beauty': 1.0, 'lit': .8, 'adds total': .3, 'past total': .06, 'adds diffuse': .2, 'adds glossy': .08, 'past glossy': .001, 'adds presence': .25,
             'past presence': .25, 'light m0': .5, 'light m1': .3}

    def __init__(self, serial):
        self.xpu2_active, self.xpu2_refused, self.serial, self.asked, self.busy = True, None, serial, [], False
        self.applied = {'id': serial, 'text': SCENE + 'table.insert(objects, 1)\n'}
        self.counted = '1240000 1240000 0 0 0 61 0'

    def measurable(self, serial):
        return serial == self.serial and not self.busy

    def measure(self, delta, undo, done, first=True):
        self.asked.append(delta)
        self.busy = True
        made = window.takes.reading.made
        file, questions = next((file, questions) for text, file, questions in made.passes if text == delta)
        size = 'x'.join(re.search(r'"image_%s"\] = (\d+)' % side, made.passes[0][0]).group(1) for side in ('width', 'height'))
        steps = []
        for what, channel in questions:
            steps += ['--pattern', 'constant:color=%s' % ','.join([str(self.LIGHT.get(what, 0.0))] * 3), size, '3', '--chnames', ','.join('%s.%s' % (channel, part) for part in 'RGB')]
        tool(*steps, *(['--chappend:n=%d' % len(questions)] if len(questions) > 1 else []), '-d', 'half', '-o', file)

        def over():
            self.busy = False
            done(True)
        QtCore.QTimer.singleShot(30, over)
        return True


HERE = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
thing = lambda name, count, **more: dict({'name': name, 'identity': name, 'vertices': [[0, 0, 0]] * 8, 'faces': [[0, 1, 2, 3]] * count, 'material': 'leaf', 'matrix': HERE}, **more)
window.holds = {'meshes': [thing('Garden Table with a Rather Long Name', 5200, subdivision='CATMULL_CLARK', subdivision_level=3), thing('Leaves', 90000), thing('Ground', 1)],
                'materials': {'leaf': {'presence': .5}}, 'environments': [{'type': 'color', 'color': [1, 1, 1], 'radiance': 1.0}],
                'entities': [{'class': 'RectLight', 'name': 'Window', 'identity': 'lamp1', 'attributes': {}}, {'class': 'FogVolume', 'name': 'Mist', 'identity': 'mist', 'attributes': {}}],
                '_left_out': [['Old Sun', 'not set to render', 'light7']]}
settled_before = copy.deepcopy(window.stored)
window._store(render=dict(window.stored.get('render') or {}, max_presence_depth=0, volume_illumination_samples=0))
window.renderer.session, window.renderer.session_serial = Session(40), 40
window.begin()
window.end('scene', GREEN)
window.settled()
take = kept()[-1]
if take.facts is None:
    failures.append('the scene was not looked over')


def section(key):
    """A section of what is in the scene, in the pane that has it."""
    name = next(name for name, held in advice.PANES.items() if key in held)
    if board.pane != name:
        pane(name)
    return board.differences.scene.sections[key]


def long_picture(name):
    """The whole pane at the right of the picture, as long as it is."""
    held = board.differences.area.widget()
    held.grab().save(str(folder / name))


folder = ROOT / 'test-results/takes'
check('the bounces stand with the samples', (list(board.differences.scene.sections), len(board.differences.maps)), (['bounces'], 1))
check('where the light can be measured', (board.differences.scene.button.text(), board.differences.scene.button.isEnabled()), ('Measure Light', True))
check('the other pane has something as well', panes(), ['Samples && Bounces (2)', 'Scene (1)'])
pane('scene')
check('the rest in a pane of its own', (list(board.differences.scene.sections), board.differences.thumbnails, board.differences.foot.isVisible(), window.preferences['takes/pane']),
      (['geometry', 'lights', 'volumes'], [], False, 'scene'))
check('of the render looked at', 'The scene of render %d' % take.number in words_in(board.differences.scene), True)
check('its light can be measured here too', (board.differences.scene.button.text(), board.differences.scene.button.isEnabled()), ('Measure Light', True))
check('with what is recommended for it', ([[key for key, _ in one.changes] for one in advice.of('scene', board.advised()[2])], len(sets())), ([['volume_illumination_samples']], 1))
check('what XPU2 counted', any('1.24 M' in words for words in words_in(section('geometry'))), True)
check('what is left out', any('Old Sun' in words for words in words_in(section('lights'))), True)
long_picture('scene.png')
# A name of an item lights up under the pointer, and a click selects it in Modo.
def name_of(words, key):
    return next(held for held in section(key).findChildren(facts_view.Name) if held.words == words)


def orange(widget):
    """Whether a name is drawn in the accent: its letters, thin as they are, have more red than blue."""
    drawn = widget.grab().toImage()
    colours = [QtGui.QColor(drawn.pixel(x, y)) for x in range(drawn.width()) for y in range(drawn.height())]
    return max(colour.red() - colour.blue() for colour in colours) > (QtGui.QColor(style.ACCENT).red() - QtGui.QColor(style.ACCENT).blue()) / 2


def pointed(widget):
    """Whether a name is in the accent with the pointer elsewhere, and on it."""
    found = []
    for on in (False, True):
        widget.setAttribute(QtCore.Qt.WA_UnderMouse, on)
        found.append(orange(widget))
    widget.setAttribute(QtCore.Qt.WA_UnderMouse, False)
    return found


for words, key in (('Leaves', 'geometry'), ('Window', 'lights'), ('Old Sun', 'lights'), ('Mist', 'volumes')):
    check('%s lights up' % words, (pointed(name_of(words, key)), name_of(words, key).cursor().shape()), ([False, True], QtCore.Qt.PointingHandCursor))
check('a count does not', (pointed(name_of('Objects', 'geometry')), name_of('Objects', 'geometry').cursor().shape()), ([False, False], QtCore.Qt.ArrowCursor))
click(name_of('Leaves', 'geometry'))
mouse(name_of('Window', 'lights'), QtCore.QEvent.MouseButtonPress, QtCore.QPoint(4, 4), keys=QtCore.Qt.ShiftModifier)
mouse(name_of('Window', 'lights'), QtCore.QEvent.MouseButtonRelease, QtCore.QPoint(4, 4), held=QtCore.Qt.NoButton, keys=QtCore.Qt.ShiftModifier)
click(name_of('Objects', 'geometry'))
drag(name_of('Mist', 'volumes'), QtCore.QPoint(4, 4), QtCore.QPoint(4, 400))
wait(lambda: len(window.picked) > 1)
check('and a click picks it', window.picked, [('Leaves', 'Leaves', 'set', True), ('lamp1', 'Window', 'add', True)])
# The outline a mesh shows: its picture stands on its own, however large it is.
for wide, high in ((640, 360), (800, 1000), (1600, 900)):
    row = [0xff000000 | x for x in range(wide)]
    made = (ctypes.c_uint32 * (wide * high))(*(row * high))
    with mock.patch.object(selection_outline, 'pixels', lambda *asked: made):
        pictures = [selection_outline.picture({}, {}, 0, (wide, high)) for _ in range(8)]
    check('an outline of %d by %d' % (wide, high), {image.pixel(x, y) & 0xffffff for image in pictures for x in (3, wide - 1) for y in (0, high // 2, high - 1)}, {3, wide - 1})
check('what a click does is said', 'Click to select it in Modo.' in name_of('Leaves', 'geometry').toolTip(), True)
click(section('geometry').head)
check('folded', (section('geometry').body, section('lights').body is not None, window.preferences['takes/folded']), (None, True, 'geometry'))
click(section('geometry').head)
check('and shown', (section('geometry').body is not None, window.preferences['takes/folded']), (True, ''))
click(board.differences.scene.button)
check('under way', (board.differences.scene.button.text(), board.differences.scene.button.isEnabled()), ('Measuring...', False))
check('measured', wait(lambda: board.reading is None), True)
check('in small renders one after another', (len(window.renderer.session.asked), take.shares_trouble), (2, ''))
found = take.shares
check('what it found', None if found is None else (round(found.seen, 2), round(found.adds['total'], 2), round(found.past['presence'][0], 2), {name: round(share, 3) for name, share in found.lights.items()}),
      (.2, .3, .25, {'lamp1': .375, 'environment:0': .625}))
check('its button', (board.differences.scene.button.text(), board.differences.scene.button.isEnabled()), ('Measure Again', True))
check('said of the limit', section('bounces').findChild(QtWidgets.QLabel, 'cut') is not None, True)
check('and recommended first, once', [[key for key, _ in one.changes] for one in advice.of('samples', board.advised()[2])][:2], [['max_presence_depth'], ['max_depth', 'max_mirror_depth']])
check('and where, in small pictures', [held.image.key[0] for held in board.differences.thumbnails if held.image.key[0] != 'noise'],
      ['adds total', 'adds diffuse', 'adds glossy', 'adds presence', 'past total', 'past presence'])
click(small('past presence'))
check('one of them in the window', (large(), window.preview.compare.told(10, 10)), ('Render %d: light cut off by Presence' % take.number, 'Presence cuts off 25 % of the light here'))
long_picture('measured.png')
window.grab().save(str(folder / 'cut.png'))
pane('scene')
check('gone with its pane', (large(), board.imaged), ('', None))
check('a small picture for each light', [(held.image.key[0], held.image.beside) for held in board.differences.thumbnails], [('light environment:0', '62.5 %'), ('light lamp1', '37.5 %')])
click(small('light lamp1'))
check('a light in the window', (large(), window.preview.compare.told(10, 10)), ('Render %d: light from Window' % take.number, 'Window: 38 % of the light that falls here'))
long_picture('measured-scene.png')


# What is clicked in a pane, and what is under the mouse as it comes in, is there until Qt is done with it (Differences._put; the user,
# 2026-12-30: "modo just crashed"). Deleted sooner, this ended here, or wrote where another thing stood.
def outlives(button):
    """Whether a button is there still once its click has made the pane anew, and once Qt has gone back to its own."""
    held, refresh = [], board.refresh

    def then():
        refresh()
        held.append(shiboken2.isValid(button))
    with mock.patch.object(board, 'refresh', then):
        click(button)
    app.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
    return held + [shiboken2.isValid(button)]


for _ in range(2):
    check('a heading outlives its click', outlives(section('geometry').head), [True, False])
    check('Set outlives its click', outlives(sets()[0]), [True, False])
pane('samples')
check('the choice of a denoiser outlives its click', [outlives(board.differences.advised.aims[place]) for place in (1, 0)], [[True, False]] * 2)
pane('scene')
came = board.differences.listed
for turn in range(6):
    QtGui.QCursor.setPos(window.mapToGlobal(QtCore.QPoint(3, 3)))
    app.processEvents()
    named = name_of('Window', 'lights')
    board.differences.area.ensureWidgetVisible(named)
    take.chosen = take.chosen ^ {advice.mark(advice.of('scene', board.advised()[2])[0])}
    QtGui.QCursor.setPos(named.mapToGlobal(named.rect().center()))
    app.processEvents()
    there = shiboken2.isValid(named)
    app.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
    check('the mouse coming in makes the pane anew', (board.differences.listed is not came, there, shiboken2.isValid(named)), (True, True, False))
    came = board.differences.listed
check('and nothing is set by that', take.chosen, set())
QtGui.QCursor.setPos(window.mapToGlobal(QtCore.QPoint(3, 3)))
app.processEvents()
# All of it set, in both panes, and none.
window.stores.clear()
every = board.differences.all
check('Set All says how much', (every.text(), every.isChecked(), every.toolTip()), ('Set All', False, 'Set all that is recommended, in both panes (4). Nothing changes in the scene before you render again.'))
click(every)
check('all is set', ([one.isChecked() for one in sets()], len(board.advised()[6]), every.isChecked(), board.differences.again.isEnabled(), window.stores), ([True], 4, True, True, []))
window.grab().save(str(folder / 'all.png'))
pane('samples')
check('in the other pane too', [one.isChecked() for one in sets()], [True] * 3)
click(every)
check('and none', ([one.isChecked() for one in sets()], board.advised()[6], every.isChecked(), board.differences.again.isEnabled()), ([False] * 3, [], False, False))
# Three of the four, from both panes: one change of the settings, one render.
for one in range(2):
    click(sets()[one])
pane('scene')
click(sets()[0])
pane('samples')
check('three are set', ([one.isChecked() for one in sets()], len(board.advised()[6]), every.isChecked(), window.stores), ([True, True, False], 3, False, []))
click(small('noise'))
check('a picture is up', large().endswith(': noise'), True)
click(board.differences.again)
check('a new render puts it away', (large(), board.imaged), ('', None))
THREE = ('max_presence_depth', 'max_depth', 'max_mirror_depth', 'volume_illumination_samples')
rendered = scene_settings.complete(window.stored)['render']
check('rendered with them at once', (len(window.stores), window._rendering, [rendered[key] for key in THREE]), (1, True, [16, 6, 6, 4]))
window.end('both', GREEN)
window.settled()
check('and said of that render', (kept()[-1].tried[0], any(words.startswith('<b>As recommended.</b>') for words in words_in(board.differences.advised))), (take, True))
window._store(render=dict(window.stored['render'], max_depth=9))
window.stores.clear()
click(board.differences.revert)
rendered = scene_settings.complete(window.stored)['render']
check('all taken back but what was set by hand', (len(window.stores), [rendered[key] for key in THREE]), (1, [0, 9, 4, 0]))
board.remove(kept()[-1])
board.look(take)
window.settled()
check('its folder is gone', wait(lambda: not (pathlib.Path(take.frame['folder']) / 'light').exists()), True)
# another render: the scene of the one before it is not loaded any more
window.renderer.session.serial = 41
board.refresh()
check('not of an earlier one', (board.differences.scene.button.isEnabled(), board.differences.scene.button.toolTip()),
      (False, 'The scene of this render is not loaded any more. Press Render, and measure that one.'))
board.remove(take)
takes.STORE.numbers[7] = 24
window.holds, window.stored = {}, settled_before
window.renderer.session, window.renderer.session_serial = idle_session(), 0
window.settled()

# ---- the window made anew, as a workspace switched to makes one
root = window.renderer.buffers.root
window.close()
check('its folder is gone', wait(lambda: not root.exists()), True)
window = Window(window.preferences)
board = window.takes
window.settled()
# (Ten are kept: the two made for the sections above took the places of the two oldest, and were let go of again.)
check('the takes are there', [held.take.number for held in board.cards.cards], list(range(17, 25)))
click(card(window, 24).picture)
window.settled()
check('and are shown', near(seen(window, .5), shown(GREEN)), True)

# ---- another scene has none of them, and this one's go as it closes
window.scene = 8
board.look_at_scene(8)
window.settled()
check('another scene', (len(board.cards.cards), board.sides()), (0, (None, None)))

# ---- a render that the next one follows at once, before the screen had its last picture, is kept as well
window.begin('moonlightipr')
window.renderer.moonlightipr_serial = 12
window.renderer.moonlightipr.samples_now = (12, 256)
window.renderer.buffers.publish_memory('beauty', WIDTH, HEIGHT, numbers(GREEN), RUNTIME, window.snapshot, 'MoonLightIPR active (test)')
board.finished()
check('not yet', len(takes.STORE.of(8)), 0)
window.begin('moonlightipr')
window.settled()
check('followed at once', ([take.lines()[0] for take in takes.STORE.of(8)], board.own, board.names()), (['256 samples'], None, ('render 1', 'rendering')))
takes.STORE.drop(8)
window._rendering = False
window.settled()
folder = takes.STORE.root()
takes.STORE.scenes[7] = 1234
takes.STORE.closed(1234)
check('closed', (kept(), wait(lambda: not any(folder.iterdir()))), ([], True))
window.close()
takes.STORE.clear()
check('nothing is left', folder.exists(), False)

import shutil  # noqa: E402
shutil.rmtree(str(WORK), ignore_errors=True)
print('\n'.join(failures) or 'The takes: as they should be.')
sys.exit(bool(failures))

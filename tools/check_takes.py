# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The History strip, offscreen: the real strip, cards, settings list, picture and buffers over a stand-in preview window, with
renders made here (flat pictures with a known noise) and real mouse and key events. A finished render becomes a take, with its
samples and its noise read from what the renderer hands over; two are looked at in turn, split by a line that is dragged, and
subtracted; the settings of one are brought back in one step; a render under way, realtime and MoonLightIPR's pictures in memory
are compared and kept; the eleventh render lets go of the first, a window made anew has the takes of the one before it, and a
closed scene takes its own with it. Writes test-results/takes/strip.png, a picture of the whole.

Run with Modo's Python (PySide2):
  "C:\\Program Files\\Modo16.1v9\\modo\\resrc\\python3kit\\extra64\\python.exe" -S tools/check_takes.py [runtime folder]
with PYTHONHOME/PYTHONPATH as moonlight-dev-environment says (this script sets the Qt ones). The runtime, for its image tool and
display processor, is the personal kit's unless another is named."""
import array
import copy
import os
import pathlib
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

from PySide2 import QtCore, QtGui, QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
app.setFont(QtGui.QFont('Tahoma', 8))
SHEET = MODO / 'resrc/style/style.css'
if SHEET.is_file():
    app.setStyleSheet(SHEET.as_uri())
from moonray_modo import native, scene_settings, takes, takes_view  # noqa: E402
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


class Renderer(QtCore.QObject):
    def __init__(self, panel):
        super().__init__(panel)
        self.buffers = BufferCache(self)
        self.backend_status, self.backend_known, self.using_moonlightipr, self.took = 'XPU requested', 'XPU active (test)', False, (4.0, 6.0)
        self.using_session, self.session = True, SimpleNamespace(xpu2_active=False, xpu2_refused=None)
        self.active, self.moonlightipr_serial, self.moonlightipr_frame, self.moonlightipr_gathering = None, 0, None, 256
        self.moonlightipr = SimpleNamespace(samples_now=None)


class Window(QtWidgets.QWidget):
    def __init__(self, preferences):
        super().__init__()
        self.disposed, self.sequence, self._following, self._rendering, self.stores = False, None, False, False, []
        self.preferences, self.stored = preferences, {}
        self.scene = 7
        self.renderer = Renderer(self)
        self.preview = Preview()
        self.status, self.draft = QtWidgets.QLabel(), QtWidgets.QToolButton()
        self.draft.setCheckable(True)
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

    def _xpu2_previews(self):
        return self.renderer.session.xpu2_active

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


def seen(window, share):
    """The colour of the picture at a share of its width, a little below its middle, as it is drawn."""
    window.preview.repaint()
    area = window.preview.image_rect()
    drawn = window.preview.grab().toImage()
    scale = drawn.width() / window.preview.width()
    return QtGui.QColor(drawn.pixel(int((area.left() + share * area.width()) * scale), int((area.top() + .7 * area.height()) * scale))).getRgb()[:3]


def near(colour, expected):
    return all(abs(a - b) <= 3 for a, b in zip(colour, expected))


def mouse(widget, kind, point, button=QtCore.Qt.LeftButton, held=QtCore.Qt.LeftButton):
    event = QtGui.QMouseEvent(kind, QtCore.QPointF(point), button, held, QtCore.Qt.NoModifier)
    app.sendEvent(widget, event)


def click(widget, point=None):
    point = point or widget.rect().center()
    mouse(widget, QtCore.QEvent.MouseButtonPress, point)
    mouse(widget, QtCore.QEvent.MouseButtonRelease, point, held=QtCore.Qt.NoButton)


def card(window, number):
    return next(card for card in window.takes.cards.cards if card.take.number == number)


RED, GREEN, BLUE = (.8, .1, .1), (.1, .7, .2), (.1, .2, .9)


def shown(colour):
    return tuple(int(round(255 * value)) for value in colour)


window = Window(Preferences({'takes/settings': True, 'takes/gain': 4, 'takes/open': False}))
board = window.takes
check('open is remembered', window.preferences['takes/open'], True)
check('nothing to compare yet', [name for name, button in board.modes.items() if button.isEnabled()], ['b'])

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
check('the readings are gone', (first.frame['folder'] / 'readings.exr').exists() or 'readings' in first.frame, False)
check('still nothing to compare', board.modes['split'].isEnabled(), False)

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
      [('Render time', 0), ('Samples, average', None), ('Noise, worst spot', 1), ('Noise, average', 1)])
check('the window shows its own', (window.preview.compare.mode, near(seen(window, .5), shown(GREEN))), (None, True))

# ---- in turn, by buttons and keys
click(board.modes['a'])
window.settled()
check('A alone', near(seen(window, .5), shown(RED)), True)
click(board.modes['a'])
check('A again: B', (board.mode, near(seen(window, .5), shown(GREEN))), ('b', True))
for key, colour in ((QtCore.Qt.Key_A, RED), (QtCore.Qt.Key_B, GREEN)):
    app.sendEvent(window.preview, QtGui.QKeyEvent(QtCore.QEvent.KeyPress, key, QtCore.Qt.NoModifier))
    window.settled()
    check('key %d' % key, near(seen(window, .5), shown(colour)), True)

# ---- split, the line dragged, and flat for the clipboard
click(board.modes['split'])
window.settled()
check('split in the middle', (near(seen(window, .25), shown(RED)), near(seen(window, .75), shown(GREEN))), (True, True))
area = window.preview.image_rect()
at = QtCore.QPoint(int(window.preview.compare.line()), int(area.center().y()))
to = QtCore.QPoint(int(area.left() + .8 * area.width()), at.y())
mouse(window.preview, QtCore.QEvent.MouseButtonPress, at)
mouse(window.preview, QtCore.QEvent.MouseMove, to, QtCore.Qt.NoButton)
mouse(window.preview, QtCore.QEvent.MouseButtonRelease, to, held=QtCore.Qt.NoButton)
check('the line dragged', (near(seen(window, .7), shown(RED)), near(seen(window, .9), shown(GREEN))), (True, True))
flat = board.flat()
check('as one picture', (flat.width(), near(QtGui.QColor(flat.pixel(100, 40)).getRgb()[:3], shown(RED)), near(QtGui.QColor(flat.pixel(150, 40)).getRgb()[:3], shown(GREEN))),
      (WIDTH, True, True))
folder = ROOT / 'test-results/takes'
folder.mkdir(parents=True, exist_ok=True)
window.grab().save(str(folder / 'strip.png'))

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

# ---- a third, and the cards clicked
window.begin()
window.end('three', BLUE)
window.settled()
click(card(window, 1).picture)
window.settled()
check('the first as B, with the one after it', ([take.number for take in board.sides()], near(seen(window, .5), shown(RED))), ([2, 1], True))
click(card(window, 1).sides['a'])
window.settled()
check('the first as A changes places', [take.number for take in board.sides()], [1, 2])
click(card(window, 3).picture)
window.settled()
check('A stays as it was chosen', ([take.number for take in board.sides()], window.preview.compare.mode), ([1, 3], None))
click(card(window, 1).sides['a'])
check('chosen again, it is the one before', [take.number for take in board.sides()], [2, 3])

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
native.xpu2_rt_engine, held = (lambda: 'xpu2'), native.xpu2_rt_engine
board.differences.show_two(board.side('a'), board.pending(), board.names())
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
click(card(window, 2).sides['a'])
folders = [take.frame['folder'] for take in kept()[:3]]
for number in range(10, 15):
    window.begin()
    window.end('more%d' % number, GREEN)
    window.settled()
check('ten, the second among them', [take.number for take in kept()], [2] + list(range(6, 15)))
check('the others\' pictures are deleted', wait(lambda: [folder.exists() for folder in folders] == [False, True, False]), True)

# ---- the window made anew, as a workspace switched to makes one
root = window.renderer.buffers.root
window.close()
check('its folder is gone', wait(lambda: not root.exists()), True)
window = Window(window.preferences)
board = window.takes
window.settled()
check('the takes are there', [held.take.number for held in board.cards.cards], [2] + list(range(6, 15)))
click(card(window, 14).picture)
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

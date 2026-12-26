# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The Composite following its graph as it is edited (live_composite). The user, 2026-12-26: "we need to fix the delay in
Compositor, where a preview update takes about 1-2 seconds. Seems like it's an unnecessary scene read by Modo".

What is asked of the program kept running, and when, is checked over stand-ins for Qt and for the program; with a runtime's
image tool and a program that serves, that its pictures are to the last bit those made by files, as before."""
import array
import contextlib
import importlib
import itertools
import os
import struct
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python'
sys.path.insert(0, str(KIT))
import moonray_modo  # noqa: E402
from moonray_modo import compositor, display, entities, film_view, pfm_files, rdla  # noqa: E402

W, H = 6, 4
# The pictures in memory are named by a count (live_filters.Shared): it goes on, though the module is taken in anew.
NUMBERS = itertools.count(1)


class Signal:
    def __init__(self, *kinds):
        self.heard, self.to = [], []

    def connect(self, function):
        self.to.append(function)

    def emit(self, *said):
        self.heard.append(said[0] if len(said) == 1 else said)
        for function in list(self.to):
            function(*said)


class QObject:
    def __init__(self, parent=None):
        pass

    def deleteLater(self):
        pass


class Timer(QObject):
    def __init__(self, parent=None):
        self.timeout, self.active = Signal(), False

    def setSingleShot(self, on): pass
    def setInterval(self, ms): self.ms = ms
    def start(self): self.active = True
    def stop(self): self.active = False

    @staticmethod
    def singleShot(wait, function):
        function()


class Environment:
    def __init__(self):
        self.held = dict(os.environ)

    def insert(self, key, value):
        self.held[key] = value


class Settings:
    """Qt's settings with nothing in them: every preference as it comes."""
    def __init__(self, *names): pass
    def value(self, key, default=None, **how): return default


class Process(QObject):
    """Qt's process. The image tool is run to its end as it is started (or stood for: tool); the program kept running is
    stood for by lines the test answers itself, or is the real one, asked and waited for."""
    NotRunning, NormalExit, FailedToStart, MergedChannels, Running = range(5)
    started, tool, real = [], None, False

    def __init__(self, parent=None):
        self.readyReadStandardOutput, self.finished, self.errorOccurred = Signal(), Signal(), Signal()
        self.output, self.written, self.now, self.named, self.process = b'', '', self.NotRunning, '', None

    def setProcessChannelMode(self, mode): pass
    def setProcessEnvironment(self, environment): self.environment = environment.held
    def setProgram(self, program): self.named = program
    def program(self): return self.named
    def setArguments(self, arguments): self.arguments = arguments
    def state(self): return self.now
    def errorString(self): return ''
    def waitForFinished(self, wait): return True

    def readAllStandardOutput(self):
        data, self.output = self.output, b''
        return types.SimpleNamespace(data=lambda: data)

    def start(self):
        Process.started.append(self)
        self.now = self.Running
        if self.arguments[:1] == ['--serve']:
            if self.real:
                self.process = subprocess.Popen([self.named] + self.arguments, env=self.environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                creationflags=0x08000000)
            return
        if self.tool is not None:
            code = self.tool(self.arguments)
        else:
            done = subprocess.run([self.named] + self.arguments, env=self.environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=0x08000000)
            code, self.output = done.returncode, done.stdout
        self.now = self.NotRunning
        self.finished.emit(code, self.NormalExit)

    def write(self, data):
        self.written += data.decode('utf-8')
        if self.process is not None:
            self.process.stdin.write(data)
            self.process.stdin.flush()
            if data.startswith(b'run'):
                self.output = self.process.stdout.readline()
                self.readyReadStandardOutput.emit()

    def says(self, line):
        self.output = (line + '\n').encode('utf-8')
        self.readyReadStandardOutput.emit()

    def kill(self):
        if self.process is not None:
            self.process.kill()
            self.process.wait()
            self.process.stdin.close()
            self.process.stdout.close()
            self.process = None
        if self.now != self.NotRunning:
            self.now = self.NotRunning
            self.finished.emit(62097, 1)


@contextlib.contextmanager
def modules():
    """cached_composite and live_composite over the stand-ins for Qt, taken out again after."""
    core = types.ModuleType('PySide2.QtCore')
    core.QObject, core.QTimer, core.QProcess, core.QProcessEnvironment, core.QSettings, core.Signal, core.Slot = QObject, Timer, Process, Environment, Settings, Signal, lambda *a: (lambda f: f)
    qt = types.ModuleType('PySide2')
    qt.QtCore = core
    names = ('live_filters', 'live_composite', 'cached_composite', 'terminal')
    held = {name: getattr(moonray_modo, name) for name in names if hasattr(moonray_modo, name)}
    with mock.patch.dict(sys.modules, {'PySide2': qt, 'PySide2.QtCore': core}):
        for name in names:
            sys.modules.pop('moonray_modo.' + name, None)
        terminal = types.ModuleType('moonray_modo.terminal')
        terminal.watch = lambda *watched, **how: None
        sys.modules['moonray_modo.terminal'] = moonray_modo.terminal = terminal
        try:
            cached, live = importlib.import_module('moonray_modo.cached_composite'), importlib.import_module('moonray_modo.live_composite')
            live.Shared.numbers = NUMBERS
            yield cached, live
        finally:
            for name in names:
                sys.modules.pop('moonray_modo.' + name, None)
                if name in held:
                    setattr(moonray_modo, name, held[name])
                elif hasattr(moonray_modo, name):
                    delattr(moonray_modo, name)


def graph(exposure=0.0, buffers=('beauty',), **more):
    nodes = {'b%d' % i: ('input', {'buffer': key}, {}) for i, key in enumerate(buffers)}
    nodes['sum'] = ('sum', {}, {name: 'b%d' % i for i, name in zip(range(len(buffers)), compositor.SUM_INPUTS)})
    nodes['g'] = ('grade', {'exposure': exposure}, {'image': 'sum'})
    nodes.update(more)
    nodes['out'] = ('output', {}, {'image': 'last' if 'last' in more else 'g'})
    return {'nodes': {key: {'type': kind, 'parameters': held, 'inputs': inputs, 'position': [0, 0]} for key, (kind, held, inputs) in nodes.items()}, 'root': 'out'}


def pfm(path, value=0.5, width=W, height=H):
    pixels = array.array('f', [value * (1 + i % 7) for i in range(width * height * 3)])
    path.write_bytes(b'PF\n%d %d\n-1.0\n' % (width, height) + pixels.tobytes())
    return path


def tiff(path, width=W, height=H, value=0.25):
    """An uncompressed float TIFF of one strip, as the image tool's are read (pfm_files, composite.cpp)."""
    pixels = array.array('f', [value] * (width * height * 3)).tobytes()
    entries = [(256, 4, 1, width), (257, 4, 1, height), (258, 3, 1, 32), (259, 3, 1, 1), (277, 3, 1, 3), (278, 4, 1, height), (339, 3, 1, 3)]
    at = 8 + 2 + 12 * (len(entries) + 2) + 4
    entries += [(273, 4, 1, at), (279, 4, 1, len(pixels))]
    path.write_bytes(b'II' + struct.pack('<HI', 42, 8) + struct.pack('<H', len(entries)) + b''.join(struct.pack('<HHII', *entry) for entry in sorted(entries))
                     + struct.pack('<I', 0) + pixels)
    return path


class Head(unittest.TestCase):
    def test_a_pictures_size_is_read_from_its_head(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            self.assertEqual(pfm_files.size_of(pfm(folder / 'a.pfm', width=1077, height=606)), (1077, 606))
            self.assertEqual(pfm_files.size_of(tiff(folder / 'a.tif', width=300, height=70)), (300, 70))
            (folder / 'a.exr').write_bytes(b'v/1\x01' + bytes(100))
            with self.assertRaises(ValueError):
                pfm_files.size_of(folder / 'a.exr')


class Followed(unittest.TestCase):
    """What the program is asked, over stand-ins for Qt and for it."""

    def setUp(self):
        held = modules()
        self.cached, self.live = held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)
        self.folder = Path(tempfile.mkdtemp(prefix='live-composite-'))
        self.addCleanup(__import__('shutil').rmtree, str(self.folder), ignore_errors=True)
        Process.started, Process.real, self.tooled = [], False, []

        def tool(arguments):
            self.tooled.append(arguments)
            tiff(Path(arguments[-1]))
            return 0
        Process.tool = staticmethod(tool)
        self.addCleanup(setattr, Process, 'tool', None)
        for patch in (mock.patch.object(compositor, 'program', lambda runtime: Path('C:/kit/modo_composite.exe')), mock.patch.object(self.live, 'serves', lambda program: True),
                      mock.patch.dict(os.environ, MOONRAY_MODO_LIVE_COMPOSITE='1')):
            patch.start()
            self.addCleanup(patch.stop)
        self.shown = 0

        def request():
            self.shown += 1
        def show_ready(width, height, data):
            self.cache.ready_shown, self.made.on_screen = True, False
            self.drew.append(data[0])
        self.drew = []
        self.cache = types.SimpleNamespace(frame=self.frame('one'), closed=False, serial=0, notice=Signal(), key='composite', _request=request, _on_disk=lambda folder: folder,
                                           _display_of=lambda snapshot, key=None: display.values({'view': 'srgb'}), busy=lambda: self.converting, ready_shown=False, show_ready=show_ready)
        self.converting = False
        self.made = self.cached.CachedComposite(self.cache)
        # The display's table a value being dragged is drawn through; none unless a test has one.
        self.table = None
        self.made._table = lambda frame: self.table

    def frame(self, name, **files):
        folder = self.folder / name
        folder.mkdir()
        held = {}
        for key in ('beauty', 'emission'):
            held[key] = folder / (key + '.exr')
            held[key].write_bytes(b'the image tool reads this')
        return {'folder': folder, 'files': dict(held, **files), 'runtime': Path('C:/kit/runtime'), 'partial': False,
                'snapshot': {'camera': {'matrix': rdla.IDENTITY}, 'meshes': [], 'entities': []}}

    def program(self):
        """The programs kept running so far."""
        return [process for process in Process.started if process.arguments == ['--serve']]

    def runs(self, process=None):
        return [line for line in (process or self.program()[-1]).written.splitlines() if line.startswith(('run', 'forget'))]

    def answer(self, value=1.0):
        """The run under way done: a picture put where its steps say."""
        process = self.program()[-1]
        if '\ndraw ' in process.written.split('\nrun ')[-1]:
            self.made.live.shared.memory[:W * H * 4] = bytes([int(value)]) * (W * H * 4)
        else:
            self.made.live.shared.put(array.array('f', [value] * (W * H * 3)).tobytes())
        process.says('@@COMPOSITE DONE %s gpu 4.0' % self.runs()[-1].split()[1])

    def test_an_edit_reads_nothing_again(self):
        self.made.request(graph(0.5, ('beauty', 'emission')))
        self.assertEqual([Path(arguments[1]).name for arguments in self.tooled], ['beauty.exr', 'emission.exr'], 'each buffer read once')
        self.assertEqual(self.tooled[0][:4] + self.tooled[0][4:6], ['--no-autopremult', str(self.cache.frame['files']['beauty']), '--fixnan', 'black', '--ch', '0,1,2'])
        self.answer(2.0)
        width, height, pixels = self.cache.frame['linear']['composite']
        self.assertEqual((width, height, array.array('f', pixels)[0]), (W, H, 2.0))
        self.assertNotIn('composite', self.cache.frame['files'], 'no file is written for it')
        self.assertEqual((self.shown, self.cache.notice.heard), (1, ['Composite ready']))
        for step in range(5):
            self.made.request(graph(0.1 * step, ('beauty', 'emission')))
            self.answer(step)
        self.assertEqual((len(self.tooled), len(self.program()), len(self.runs())), (2, 1, 6), 'the graph alone is run')
        self.assertEqual((self.shown, self.cache.notice.heard), (6, ['Composite ready']), 'said once a render')
        # The same graph again, or one with a node put elsewhere: nothing.
        moved = graph(0.4, ('beauty', 'emission'))
        moved['nodes']['g']['position'] = [500, 20]
        self.made.request(moved)
        self.assertEqual(len(self.runs()), 6)

    def test_the_newest_graph_goes_next(self):
        self.made.request(graph(0.5))
        for step in range(1, 6):
            self.made.edited(graph(0.5 + step))
        self.assertEqual(len(self.runs()), 1, 'one at a time')
        self.answer()
        self.assertEqual(len(self.runs()), 2, 'the four between are passed over')
        self.assertIn('step 3 ', self.program()[0].written.split('run 2 ')[1])
        self.assertIn(repr(2.0 ** 5.5), self.program()[0].written.split('run 2 ')[1])
        self.assertEqual(self.shown, 1, 'and the first is shown meanwhile')
        self.answer()
        self.assertEqual((len(self.runs()), self.shown), (2, 2))

    def test_each_is_shown_before_the_next_is_made(self):
        """A picture come while another is made ready to show puts that one aside (buffer_cache): made as fast as they could be,
        nothing of a value dragged for three seconds was seen before it stood still."""
        self.converting = True      # from here on a picture handed over is being made ready to show
        self.made.edited(graph(0.0))
        self.assertEqual(self.program(), [], 'something else is being shown still')
        self.made.shown()
        self.converting = False
        self.made.shown()
        self.assertEqual(len(self.runs()), 1)
        self.converting = True
        self.answer()
        for step in range(1, 9):
            self.made.edited(graph(0.1 * step))
        self.assertEqual((len(self.runs()), self.shown), (1, 1), 'none is made meanwhile')
        self.converting = False
        self.made.shown()
        self.assertEqual(len(self.runs()), 2)
        self.assertIn(repr(2.0 ** 0.8), self.program()[0].written.split('run 2 ')[1], 'and then the newest')
        text = (KIT / 'moonray_modo/buffer_cache.py').read_text(encoding='utf-8')
        self.assertIn('self.compositor.shown()', text[text.index('    def _release_held(self):'):text.index('    def show_ready(')])

    def test_a_dragged_value_is_drawn_and_made_in_numbers_once_it_stands_still(self):
        self.made.request(graph(0.0))
        self.answer(1.0)
        self.table, self.converting = Path('C:/tables/a.mlt'), True     # (the last picture at rest is being made ready still)
        drawn = []
        self.made.drawers.append(lambda width, height, data: drawn.append((width, height, len(data))))
        for step in range(1, 6):
            self.made.edited(graph(0.1 * step))
            self.answer(10 * step)
        self.assertEqual((self.drew, self.shown), ([10, 20, 30, 40, 50], 1), 'each at once, none waited for')
        self.assertEqual(drawn, [(W, H, W * H * 4)] * 5, "the editor's own viewer has them as well")
        said = self.program()[0].written.split('\nrun ')[-1]
        self.assertIn('\ntable C:\\tables\\a.mlt\ndraw ' if os.sep == '\\' else '\ntable C:/tables/a.mlt\ndraw ', said)
        self.assertNotIn('\nsave ', said)
        self.assertEqual(array.array('f', self.made.picture()[2])[0], 1.0, 'the picture held is the last one there is in numbers')
        self.assertTrue(self.cache.ready_shown)
        self.converting = False
        self.made.written()
        self.made.stored(graph(0.5))
        self.assertEqual(len(self.runs()), 7)
        self.assertIn('\nsave ', self.program()[0].written.split('\nrun ')[-1])
        self.answer(6.0)
        self.assertEqual((array.array('f', self.made.picture()[2])[0], self.shown, self.cache.ready_shown, self.made.drawn), (6.0, 2, False, False))
        self.assertEqual(self.cache.notice.heard, ['Composite ready'])

    def test_a_value_put_back_or_another_buffer_chosen_shows_what_is_held(self):
        self.made.request(graph(0.5))
        self.answer(1.0)
        self.table, told = Path('C:/tables/a.mlt'), []
        self.made.followers.append(lambda: told.append(1))
        self.made.edited(graph(0.7))
        self.answer(9)
        self.made.edited(graph(0.5))
        self.assertEqual((self.drew, self.shown, self.cache.ready_shown, told), ([9], 2, False, [1]), 'the picture there is of it is shown again')
        self.made.edited(graph(0.8))
        self.answer(8)
        self.made.off_screen()          # another buffer chosen, or another view (buffer_cache.select)
        self.assertFalse(self.cache.ready_shown)
        self.made.edited(compositor.new())
        self.assertEqual((self.made.picture(), self.made.drawn), (None, False))
        # What is up of a realtime session's own (show_ready) is not the compositor's to put away.
        self.made.edited(graph(0.9))
        self.answer(7)
        self.cache.show_ready(W, H, b'\x05')
        self.made.off_screen()
        self.assertTrue(self.cache.ready_shown)
        text = (KIT / 'moonray_modo/buffer_cache.py').read_text(encoding='utf-8')
        choosing = text[text.index('    def select(self'):text.index('    def forget(self):')]
        self.assertLess(choosing.index('self.compositor.off_screen()'), choosing.index('self._request()'))
        self.assertIn('self.compositor.on_screen=False', text[text.index('    def show_ready('):text.index('    def publish_memory(')])

    def test_a_viewer_of_its_own_is_drawn_for_while_the_window_shows_another_buffer(self):
        self.cache.key, self.table, drawn = 'beauty', Path('C:/tables/a.mlt'), []
        self.made.viewers.append(lambda: False)
        self.made.drawers.append(lambda width, height, data: drawn.append(data[0]))
        self.made.edited(graph(0.7))
        self.answer(9)
        self.assertEqual((drawn, self.drew, self.cache.ready_shown), ([9], [], False))

    def test_the_table_is_made_once_beside_modo(self):
        """By a display processor of its own: until it is there the pictures are made ready as at rest."""
        asked, stopped = [], []

        class Stream:
            def __init__(self, parent): pass
            def convert(self, pixels, width, height, kind, shown, runtime, done): asked.append((width, height, kind, shown['view'], done))
            def stop(self): stopped.append(1)
        streams, stream = types.ModuleType('moonray_modo.display_async'), types.ModuleType('moonray_modo.display_stream')
        streams.Stream, stream.available = Stream, lambda runtime: True
        from moonray_modo import display_table
        target, look = self.folder / 'tables/a.mlt', self.cached.CachedComposite._table
        with mock.patch.dict(sys.modules, {'moonray_modo.display_async': streams, 'moonray_modo.display_stream': stream}), \
                mock.patch.object(moonray_modo, 'display_async', streams, create=True), mock.patch.object(moonray_modo, 'display_stream', stream, create=True), \
                mock.patch.object(display_table, 'path_for', lambda shown, runtime, folder: target):
            frame = self.cache.frame
            self.assertIsNone(look(self.made, frame))
            self.assertIsNone(look(self.made, frame))
            self.made.written()
            self.assertIsNone(look(self.made, frame), 'one is being made')
            n = display_table.SIZE
            self.assertEqual([entry[:4] for entry in asked], [(n * n, n, 'beauty', 'srgb')])
            asked[0][4](types.SimpleNamespace(outcome=(bytes(range(256)) * (n ** 3 // 64) + bytes(n ** 3 % 64 * 4), n * n, n, '')))
            self.assertEqual((look(self.made, frame), stopped, display_table.there(target)), (target, [1], True))
            self.made.written()
            self.assertEqual((look(self.made, frame), len(asked)), (target, 1), 'and is found by the next edit')

    def test_an_edit_nobody_looks_at_waits_for_the_scene(self):
        self.cache.key = 'beauty'
        for step in range(5):
            self.made.edited(graph(0.1 * step))
        self.assertEqual(self.program(), [])
        self.made.written()
        self.made.stored(graph(0.4))
        self.assertEqual(len(self.runs()), 1)
        self.answer()
        self.made.viewers.append(lambda: False)     # the editor's own viewer opened
        self.made.edited(graph(0.6))
        self.assertEqual(len(self.runs()), 2)

    def test_the_editors_graph_goes_before_the_scenes_until_it_is_written(self):
        self.made.stored(graph(0.0))
        self.answer()
        self.made.edited(graph(1.0))
        self.answer()
        self.made.stored(graph(0.0))        # the window's look, twice a second, at a scene that has the old one still
        self.assertEqual(len(self.runs()), 2)
        self.made.written()
        self.made.stored(graph(1.0))
        self.assertEqual(len(self.runs()), 2, 'that very one is there')
        self.made.stored(graph(0.0))        # Modo's undo
        self.assertEqual(len(self.runs()), 3)

    def test_another_render_is_read_anew_and_the_last_forgotten(self):
        self.made.request(graph(0.5))
        self.answer()
        last, self.cache.frame = self.cache.frame, self.frame('two')
        self.made.again()
        self.assertEqual([line.split()[0] for line in self.runs()], ['run', 'forget', 'run'])
        self.assertEqual(len(self.tooled), 2)
        self.answer(3.0)
        self.assertEqual(array.array('f', self.cache.frame['linear']['composite'][2])[0], 3.0)
        self.assertEqual(array.array('f', last['linear']['composite'][2])[0], 1.0)

    def test_an_emptied_graph_leaves_none_not_even_one_under_way(self):
        self.made.request(graph(0.5))
        self.answer()
        self.made.edited(graph(0.7))
        self.made.edited(compositor.new())
        self.assertIsNone(self.made.picture())
        self.answer()
        self.assertIsNone(self.made.picture())
        self.assertNotIn('composite_signature', self.cache.frame)

    def test_one_gone_back_to_is_not_put_aside_for_one_asked_for_before(self):
        self.made.request(graph(0.5))
        self.answer(1.0)
        self.made.edited(graph(0.9))
        self.assertTrue(self.made.coming())
        self.made.edited(graph(0.5))        # an undo, before the edit's picture is there
        self.assertFalse(self.made.coming())
        self.answer(2.0)
        self.assertEqual((array.array('f', self.made.picture()[2])[0], self.shown), (1.0, 1))

    def test_what_cannot_be_made_is_said_and_the_next_edit_is(self):
        self.made.request(graph(0.4))
        self.answer()
        self.made.request(graph(0.5))
        self.program()[0].says('@@COMPOSITE FAILED 2 Cannot read a.tif')
        self.assertIn('Cannot read a.tif', self.cache.notice.heard[-1])
        self.made.request(graph(0.6))
        self.answer()
        self.assertEqual((self.shown, self.cache.notice.heard[-1]), (2, 'Composite ready'), 'the words do not stay')
        self.made.request(graph(0.6, ('beauty', 'albedo')))
        self.assertIn('The render has no albedo buffer', self.cache.notice.heard[-1])

    def test_a_program_that_ends_is_begun_again_and_then_left(self):
        self.made.request(graph(0.5))
        for time in range(2):
            self.program()[-1].kill()
            self.assertEqual(len(self.program()), time + 2)
        with mock.patch.object(compositor, 'jobs', side_effect=ValueError('by files')) as files:
            self.program()[-1].kill()
        self.assertEqual((len(self.program()), files.call_count), (3, 1), 'by files, as before it could be kept running')

    def test_it_ends_with_the_scene_and_begins_again(self):
        self.made.request(graph(0.5))
        self.answer()
        self.made.end()
        self.assertEqual(self.program()[0].state(), Process.NotRunning)
        self.made.request(graph(0.7))
        self.assertEqual((len(self.program()), len(self.tooled)), (2, 1), 'what the image tool made is there still')
        self.made.close()

    def test_a_render_begun_afresh_has_the_card_to_itself(self):
        text = (KIT / 'moonray_modo/buffer_cache.py').read_text(encoding='utf-8')
        self.assertIn('self.compositor.end()', text[text.index('    def forget(self):'):text.index('    def _on_disk(self')])
        self.assertIn("key=='composite' and self.compositor.coming()", text, 'nothing is said while it is made')

    def test_a_file_is_written_when_one_is_asked_for(self):
        self.made.on_disk()
        self.assertNotIn('composite', self.cache.frame['files'])
        self.made.request(graph(0.5))
        self.answer(0.75)
        self.made.on_disk()
        path = self.cache.frame['files']['composite']
        self.assertEqual((pfm_files.size_of(path), path.read_bytes()[-4:]), ((W, H), struct.pack('<f', 0.75)))
        self.made.request(graph(0.9))
        self.answer(0.5)
        self.assertFalse(path.exists(), 'the last one is not the composite any more')
        self.assertNotIn('composite', self.cache.frame['files'])

    def test_it_is_shown_only_where_it_is_looked_at(self):
        self.cache.key, told = 'beauty', []
        self.made.followers.append(lambda: told.append(self.made.picture()[:2]))
        self.made.request(graph(0.5))
        self.answer()
        self.assertEqual((self.shown, self.cache.serial, told), (0, 0, [(W, H)]), "the editor's own viewer is told")

    def test_an_older_program_goes_by_files(self):
        with mock.patch.object(self.live, 'serves', lambda program: False), mock.patch.object(compositor, 'jobs', side_effect=ValueError('by files')) as files:
            self.made.request(graph(0.5))
        self.assertEqual((files.call_count, self.program()), (1, []))


class Serves(unittest.TestCase):
    def test_a_program_says_so_in_its_own_bytes(self):
        with modules() as (_, live), tempfile.TemporaryDirectory() as folder:
            for name, data, does in (('new.exe', b'MZ..@@COMPOSITE DONE ..', True), ('old.exe', b'MZ..@@COMPOSITE ..', False)):
                (Path(folder) / name).write_bytes(data)
                self.assertEqual(live.serves(Path(folder) / name), does)
            self.assertFalse(live.serves(Path(folder) / 'none.exe'))
            self.assertFalse(live.serves(None))
        source = (ROOT / 'moonlightipr/composite/composite.cpp').read_text(encoding='utf-8')
        self.assertIn('"@@COMPOSITE DONE "', source)


def real():
    """(a runtime with the image tool, a compositor program that serves), or None."""
    for folder in (os.environ.get('MOONRAY_TEST_COMPOSITE'), ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime/moonlightipr'):
        for runtime in (os.environ.get('MOONRAY_TEST_RUNTIME'), ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime'):
            if folder and runtime and (Path(runtime) / 'oiiotool.exe').is_file():
                program = Path(folder) / 'modo_composite.exe'
                if program.is_file() and b'@@COMPOSITE DONE ' in program.read_bytes():
                    return Path(runtime), program
    return None


@unittest.skipUnless(real(), 'needs a runtime with a compositor program that can be kept running')
class Pictures(unittest.TestCase):
    """The program kept running makes the pictures it makes by files, to the last bit."""
    FILM = {'identity': 'film1', 'name': 'Film', 'class': 'VintageFilter', 'parameters': {'input': 'Beauty', 'stock': 3}}

    def setUp(self):
        self.runtime, self.exe = real()
        self.folder = Path(tempfile.mkdtemp(prefix='live-composite-'))
        self.addCleanup(__import__('shutil').rmtree, str(self.folder), ignore_errors=True)
        Process.started, Process.real, Process.tool = [], True, None
        self.addCleanup(setattr, Process, 'real', False)
        patch = mock.patch.object(compositor, 'program', lambda runtime: self.exe)
        patch.start()
        self.addCleanup(patch.stop)

    def exr(self, name, value, *more):
        from moonray_modo import native
        source, target = pfm(self.folder / (name + '.pfm'), value, 64, 40), self.folder / (name + '.exr')
        subprocess.run([str(self.runtime / 'oiiotool.exe'), str(source)] + list(more) + ['-d', 'half', '-o', str(target)], env=native.environment(self.runtime), check=True,
                       stdout=subprocess.DEVNULL, creationflags=0x08000000)
        return target

    def test_one_is_drawn_as_the_display_shows_it(self):
        """draw: the picture through the display's table (display_table), rows from the top, on the card and on the processor."""
        from moonray_modo import display_table
        width, height = 128, 72
        pixels = array.array('f', [0.0]) * (width * height * 3)
        for y in range(height):
            for x in range(width):
                for c in range(3):
                    pixels[(y * width + x) * 3 + c] = 2.0 ** (x / 12.0 - 7.0) * (1.0 + 0.5 * c * y / height)
        pixels[0], pixels[1], pixels[2] = float('nan'), -1.0, 0.0     # black
        source = self.folder / 'colours.pfm'
        source.write_bytes(b'PF\n%d %d\n-1.0\n' % (width, height) + pixels.tobytes())
        from moonray_modo import display_stream
        for view in ('aces', 'srgb'):
            shown = display.values({'view': view})
            table = display_table.table(shown, self.runtime, self.folder / 'accentué')
            exact, _, _ = display_stream.convert(pixels.tobytes(), width, height, 'beauty', shown, self.runtime)
            for way in ([], ['--cpu']):
                shared = importlib.import_module('mmap').mmap(-1, width * height * 4, tagname='live-composite-drawn')
                steps = 'size 0 0\nload 0 %s\nstep 0 0 0 -1 1 0 0 0 0 0 0 0 0\ntable %s\ndraw 1 memory:live-composite-drawn\n' % (source, table)
                program = subprocess.Popen([str(self.exe), '--serve'] + way, stdin=subprocess.PIPE, stdout=subprocess.PIPE, creationflags=0x08000000)
                said, _ = program.communicate(('run 1 %d\n%s' % (steps.count('\n'), steps)).encode('utf-8'), timeout=60)
                self.assertIn(b'@@COMPOSITE DONE 1 ', said)
                drawn = shared[:]
                shared.close()
                apart = [abs(a - b) for a, b in zip(exact, drawn)]
                self.assertLessEqual(max(apart), 8, (view, way))
                self.assertLess(sum(apart) / len(apart), 0.5, (view, way))
                self.assertEqual(set(drawn[3::4]), {255})
        display_stream.close()

    def test_they_are_the_same(self):
        film = entities.filter_key(self.FILM)
        files = {'beauty': self.exr('beauty', 0.3), 'emission': self.exr('emission', 0.05), 'depth': self.exr('depth', 0.4, '--ch', 'R'), film: self.exr('film', 0.12),
                 'keep': pfm(self.folder / 'keep.pfm', 0.2, 64, 40)}
        graphs = {
            'graded': graph(0.7, ('beauty', 'emission')),
            'glow': graph(0.2, last=('glow', {'threshold': 0.4, 'radius': 5.0, 'strength': 0.6}, {'image': 'g'})),
            'depth as a mask': graph(0.0, ('beauty', 'depth'), last=('merge', {'mode': 'screen', 'mix': 0.6}, {'a': 'b0', 'b': 'g', 'mask': 'b1'})),
            'the film': graph(0.3, (film, 'beauty')),
            'one read as it is': graph(0.3, ('keep',)),
            'made pictures alone': graph(0.0, ('beauty',), last=('ramp', {}, {}))}
        chosen = display.values({'view': 'aces'})
        made = {}
        for way in ('0', '1'):
            with modules() as (cached, _), mock.patch.dict(os.environ, MOONRAY_MODO_LIVE_COMPOSITE=way):
                folder = self.folder / ('frame' + way)
                folder.mkdir()
                frame = {'folder': folder, 'files': dict(files), 'runtime': self.runtime, 'partial': False, 'snapshot': {'camera': {'matrix': rdla.IDENTITY}, 'meshes': [], 'entities': [self.FILM]}}
                cache = types.SimpleNamespace(frame=frame, closed=False, serial=0, notice=Signal(), key='composite', _request=lambda: None, _on_disk=lambda at: at,
                                              _display_of=lambda snapshot, key=None: chosen, busy=lambda: False, ready_shown=False)
                composite = cached.CachedComposite(cache)
                try:
                    for name, built in graphs.items():
                        composite.request(built)
                        self.assertEqual([words for words in cache.notice.heard if words != 'Composite ready'], [], name)
                        if way == '1':
                            self.assertNotIn('composite', frame['files'], name)
                            made[name, way] = frame['linear']['composite'][2]
                        else:
                            target = self.folder / 'read.pfm'
                            from moonray_modo import native
                            pfm_files.through_tiff(lambda to: subprocess.run([str(self.runtime / 'oiiotool.exe'), str(frame['files']['composite']), '-d', 'float', '--compression', 'none',
                                                                              '-o', str(to)], env=native.environment(self.runtime), check=True, stdout=subprocess.DEVNULL, creationflags=0x08000000), target)
                            made[name, way] = target.read_bytes()[-64 * 40 * 12:]
                finally:
                    composite.close()
        self.assertEqual(len([process for process in Process.started if process.arguments == ['--serve']]), 1)
        self.assertNotEqual(film_view.undone(chosen), [])
        for name in graphs:
            self.assertEqual(made[name, '0'], made[name, '1'], name)
        self.assertEqual(len({made[name, '1'] for name in graphs}), len(graphs))


class Wired(unittest.TestCase):
    """The window's side, by its text: Qt is not here to run it."""

    def read(self, name):
        return (KIT / 'moonray_modo' / name).read_text(encoding='utf-8')

    def test_an_edit_of_the_graph_has_nothing_read_or_rendered_again(self):
        self.assertIn("nothing_to_render() if set(changes) <= {'display', 'compositor'}", self.read('panel_tools.py'))
        panel = self.read('panel.py')
        self.assertIn("self.renderer.buffers.compositor.stored(values['compositor'])", panel)
        self.assertIn("compositor=values['compositor'])", panel, 'each render takes the graph as it now is')
        self.assertIn("key=='composite' and self._composite_has(stored.get('compositor'))", panel)
        editor = self.read('compositor_editor.py')
        self.assertIn('compositor.edited(compositor.validate(self.graph))', editor)
        self.assertIn('compositor.written()', editor)

    def test_export_has_its_file_and_a_scene_closed_ends_the_program(self):
        self.assertLess(self.read('panel_tools.py').index('compositor.on_disk()'), self.read('panel_tools.py').index('self._export_buffers(frame, self.buffer_names(frame))'))
        self.assertIn('self.live_filters.end();self.buffers.compositor.end()', self.read('render.py'))


if __name__ == '__main__':
    unittest.main()

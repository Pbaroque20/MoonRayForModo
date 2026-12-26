# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A followed drag's pictures reach the screen without waiting on Python's lock, on repeated conversions or on the
pipes (the user's drags of 2026-12-16: a picture took 150 to 185 ms from its arrival to ready to draw, of which the
conversion itself was 21 to 34 ms).

- A render with the same buffer shown the same way chooses nothing: choosing dropped the conversion under way and
  converted the picture already up again (render.py; it was done for drafts alone).
- Pictures in memory are converted through Qt's process pipes on Modo's own thread (display_async), not a thread that
  first waits for Python's lock.
- Where the runtime's display processor takes it, the picture goes in and comes out through shared memory, and the pipes
  carry a few bytes (native-port/modo_display_stream.cpp, the request tagged modo-display-shared-v1)."""
import struct
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python/moonray_modo'


def read(path):
    return path.read_text(encoding='utf-8')


class DisplayAsync(unittest.TestCase):
    def test_the_same_buffer_is_not_chosen_again(self):
        render = read(KIT / 'render.py')
        self.assertIn("if not (chosen==self.buffers.key and dict(shown)==self.buffers.display):", render)
        self.assertIn("else:self._select_view(chosen)", render)
        self.assertNotIn("if not (snapshot.get('_draft') and chosen==self.buffers.key", render)

    def test_pictures_in_memory_go_through_the_stream(self):
        cache = read(KIT / 'buffer_cache.py')
        self.assertIn("self.worker=self.stream.convert(pixels,width,height,kind,display,frame['runtime'],self._converted);return", cache)
        self.assertIn("if self.stream is not None:self.stream.stop()", cache)
        stream = read(KIT / 'display_async.py')
        self.assertNotIn('QThread', stream)
        self.assertIn('display_stream.command(kind, settings, runtime)', stream)
        # Both paths start the processor the same way.
        self.assertIn('args,signature=command(kind,settings,runtime)', read(KIT / 'display_stream.py'))

    def test_shared_memory_request(self):
        stream = read(KIT / 'display_async.py')
        self.assertIn("SHARED = b'modo-display-shared-v1'", stream)
        self.assertIn('if shares(runtime):', stream)
        self.assertIn("if status == 2 and self.shared is not None", stream)
        processor = read(ROOT / 'native-port/modo_display_stream.cpp')
        self.assertIn('static const char sharedRequest[]="modo-display-shared-v1";', processor)
        self.assertIn('uint32_t response[]={2,w,h};', processor)
        # A file's path is still a file request: the text is read once, then told apart by its tag.
        self.assertIn('if(request.compare(0,sizeof(sharedRequest)-1,sharedRequest)==0){', processor)
        self.assertIn('const std::string& path=request;', processor)

    def test_started_as_the_render_begins(self):
        render = read(KIT / 'render.py')
        submit = render[render.index('    def submit(self'):render.index('    def resume_denoise(self')]
        self.assertIn('self.buffers.expect(runtime,snapshot)', submit)

    def test_the_wait_is_said_part_by_part(self):
        timing = read(KIT / 'drag_timing.py')
        for part in ("('queued',", "('convert',", "('handover',", "('to_start',", "('in_start',"):
            self.assertIn(part, timing)


class Signal:
    def connect(self, slot):
        pass

    disconnect = connect


class Process:
    """QProcess, as far as the stream asks it anything: what was written kept, its answers given by the test."""
    NotRunning, Running = 0, 2
    made = []

    def __init__(self, parent=None):
        self.readyReadStandardOutput, self.finished, self.errorOccurred = Signal(), Signal(), Signal()
        self.written, self.answers, self.on = b'', b'', self.NotRunning
        Process.made.append(self)

    def setProcessEnvironment(self, environment): pass
    def setStandardErrorFile(self, name): pass
    def setProgram(self, name): pass
    def setArguments(self, names): pass
    def deleteLater(self): pass
    def waitForFinished(self, most): pass
    def start(self): self.on = self.Running
    def kill(self): self.on = self.NotRunning
    def state(self): return self.on

    @staticmethod
    def nullDevice(): return 'NUL'

    def write(self, data): self.written += bytes(data)

    def readAllStandardOutput(self):
        answers, self.answers = self.answers, b''
        return types.SimpleNamespace(data=lambda: answers)


class Object:
    def __init__(self, parent=None):
        pass


class ExpectsThePicture(unittest.TestCase):
    """The converter started as a render begins, a small picture sent through it (Stream.expect): its answer is nobody's."""

    def setUp(self):
        Process.made.clear()
        core = types.ModuleType('PySide2.QtCore')
        core.QObject, core.QProcess, core.Slot = Object, Process, lambda *kinds: (lambda function: function)
        core.QProcessEnvironment = lambda: types.SimpleNamespace(insert=lambda key, value: None)
        qt = types.ModuleType('PySide2')
        qt.QtCore = core
        display_stream = types.SimpleNamespace(command=lambda kind, settings, runtime: (['program', kind], (kind, str(settings))))
        with patch.dict(sys.modules, {'PySide2': qt, 'PySide2.QtCore': core}):
            source = read(KIT / 'display_async.py').replace('from . import disk_work, display_stream, native\n', '')
            space = {'__name__': 'stream', 'disk_work': None, 'display_stream': display_stream, 'native': types.SimpleNamespace(environment=lambda runtime: {})}
            exec(compile(source, 'display_async.py', 'exec'), space)
        space['shares'] = lambda runtime: False
        self.stream, self.shown = space['Stream'](), []

    def convert(self, settings='sRGB'):
        return self.stream.convert(bytes(2 * 1 * 12), 2, 1, 'beauty', settings, 'runtime', lambda job: self.shown.append(job.outcome))

    def answer(self, *pieces):
        for piece in pieces:
            self.stream.process.answers = piece
            self.stream._read()

    def test_the_first_picture_gets_its_own(self):
        self.stream.expect('beauty', 'sRGB', 'runtime')
        self.assertEqual(self.stream.process.written, struct.pack('<III', 16, 16, 0) + bytes(16 * 16 * 12))
        small = struct.pack('<III', 1, 16, 16) + b'\x07' * (16 * 16 * 4)
        own = struct.pack('<III', 1, 2, 1) + b'picture!'
        for pieces in ((small, own), (small + own,), (small[:5], small[5:700], small[700:] + own[:14], own[14:])):
            self.shown.clear()
            self.stream.stop()
            self.stream.expect('beauty', 'sRGB', 'runtime')
            self.convert()
            self.answer(*pieces)
            self.assertEqual(self.shown, [(b'picture!', 2, 1, '')])
            self.assertEqual(self.stream.unasked, 0)

    def test_answered_before_the_picture_comes(self):
        self.stream.expect('beauty', 'sRGB', 'runtime')
        self.answer(struct.pack('<III', 1, 16, 16) + bytes(16 * 16 * 4))
        self.assertEqual((self.stream.unasked, bytes(self.stream.received), self.shown), (0, b'', []))
        self.convert()
        self.assertEqual(len(Process.made), 1, 'the same process')
        self.answer(struct.pack('<III', 1, 2, 1) + b'picture!')
        self.assertEqual(self.shown, [(b'picture!', 2, 1, '')])

    def test_its_error_is_passed_over_too(self):
        self.stream.expect('beauty', 'sRGB', 'runtime')
        self.convert()
        self.answer(struct.pack('<III', 0, 9, 0) + b'no colour' + struct.pack('<III', 0, 8, 0) + b'not this')
        self.assertEqual(self.shown, [(None, 0, 0, 'not this')])

    def test_once_and_for_the_display_chosen(self):
        self.stream.expect('beauty', 'sRGB', 'runtime')
        self.stream.expect('beauty', 'sRGB', 'runtime')
        self.assertEqual(len(Process.made), 1)
        self.convert('another display')
        self.assertEqual((len(Process.made), self.stream.unasked), (2, 0), 'started again, with nothing asked of it')
        self.answer(struct.pack('<III', 1, 2, 1) + b'picture!')
        self.assertEqual(self.shown, [(b'picture!', 2, 1, '')])


if __name__ == '__main__':
    unittest.main()

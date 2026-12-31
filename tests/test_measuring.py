# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The small renders behind Measure Light (persistent.Session.measure): made of the scene the renderer has loaded, by the process that has it
loaded, so that no second one is on the graphics card beside it (the user, 2026-12-22: "make sessions not overlap") and nothing is loaded
again for it. What is asked for meanwhile goes first, and the scene is put back by the next change that goes to it.

The session is a Qt object, and Qt comes with Modo: its methods are run here on a stand-in for its process."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tests'))
from test_bucket_settings import persistent_session  # noqa: E402

CHANGE, UNDO = 'SceneVariables {\n  ["max_depth"] = 8,\n}\n', 'SceneVariables {\n  ["max_depth"] = 4,\n}\n'
EDIT = 'SphereLight("/modo/light/a") {\n  ["intensity"] = 2,\n}\n'


class Process:
    """What the session asks of the QProcess that runs the renderer."""
    def __init__(self):
        self.on, self.said, self.killed = True, [], 0

    def state(self):
        return 2 if self.on else 0

    def processId(self):
        return os.getpid()

    def program(self):
        return 'moonray_xpu2.exe'

    def readAllStandardOutput(self):
        said, self.said = ''.join(line + '\n' for line in self.said), []
        return SimpleNamespace(data=said.encode)

    def kill(self):
        self.killed += 1


class Measuring(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        Session = persistent_session()
        space = Session.measure.__globals__
        self.timers = []
        core = SimpleNamespace(QTimer=SimpleNamespace(singleShot=lambda wait, what: self.timers.append((wait, what))), QProcess=SimpleNamespace(NotRunning=0, FailedToStart=0))
        # (Only what decides is looked at: nothing here is compared on a thread, cleared from a disk or read from the registry.)
        native = Mock(wraps=space['native'], source_switches=lambda: (), cpu_instruction_set=lambda: 'avx', gpu_program_failed=lambda reason: 'error 719' in reason)
        held = patch.dict(space, QtCore=core, native=native, xpu2_chosen=lambda session: True, vintage_optics=lambda text: False, takes_lists=lambda session: False)
        held.start()
        self.addCleanup(held.stop)
        from moonray_modo import disk_work
        later = patch.object(disk_work, 'later', lambda *work: None)
        later.start()
        self.addCleanup(later.stop)

        self.session = one = Session.__new__(Session)
        one.process, one.root, one.idle = Process(), Path(folder.name), Mock(since=None)
        for signal in ('output', 'status', 'notice', 'failed', 'ready', 'acknowledged', 'fallback', 'image', 'memory_image'):
            setattr(one, signal, Mock())
        one.latest = one.sent = one.applied = one.measuring = one.finished = None
        one.undo = one.counted = one.partial = ''
        one.scene_memory, one.mappings, one.command_channel, one.xpu2_active, one.xpu2_isa = False, {}, None, True, 'avx'
        one.stopping = one.closed = False
        one._launch = Mock()
        one.signature = ('r', 4, 'xpu', 0, None) + (True,)
        one.heard = []
        # The scene of picture 7 loaded, and its picture finished.
        one.latest = one.sent = self.request(7, 'the scene')
        self.says('@@MODO_SESSION APPLIED 7', '@@MODO_XPU2 GEOMETRY 12 12 0 0 0 1 0 | 12 12 /modo/mesh/0', '@@MODO_SESSION DONE 7')

    def request(self, number, text, **more):
        return dict(dict(id=number, text=text, runtime=Path('r'), mode='xpu', threads=4, bucket_size=0, prepared=None, again=None, drag=False), **more)

    def says(self, *lines):
        self.session.process.said += lines
        self.session._read()

    def measure(self, delta=CHANGE, first=True):
        return self.session.measure(delta, UNDO, self.session.heard.append, first)

    def edit(self, number, **more):
        """A change of the scene asked for, as the preview asks for it."""
        self.session.submit('the scene, changed', 'r', 4, 'xpu', number, prepared=dict(dict(base=self.session.applied, delta=EDIT, full_bytes=None), **more))

    def sent(self):
        """The command that lies there for the renderer: (its number, what it is, the text it hands over)."""
        lines = (self.session.root / 'command.txt').read_text(encoding='utf-8').split('\n')
        return int(lines[0]), lines[1], Path(lines[2]).read_text(encoding='utf-8')

    def test_only_a_finished_picture_of_the_loaded_scene_is_measured(self):
        one = self.session
        self.assertTrue(one.measurable(7))
        self.assertFalse(one.measurable(6))
        for name, value in (('finished', 6), ('stopping', True), ('closed', True), ('sent', {'id': 8}), ('latest', {'id': 8}), ('applied', None), ('measuring', {'id': -1})):
            with self.subTest(name), patch.object(one, name, value):
                self.assertFalse(one.measurable(7))
        one.process.on = False
        self.assertFalse(one.measurable(7))
        self.assertFalse(self.measure())
        self.assertFalse((one.root / 'command.txt').exists())

    def test_it_goes_as_a_change_under_a_number_no_picture_has(self):
        self.assertTrue(self.measure())
        self.assertEqual(self.sent(), (-1, 'delta', CHANGE))
        self.assertFalse(self.measure())                      # (one at a time)
        self.says('@@MODO_SESSION APPLIED -1', '@@MODO_SESSION DONE -1')
        self.assertEqual(self.session.heard, [True])
        # The scene loaded is still the picture's, for all that is asked of it next.
        self.assertEqual((self.session.applied['id'], self.session.latest['id'], self.session.finished), (7, 7, 7))
        self.session.acknowledged.emit.assert_called_once_with(7)
        self.session.ready.emit.assert_called_once_with(7)

    def test_the_next_change_puts_the_scene_back_once(self):
        # Two small renders one after another: what the first left is the second's to change on.
        self.measure()
        self.says('@@MODO_SESSION APPLIED -1', '@@MODO_SESSION DONE -1')
        self.assertTrue(self.measure('second', first=False))
        self.assertEqual(self.sent(), (-2, 'delta', 'second'))
        self.says('@@MODO_SESSION APPLIED -2', '@@MODO_SESSION DONE -2')
        self.edit(8)
        self.assertEqual(self.sent(), (8, 'delta', UNDO + EDIT))
        self.says('@@MODO_SESSION APPLIED 8', '@@MODO_SESSION DONE 8')
        self.edit(9)
        self.assertEqual(self.sent(), (9, 'delta', EDIT))
        self.assertEqual(self.session.heard, [True, True])

    def test_measured_again_it_goes_from_the_scene_as_it_is(self):
        # What the first one left there would be written once more, in a folder that is gone by then: the renderer gave the scene up.
        self.measure()
        self.says('@@MODO_SESSION APPLIED -1', '@@MODO_SESSION DONE -1')
        self.assertEqual(self.session.undo, UNDO)
        # The next of the same measurement goes on from the one before it.
        self.assertTrue(self.measure(first=False))
        self.assertEqual(self.sent(), (-2, 'delta', CHANGE))
        self.says('@@MODO_SESSION APPLIED -2', '@@MODO_SESSION DONE -2')
        self.assertTrue(self.measure())
        self.assertEqual(self.sent(), (-3, 'delta', UNDO + CHANGE))
        self.says('@@MODO_SESSION APPLIED -3', '@@MODO_SESSION DONE -3')
        self.edit(8)
        self.assertEqual(self.sent(), (8, 'delta', UNDO + EDIT))
        self.assertEqual(self.session.heard, [True, True, True])

    def test_a_whole_scene_needs_no_putting_back(self):
        self.measure()
        self.says('@@MODO_SESSION APPLIED -1', '@@MODO_SESSION DONE -1')
        with patch.dict(type(self.session)._dispatch.__globals__, _change=lambda *a, **k: (None, None), _Rediff=Mock()):
            self.edit(8, base={'id': 1}, delta=None)
        self.assertEqual(self.sent(), (8, 'full', 'the scene, changed'))

    def test_what_is_asked_for_meanwhile_goes_first(self):
        self.measure()
        self.edit(8)
        # Given up at once; what was asked for goes as soon as the renderer has taken the change before it.
        self.assertEqual((self.session.heard, self.sent()[0]), ([False], -1))
        self.says('@@MODO_SESSION APPLIED -1')
        self.assertEqual(self.sent(), (8, 'delta', UNDO + EDIT))
        self.says('@@MODO_SESSION CANCELED -1', '@@MODO_SESSION APPLIED 8', '@@MODO_SESSION DONE 8')
        self.assertEqual((self.session.heard, self.session.undo, self.session.finished), ([False], '', 8))
        self.assertTrue(self.session.measurable(8))

    def test_one_that_did_not_get_away_is_put_back_all_the_same(self):
        # In the middle of its small render: the renderer goes over to the new one, and says so of the old one after it.
        self.measure()
        self.says('@@MODO_SESSION APPLIED -1')
        self.edit(8)
        self.assertEqual(self.sent(), (8, 'delta', UNDO + EDIT))
        self.assertEqual(self.session.heard, [False])

    def test_a_drags_step_puts_the_scene_back_too(self):
        # A drag's step holds the camera's place and nothing else. The one after it goes in its place where it is not taken yet.
        one = self.session
        self.measure()
        self.says('@@MODO_SESSION APPLIED -1', '@@MODO_SESSION DONE -1')
        one.scene_memory, one.command_channel, handed = True, Mock(replace=Mock(return_value=True)), []
        with patch.object(one, '_write_scene', lambda request, suffix, text, payload=None: handed.append(text) or 'there'):
            self.edit(8, delta='first', absolute=True, again=(), written=())
            self.assertEqual(one.command_channel.send.call_args[0][0].split('\n')[:2], ['8', 'delta'])
            one.latest['drag'] = True
            self.assertTrue(one.step(9, dict(delta='second', absolute=True, again=(), written=())))
            self.assertEqual(one.command_channel.replace.call_args[0][0], '9\ndelta\nthere\nnone\ndrag\n')
            self.says('@@MODO_SESSION APPLIED 9')
            self.assertTrue(one.step(10, dict(delta='third', absolute=True, again=(), written=())))
        self.assertEqual(handed, [UNDO + 'first', UNDO + 'second', 'third'])
        self.assertEqual(one.undo, '')

    def test_its_pictures_and_notices_are_nobodys(self):
        from moonray_modo import shared_image
        self.measure()
        self.says('@@MODO_SESSION APPLIED -1')
        with patch.object(shared_image, 'receive', Mock(return_value=(-1, 'beauty'))) as receive:
            self.says('@@MODO_SHARED -1 beauty', '@@MODO_XPU2 NOTICE Textures were left out.')
        receive.assert_called_once()        # (its memory is given back)
        self.session.memory_image.emit.assert_not_called()
        self.session.notice.emit.assert_not_called()

    def test_the_count_kept_is_of_the_scene_as_it_is_rendered(self):
        one = self.session
        scene = '12 12 0 0 0 1 0 | 12 12 /modo/mesh/0'
        self.assertEqual(one.counted, scene)
        # Of a small picture its meshes are cut more coarsely.
        self.measure()
        self.says('@@MODO_SESSION APPLIED -1', '@@MODO_XPU2 GEOMETRY 3 3 0 0 0 1 0', '@@MODO_SESSION DONE -1')
        self.assertEqual(one.counted, scene)
        self.edit(8)
        self.says('@@MODO_SESSION APPLIED 8', '@@MODO_XPU2 GEOMETRY 24 24 0 0 0 1 0')
        self.assertEqual(one.counted, '24 24 0 0 0 1 0')

    def test_a_renderer_that_cannot_make_it_leaves_the_picture_be(self):
        # Not as for a picture's: MoonRay XPU does not take the preview over, and XPU2 is not marked as refusing the scene.
        for reason, killed in (('out of memory', 0), ('OptiX launch: CUDA error 719', 1)):
            with self.subTest(reason):
                self.setUp()
                one = self.session
                self.measure()
                self.says('@@MODO_SESSION APPLIED -1', '@@MODO_XPU2 FALLBACK ' + reason)
                self.assertEqual((one.heard, one.process.killed), ([None], killed))
                one.process.on = False
                one._exit(0, 0)
                one._launch.assert_not_called()
                one.fallback.emit.assert_not_called()
                one.failed.emit.assert_not_called()
                self.assertIsNone(one.xpu2_refused)
                self.assertFalse(one.stopping)

    def test_a_renderer_that_ends_in_it_leaves_the_picture_be(self):
        one = self.session
        self.measure()
        self.says('@@MODO_SESSION APPLIED -1')
        one.process.on = False
        one._exit(3221225477, 1)
        self.assertEqual(one.heard, [None])
        one._launch.assert_not_called()
        one.failed.emit.assert_not_called()
        self.assertIsNone(one.xpu2_refused)

    def test_what_was_asked_for_meanwhile_is_rendered_by_the_next_process(self):
        one = self.session
        self.measure()
        self.edit(8)
        self.says('@@MODO_XPU2 FALLBACK out of memory')
        one.process.on = False
        one._exit(0, 0)
        one._launch.assert_called_once_with()
        self.assertEqual(one.latest['id'], 8)

    def test_one_that_takes_too_long_ends_with_what_it_has(self):
        one = self.session
        self.measure()
        self.says('@@MODO_SESSION APPLIED -1')
        (wait, late), = self.timers
        late()
        self.assertEqual((wait, (one.root / 'drain.txt').read_text()), (40000, '-1'))
        self.says('@@MODO_SESSION DONE -1')
        self.assertEqual(one.heard, [True])
        # One that does not even then is given up, and the timer of one long over touches nothing.
        self.measure()
        self.timers[-1][1]()
        self.timers[1][1]()
        self.assertEqual(one.heard, [True])
        self.timers[-1][1]()
        self.assertEqual(one.heard, [True, None])

    def test_stop_ends_it_and_keeps_the_process(self):
        # Pressed in the middle of a small render; and once something else was asked for and has not gone yet.
        for asked in (False, True):
            with self.subTest(asked=asked):
                self.setUp()
                one = self.session
                self.measure()
                if asked:
                    self.edit(8)
                self.assertTrue(one.pause())
                self.assertEqual((one.heard, one.latest['id'], (one.root / 'drain.txt').read_text()), ([False], 7, '-1'))
                one.idle.arm.reset_mock()
                self.says('@@MODO_SESSION APPLIED -1', '@@MODO_SESSION DONE -1')
                self.assertEqual(self.sent()[0], -1)          # (nothing is sent after it)
                one.idle.arm.assert_called_once_with()        # (its memory is given back in time)
                self.edit(9)
                self.assertEqual(self.sent(), (9, 'delta', UNDO + EDIT))
                self.assertEqual(one.process.killed, 0)

    def test_a_scene_switched_or_a_kit_closed_gives_it_up(self):
        for way in ('stop', 'release'):
            with self.subTest(way):
                self.setUp()
                self.measure()
                getattr(self.session, way)()
                self.assertEqual(self.session.heard, [False])
                self.assertIsNone(self.session.measuring)


if __name__ == '__main__':
    unittest.main()

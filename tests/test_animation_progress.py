# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Render Animation's progress window (kit animation_progress.py; the user, 2026-12-20: "we need to add a dialogue while
rendering animations, where the user could cancel mid-way"): what it says, its estimate, Stop After This Frame and
Cancel, and that both renderers of an animation open and close it."""
import pathlib
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python'
sys.path.insert(0, str(KIT))
from moonray_modo import animation_progress  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class Texts(unittest.TestCase):
    def test_clock(self):
        self.assertEqual(animation_progress.clock(42), '0:42')
        self.assertEqual(animation_progress.clock(725), '12:05')
        self.assertEqual(animation_progress.clock(3725), '1:02:05')

    def test_the_estimate_by_the_frames_done_in_this_run(self):
        now = Clock()
        watch = animation_progress.Watch(10, done_before=2, now=now)
        self.assertIsNone(watch.left())
        self.assertIn('time left known after the first frame', watch.times())
        self.assertEqual(watch.heading(5), 'Rendering frame 5  \u00b7  3 of 10')
        now.t += 30
        watch.frame_done()
        now.t += 30
        watch.frame_done()
        self.assertEqual(watch.done, 4)
        self.assertAlmostEqual(watch.per_frame(), 30.0)
        watch.fraction = 0.5
        self.assertAlmostEqual(watch.left(), 5.5 * 30)  # six to go, half of one done
        self.assertEqual(watch.times(), 'Elapsed 1:00  \u00b7  about 2:45 left (0:30 a frame)')
        self.assertEqual(watch.bar(), 450)

    def test_the_question_says_what_is_kept(self):
        self.assertEqual(animation_progress.question_text(0), 'The frame being rendered is not saved. No frame is finished yet.')
        self.assertIn('The frame finished is kept in the folder', animation_progress.question_text(1))
        self.assertIn('The 4 frames finished are kept in the folder', animation_progress.question_text(4))

    def test_a_finished_frame_clears_its_line(self):
        watch = animation_progress.Watch(3, now=Clock())
        watch.label, watch.fraction = 'Complete', 1.0
        watch.frame_done()
        self.assertEqual((watch.label, watch.fraction), ('', 0.0))

    def test_all_done(self):
        watch = animation_progress.Watch(2, now=Clock())
        watch.frame_done()
        watch.frame_done()
        self.assertEqual(watch.heading(2), 'All 2 frames rendered')
        self.assertEqual(watch.bar(), 1000)


class Sequence:
    def __init__(self):
        self.total, self.completed, self.frame, self.running = 5, ['a'], 3, True
        self.directory = pathlib.Path('C:/renders/shot')
        self.status = []
        self.panel = types.SimpleNamespace(status=types.SimpleNamespace(setText=self.status.append))
        self.stopped = None

    def stop(self, status='canceled'):
        self.stopped = status
        self.running = False


class Stopping(unittest.TestCase):
    def test_stop_after_this_frame_is_asked_of_the_watch(self):
        sequence = Sequence()
        animation_progress.watched(sequence)
        self.assertFalse(animation_progress.stop_after_frame(sequence))
        sequence._progress_watch.stop_after = True
        self.assertTrue(animation_progress.stop_after_frame(sequence))
        self.assertEqual(animation_progress.stopped_text(sequence, 'after'),
                         'Animation stopped after this frame, as asked: 1 of 5 frames in %s.' % sequence.directory)

    def test_cancel_stops_now_and_says_what_is_kept(self):
        sequence = Sequence()
        animation_progress.cancel(sequence)
        self.assertEqual(sequence.stopped, 'canceled')
        self.assertEqual(sequence.status, ['Animation canceled: 1 of 5 frames kept in %s; Render missing frames takes it up '
                                           'from there.' % sequence.directory])

    def test_progress_follows_the_frame(self):
        sequence = Sequence()
        animation_progress.watched(sequence)
        animation_progress.progress(sequence, 40, 'Gen. 16')
        self.assertAlmostEqual(sequence._progress_watch.fraction, 0.4)
        self.assertEqual(sequence._progress_watch.label, 'Gen. 16')
        animation_progress.progress(sequence, -1, 'busy')  # unknown: the fraction kept
        self.assertAlmostEqual(sequence._progress_watch.fraction, 0.4)
        animation_progress.frame_done(sequence)
        self.assertEqual(sequence._progress_watch.fraction, 0.0)

    def test_without_qt_no_window_and_no_error(self):
        sequence = Sequence()
        if 'PySide2' not in sys.modules:
            self.assertIsNone(animation_progress.show(sequence))
        animation_progress.ended(sequence, 'canceled')


class Hooked(unittest.TestCase):
    def test_both_renderers_open_count_and_close_it(self):
        sequence = (KIT / 'moonray_modo/animation.py').read_text(encoding='utf-8')
        self.assertIn('animation_progress.show(self)', sequence)
        self.assertIn('animation_progress.frame_done(self)', sequence)
        self.assertIn("if self.pending_frames and animation_progress.stop_after_frame(self):", sequence)
        self.assertIn("animation_progress.ended(self, 'failed', said)", sequence)
        self.assertIn("if status!='failed':", sequence)
        playblast = (KIT / 'moonray_modo/playblast.py').read_text(encoding='utf-8')
        mli = playblast[playblast.index('class MoonLightIPRAnimation'):]
        self.assertIn('animation_progress.show(self)', mli)
        self.assertIn('animation_progress.frame_done(self)', mli)
        self.assertIn('animation_progress.stop_after_frame(self)', mli)
        self.assertIn("self.stop('failed')", mli)
        # A playblast (Playblast itself) has no window.
        self.assertNotIn('animation_progress', playblast[:playblast.index('class MoonLightIPRAnimation')])
        panel = (KIT / 'moonray_modo/panel.py').read_text(encoding='utf-8')
        self.assertIn('animation_progress.progress(self.sequence,value,label)', panel)


if __name__ == '__main__':
    unittest.main()

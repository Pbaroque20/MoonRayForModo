# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The Render Animation window once every frame is rendered: it stays, saying so, its Cancel become OK, which closes it.
The user, 2026-12-21: "when animation completes there's no way for the dialogue to close. it stays open even if you
press cancel. so there should be a button which changes Cancel to OK". No Modo."""
import pathlib
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import animation_progress  # noqa: E402

SOURCE = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/animation_progress.py').read_text(encoding='utf-8')


class Window:
    def __init__(self):
        self.calls = []

    def complete(self):
        self.calls.append('complete')

    def failed(self, message):
        self.calls.append(('failed', message))

    def canceled(self):
        self.calls.append('canceled')

    def close(self):
        self.calls.append('close')


def sequence(total, done):
    held = types.SimpleNamespace()
    held._progress_watch = animation_progress.Watch(total, done_before=done, now=lambda: 0.0)
    window = Window()
    animation_progress._WINDOWS[id(held)] = window
    return held, window


class Ended(unittest.TestCase):
    def test_complete_stays_with_ok(self):
        held, window = sequence(3, 3)
        animation_progress.ended(held, 'complete')
        self.assertEqual(window.calls, ['complete'])
        self.assertNotIn(id(held), animation_progress._WINDOWS)

    def test_every_frame_done_is_complete_whatever_the_status(self):
        # MoonLightIPR's animation stops with its default status once its last frame is written (playblast).
        held, window = sequence(2, 2)
        animation_progress.ended(held, 'canceled')
        self.assertEqual(window.calls, ['complete'])

    def test_canceled_part_way_stays_with_close(self):
        # "after cancelling, the button should change to close. when the animation ends, it changes to OK"
        held, window = sequence(4, 1)
        animation_progress.ended(held, 'canceled')
        self.assertEqual(window.calls, ['canceled'])
        heading, line = animation_progress.canceled_text(held._progress_watch, 'D:/frames')
        self.assertEqual(heading, 'Animation canceled  \u00b7  1 frame kept of 4')
        self.assertIn('Render missing frames', line)
        canceled = SOURCE[SOURCE.index('        def canceled(self):'):]
        self.assertIn("self.cancel.setText('Close')", canceled[:1500])

    def test_failed_stays_with_the_reason(self):
        held, window = sequence(4, 1)
        animation_progress.ended(held, 'failed', 'out of memory')
        self.assertEqual(window.calls, [('failed', 'out of memory')])

    def test_what_it_says(self):
        watch = animation_progress.Watch(12, now=lambda: 0.0)
        heading, line = animation_progress.complete_text(watch, 'D:/frames')
        self.assertEqual(heading, 'Animation complete  \u00b7  12 frames')
        self.assertEqual(line, 'Every frame is in D:/frames')
        self.assertEqual(animation_progress.complete_text(animation_progress.Watch(1, now=lambda: 0.0), 'x')[0],
                         'Animation complete  \u00b7  1 frame')
        clock = iter([0.0, 30.0, 30.0, 30.0])
        timed = animation_progress.Watch(2, now=lambda: next(clock))
        timed.frame_done()
        self.assertTrue(timed.took().startswith('Took '))

    def test_the_window_turns_cancel_into_ok_and_ok_closes(self):
        complete = SOURCE[SOURCE.index('        def complete(self):'):]
        complete = complete[:complete.index('        def failed(self, message):')]
        self.assertIn("self.cancel.setText('OK')", complete)
        self.assertIn('self.over = True', complete)
        self.assertIn('self.after.setEnabled(False)', complete)
        # Its button (ask_cancel) closes a window that is done, asking nothing.
        ask = SOURCE[SOURCE.index('        def ask_cancel(self):'):]
        self.assertIn('if self.over or not getattr(self.sequence, \'running\', False):\n                self.close()', ask)

    def test_the_window_never_shadows_qdialog_done(self):
        # "OK does not close the window": a flag named done hid QDialog.done(), which close() and reject() call to hide it.
        window = SOURCE[SOURCE.index('    class Window(QtWidgets.QDialog):'):]
        window = window[:window.index('    _CLASS.append(Window)')]
        self.assertNotIn('self.done =', window)
        self.assertNotIn('self.done or', window)
        self.assertNotIn('if self.done', window)
        self.assertNotIn('not self.done', window)
        # ended() leaves the flag to the window's own methods (complete, canceled, failed).
        ended = SOURCE[SOURCE.index('def ended('):SOURCE.index('def canceled_text(')]
        self.assertNotIn('window.done', ended)


if __name__ == '__main__':
    unittest.main()

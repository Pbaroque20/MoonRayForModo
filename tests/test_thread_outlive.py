# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A running QThread is never deleted with its owner (threads.outlive): Qt ends the whole program when it is (qFatal,
"QThread: Destroyed while thread is still running"; Modo crashed so in Qt5Core, 0xc0000409, on 2026-12-03 with XPU2
realtime on and a graph being edited). persistent.Session.close hands its helper threads to it."""
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
try:
    from PySide2 import QtCore
except ImportError:
    QtCore = None


@unittest.skipIf(QtCore is None, 'Requires PySide2')
class Outlive(unittest.TestCase):
    def setUp(self):
        self.app = QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])

    def test_a_running_thread_outlives_its_owner(self):
        from moonray_modo import threads
        go = threading.Event()

        class Slow(QtCore.QThread):
            def run(self):
                go.wait(5)

        owner = QtCore.QObject()
        thread = Slow(owner)
        thread.start()
        threads.outlive(thread, 10)
        self.assertIn(thread, threads._outliving)
        self.assertIsNone(thread.parent())
        owner.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)   # no qFatal: it is not the owner's
        go.set()
        self.assertTrue(thread.wait(5000))
        for _ in range(50):
            self.app.processEvents()
            if thread not in threads._outliving:
                break
        self.assertNotIn(thread, threads._outliving)

    def test_a_finished_thread_is_left_with_its_owner(self):
        from moonray_modo import threads
        owner = QtCore.QObject()
        thread = QtCore.QThread(owner)
        threads.outlive(thread)
        self.assertIs(thread.parent(), owner)
        self.assertNotIn(thread, threads._outliving)


class SessionClose(unittest.TestCase):
    def test_the_session_hands_its_threads_over(self):
        text = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/persistent.py').read_text(encoding='utf-8')
        close = text[text.index('    def close(self):'):]
        self.assertIn('outlive(', close[:600])
        self.assertIn("'_telling'", close[:600])


if __name__ == '__main__':
    unittest.main()

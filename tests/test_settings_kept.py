# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The preview's settings are kept for a moment (native.settings_value, 2026-12-08): read from Windows' registry at every
call, about 8 ms each, the panel's timers and a scene's writing held a realtime camera move in a scene of heavy
replicators back by seconds. A value is kept SETTINGS_FRESH seconds; a write through the kit lets go of it at once."""
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import native  # noqa: E402


def qt(values, reads):
    class QSettings:
        def __init__(self, *args):
            pass

        def value(self, key, default=None):
            reads.append(key)
            return values.get(key, default)
    pyside = types.ModuleType('PySide2')
    pyside.QtCore = types.SimpleNamespace(QSettings=QSettings)
    return pyside


class Kept(unittest.TestCase):
    def setUp(self):
        native.settings_forget()
        native._HELD_AT[0] = None

    def test_read_once_within_the_moment(self):
        reads = []
        with mock.patch.dict(sys.modules, {'PySide2': qt({'xpu2/renderer': 'xpu2'}, reads)}):
            self.assertEqual(native.settings_value('xpu2/renderer', 'xpu'), 'xpu2')
            self.assertEqual(native.settings_value('xpu2/renderer', 'xpu'), 'xpu2')
        self.assertEqual(reads, ['xpu2/renderer'])

    def test_read_again_after_it(self):
        reads, values = [], {'xpu2/renderer': 'xpu2'}
        with mock.patch.dict(sys.modules, {'PySide2': qt(values, reads)}):
            clock = [100.0]
            with mock.patch('time.monotonic', lambda: clock[0]):
                native.settings_value('xpu2/renderer')
                values['xpu2/renderer'] = 'xpu'
                clock[0] += native.SETTINGS_FRESH + 0.01
                self.assertEqual(native.settings_value('xpu2/renderer'), 'xpu')
        self.assertEqual(len(reads), 2)

    def test_a_write_through_the_kit_is_seen_at_once(self):
        reads, values = [], {'scene_cache': 'true'}
        with mock.patch.dict(sys.modules, {'PySide2': qt(values, reads)}):
            native.settings_value('scene_cache')
            values['scene_cache'] = 'false'
            native.settings_forget('scene_cache')
            self.assertEqual(native.settings_value('scene_cache'), 'false')

    def test_missing_gives_the_default(self):
        with mock.patch.dict(sys.modules, {'PySide2': qt({}, [])}):
            self.assertEqual(native.settings_value('nothing', 7), 7)
            self.assertIsNone(native.settings_value('nothing'))

    def test_a_stand_in_store_is_never_answered_from_another(self):
        with mock.patch.dict(sys.modules, {'PySide2': qt({'k': 'one'}, [])}):
            self.assertEqual(native.settings_value('k'), 'one')
        with mock.patch.dict(sys.modules, {'PySide2': qt({'k': 'two'}, [])}):
            self.assertEqual(native.settings_value('k'), 'two')


if __name__ == '__main__':
    unittest.main()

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


class Unwritten(unittest.TestCase):
    """Past its moment a setting is still not read again while Windows' registry was not written where it is kept."""
    def setUp(self):
        native.settings_forget(); native._STAMPS.clear(); native._HELD_AT[0] = None
        self.reads, self.values, self.written, self.opened, self.clock = [], {'xpu2/renderer': 'xpu2', 'cpu_isa': 'avx'}, {}, [], [100.0]
        stand_in = qt(self.values, self.reads)
        stand_in.QtCore.QSettings.__module__ = 'PySide2.QtCore'  # Windows' own store, not a test's
        test = self

        class Key:
            def __init__(self, path): self.path = path
            def __enter__(self): return self
            def __exit__(self, *_): return False

        def opened(_, path):
            test.opened.append(path)
            if path not in test.written: raise FileNotFoundError(path)
            return Key(path)
        registry = types.SimpleNamespace(HKEY_CURRENT_USER=1, OpenKey=opened, QueryInfoKey=lambda key: (0, 0, test.written[key.path]))
        for patch in (mock.patch.dict(sys.modules, {'PySide2': stand_in, 'winreg': registry}), mock.patch('time.monotonic', lambda: self.clock[0]),
                      mock.patch('time.time', lambda: self.clock[0]), mock.patch.dict('os.environ', {'MOONRAY_MODO_PREFERENCES': 'Tests'})):
            patch.start(); self.addCleanup(patch.stop)
        self.write('', 10.0); self.write('xpu2', 10.0)

    def write(self, group, at):
        self.written['\\'.join(['Software', 'MoonRayForModo', 'Tests'] + ([group] if group else []))] = int((at + 11644473600) * 1e7)

    def test_kept_while_nothing_is_written(self):
        for _ in range(5):
            self.assertEqual(native.settings_value('xpu2/renderer'), 'xpu2')
            self.assertEqual(native.settings_value('cpu_isa'), 'avx')
            self.clock[0] += native.SETTINGS_FRESH + 1
        self.assertEqual(self.reads, ['xpu2/renderer', 'cpu_isa'])

    def test_read_again_once_its_own_part_is_written(self):
        native.settings_value('xpu2/renderer'); native.settings_value('cpu_isa')
        self.clock[0] += 5; self.values['xpu2/renderer'] = 'xpu'; self.write('xpu2', self.clock[0]); self.clock[0] += 1
        self.assertEqual(native.settings_value('xpu2/renderer'), 'xpu')
        self.assertEqual(native.settings_value('cpu_isa'), 'avx')
        self.assertEqual(self.reads, ['xpu2/renderer', 'cpu_isa', 'xpu2/renderer'])

    def test_one_written_a_moment_ago_is_not_relied_on(self):
        # Two writes in one tick of the registry's clock leave one time: what was read between them is read again.
        self.write('', self.clock[0] - 0.01)
        native.settings_value('cpu_isa')
        self.values['cpu_isa'] = 'avx2'; self.clock[0] += native.SETTINGS_FRESH + 0.01
        self.assertEqual(native.settings_value('cpu_isa'), 'avx2')

    def test_settings_asked_together_ask_the_registry_once(self):
        for key in ('cpu_isa', 'runtime', 'scene_cache'): native.settings_value(key)
        self.assertEqual(len(self.opened), 1)

    def test_a_part_with_nothing_stored(self):
        self.assertEqual(native.settings_value('ipr/samples', 4), 4)
        self.clock[0] += 1
        self.assertEqual(native.settings_value('ipr/samples', 4), 4)
        self.assertEqual(self.reads, ['ipr/samples'])
        self.values['ipr/samples'] = 9; self.write('ipr', self.clock[0]); self.clock[0] += 1
        self.assertEqual(native.settings_value('ipr/samples', 4), 9)


if __name__ == '__main__':
    unittest.main()

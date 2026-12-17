# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay > Reset Preview Window (moonray.preview.reset): the preview's settings backed up to a file and cleared, so
that it opens with its defaults (a tester's window stuck empty, its toolbar in a corner, 2026-12-16), and a backup put
back by restore()."""
import json
import pathlib
import sys
import tempfile
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import preview_reset  # noqa: E402

STORES = {}


class Settings:
    """A stand-in QSettings: one dict a name."""
    def __init__(self, org, name):
        self.held = STORES.setdefault((org, name), {})

    def allKeys(self):
        return list(self.held)

    def value(self, key, default=None):
        return self.held.get(key, default)

    def setValue(self, key, value):
        self.held[key] = value

    def clear(self):
        self.held.clear()

    def sync(self):
        pass


QT = types.SimpleNamespace(QSettings=Settings)


class Reset(unittest.TestCase):
    def setUp(self):
        STORES.clear()
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def store(self):
        from moonray_modo import native
        return STORES.setdefault(('MoonRayForModo', native.settings_name()), {})

    def test_backed_up_and_cleared(self):
        self.store().update({'engine': 'moonlightipr', 'runtime': 'C:/kit/runtime', 'moonlightipr/follow_drags': True})
        path, count = preview_reset.reset(QT, self.folder.name, 'test')
        self.assertEqual(count, 3)
        self.assertEqual(self.store(), {})
        self.assertEqual(json.loads(pathlib.Path(path).read_text(encoding='utf-8'))['engine'], 'moonlightipr')

    def test_nothing_set_writes_no_file(self):
        self.assertEqual(preview_reset.reset(QT, self.folder.name, 'test'), (None, 0))
        self.assertEqual(list(pathlib.Path(self.folder.name).iterdir()), [])

    def test_a_backup_put_back(self):
        self.store().update({'engine': 'xpu2', 'display': 'aces'})
        path, _ = preview_reset.reset(QT, self.folder.name, 'test')
        self.store()['engine'] = 'moonray'
        self.assertEqual(preview_reset.restore(path, QT), 2)
        self.assertEqual(self.store(), {'engine': 'xpu2', 'display': 'aces'})

    def test_in_the_menu_and_blessed(self):
        self.assertIn('cmd moonray.preview.reset', (ROOT / 'kit/MoonRayForModo/layout.cfg').read_text(encoding='utf-8'))
        self.assertIn("lx.bless(ResetPreview,'moonray.preview.reset')",
                      (ROOT / 'kit/MoonRayForModo/lxserv/moonray_commands.py').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()

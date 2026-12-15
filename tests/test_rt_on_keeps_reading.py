# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Realtime switched on again, and the Texture Manager opened, take the reading realtime kept where it still holds, with
only what was edited meanwhile read again, as an edit is followed (the user, 2026-12-15: "in moonlightIPR, why does it
read modo's scene graph several times? it should read it once"; the AC Cobra read whole, 3 s, at each)."""
import ast
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py'
TOOLS = ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel_tools.py'


def node(path, name):
    text = path.read_text(encoding='utf-8')
    found = next(n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.FunctionDef) and n.name == name)
    return found, ast.get_source_segment(text, found)


def methods(*names):
    namespace = {'__package__': 'moonray_modo'}
    for name in names:
        exec(compile(ast.Module(body=[node(PANEL, name)[0]], type_ignores=[]), str(PANEL), 'exec'), namespace)
    return namespace


class Stand(unittest.TestCase):
    def setUp(self):
        self.classified = []
        self.answer = True
        incremental = types.ModuleType('moonray_modo.incremental')

        def classify(scene, items, cache):
            self.classified.append(set(items))
            return self.answer
        incremental.classify = classify
        package = types.ModuleType('moonray_modo')
        package.__path__ = []
        modo = types.ModuleType('modo')
        modo.Scene = lambda: SimpleNamespace(renderItem=SimpleNamespace(id='render'))
        self.kept = {name: sys.modules.get(name) for name in ('moonray_modo', 'moonray_modo.incremental', 'modo')}
        sys.modules.update({'moonray_modo': package, 'moonray_modo.incremental': incremental, 'modo': modo})
        self.space = methods('_kept_in_step', '_followed_reading', '_scene_now')
        self.reads = []
        self.panel = SimpleNamespace(
            _following=True, _geometry_cache={'meshes': []}, _kept_followed=True, _scene_id='render', _kept_key='key',
            _capture_key=lambda: 'key', changes=SimpleNamespace(registered=True, full=False, items=set()),
            _capture=lambda reuse=False, items=None: self.reads.append((reuse, items)) or {'read': reuse},
            _unchanged_scene=lambda: None)
        for name in ('_kept_in_step', '_followed_reading', '_scene_now'):
            setattr(self.panel, name, getattr(self, 'bound')(name))

    def bound(self, name):
        return lambda *a: self.space[name](self.panel, *a)

    def tearDown(self):
        for name, module in self.kept.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


class FollowedReading(Stand):
    def test_nothing_told_keeps_every_mesh(self):
        self.assertEqual(self.panel._followed_reading(), {'read': True})
        self.assertEqual(self.reads, [(True, None)])

    def test_a_camera_moved_while_off_is_read_alone(self):
        self.panel.changes.items = {'camera'}
        self.answer = 'transforms'
        self.panel._followed_reading()
        self.assertEqual(self.reads, [('transforms', {'camera'})])

    def test_a_drags_items_looked_at_again(self):
        self.panel._drag_moved = {'car'}
        self.answer = 'transforms'
        self.panel._followed_reading()
        self.assertEqual(self.classified, [{'car'}])

    def test_what_needs_a_whole_reading_is_read_whole(self):
        self.panel.changes.items = {'mesh'}
        self.answer = False
        self.assertIsNone(self.panel._followed_reading())
        self.assertEqual(self.reads, [])

    def test_not_in_step_reads_whole(self):
        for change in ({'_kept_followed': False}, {'_following': False}, {'_geometry_cache': None},
                       {'_kept_key': 'other settings, time or engine'}, {'_scene_id': 'another scene'}):
            with self.subTest(change=change):
                saved = {key: getattr(self.panel, key) for key in change}
                for key, value in change.items():
                    setattr(self.panel, key, value)
                self.assertFalse(self.panel._kept_in_step())
                self.assertIsNone(self.panel._followed_reading())
                for key, value in saved.items():
                    setattr(self.panel, key, value)
        self.panel.changes.full = True
        self.assertIsNone(self.panel._followed_reading())
        self.panel.changes.full, self.panel.changes.registered = False, False
        self.assertIsNone(self.panel._followed_reading())
        self.assertEqual(self.reads, [])

    def test_what_was_told_stays_for_realtime(self):
        self.panel.changes.items = {'light'}
        self.panel._followed_reading()
        self.assertEqual(self.panel.changes.items, {'light'})


class SceneNow(Stand):
    def test_unchanged_reading_first(self):
        self.panel._unchanged_scene = lambda: {'kept': True}
        self.assertEqual(self.panel._scene_now(), {'kept': True})
        self.assertEqual(self.reads, [])

    def test_else_the_edits_alone(self):
        self.assertEqual(self.panel._scene_now(), {'read': True})

    def test_else_whole(self):
        self.panel._kept_followed = False
        self.assertEqual(self.panel._scene_now(), {'read': False})
        self.assertEqual(self.reads, [(False, None)])


class Wired(unittest.TestCase):
    def test_rt_on_reads_through_it(self):
        self.assertIn('scene=self._capture_preview(self._followed_reading())', node(PANEL, 'render_once')[1])

    def test_kept_says_whether_realtime_made_it(self):
        self.assertIn('self._kept_followed=bool(self._following)', node(PANEL, '_submit')[1])

    def test_reading_said_only_for_a_whole_reading(self):
        self.assertIn('if not (self._kept_in_step() or self._unchanged_scene() is not None):', node(PANEL, 'start_render')[1])

    def test_texture_manager_looks_at_the_kept_reading(self):
        body = node(TOOLS, '_texture_manager')[1]
        self.assertIn('scene = self._scene_now()', body)
        self.assertNotIn('scene = self._capture()', body)


if __name__ == '__main__':
    unittest.main()

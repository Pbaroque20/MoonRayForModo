# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""RT over a scene that could not be read goes on once the scene was edited. The Alembic curves of a missing file (2026-12-29): said
in the status and the notices, the item deleted, and the preview still stood: RT said On, nothing was followed any more, and
the Render button was greyed because RT was on, until RT was switched off and on again."""
import ast
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
PANEL = PACKAGE / 'panel.py'


def taken(path, kind, name, **space):
    """One function or class of a module, by itself: nothing of the kit or of Modo is imported for it."""
    found = next(n for n in ast.walk(ast.parse(path.read_text(encoding='utf-8'))) if isinstance(n, kind) and n.name == name)
    space['__package__'] = 'moonray_modo'
    exec(compile(ast.Module(body=[found], type_ignores=[]), str(path), 'exec'), space)
    return space[name]


def edits():
    """changes.Changes as the panel has it, told of edits by hand."""
    kind = taken(PACKAGE / 'changes.py', ast.ClassDef, 'Changes', lxifc=SimpleNamespace(SceneItemListener=object))
    held = kind.__new__(kind)
    held.__dict__.update(items=set(), channel_items=set(), consumed_channels=set(), registered=True, _records={None: None})
    return held


class GoesOn(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.held = False
        self.changes = edits()
        self.panel = SimpleNamespace(
            changes=self.changes, _following=True, last_digest='sent', _failure=None, said=[], followed=0,
            ipr_mode=SimpleNamespace(isChecked=lambda: self.on), preview_lock=SimpleNamespace(isChecked=lambda: False), _output_busy=lambda: False)
        self.on = True
        self.panel._failed = self.failed
        self.panel._follow = self.follow
        interaction = types.ModuleType('moonray_modo.interaction')
        interaction.dragging = lambda: self.held
        package = types.ModuleType('moonray_modo')
        package.__path__ = []
        for patch in (mock.patch.dict(sys.modules, {'moonray_modo': package, 'moonray_modo.interaction': interaction}),
                      mock.patch('time.perf_counter', lambda: self.now)):
            patch.start()
            self.addCleanup(patch.stop)
        self.reading_failed, self.read_again = (taken(PANEL, ast.FunctionDef, name) for name in ('_reading_failed', '_read_again'))

    def failed(self, message):
        self.panel.said.append(message)
        self.panel._failure, self.panel._following = message, False

    def follow(self, on):
        self.panel._following, self.panel._unread = on, None
        self.panel.followed += on

    def fail(self, took=0.0):
        began = self.now
        self.now += took
        self.reading_failed(self.panel, ValueError('no file'), began)

    def look(self, after=0.5):
        """The poll, half a second on: whether the preview follows again."""
        self.now += after
        self.read_again(self.panel)
        return self.panel._following

    def test_an_edit_has_it_read_again_and_whole(self):
        for edit in (lambda: self.changes.items.add('mesh'), self.changes.invalidate):
            self.panel._following = True
            self.fail()
            self.assertEqual([self.look() for _ in range(20)], [False] * 20)      # left alone, nothing is read
            edit()
            self.assertTrue(self.look())
            self.assertTrue(self.changes.consume()[0])                            # whole: what was told before the failure was not read
            self.assertIsNone(self.panel._failure)
            self.assertIsNone(self.panel.last_digest)                             # sent though it be the scene sent last
        self.assertEqual(self.panel.said, ['no file'] * 2)

    def test_what_was_told_before_the_failure_is_no_new_edit(self):
        self.changes.items.add('lost')
        self.changes.invalidate()
        self.fail()
        self.assertFalse(self.look())

    def test_it_fails_again_and_waits_again(self):
        self.fail()
        for _ in range(3):
            self.changes.invalidate()
            self.assertTrue(self.look())
            self.fail()
            self.assertEqual([self.look() for _ in range(5)], [False] * 5)

    def test_a_heavy_scene_waits_for_a_pause(self):
        self.fail(took=2.0)
        for _ in range(12):
            self.changes.invalidate()                                             # edited on, twice a second
            self.assertFalse(self.look())
        self.assertEqual([self.look() for _ in range(8)], [False] * 7 + [True])   # then left alone for twice what it takes
        self.panel._following = True
        self.fail(took=60.0)
        self.changes.invalidate()
        self.assertFalse(self.look())
        self.assertTrue(self.look(after=10.0))                                    # never longer than ten seconds

    def test_not_while_something_is_dragged(self):
        self.fail()
        self.held = True
        self.changes.items.add('mesh')
        self.assertFalse(self.look())
        self.held = False
        self.assertTrue(self.look())

    def test_not_with_rt_off(self):
        self.on = False
        self.fail()
        self.changes.invalidate()
        self.assertFalse(self.look())
        self.on = True
        self.panel._following = True
        self.fail()
        self.on = False
        self.changes.invalidate()
        self.assertFalse(self.look())

    def test_a_render_that_fails_keeps_what_was_told(self):
        """Render pressed, without RT: what the reading was not told of yet is still to be read."""
        self.on = False
        self.changes.items.add('mesh')
        self.fail()
        self.assertEqual(self.changes.consume(), (False, {'mesh'}))

    def test_where_the_panel_has_it(self):
        source = PANEL.read_text(encoding='utf-8')
        self.assertEqual(source.count('self._reading_failed(exc,began)'), 2)
        self.assertIn('        self._sync_engines()\n        self._read_again()\n', source)
        self.assertIn('self._unread=None', source[source.index('    def _follow(self,following):'):][:400])


if __name__ == '__main__':
    unittest.main()

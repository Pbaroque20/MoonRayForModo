# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A joint pulled in Modo's own view, where Modo draws a heavy skin anew at each step, is shown in the preview once it is let go (the user, 2027-01-01:
"let's have joint deformations in modo's viewport update preview window on release"): Modo has its thread and the graphics card to itself for that. Where
that redraw is put off (test_deferred_meshops), of a light character, and for a pull by the handles in the preview's picture, it is followed live."""
import ast
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
sys.path.insert(0, str(PACKAGE.parent))
from moonray_modo import interaction, shapes  # noqa: E402

PANEL = (PACKAGE / 'panel.py').read_text(encoding='utf-8')
TREE = {node.name: node for node in ast.walk(ast.parse(PANEL)) if isinstance(node, ast.FunctionDef)}


def function(name, **names):
    """One of the panel's functions by itself."""
    names.update(__name__='moonray_modo.panel', __package__='moonray_modo')
    exec(compile(ast.Module(body=[TREE[name]], type_ignores=[]), 'panel.py', 'exec'), names)
    return names[name]


def rig(**hang):
    """A scene of names, and what hangs from each."""
    return SimpleNamespace(item=lambda name: SimpleNamespace(id=name, children=lambda recursive: [SimpleNamespace(id=child) for child in hang.get(name, ())]))


BODY = {'meshes': {'body': shapes.Shaped(frozenset(['skin', 'hip', 'arm']), frozenset(['hip', 'arm']), True, None)}, 'driven': False}


class WhatIsPulled(unittest.TestCase):
    def test_joints_and_what_they_hang_from(self):
        scene = rig(root=['body', 'hip', 'arm'], hip=['arm'], spine=['hip', 'arm'])
        for items, bends in ((['arm'], True), (['hip'], True), (['spine'], True), (['car'], False), (['car', 'arm'], True), ([], False),
                             (['root'], False),             # (the character as a whole: an object like any other)
                             (['body'], True)):             # (its mesh from under its joints)
            self.assertIs(shapes.shaping(scene, BODY, items), bends, items)
        self.assertIs(shapes.shaping(scene, None, ['arm']), False)
        self.assertIs(shapes.shaping(scene, {'meshes': {}, 'driven': True}, ['arm']), False)

    def test_an_edit_that_bends_and_does_no_more(self):
        bends = function('_bends')
        panel = SimpleNamespace(_geometry_cache={'_shapes': BODY})
        self.assertEqual(bends(panel, {'dirty_meshes': {'body'}, 'placements': True}), {'body'})
        for other in (True, False, 'transforms', 'materials', {'dirty_meshes': {'body'}}, {'dirty_meshes': {'body', 'car'}, 'placements': True},
                      {'dirty_meshes': set(), 'placements': True}, {'dirty_meshes': {'body'}, 'placements': True, 'layers': None}):
            self.assertIsNone(bends(panel, other), other)

    def test_the_tool_says_it_where_the_first_notice_does_not(self):
        """A joint turned for the first time is given a rotation: told as something new, which would have the scene read whole in the middle of the pull."""
        tools = types.ModuleType('moonray_modo.transform_tool')
        tools.active_tool, tools.items_selected = lambda: 'TransformRotate', lambda: [SimpleNamespace(id='arm')]
        panel = SimpleNamespace(_shapes_meshes=lambda items: items == ['arm'])
        may = function('_may_bend')
        with mock.patch.dict(sys.modules, {'moonray_modo.transform_tool': tools}), mock.patch.object(sys.modules['moonray_modo'], 'transform_tool', tools, create=True):
            self.assertTrue(may(panel))
            tools.active_tool = lambda: None
            self.assertFalse(may(panel))
            tools.active_tool = mock.Mock(side_effect=RuntimeError)
            self.assertFalse(may(panel))

    def test_where_modo_redraws_and_it_is_not_pulled_in_the_picture(self):
        watch = types.ModuleType('moonray_modo.deferred_meshops')
        told = function('_modo_redraws')
        with mock.patch.dict(sys.modules, {'moonray_modo.deferred_meshops': watch}), mock.patch.object(sys.modules['moonray_modo'], 'deferred_meshops', watch, create=True):
            for redraws, pull, left in ((True, None, True), (False, None, False), (True, object(), False), (False, object(), False)):
                watch.redraws = lambda: redraws
                self.assertIs(told(SimpleNamespace(transform_tool=SimpleNamespace(pull=pull))), left)


class TheLook(unittest.TestCase):
    """What becomes of a look at the scene (panel._live_tick)."""
    TICK = PANEL[PANEL.index('    def _live_tick(self):'):]
    TICK = TICK[:TICK.index('\n    def ', 10)]

    def test_nothing_is_asked_of_modo_while_it_goes_on(self):
        waits = []
        panel = SimpleNamespace(disposed=False, _following=True, left_to_modo=True, _step_awaited=lambda: self.fail('not while it is held'), _output_busy=lambda: False, _time_settled=lambda: True,
                                preview_lock=SimpleNamespace(isChecked=lambda: False), release_timer=SimpleNamespace(start=lambda: waits.append('release')),
                                changes=mock.Mock(**{'consume.side_effect': AssertionError('looked at')}))
        with mock.patch.object(interaction, 'dragging', lambda: True):
            function('_live_tick')(panel)
        self.assertEqual(waits, ['release'])

    def test_it_is_found_before_anything_of_it_is_read(self):
        found = self.TICK.index("self._bends(reuse) or reuse not in (True,'transforms','materials') and self._may_bend()")
        self.assertIn('if held and not polled and self._modo_redraws() and (', self.TICK[found - 80:found])
        branch = self.TICK[found:found + 420]
        for line in ('self.left_to_modo=True;self.turns.watch(False)', 'self.changes.put_back(full,items);self.release_timer.start();return'):
            self.assertIn(line, branch)
        for later in ('poses=self._poses_followed(reuse)', 'self._live_drag_read=True', 'fast=move_only('):
            self.assertLess(found, self.TICK.index(later), later)
        # Another view navigated, its camera looked at, is followed as ever.
        self.assertLess(self.TICK.index('polled=self._camera_moved()'), found)

    def test_over_with_the_button(self):
        self.assertIn('if not held:self._live_drag_read=self._pull_waits=self.left_to_modo=False', self.TICK)
        # (The mouse is looked at 62 times a second, whatever else goes on: another thing pulled at once is not taken for it.)
        press = PANEL[PANEL.index('    def _poll_press(self):'):]
        self.assertIn("down=dragging()\n        if not down:self.left_to_modo=False\n", press[:1600])

    def test_let_go_its_points_alone_are_sent(self):
        """As the last step of a pull that was followed is: not the mesh read and cut anew, which faded in a second and a half later."""
        self.assertIn('poses=self._poses_followed(reuse) if (xdrag or ipr and self._ipr_drags()) and not (new or gone or seen or tree) else None', self.TICK)
        self.assertIn("if (ipr and (released and getattr(self,'_drag_scene',None) is not None or poses and not held) and not full and not changed", self.TICK)
        self.assertIn("and not ocean_plane and (getattr(self,'_drag_scene',None) is not None or poses)", self.TICK)

    def test_its_first_picture_is_not_overtaken_by_the_refining(self):
        """It is sent as a pull's only step first, and its release once that one is on the screen: sent right behind it, XPU2 left the step for it, and the new
        pose was seen after 0.7 s in place of 0.2."""
        step = self.TICK[self.TICK.index('elif release_move and only:'):]
        step = step[:step.index('elif release_move:')]
        for line in ('self._drag_scene=fast;moved.update(items)', 'self._submit(dict(scene,_xpu2_drag=True)', 'self._only_step=(serial,clock.monotonic()+ONLY_STEP) if serial!=before else None',
                     'self._shown_beside()'):
            self.assertIn(line, step)
        self.assertLess(self.TICK.index('if not held and (self._step_awaited() or self._skin_awaited()):return'), self.TICK.index('self.changes.consume('))
        now, panel = [10.0], SimpleNamespace(renderer=SimpleNamespace(shown_serial=6), _only_step=(7, 10.4))
        waits = function('_step_awaited')
        with mock.patch('time.monotonic', lambda: now[0]):
            self.assertTrue(waits(panel))
            panel.renderer.shown_serial = 7                 # on the screen
            self.assertFalse(waits(panel))
            self.assertIsNone(panel._only_step)
            panel.renderer.shown_serial, panel._only_step = None, (8, 10.4)
            self.assertTrue(waits(panel))
            now[0] = 10.5                                   # (none came: an engine that shows no steps, a renderer that ended)
            self.assertFalse(waits(panel))
            self.assertFalse(waits(SimpleNamespace(renderer=None)))

    def test_moonlightipr_shows_it_the_same_way(self):
        """Its release packs the whole scene: 1.5 s for a dragon, which no longer comes before the first picture of the pose."""
        branch = self.TICK[self.TICK.index("if (ipr and (released and getattr(self,'_drag_scene',None) is not None"):]
        branch = branch[:branch.index('blurred=False;moving=False;first=None')]
        self.assertIn("only=bool(poses) and not (released and getattr(self,'_drag_scene',None) is not None)", branch)
        step, release = branch.split('if step is not None and only:')[1].split('                if step is not None:\n')
        for line in ('self._drag_scene=step;self._drag_held=True;moved.update(items)', 'self._submit(dict(step,_drag=True)', 'self._shown_beside();self.timer.start();return'):
            self.assertIn(line, step)
        self.assertIn('self._submit(step,digest=self._digest(step,timeless=True))', release)

    def test_draft_waits_for_it_as_well(self):
        draft = PANEL[PANEL.index('    def _draft_tick(self):'):]
        draft = draft[:draft.index('\n    def ', 10)]
        found = draft.index('if held and not polled and self._modo_redraws() and (self._bends(reuse) or reuse is False and self._may_bend()):')
        self.assertIn('self.left_to_modo=True;self.changes.put_back(full,items);return', draft[found:found + 260])
        self.assertLess(found, draft.index('self._draft_drag_read=True'))
        self.assertLess(draft.index('if held and self.left_to_modo or not held and self._skin_awaited():return'), draft.index('self.changes.consume()'))
        self.assertIn('self._draft_drag_read=self.left_to_modo=False', draft)

    def test_the_handles_stay_where_the_picture_has_the_joint(self):
        look = (PACKAGE / 'transform_tool.py').read_text(encoding='utf-8')
        look = look[look.index('    def look(self):'):]
        self.assertIn('        if self.pull is not None or self.panel.left_to_modo:\n            return\n', look[:520])


if __name__ == '__main__':
    unittest.main()

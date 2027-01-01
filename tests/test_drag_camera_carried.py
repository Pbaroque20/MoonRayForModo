# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A drag that navigates the viewport's camera carries where the camera now stands at every one of its steps, not only
at those whose poll found it moved further (panel._drag_carried): a step told of something else was built on the
capture kept from the drag's start, and the picture snapped back to where the drag began (the user, 2026-12-05)."""
import ast
import unittest
from pathlib import Path
from types import SimpleNamespace

PANEL = Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python/moonray_modo/panel.py'


def method(name):
    tree = ast.parse(PANEL.read_text(encoding='utf-8'))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            namespace = {}
            exec(compile(ast.Module(body=[node], type_ignores=[]), str(PANEL), 'exec'), namespace)
            return namespace[name]
    raise AssertionError(name + ' not found')


class DragCameraCarried(unittest.TestCase):
    def test_kept_through_the_drag_and_dropped_at_release(self):
        carried = method('_drag_carried')
        panel = SimpleNamespace()
        self.assertEqual(carried(panel, True, set()), set())          # pressed, nothing moved yet
        self.assertEqual(carried(panel, True, {'cam'}), {'cam'})      # the poll finds the camera moved
        self.assertEqual(carried(panel, True, set()), {'cam'})        # a step told of something else: still carried
        self.assertEqual(carried(panel, False, set()), set())         # let go: Modo has the camera's place now
        self.assertEqual(carried(panel, True, set()), set())          # the next drag starts afresh

    def test_both_drag_paths_use_it(self):
        text = PANEL.read_text(encoding='utf-8')
        self.assertEqual(text.count('carried=self._drag_carried(held,polled)'), 2)
        self.assertEqual(text.count("camera_moved=bool(carried),camera_matrix=getattr(self,'_camera_place',None) if carried else None"), 2)
        self.assertIn('camera_alone=fast is not None and not others and bool(carried)', text)


class StartPlaceNotTaken(unittest.TestCase):
    """Mid-drag, with no viewport found looking from elsewhere on a tick, the camera stays where it was last seen, not
    at the camera item's place (where the drag began: Modo moves the item only at the release)."""
    def test_fallback_keeps_the_last_place(self):
        text = PANEL.read_text(encoding='utf-8')
        self.assertIn("if near(item,getattr(self,'_camera_item',None)):matrix=before[1]", text)
        self.assertIn("self._camera_item=matrix", text)


class ReadTheUsualWayCarried(unittest.TestCase):
    """A held drag's step read the usual way (move_only refused it: a dicing camera, something else moved) carries the
    dragged camera too: read from Modo's camera item, it went back to where the drag began (the user, 2026-12-07)."""
    def carry(self, scene, refuse=False):
        import sys
        import types
        calls = []

        def move_only(modo_scene, snapshot, identities, camera_moved=False, loose=(), camera_matrix=None, watched=None):
            calls.append((snapshot.get('dicing_camera'), identities, camera_moved, camera_matrix, watched))
            return None if refuse else dict(snapshot, camera=dict(snapshot['camera'], matrix=list(camera_matrix)))
        package = types.ModuleType('moonray_modo')
        package.__path__ = []
        fakes = {'modo': types.SimpleNamespace(Scene=lambda: None), 'moonray_modo': package,
                 'moonray_modo.incremental': types.SimpleNamespace(move_only=move_only)}
        package.incremental = fakes['moonray_modo.incremental']
        kept = {name: sys.modules.get(name) for name in fakes}
        sys.modules.update(fakes)
        try:
            namespace = {'__package__': 'moonray_modo', '__name__': 'moonray_modo.panel'}
            tree = ast.parse(PANEL.read_text(encoding='utf-8'))
            node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == '_carry_camera')
            exec(compile(ast.Module(body=[node], type_ignores=[]), str(PANEL), 'exec'), namespace)
            panel = SimpleNamespace(_camera_place=[9.0] * 16, _geometry_cache=None)
            return namespace['_carry_camera'](panel, scene, {'cam'}), calls
        finally:
            for name, module in kept.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module

    def test_the_camera_goes_where_the_drag_brought_it(self):
        scene = {'camera': {'identity': 'cam', 'matrix': [1.0] * 16}, 'dicing_camera': {'matrix': [2.0] * 16}}
        result, calls = self.carry(scene)
        self.assertEqual(result['camera']['matrix'], [9.0] * 16)
        self.assertEqual(result['dicing_camera'], {'matrix': [2.0] * 16})   # the scene's dicing camera as read
        self.assertEqual(calls, [(None, [], True, [9.0] * 16, 'cam')])      # not refused for it

    def test_kept_as_read_where_it_cannot_be_moved(self):
        scene = {'camera': {'identity': 'cam', 'matrix': [1.0] * 16}}
        result, _ = self.carry(scene, refuse=True)
        self.assertIs(result, scene)

    def test_both_paths_carry_it(self):
        text = PANEL.read_text(encoding='utf-8')
        self.assertIn('if held and (ipr or xdrag) and carried:scene=self._carry_camera(scene,carried)', text)
        self.assertIn('if held and carried:scene=self._carry_camera(scene,carried)', text)


class ReleaseCarried(unittest.TestCase):
    """The release of a camera drag read before Modo has moved the camera item keeps where the drag left the camera (the
    user, 2026-12-07: "it happens on release after camera dragging"); once Modo has moved the item, the item is read."""
    START, END = [1.0] * 16, [9.0] * 16

    def release(self, item):
        import sys
        import types
        package = types.ModuleType('moonray_modo')
        package.__path__ = []
        camera = object()
        fakes = {'modo': types.SimpleNamespace(Scene=lambda: types.SimpleNamespace(item=lambda identity: camera)),
                 'moonray_modo': package,
                 'moonray_modo.host': types.SimpleNamespace(world_matrix=lambda held: list(item))}
        package.host = fakes['moonray_modo.host']
        kept = {name: sys.modules.get(name) for name in fakes}
        sys.modules.update(fakes)
        try:
            namespace = {'__package__': 'moonray_modo', '__name__': 'moonray_modo.panel'}
            tree = ast.parse(PANEL.read_text(encoding='utf-8'))
            nodes = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name in ('_carry_release', '_drag_carried')]
            exec(compile(ast.Module(body=nodes, type_ignores=[]), str(PANEL), 'exec'), namespace)
            carried = []
            panel = SimpleNamespace(_camera_item=list(self.START), _camera_place=list(self.END),
                                    _carry_camera=lambda scene, cams, place: carried.append((cams, place)) or dict(scene, camera='carried'))
            namespace['_drag_carried'](panel, True, {'cam'})      # a step of the drag moved the camera
            # The watch between drags (_camera_watch) runs as the mouse comes up, before Modo has moved the camera item:
            # it takes the item's place, where the drag began (the user's log, 2026-12-07).
            panel._camera_place = list(self.START)
            namespace['_drag_carried'](panel, False, set())       # let go
            first = namespace['_carry_release'](panel, {'camera': 'read'})
            second = namespace['_carry_release'](panel, {'camera': 'read'})
            return first, second, carried
        finally:
            for name, module in kept.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module

    def test_modo_not_caught_up_the_drag_place_is_kept(self):
        first, second, carried = self.release(self.START)
        self.assertEqual(first['camera'], 'carried')
        # Where the drag's last step put the camera, not the place the watch took back at the release.
        self.assertEqual(carried, [({'cam'}, self.END)])
        self.assertEqual(second['camera'], 'read')          # once only

    def test_modo_moved_the_item_it_is_read(self):
        first, _, carried = self.release(self.END)
        self.assertEqual(first['camera'], 'read')
        self.assertEqual(carried, [])

    def test_the_release_uses_it(self):
        self.assertIn('if not held and released and ipr:scene=self._carry_release(scene)', PANEL.read_text(encoding='utf-8'))


class ReleasedAsRheaDoes(unittest.TestCase):
    """MoonLightIPR's release of a followed drag goes as XPU2 RT's (Rhea's): the last step sampled to the end, made new
    by move_only where Modo told of a move, not the scene read again (the user, 2026-12-07)."""
    def test_release_sends_the_last_step(self):
        text = PANEL.read_text(encoding='utf-8')
        begins = "if (ipr and (released and getattr(self,'_drag_scene',None) is not None or poses and not held) and not full and not changed"
        branch = text[text.index(begins):]
        branch = branch[:branch.index('blurred=False;moving=False;first=None')]
        self.assertIn('else:step=self._drag_scene', branch)
        self.assertIn('step=move_only(modo.Scene(),self._kept_capture,list(items)', branch)
        self.assertIn('self._submit(step,digest=self._digest(step,timeless=True))', branch)
        self.assertIn('self._drag_held=False', branch)
        # Before the scene is read at the shutter's ends.
        self.assertLess(text.index(begins), text.index('if not held and self._preview_blurred():'))


class SettleWithMotionBlur(unittest.TestCase):
    """A camera drag of a scene with motion blur no longer reads the camera again at its release: the reading at the frame
    takes the camera where the drag's last step sent it before its settle check (the mosquito scene stalled 12 s)."""
    def test_camera_brought_to_the_last_step_before_the_check(self):
        text = PANEL.read_text(encoding='utf-8')
        branch = text[text.index("if kept.get('motion_steps'):"):]
        branch = branch[:branch.index("found=out_of_place(modo.Scene(),cache")]
        self.assertIn("cache['camera']=dict(held,matrix=list(sent['matrix']))", branch)


if __name__ == '__main__':
    unittest.main()

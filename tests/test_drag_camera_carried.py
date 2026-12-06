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

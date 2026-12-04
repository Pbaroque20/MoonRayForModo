# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A drag through a MoonRay camera item (one chosen to render through, entities.render_camera) moves the picture as a
drag through the Modo camera does: every engine writes such a camera from its own record, which a drag's step
(incremental.move_only) left where the drag began until the mouse was let go (the user, 2026-11-29: "drags other
than the modo camera doesn't work, such as the moonray ones")."""
import pathlib
import sys
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
_lxu = types.ModuleType('lxu')
_lxu.utils = types.ModuleType('lxu.utils')
_stubs = {'lx': types.ModuleType('lx'), 'lxu': _lxu, 'lxu.utils': _lxu.utils, 'lxifc': types.ModuleType('lxifc'),
          'modo': types.ModuleType('modo')}
with mock.patch.dict(sys.modules, {name: module for name, module in _stubs.items() if name not in sys.modules}):
    from moonray_modo import entities, host, incremental, rdla  # noqa: E402

BEGAN = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 1.6, 5, 1]
MOVED = [0, 0, -1, 0, 0, 1, 0, 0, 1, 0, 0, 0, 2, 1.6, 5, 1]   # turned a quarter about Y, moved along X


def camera_item(kind='PerspectiveCamera', **extra):
    return dict({'identity': 'mrcam', 'name': 'MoonRay camera', 'class': kind, 'matrix': list(BEGAN),
                 'parameters': {'modo_render_camera': True}}, **extra)


def delta(scene):
    """rdla.camera_delta with this file's entities module (patched here), not one imported anew."""
    # rdla's `from . import entities` resolves through the package's attribute, which another test may have set anew.
    with mock.patch.dict(sys.modules, {'moonray_modo.entities': entities}), \
            mock.patch.object(sys.modules['moonray_modo'], 'entities', entities, create=True):
        return rdla.camera_delta(scene)


def step(snapshot):
    with mock.patch.dict(sys.modules, dict(_stubs, **{'moonray_modo.host': host})):
        return incremental.move_only(None, snapshot, [], camera_moved=True, camera_matrix=MOVED)


class MoonRayCameraDrag(unittest.TestCase):
    def snapshot(self, entity):
        return {'camera': {'identity': 'mrcam', 'matrix': list(BEGAN)}, 'entities': [entity], 'meshes': []}

    def test_the_camera_item_goes_where_the_drag_takes_it(self):
        for kind in ('PerspectiveCamera', 'TiltShiftCamera', 'OrthographicCamera', 'FisheyeCamera'):
            snapshot = self.snapshot(camera_item(kind))
            moved = step(snapshot)
            self.assertIsNotNone(moved, incremental.REFUSED)
            (entity,) = moved['entities']
            self.assertEqual(entity['matrix'], MOVED, kind)
            self.assertEqual(moved['camera']['matrix'], MOVED)
            self.assertEqual(snapshot['entities'][0]['matrix'], BEGAN)   # the scene sent last is kept

    def test_every_engine_sees_it_moved(self):
        moved = step(self.snapshot(camera_item()))
        # MoonRay's scene and XPU2's whole scene (rdla.scene_text, entities.camera_lines)...
        lines = '\n'.join(entities.camera_lines(moved, entities.render_camera(moved)))
        self.assertIn(rdla.matrix(MOVED), lines)
        self.assertNotIn(rdla.matrix(BEGAN), lines)
        # ...XPU2 RT's step, its place alone, as a Modo camera's is...
        edit = delta(moved)
        self.assertTrue(edit.startswith('PerspectiveCamera("/modo/camera")'), edit)
        self.assertIn(rdla.matrix(MOVED), edit)
        # ...and MoonLightIPR's view through it.
        entity = entities.render_camera(moved)
        view = entities.camera_view(moved['camera'], entity, entity['matrix'], lambda what: None)
        self.assertEqual(view['matrix'], MOVED)

    def test_blurred_it_is_shown_sharp_at_its_new_place(self):
        moved = step(self.snapshot(camera_item(matrix_close=list(BEGAN))))
        (entity,) = moved['entities']
        self.assertEqual(entity['matrix_close'], MOVED)
        self.assertIn('blur(%s, %s)' % ((rdla.matrix(MOVED),) * 2), delta(moved))

    def test_a_tilt_shift_camera_without_its_override_steps_as_the_perspective_one_it_renders_as(self):
        moved = step(self.snapshot(camera_item('TiltShiftCamera')))
        with mock.patch.object(entities, 'tilt_shift', return_value=False):
            self.assertTrue(delta(moved).startswith('PerspectiveCamera("/modo/camera")'))
        with mock.patch.object(entities, 'tilt_shift', return_value=True):
            self.assertTrue(delta(moved).startswith('TiltShiftCamera("/modo/camera")'))

    def test_a_bake_camera_is_left_to_the_whole_scene(self):
        moved = step(self.snapshot(camera_item('BakeCamera')))
        self.assertIsNone(delta(moved))

    def test_a_camera_chosen_to_render_through_moves_and_the_modo_camera_stays(self):
        """The usual case: the MoonRay camera picked in the preview's camera list (camera_choice), the scene's camera
        Modo's render camera, whose id it does not share. The viewport navigated through it (the panel's _camera_moved,
        watched) moves its record; its place went on the Modo camera's before, and nothing moved (the user, 2026-11-29:
        "the moonray camera drag doesn't work")."""
        snapshot = {'camera': {'identity': 'modocam', 'matrix': list(BEGAN)}, 'entities': [camera_item()], 'meshes': []}
        with mock.patch.dict(sys.modules, dict(_stubs, **{'moonray_modo.host': host})):
            moved = incremental.move_only(None, snapshot, [], camera_moved=True, camera_matrix=MOVED, watched='mrcam')
        self.assertIsNotNone(moved, incremental.REFUSED)
        self.assertEqual(moved['entities'][0]['matrix'], MOVED)
        self.assertEqual(moved['camera']['matrix'], BEGAN)
        lines = '\n'.join(entities.camera_lines(moved, entities.render_camera(moved)))
        self.assertIn(rdla.matrix(MOVED), lines)
        edit = delta(moved)
        self.assertTrue(edit.startswith('PerspectiveCamera("/modo/camera")'), edit)
        self.assertIn(rdla.matrix(MOVED), edit)
        entity = entities.render_camera(moved)
        self.assertEqual(entities.camera_view(moved['camera'], entity, entity['matrix'], lambda what: None)['matrix'], MOVED)

    def test_a_camera_navigated_that_is_not_in_the_scene_sent_is_read_the_usual_way(self):
        snapshot = {'camera': {'identity': 'modocam', 'matrix': list(BEGAN)}, 'entities': [], 'meshes': []}
        with mock.patch.dict(sys.modules, dict(_stubs, **{'moonray_modo.host': host})):
            self.assertIsNone(incremental.move_only(None, snapshot, [], camera_moved=True, camera_matrix=MOVED, watched='mrcam'))

    def test_a_camera_item_not_rendered_through_is_left_alone(self):
        other = dict(camera_item(), identity='other', parameters={})
        snapshot = {'camera': {'identity': 'mrcam', 'matrix': list(BEGAN)}, 'entities': [camera_item(), other], 'meshes': []}
        moved = step(snapshot)
        self.assertEqual([e['matrix'] for e in moved['entities']], [MOVED, BEGAN])


if __name__ == '__main__':
    unittest.main()

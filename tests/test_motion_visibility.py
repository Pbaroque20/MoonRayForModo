# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Motion blur with a mesh whose visibility flags differ at an end of the shutter: the frame's flags are kept, with a
notice, rather than the render refused (a tester, 2026-11-29: "Render unavailable: Motion blur cannot change visibility:
mesh262|evaluated_material_3|0" starting realtime after a Render Animation). A material that changes is still refused."""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo.motion import apply_motion, IDENTITY


def placed(x):
    matrix = list(IDENTITY)
    matrix[12] = x
    return matrix


def scene(x, visibility, material='glass'):
    return {'camera': {'identity': 'cam', 'matrix': list(IDENTITY), 'focal_mm': 50},
            'meshes': [{'identity': 'crystal', 'name': 'mesh262', 'faces': [[0, 1, 2]], 'vertices': [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
                        'material': material, 'matrix': placed(x), 'visibility': list(visibility)}],
            'lights': []}


class VisibilityThroughTheShutter(unittest.TestCase):
    def test_a_stale_frame_takes_the_shutters_flags(self):
        # Realtime's kept reading for the frame older than the shutter's two (which agree): theirs are taken.
        frame = scene(0.0, [True] * 5 + [False])
        apply_motion(frame, scene(-0.1, [True] * 6), scene(0.1, [True] * 6), [-.25, .25])
        mesh = frame['meshes'][0]
        self.assertEqual(mesh['visibility'], [True] * 6)
        self.assertEqual(mesh['matrix_close'][12], 0.1)
        self.assertTrue(any('read again from the shutter' in w for w in frame['warnings']))

    def test_flags_that_change_through_the_shutter_are_the_frames(self):
        frame = scene(0.0, [True] * 6)
        apply_motion(frame, scene(-0.1, [True] * 5 + [False]), scene(0.1, [True] * 6), [-.25, .25])
        self.assertEqual(frame['meshes'][0]['visibility'], [True] * 6)
        self.assertTrue(any('seen by changes during the shutter' in w for w in frame['warnings']))

    def test_the_same_flags_say_nothing(self):
        frame = scene(0.0, [True] * 6)
        apply_motion(frame, scene(-0.1, [True] * 6), scene(0.1, [True] * 6), [-.25, .25])
        self.assertFalse(any('seen by' in w for w in frame.get('warnings', [])))

    def test_a_changing_material_is_still_refused(self):
        frame = scene(0.0, [True] * 6)
        with self.assertRaises(ValueError):
            apply_motion(frame, scene(-0.1, [True] * 6, 'paint'), scene(0.1, [True] * 6), [-.25, .25])


if __name__ == '__main__':
    unittest.main()

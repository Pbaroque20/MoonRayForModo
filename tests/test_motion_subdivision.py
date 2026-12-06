# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Motion blur with a mesh whose subdivision differs at an end of the shutter: where both ends agree, theirs are taken
(the reading kept for the frame was older); where they do not, the frame's; a notice either way, the render not refused
(a user's mosquito scene, 2026-12-05: "Render unavailable: Motion blur cannot change subdivision_level: mesh016|True|...").
MoonLightIPR reads every scene with the shutter's ends, blur on or off, so this refused realtime too."""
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


def scene(x, level, subdivided=True, material='chitin'):
    return {'camera': {'identity': 'cam', 'matrix': list(IDENTITY), 'focal_mm': 50},
            'meshes': [{'identity': 'mesh016|True|0', 'name': 'mesh016', 'faces': [[0, 1, 2, 3]],
                        'vertices': [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], 'material': material, 'matrix': placed(x),
                        'visibility': [True] * 6, 'subdivision': subdivided, 'subdivision_level': level}],
            'lights': []}


class SubdivisionThroughTheShutter(unittest.TestCase):
    def test_a_stale_frame_takes_the_shutters_level(self):
        frame = scene(0.0, 2)
        apply_motion(frame, scene(-0.1, 3), scene(0.1, 3), [-.25, .25])
        mesh = frame['meshes'][0]
        self.assertEqual(mesh['subdivision_level'], 3)
        self.assertEqual(mesh['matrix_close'][12], 0.1)
        self.assertTrue(any('subdivision read again from the shutter' in w for w in frame['warnings']))

    def test_a_level_that_changes_through_the_shutter_is_the_frames(self):
        frame = scene(0.0, 2)
        apply_motion(frame, scene(-0.1, 3), scene(0.1, 2), [-.25, .25])
        self.assertEqual(frame['meshes'][0]['subdivision_level'], 2)
        self.assertTrue(any('subdivision changes during the shutter' in w for w in frame['warnings']))

    def test_subdivision_switched_on_in_the_shutters_readings(self):
        frame = scene(0.0, 2, subdivided=False)
        apply_motion(frame, scene(-0.1, 2), scene(0.1, 2), [-.25, .25])
        self.assertIs(frame['meshes'][0]['subdivision'], True)

    def test_the_same_level_says_nothing(self):
        frame = scene(0.0, 2)
        apply_motion(frame, scene(-0.1, 2), scene(0.1, 2), [-.25, .25])
        self.assertFalse(any('subdivision' in w for w in frame.get('warnings', [])))

    def test_a_changing_material_is_still_refused(self):
        frame = scene(0.0, 2)
        with self.assertRaises(ValueError):
            apply_motion(frame, scene(-0.1, 2, material='glass'), scene(0.1, 2), [-.25, .25])


if __name__ == '__main__':
    unittest.main()

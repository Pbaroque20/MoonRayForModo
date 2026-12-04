# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Motion blur on strands and points with no IDs (motion.apply_motion, policy 'auto'): Modo's fur, made the same way at
every moment, is followed by its order; where the counts change it renders still with a notice, as the preview does.
A render with fur and motion blur stopped with "Strict point/strand motion requires persistent IDs" before (the
animation soak, 2026-11-30). An explicit 'strict' policy still refuses."""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'kit', 'MoonRayForModo', 'python'))
from moonray_modo import motion, rdla  # noqa: E402


def scene(shift=0.0, strands=2):
    curves = {'kind': 'curves', 'identity': 'fur', 'name': 'Fur', 'counts': [2] * strands,
              'vertices': [[k + shift, y, 0.0] for k in range(strands) for y in (0.0, 1.0)], 'matrix': list(rdla.IDENTITY)}
    return {'camera': {'identity': 'camera', 'matrix': list(rdla.IDENTITY), 'focal_mm': 50, 'film_mm': 36},
            'materials': {'': {'color': [.5, .5, .5]}}, 'lights': [], 'fps': 24, 'meshes': [], 'extra_geometry': [curves]}


class StrandsWithoutIds(unittest.TestCase):
    def test_same_layout_followed_by_order(self):
        center, first, last = scene(), scene(-0.1), scene(0.1)
        motion.apply_motion(center, first, last, [-.25, .25])
        fur = center['extra_geometry'][0]
        self.assertEqual(fur['vertices'][0], [-0.1, 0.0, 0.0])
        self.assertEqual(fur['vertices_close'][0], [0.1, 0.0, 0.0])

    def test_changed_counts_render_still_with_a_notice(self):
        center, first, last = scene(), scene(-0.1), scene(0.1, strands=3)
        motion.apply_motion(center, first, last, [-.25, .25])
        fur = center['extra_geometry'][0]
        self.assertNotIn('vertices_close', fur)
        self.assertTrue(any('render still' in w for w in center['warnings']))

    def test_strict_still_refuses(self):
        center, first, last = scene(), scene(-0.1), scene(0.1)
        center['motion_policies'] = {'fur': 'strict'}
        with self.assertRaises(ValueError):
            motion.apply_motion(copy.deepcopy(center), first, last, [-.25, .25])


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Solid procedurals' rows keep a surface lying on a whole plane of the pattern (a floor at y = 0) to one side of it
(procedurals.steady): MoonRay meets such a floor a few millionths above or below 0, by its ray, and Plaid, Shingles and
Display Counter came out grainy in MoonRay alone (the materials soak, round 9b, all three MoonRay modes)."""
import math
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'kit' / 'MoonRayForModo' / 'python'))
from moonray_modo import procedurals  # noqa: E402

IDENTITY = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0]]


class SteadyRows(unittest.TestCase):
    def test_each_offset_moves_by_the_same_small_amount(self):
        moved = procedurals.steady(IDENTITY)
        for before, after in zip(IDENTITY, moved):
            self.assertEqual(before[:3], after[:3])
            self.assertAlmostEqual(after[3] - before[3], procedurals.STEADY)
        self.assertLess(procedurals.STEADY, 1e-3)    # no visible move in any pattern

    def test_a_floor_at_0_lands_on_one_side_whatever_the_ray_error(self):
        moved = procedurals.steady(IDENTITY)
        sides = set()
        for error in (-3e-6, -1e-7, 0.0, 1e-7, 3e-6):
            y = sum(moved[1][k] * p for k, p in enumerate((0.25, error, 0.5))) + moved[1][3]
            sides.add(math.floor(y))
        self.assertEqual(sides, {0})


if __name__ == '__main__':
    unittest.main()

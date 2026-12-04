# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""EasyGrad's cusps in their own order, as Modo reads them (its render of the processing suite, 2026-12-02): the first two
neighbours whose span holds the value blend it, a pair running backwards holds nothing, below the first cusp is the first
colour. The kit sorted them, which put a moved cusp's colour between the others. No Modo."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import procedurals as P  # noqa: E402

COLOURS = [[0, 0, 0], [0, 0, 1], [0, 1, 0], [0, 1, 1], [1, 0, 0], [1, 0, 1], [1, 1, 0], [1, 1, 1]]
DEFAULT = [0, .15, .3, .45, .6, .75, .9, 1]


def stops(positions):
    return [(p, c, 1.0) for p, c in zip(positions, COLOURS)]


def ramp_at(positions, colors, v):
    if v <= positions[0]:
        return colors[0]
    for a, b, ca, cb in zip(positions, positions[1:], colors, colors[1:]):
        if a <= v <= b:
            t = (v - a) / (b - a)
            return [x + (y - x) * t for x, y in zip(ca, cb)]
    return colors[-1]


class Cusps(unittest.TestCase):
    def close(self, a, b):
        for x, y in zip(a, b):
            self.assertAlmostEqual(x, y, places=2)

    def test_default_order_is_the_plain_ramp(self):
        self.close(P.easygrad_at(stops(DEFAULT), 0.577)[0], [0.847, 0.153, 0.153])

    def test_a_cusp_moved_back_is_skipped_by_values_above_it(self):
        moved = list(DEFAULT); moved[4] = 0.3   # Cusp5 (red) to 0.3: Modo gave the light grey (1, 0, 0.614)
        self.close(P.easygrad_at(stops(moved), 0.577)[0], [1.0, 0.0, 0.615])
        self.close(P.easygrad_at(stops(moved), 0.045)[0], [0.0, 0.0, 0.3])

    def test_below_the_first_cusp_is_the_first_colour(self):
        moved = list(DEFAULT); moved[0] = 0.5   # Cusp1 (black) to 0.5: Modo gave the dark grey black, the light as before
        self.close(P.easygrad_at(stops(moved), 0.045)[0], [0, 0, 0])
        self.close(P.easygrad_at(stops(moved), 0.577)[0], [0.847, 0.153, 0.153])
        # Under Cusp1, where later cusps' spans lie (Cusps 3-4 at 0.3-0.45): still the first colour, as Modo drew it.
        self.close(P.easygrad_at(stops(moved), 0.4)[0], [0, 0, 0])

    def test_the_ramp_draws_the_same(self):
        moved = list(DEFAULT); moved[4] = 0.3
        positions, colors, _ = P.easygrad_ramp(stops(moved))
        self.assertEqual(positions, sorted(positions))
        for v in (0.05, 0.229, 0.4, 0.577, 0.8, 0.95):
            self.close(ramp_at(positions, colors, v), P.easygrad_at(stops(moved), v)[0])


if __name__ == '__main__':
    unittest.main()

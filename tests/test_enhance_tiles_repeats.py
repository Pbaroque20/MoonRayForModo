# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Enhance: Modo's Tiles as Modo lays them (Modo's own pictures on a wall, tools/probe_cl_rjj_reference.py, 2026-12-01):
X Repeats and Y Repeats tiles to the locator's unit across and up (24 and 12 by default; the kit's were 5-10x too
coarse without), and each tile's own value (Distrib) only with Regions on."""
import pathlib
import sys
import types
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'kit' / 'MoonRayForModo' / 'python'))
from moonray_modo import procedurals  # noqa: E402

IDENTITY = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]


def read(channels, kind='val.Tiles_Bricks.RJJ'):
    layer = types.SimpleNamespace(type=kind)
    channel = lambda item, name, default=None: channels.get(name, default)
    color = lambda item, name, default: list(default)
    return procedurals.enhance(layer, channel, color, True, IDENTITY)


class TilesRepeats(unittest.TestCase):
    def test_the_repeats_scale_across_and_up(self):
        rows = read({'XRepeats': 24.0, 'YRepeats': 12.0})['rows']
        self.assertAlmostEqual(rows[0][0], 24.0)
        self.assertAlmostEqual(rows[1][1], 12.0)
        self.assertAlmostEqual(rows[2][2], 1.0)

    def test_distrib_only_with_regions(self):
        names = procedurals.ENHANCE['val.Tiles_Bricks.RJJ'][2]
        at = names.index('Distrib')
        self.assertEqual(read({'Distrib': 0.7, 'Regions': 0})['settings'][at], 0.0)
        self.assertAlmostEqual(read({'Distrib': 0.7, 'Regions': 1})['settings'][at], 0.7)

    def test_distrib_fades_diamond_deck_and_rounded_tile(self):
        # Modo draws them black at Distrib 0 (2026-12-02): their Fore colour fades to the Back one.
        for kind in ('val.Tiles_DiamondDeck.RJJ', 'val.Tiles_RoundedTile.RJJ'):
            self.assertEqual(read({'Distrib': 0.0, 'Regions': 0}, kind)['color1'], [0.0, 0.0, 0.0])
            self.assertEqual(read({'Distrib': 0.25, 'Regions': 0}, kind)['color1'], [0.25, 0.25, 0.25])
            self.assertEqual(list(read({'Distrib': 1.0, 'Regions': 0}, kind)['color1']), [1.0, 1.0, 1.0])
        self.assertEqual(list(read({'Distrib': 0.0, 'Regions': 0})['color1']), [1.0, 1.0, 1.0])

    def test_other_families_are_not_scaled(self):
        rows = read({'XRepeats': 24.0}, 'val.Geometric_Linear.RJJ')['rows']
        self.assertAlmostEqual(rows[0][0], 1.0)


if __name__ == '__main__':
    unittest.main()

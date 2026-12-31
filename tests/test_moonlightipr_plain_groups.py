# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A Shader Tree group that hands on what it holds as it is (laid on normally, whole, neither inverted nor masked) is no group to
MoonLightIPR's materials: the constants in it are worked out as the material is packed. Every material of a car that sits in such groups had 19
to 22 rows to work out at each hit, and a constant dissolve of nothing that had every ray ask whether the surface is there."""
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import moonlightipr_materials as mm  # noqa: E402

BASE = {'color': [.8, .1, .05], 'raw_color': [.8, .1, .05], 'roughness': .3, 'metallic': 0, 'specular': [.04] * 3, 'standard_material': True}
OUTER, INNER = {'id': 'g1', 'blend': 'normal', 'opacity': 1.0}, {'id': 'g2', 'blend': 'normal', 'opacity': 1}


def compiled(groups, layers=(), **material):
    """A material in groups, as a stack of one row: (its rows on the card as (channel, flags), its colour and roughness)."""
    row = dict(BASE, base_layer_id='base', material_groups=groups, layers=[dict(layer) for layer in layers], **material)
    compiler = mm.Compiler()
    record = compiler.material(dict(row, material_stack=[row]), 'paint')
    channels = [struct.unpack_from('<3I', held) for held in compiler.layers]
    return [(channel, flags) for channel, _, flags in channels], [round(v, 5) for v in struct.unpack_from('<5f', record)]


class PlainGroups(unittest.TestCase):
    def test_what_is_in_them_is_worked_out_ahead(self):
        rows, start = compiled([OUTER, INNER])
        self.assertEqual(rows, [])
        self.assertEqual((rows, start), compiled([]))
        self.assertEqual(start[:3], [.8, .1, .05])

    def test_a_group_that_changes_what_it_holds_stays(self):
        for what, group in {'half of it': dict(OUTER, opacity=.5), 'multiplied': dict(OUTER, blend='multiply'), 'inverted': dict(OUTER, invert=True)}.items():
            with self.subTest(what):
                rows, _ = compiled([group, INNER])
                # The one that matters alone: the one inside it is no group.
                self.assertEqual([channel for channel, _ in rows if channel in (mm.LAYER_GROUP_BEGIN, mm.LAYER_GROUP_END)],
                                 [mm.LAYER_GROUP_BEGIN, mm.LAYER_GROUP_END])

    def test_a_masked_group_stays(self):
        mask = {'kind': 'constant', 'effect': 'groupMask', 'value': [.25] * 3, 'groups': [OUTER], 'absolute_groups': [OUTER]}
        self.assertIn(mm.LAYER_GROUP_BEGIN, [channel for channel, _ in compiled([OUTER], [mask])[0]])
        self.assertEqual(mm.plain_groups([dict(mask), {'effect': 'diffCol', 'groups': [OUTER, INNER]}]), {'g2'})
        self.assertEqual(mm.plain_groups([{'effect': 'layerMask', 'mask_target': 'g1'}, {'effect': 'diffCol', 'groups': [OUTER, INNER]}]), {'g2'})
        # One that is whole on one row and not on another is not told apart by its name: it stays.
        self.assertEqual(mm.plain_groups([{'effect': 'diffCol', 'groups': [OUTER]}, {'effect': 'rough', 'groups': [dict(OUTER, opacity=.5)]}]), set())

    def test_a_gradient_keeps_the_channel_it_reads_and_no_other(self):
        ramp = {'positions': [0, 1], 'values': [[0, 0, 0], [1, 1, 1]], 'input': 'rough'}
        by_roughness = {'kind': 'gradient', 'effect': 'metallic', 'gradient': ramp, 'groups': [], 'opacity': 1.0}
        rows, start = compiled([OUTER], [by_roughness])
        channels = [channel for channel, _ in rows]
        # Its roughness is a row still, for the gradient to read where it stands; its colour is not.
        self.assertIn(mm.CHANNELS['rough'], channels)
        self.assertNotIn(mm.CHANNELS['diffCol'], channels)
        self.assertEqual(start[:3], [.8, .1, .05])


if __name__ == '__main__':
    unittest.main()

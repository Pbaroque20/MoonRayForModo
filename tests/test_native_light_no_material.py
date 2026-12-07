# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A MoonRay light made a Modo light by Change Type has no light material (an older scene opened again): its colour is
the MoonRay colour it still carries, not white (entities.modo_light_values). The user, 2026-12-07: the coffee maker of
MoonRay's examples, saved with 0.6 and opened again, had its lights of colour 2 at half their strength."""
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for name in ('lx', 'lxu', 'lxifc', 'modo', 'lxu.command', 'lxu.select', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
from moonray_modo import entities  # noqa: E402


def reader(channels):
    def read(channel):
        if channel not in channels:
            return None
        return channels[channel]
    return read


class NoLightMaterial(unittest.TestCase):
    def colour_channel(self):
        return next(channel for key, channel, _, _, _ in entities.channels('RectLight') if key == 'color')

    def test_the_moonray_colour_is_kept(self):
        held = self.colour_channel()
        values = entities.modo_light_values('RectLight', reader({'radiance': 1.0, 'width': 0.4, 'height': 0.4, 'visCam': 1,
                                                                 held + '.R': 2.0, held + '.G': 2.0, held + '.B': 2.0}))
        self.assertEqual(values['color'], [2.0, 2.0, 2.0])

    def test_a_light_material_still_drives_it(self):
        held = self.colour_channel()
        material = entities.MATERIAL + 'lightCol.'
        values = entities.modo_light_values('RectLight', reader({'radiance': 1.0, 'width': 0.4, 'height': 0.4, material + 'R': 0.5,
                                                                 material + 'G': 0.25, material + 'B': 1.0,
                                                                 held + '.R': 2.0, held + '.G': 2.0, held + '.B': 2.0}))
        self.assertEqual(values['color'], [0.5, 0.25, 1.0])

    def test_every_kind_driven_by_the_modo_light(self):
        # Every MoonRay light whose colour is the Modo light's (MODO_LOOK): rect, disk, sphere, spot, distant.
        for name in entities.MODO_LOOK:
            with self.subTest(name):
                held = next(channel for key, channel, _, _, _ in entities.channels(name) if key == 'color')
                values = entities.modo_light_values(name, reader({'radiance': 1.0, 'width': 0.4, 'height': 0.4, 'radius': 0.2,
                                                                  held + '.R': 2.0, held + '.G': 3.0, held + '.B': 4.0}))
                self.assertEqual(values['color'], [2.0, 3.0, 4.0])

    def test_white_with_neither(self):
        values = entities.modo_light_values('RectLight', reader({'radiance': 1.0, 'width': 0.4, 'height': 0.4}))
        self.assertEqual(values['color'], [1.0, 1.0, 1.0])


if __name__ == '__main__':
    unittest.main()

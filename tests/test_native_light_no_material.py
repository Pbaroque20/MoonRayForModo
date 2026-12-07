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

    def test_a_light_without_one_is_given_one(self):
        """give_light_material: a lightMaterial made under the light, its Light Colour the MoonRay colour it carries."""
        made = []

        class Channel:
            def __init__(self, store, key):
                self.store, self.key = store, key

            def get(self):
                return self.store[self.key]

            def set(self, value):
                self.store[self.key] = value

        class Item:
            def __init__(self, kind, values=None):
                self.type, self.values, self.kids, self.parent = kind, dict(values or {}), [], None

            def children(self):
                return list(self.kids)

            def channel(self, name):
                return Channel(self.values, name)

            def setParent(self, parent):
                self.parent = parent
                parent.kids.append(self)

        class Scene:
            def addItem(self, kind):
                made.append(Item(kind))
                return made[-1]

        held = self.colour_channel()
        light = Item('areaLight', {held + '.R': 2.0, held + '.G': 2.0, held + '.B': 2.0})
        modo = sys.modules['modo']
        kept = getattr(modo, 'Scene', None)
        modo.Scene = Scene
        try:
            material = entities.give_light_material(light, 'RectLight')
            self.assertIs(entities.light_material(light), material)
            self.assertEqual(material.type, 'lightMaterial')
            self.assertEqual([material.values['lightCol.' + a] for a in 'RGB'], [2.0, 2.0, 2.0])
            # Once there, it is kept: no second one.
            self.assertIs(entities.give_light_material(light, 'RectLight', [0.1, 0.1, 0.1]), material)
            self.assertEqual(len(made), 1)
            # A colour given wins over the one the light carries.
            other = Item('areaLight', {held + '.R': 2.0, held + '.G': 2.0, held + '.B': 2.0})
            given = entities.give_light_material(other, 'RectLight', [0.5, 0.25, 1.0])
            self.assertEqual([given.values['lightCol.' + a] for a in 'RGB'], [0.5, 0.25, 1.0])
        finally:
            if kept is None:
                del modo.Scene
            else:
                modo.Scene = kept

    def test_the_scene_opening_repairs_them(self):
        text = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_entities.py').read_text(encoding='utf-8')
        self.assertIn("if entities.lacking_light_material(modo.Scene()):lx.eval('moonray.light.materials')", text)
        self.assertIn("lx.bless(LightMaterials,'moonray.light.materials')", text)

    def test_white_with_neither(self):
        values = entities.modo_light_values('RectLight', reader({'radiance': 1.0, 'width': 0.4, 'height': 0.4}))
        self.assertEqual(values['color'], [1.0, 1.0, 1.0])


if __name__ == '__main__':
    unittest.main()

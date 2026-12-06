# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay lights made Modo lights (entities.NATIVE_LIGHTS), as MoonRay cameras are Modo cameras (the user, 2026-12-05):
each class's Modo kind and package, its size read from the Modo light's channels (modo_light_size) and written back
(set_modo_light_size), and the forms leaving the MoonRay size out. Checked in Modo by tools/probe_cl_native_lights.py."""
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import entities  # noqa: E402


class FakeItem:
    def __init__(self):
        self.values = {}

    def channel(self, name):
        item = self

        class Channel:
            def set(self, value):
                item.values[name] = value

            def get(self):
                return item.values[name]
        return Channel()


class NativeLights(unittest.TestCase):
    def test_every_moonray_light_has_a_modo_kind_and_package(self):
        # BackplateEnvironment is the kit's own (a backplate, not a light Modo has): it stays an item of its own.
        lights = [n for n in entities.classes() if entities.catalog()[n]['category'] == 'light' and n != 'BackplateEnvironment']
        self.assertEqual(sorted(lights), sorted(entities.NATIVE_LIGHTS))
        self.assertIsNone(entities.native_type('BackplateEnvironment'))
        self.assertEqual(entities.NATIVE_LIGHTS['RectLight'], 'areaLight')
        self.assertEqual(entities.NATIVE_LIGHTS['EnvLight'], 'domeLight')
        self.assertEqual(entities.NATIVE_LIGHTS['PortalLight'], 'portal')
        self.assertEqual(entities.package_of('SpotLight'), 'moonray.lightKind.SpotLight')
        self.assertEqual(entities.native_type('PerspectiveCamera'), 'camera')
        self.assertIsNone(entities.native_type('VdbGeometry'))

    def test_size_from_modo_channels(self):
        read = {'width': 2.0, 'height': .5, 'radius': .25, 'length': 4.0, 'cone': math.radians(40), 'edge': math.radians(5),
                'spread': math.radians(2)}.get
        self.assertEqual(entities.modo_light_size('RectLight', read), {'width': 2.0, 'height': .5})
        self.assertAlmostEqual(entities.modo_light_size('DiskLight', read)['radius'], .625)
        self.assertEqual(entities.modo_light_size('CylinderLight', read), {'radius': .25, 'height': 4.0})
        spot = entities.modo_light_size('SpotLight', read)
        self.assertAlmostEqual(spot['outer_cone_angle'], 40.0)
        self.assertAlmostEqual(spot['inner_cone_angle'], 30.0)
        self.assertAlmostEqual(entities.modo_light_size('DistantLight', read)['angular_extent'], 2.0)
        self.assertEqual(entities.modo_light_size('EnvLight', read), {})

    def test_size_round_trips_through_modo_channels(self):
        for name, held in (('RectLight', {'width': 3.0, 'height': 1.25}), ('DiskLight', {'radius': .75}),
                           ('SphereLight', {'radius': .4}), ('CylinderLight', {'radius': .2, 'height': 6.0}),
                           ('SpotLight', {'outer_cone_angle': 50.0, 'inner_cone_angle': 40.0, 'lens_radius': .05}),
                           ('DistantLight', {'angular_extent': .53}), ('PortalLight', {'width': 1.0, 'height': 2.0})):
            item = FakeItem()
            entities.set_modo_light_size(item, name, held)
            back = entities.modo_light_size(name, lambda channel: item.values.get(channel))
            for key, value in held.items():
                self.assertAlmostEqual(back[key], value, places=6, msg='%s %s' % (name, key))
        disk = FakeItem()
        entities.set_modo_light_size(disk, 'DiskLight', {'radius': 1.0})
        self.assertEqual(disk.values['shape'], 'ellipse')

    def test_forms_leave_the_moonray_size_out(self):
        self.assertEqual(set(entities.native_size_keys('RectLight')), {'width', 'height'})
        self.assertEqual(entities.native_size_keys('VdbGeometry'), ())
        text = (ROOT / 'kit/MoonRayForModo/entities.cfg').read_text(encoding='utf-8')
        self.assertIn('item.withPackageIsSelected {moonray.lightKind.RectLight}', text)
        self.assertNotIn('moonray.lightKind.RectLight$mr_width', text)
        self.assertIn('moonray.lightKind.RectLight$mr_intensity', text)


if __name__ == '__main__':
    unittest.main()

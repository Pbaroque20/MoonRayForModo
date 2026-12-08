# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay lights made Modo lights (entities.NATIVE_LIGHTS), as MoonRay cameras are Modo cameras (the user, 2026-12-05):
each class's Modo kind and package, its size read from the Modo light's channels (modo_light_size) and written back
(set_modo_light_size), its strength, colour and Visible to Camera from Modo's controls for the kinds in MODO_LOOK, an
area light's Shape picking Rect or Disk, and the forms leaving those out. Checked in Modo by tools/probe_cl_native_lights.py."""
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import entities  # noqa: E402


class FakeItem:
    def __init__(self, kind='areaLight'):
        self.values = {}
        self.type = kind
        self.material = None if kind == 'lightMaterial' else FakeItem('lightMaterial')

    def children(self):
        return [self.material] if self.material else []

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
            item = FakeItem(entities.NATIVE_LIGHTS[name])
            entities.set_modo_light_size(item, name, held)
            back = entities.modo_light_size(name, lambda channel: item.values.get(channel))
            for key, value in held.items():
                self.assertAlmostEqual(back[key], value, places=6, msg='%s %s' % (name, key))
        disk = FakeItem()
        entities.set_modo_light_size(disk, 'DiskLight', {'radius': 1.0})
        self.assertEqual(disk.values['shape'], 'ellipse')

    def test_look_from_modo_controls(self):
        """Radiance, Light Colour and Visible to Camera drive the MoonRay light, as a plain Modo light is rendered
        (the user, 2026-12-05)."""
        from moonray_modo.light_units import intensity
        values = {'radiance': 2.0, 'radius': .1, 'visCam': True, 'material:lightCol.R': 1.0, 'material:lightCol.G': .5,
                  'material:lightCol.B': .25}
        sphere = entities.modo_light_values('SphereLight', values.get)
        self.assertAlmostEqual(sphere['intensity'], intensity('pointLight', 2.0, {}))
        self.assertEqual(sphere['color'], [1.0, .5, .25])
        self.assertEqual(sphere['visible_in_camera'], 1)
        values['visCam'] = False
        self.assertEqual(entities.modo_light_values('SphereLight', values.get)['visible_in_camera'], 2)  # use default
        rect = entities.modo_light_values('RectLight', dict(values, width=2.0, height=.5).get)
        self.assertAlmostEqual(rect['intensity'], intensity('areaLight', 2.0, {'width': 2.0, 'height': .5}))
        sun = entities.modo_light_values('DistantLight', values.get, physical=([1.0, .9, .8], 3.0))
        self.assertEqual(sun['color'], [1.0, .9, .8])
        self.assertAlmostEqual(sun['intensity'], intensity('sunLight', 3.0, {}))
        # A cylinder, dome, mesh light and portal keep MoonRay's own strength and colour.
        self.assertNotIn('intensity', entities.modo_light_values('CylinderLight', values.get))

    def test_look_round_trips_through_modo_controls(self):
        for name, held in (('RectLight', {'width': 2.0, 'height': 1.0}), ('DiskLight', {'radius': .4}), ('SphereLight', {'radius': .1}),
                           ('SpotLight', {}), ('DistantLight', {})):
            item = FakeItem(entities.NATIVE_LIGHTS[name])
            entities.set_modo_light_size(item, name, dict(held, intensity=50.0, color=[1.0, .45, .1], visible_in_camera=1))

            def read(channel):
                if channel.startswith('material:'):
                    return item.material.values.get(channel[len('material:'):])
                return item.values.get(channel)
            back = entities.modo_light_values(name, read)
            self.assertAlmostEqual(back['intensity'], 50.0, places=6, msg=name)
            self.assertEqual(back['color'], [1.0, .45, .1])
            self.assertEqual(back['visible_in_camera'], 1)

    def test_area_shape_picks_rect_or_disk(self):
        item = FakeItem('areaLight')
        item.values['shape'] = 'ellipse'
        self.assertEqual(entities.area_class('RectLight', item), 'DiskLight')
        item.values['shape'] = 'rectangle'
        self.assertEqual(entities.area_class('DiskLight', item), 'RectLight')
        self.assertEqual(entities.area_class('SphereLight', FakeItem('pointLight')), 'SphereLight')

    def test_forms_leave_the_modo_controls_out(self):
        self.assertEqual(set(entities.native_size_keys('RectLight')), {'width', 'height', 'intensity', 'color', 'visible_in_camera'})
        self.assertEqual(set(entities.native_size_keys('CylinderLight')), {'radius', 'height'})
        self.assertEqual(entities.native_size_keys('VdbGeometry'), ())
        text = (ROOT / 'kit/MoonRayForModo/entities.cfg').read_text(encoding='utf-8')
        self.assertIn('item.withPackageIsSelected {moonray.lightKind.RectLight}', text)
        # Each form's controls name the channels by the Modo light's type (areaLight$...): Modo does not take the
        # package's name there, and they were missing from the forms (2026-12-07).
        def sheets(name):
            return ''.join(part for part in text.split('<hash type="Sheet" key="') if part.startswith('MoonRayEntity_%s_' % name))
        rect, cylinder = sheets('RectLight'), sheets('CylinderLight')
        self.assertNotIn('areaLight$mr_width', rect)
        self.assertNotIn('areaLight$mr_intensity', rect)
        self.assertIn('areaLight$mr_exposure', rect)
        self.assertIn('cylinderLight$mr_intensity', cylinder)
        self.assertNotIn('moonray.lightKind.', ''.join(line for line in text.splitlines() if 'item.channel' in line))


if __name__ == '__main__':
    unittest.main()

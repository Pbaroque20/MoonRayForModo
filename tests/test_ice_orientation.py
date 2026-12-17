# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""dwIceCloud's Crystal Orientation (the user, 2026-12-16: sundogs, the circumzenithal arc, tangent arcs): its choice
and Oriented Share as the shares of plates and columns the RainVolume gets (entities.ice_as_rain: halo_plates,
halo_columns, halo_wobble, halo_maps), MoonLightIPR's fog carrying them (entities.rain_fog) and its packer writing them
(form 'n'), and the maps the kit ships (rainbow/halo_maps.cpp, HALOMAP1): a sundog at 22 degrees from a sun on the
horizon, red on its inside, and the circumzenithal arc straight above a 15 degree sun. The engines' use of them is
rainbow_phase.h's (Mixer::orient, View::evalDirections)."""
import json
import pathlib
import struct
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import entities, native  # noqa: E402

CATALOG = json.loads((ROOT / 'kit/MoonRayForModo/python/moonray_modo/entity_catalog.json').read_text(encoding='utf-8'))


def ice(**parameters):
    return {'class': 'IceCloudVolume', 'identity': 'ice', 'name': 'Ice', 'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
            'attributes': {}, 'parameters': dict({'crystal_shape': 1.0, 'shape_spread': 0.5, 'visibility': 5000.0}, **parameters)}


class AsRain(unittest.TestCase):
    def test_random_crystals_as_before(self):
        made = entities.fog_as_rain(ice(crystal_orientation=0))
        self.assertEqual(made['class'], 'RainVolume')
        for key in ('halo_maps', 'halo_plates', 'halo_columns', 'halo_wobble', 'crystal_orientation', 'oriented_share', 'wobble'):
            self.assertNotIn(key, made['parameters'])

    def test_each_orientation(self):
        for choice, plates, columns in ((1, 0.6, 0.0), (2, 0.0, 0.6), (3, 0.3, 0.3)):
            made = entities.fog_as_rain(ice(crystal_orientation=choice, oriented_share=0.6, wobble=3.0))['parameters']
            self.assertAlmostEqual(made['halo_plates'], plates)
            self.assertAlmostEqual(made['halo_columns'], columns)
            self.assertAlmostEqual(made['halo_wobble'], 3.0)
            self.assertTrue(made['halo_maps'].endswith('ice_halo_maps.bin'))
            self.assertNotIn('crystal_orientation', made)

    def test_limits(self):
        made = entities.fog_as_rain(ice(crystal_orientation=1, oriented_share=4.0, wobble=50.0))['parameters']
        self.assertAlmostEqual(made['halo_plates'], 1.0)
        self.assertAlmostEqual(made['halo_wobble'], 12.0)
        self.assertNotIn('halo_maps', entities.fog_as_rain(ice(crystal_orientation=1, oriented_share=0.0))['parameters'])

    def test_moonlightipr_fog_carries_them(self):
        made = entities.fog_as_rain(ice(crystal_orientation=3, oriented_share=0.5, wobble=1.0))
        with mock.patch.object(native, 'rainbow', lambda: True):
            fog = entities.rain_fog(made)
        self.assertEqual(fog['rain']['halo'], {'plates': 0.25, 'columns': 0.25, 'wobble': 1.0, 'maps': made['parameters']['halo_maps']})
        with mock.patch.object(native, 'rainbow', lambda: True):
            self.assertNotIn('halo', entities.rain_fog(entities.fog_as_rain(ice()))['rain'])

    def test_packer_writes_form_n(self):
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/moonlightipr_materials.py').read_text(encoding='utf-8')
        self.assertIn("record += struct.pack('<3fI', *numbers, len(maps)) + maps", source)
        self.assertIn("b'MLSn'", (ROOT / 'kit/MoonRayForModo/python/moonray_modo/moonlightipr_scene.py').read_text(encoding='utf-8'))
        loader = (ROOT / 'moonlightipr/session/scene_loader.cpp').read_text(encoding='utf-8')
        self.assertIn('material.volumeHaloMaps = in.text(in.value<uint32_t>());', loader)


class Catalog(unittest.TestCase):
    def test_controls(self):
        attrs = CATALOG['IceCloudVolume']['attributes']
        self.assertEqual(attrs['crystal_orientation']['enum'], {'random': 0, 'plates': 1, 'columns': 2, 'plates and columns': 3})
        self.assertEqual(attrs['crystal_orientation']['default'], 0)
        self.assertEqual(attrs['oriented_share']['default'], 0.5)
        self.assertEqual(attrs['wobble']['default'], 2.0)
        for name in ('halo_maps', 'halo_plates', 'halo_columns', 'halo_wobble'):
            self.assertIn(name, CATALOG['RainVolume']['attributes'])
            self.assertIn(name, entities.UNSHOWN)


class Maps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = pathlib.Path(entities.ice_halo_maps()).read_bytes()
        cls.K, cls.W, cls.S, cls.E, cls.Z = struct.unpack_from('<5I', cls.data, 8)
        cls.wobbles = struct.unpack_from('<%df' % cls.W, cls.data, 28)
        cls.suns = struct.unpack_from('<%df' % cls.S, cls.data, 28 + 4 * cls.W)
        cls.start = 28 + 4 * (cls.W + cls.S + cls.K)

    def map(self, kind, wobble, sun):
        at = self.start + ((kind * self.W + wobble) * self.S + sun) * (12 + self.E * self.Z * 6)
        return struct.unpack_from('<%de' % (self.E * self.Z * 3), self.data, at + 12)

    def seen(self, m, elevation, azimuth):
        # Light seen at (elevation, azimuth from the sun) travels the other way: the map's (-elevation, 180 - azimuth).
        i = ((90 - elevation) * self.Z + (180 - azimuth)) * 3
        return m[i:i + 3]

    def test_layout(self):
        self.assertEqual(self.data[:8], b'HALOMAP1')
        self.assertEqual((self.K, self.W, self.S, self.E, self.Z), (2, 3, 31, 181, 181))
        self.assertEqual(self.wobbles, (1.0, 4.0, 12.0))
        self.assertEqual(len(self.data), self.start + self.K * self.W * self.S * (12 + self.E * self.Z * 6))

    def test_sundog_at_22_degrees_red_inside(self):
        m = self.map(0, 0, 0)
        row = [self.seen(m, 0, az) for az in range(18, 30)]
        greens = [v[1] for v in row]
        peak = 18 + greens.index(max(greens))
        self.assertIn(peak, (22, 23))
        self.assertLess(max(self.seen(m, 0, 20)), 0.05 * max(greens))  # dark inside its sharp inner edge
        red = [v[0] for v in row]
        self.assertLessEqual(18 + red.index(max(red)), peak)            # red on the inside

    def test_circumzenithal_arc_above_the_sun(self):
        m = self.map(0, 0, 5)  # sun at 15 degrees
        self.assertEqual(self.suns[5], 15.0)
        best = max((self.seen(m, el, az)[1], el, az) for el in range(30, 91) for az in range(0, 181))
        self.assertEqual(best[2], 0)
        self.assertIn(best[1], (61, 62, 63))

    def test_no_negative_colours(self):
        for kind in (0, 1):
            self.assertGreaterEqual(min(self.map(kind, 1, 3)), 0.0)


if __name__ == '__main__':
    unittest.main()

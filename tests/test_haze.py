# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Haze in dwFogVolume (the user, 2026-12-16: coloured haze and sunsets, no new item): its Particles choice picks a
haze's table (dust, smoke, sea salt, sulfate: rainbow/mie_tables.cpp haze mode) and its sizes, water droplets stay as
they were; the tables, where built, hold each colour's extinction and albedo (RAINBOW2); and the atmospherics' sun
picker reads Sun or Moon (moonbows, lunar coronas)."""
import json
import pathlib
import struct
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import entities  # noqa: E402

CATALOG = json.loads((ROOT / 'kit/MoonRayForModo/python/moonray_modo/entity_catalog.json').read_text(encoding='utf-8'))


def fog(**parameters):
    return {'class': 'FogVolume', 'identity': 'f', 'name': 'Fog', 'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
            'attributes': {}, 'parameters': dict({'droplet_radius': 10.0, 'droplet_spread': 0.1, 'visibility': 500.0}, **parameters)}


class HideDroplets(unittest.TestCase):
    """The user, 2026-12-19: "for fogvolume we should remove hide droplets because turning it off turns off the
    haze/glory/etc effect": a fog's effects are its droplets' own light. Not on its form; rendered with them always."""
    def test_a_fog_always_shows_its_droplets(self):
        self.assertIs(entities.fog_as_rain(fog(hide_drops=True))['parameters']['hide_drops'], False)

    def test_hidden_on_the_fog_alone(self):
        self.assertEqual(entities.presentation('FogVolume', 'hide_drops'), 'hidden')
        self.assertNotEqual(entities.presentation('RainVolume', 'hide_drops'), 'hidden')
        form = (ROOT / 'kit/MoonRayForModo/entities.cfg').read_text(encoding='utf-8')
        fog_form = form[form.index('MoonRayEntity_FogVolume'):]
        fog_form = fog_form[:fog_form.index('MoonRayEntity_', 30)]
        self.assertNotIn('hide_drops', fog_form)


class Particles(unittest.TestCase):
    def test_water_droplets_unchanged(self):
        made = entities.fog_as_rain(fog(particles=0))
        self.assertEqual(made['class'], 'RainVolume')
        self.assertNotIn('rainbow_table', made['parameters'])
        self.assertNotIn('particles', made['parameters'])
        self.assertNotIn('haze', made)
        self.assertAlmostEqual(made['parameters']['drop_radius'], 0.01)

    def test_water_sizes_kept_to_droplets(self):
        self.assertAlmostEqual(entities.fog_as_rain(fog(droplet_radius=0.1))['parameters']['drop_radius'], 0.001)

    def test_each_haze_its_table(self):
        for number, kind in entities.HAZES.items():
            made = entities.fog_as_rain(fog(particles=number, droplet_radius=0.2))
            self.assertEqual(made['haze'], kind)
            self.assertTrue(made['parameters']['rainbow_table'].endswith('haze_%s_phase.bin' % kind))
            self.assertAlmostEqual(made['parameters']['drop_radius'], 0.0002)
            self.assertNotIn('particles', made['parameters'])

    def test_haze_sizes(self):
        self.assertAlmostEqual(entities.fog_as_rain(fog(particles=2, droplet_radius=0.001))['parameters']['drop_radius'], 0.00002)
        self.assertAlmostEqual(entities.fog_as_rain(fog(particles=2, droplet_radius=20.0))['parameters']['drop_radius'], 0.005)

    def test_tables_ship_with_the_kit(self):
        for kind in entities.HAZES.values():
            path = pathlib.Path(entities.haze_table(kind))
            self.assertTrue(path.is_file(), path)
            data = path.read_bytes()
            self.assertEqual(data[:8], b'RAINBOW2')
            radii, angles = struct.unpack_from('<II', data, 8)
            self.assertEqual(radii, 24)
            # angles, radii, removed, phase, then extinction and albedo per radius and channel
            self.assertEqual(len(data), 16 + 4 * (angles + radii + radii * 3 + radii * 3 * angles + 2 * radii * 3))

    def test_fine_smoke_takes_blue_more_than_red(self):
        data = pathlib.Path(entities.haze_table('smoke')).read_bytes()
        radii, angles = struct.unpack_from('<II', data, 8)
        at = 16 + 4 * (angles + radii + radii * 3 + radii * 3 * angles)
        extinction = struct.unpack_from('<%df' % (radii * 3), data, at)
        albedo = struct.unpack_from('<%df' % (radii * 3), data, at + 4 * radii * 3)
        r, g, b = extinction[3 * 4:3 * 4 + 3]  # about 0.05 micrometres
        self.assertGreater(b, g)
        self.assertGreater(g, r)
        self.assertTrue(all(0.0 < a < 1.0 for a in albedo))


class Catalog(unittest.TestCase):
    def test_particles_choice(self):
        attrs = CATALOG['FogVolume']['attributes']
        self.assertEqual(attrs['particles']['default'], 0)
        self.assertEqual(sorted(attrs['particles']['enum'].values()), [0, 1, 2, 3, 4])
        self.assertEqual(list(attrs).index('particles'), list(attrs).index('droplet_radius') - 1)

    def test_sun_or_moon(self):
        for cls in ('RainVolume', 'FogVolume', 'IceCloudVolume', 'IridescentCloudVolume'):
            sun = CATALOG[cls]['attributes'].get('modo_sun')
            if sun:
                self.assertEqual(sun['label'], 'sun or moon')
                self.assertIn('moon', sun['comment'])


if __name__ == '__main__':
    unittest.main()

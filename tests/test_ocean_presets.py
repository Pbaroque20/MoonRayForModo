# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""dwOcean's presets (kit ocean_presets.py, the Preset popup moonray.ocean.preset; the user, 2026-12-12: "ocean presets
for dwOcean so that users aren't lost as to how to use and have a good starting presets")."""
import os
import pathlib
import sys
import types
import unittest

for _name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(_name, types.ModuleType(_name))
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import entities, ocean_plane, ocean_presets  # noqa: E402

IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def read(relative):
    return (ROOT / relative).read_text(encoding='utf-8')


class Presets(unittest.TestCase):
    def test_from_calm_to_storm_and_the_shallow_waters(self):
        self.assertEqual(ocean_presets.names(), ['Calm', 'Light Breeze', 'Open Sea', 'Rough Sea', 'Storm', 'Long Swell', 'Lake',
                                                 'Tropical Lagoon'])
        winds = [ocean_presets.values(name)['wind_speed'] for name in ('Calm', 'Light Breeze', 'Open Sea', 'Rough Sea', 'Storm')]
        self.assertEqual(winds, sorted(winds))  # up Beaufort's scale by the wind
        for name in ocean_presets.names():
            self.assertTrue(ocean_presets.described(name).endswith('.'), name)
        self.assertGreater(ocean_presets.values('Lake')['depth'], 0)
        self.assertGreater(ocean_presets.values('Tropical Lagoon')['depth'], 0)
        self.assertEqual(ocean_presets.values('Lake')['swell_height'], 0)

    def test_only_the_seas_own_settings_and_valid_values(self):
        spec = entities.catalog()[ocean_presets.CLASS]['attributes']
        # The plane, the viewport, the material and the time are left as they are.
        own = set(ocean_plane.OCEAN_KEYS) | {'water_color', 'crest_color', 'roughness', 'tile_size'}
        for name in ocean_presets.names():
            for key, value in ocean_presets.values(name).items():
                self.assertIn(key, own, (name, key))
                self.assertNotIn(key, ('detail', 'horizon', 'modo_material', 'time_scale', 'time_offset', 'loop', 'seed'))
                kind, low, high = spec[key]['type'], spec[key].get('min'), spec[key].get('max')
                if kind in entities.VECTORS:
                    self.assertEqual(len(value), entities.SIZES[kind], (name, key))
                    self.assertTrue(all(0 <= part <= 1 for part in value), (name, key))
                    continue
                if low is not None:
                    self.assertGreaterEqual(value, low, (name, key))
                if high is not None:
                    self.assertLessEqual(value, high, (name, key))
            self.assertTrue(0 <= ocean_presets.values(name)['roughness'] <= 1)
            self.assertTrue(0 < ocean_presets.values(name)['crest_start'] < 1)

    def test_set_as_the_items_channels(self):
        held = dict(ocean_presets.channels('Tropical Lagoon'))
        self.assertEqual([held['mr_water_color' + s] for s in ('.R', '.G', '.B')], [0.02, 0.11, 0.12])
        self.assertIs(held['mr_cascades'], True)
        self.assertEqual(held['mr_wind_speed'], 4.5)
        self.assertTrue(all(channel.startswith(entities.CHANNEL_PREFIX) for channel in held))

    def test_the_popup_shows_the_preset_until_it_is_changed(self):
        held = dict(ocean_presets.channels('Storm'))
        self.assertEqual(ocean_presets.matching(held.get), 'Storm')
        held['mr_wind_speed'] = 18.0
        self.assertIsNone(ocean_presets.matching(held.get))
        self.assertIsNone(ocean_presets.matching({}.get))

    def test_every_preset_makes_its_sea(self):
        os.environ['MOONRAY_MODO_OCEAN'] = '1'
        for name in ocean_presets.names():
            entity = {'class': ocean_presets.CLASS, 'name': 'Ocean', 'identity': 'ocean1', 'matrix': list(IDENTITY),
                      'parameters': ocean_presets.values(name)}
            result = {'camera': {'matrix': IDENTITY[:12] + [0, 4, 0, 1]}, 'materials': {}, 'meshes': [], 'entities': [entity]}
            warnings = []
            ocean_plane.apply(result, warnings)
            self.assertEqual(warnings, [], name)
            self.assertEqual(len(result['meshes']), 1, name)
            sea = result['materials'][result['meshes'][0]['material']]['node_graph']['nodes']['sea']['parameters']
            self.assertEqual(sea['wind_speed'], ocean_presets.values(name)['wind_speed'], name)


class Popup(unittest.TestCase):
    def test_first_in_the_ocean_settings(self):
        form = read('kit/MoonRayForModo/entities.cfg')
        at = form.index('<hash type="Sheet" key="MoonRayEntity_OceanPlaneGeometry_0:sheet">')
        sheet = form[at:form.index('</hash>', at)]
        self.assertIn('<atom type="Label">Ocean</atom>', sheet)
        self.assertLess(sheet.index('cmd moonray.ocean.preset ?'), sheet.index('cmd item.channel'))
        self.assertIn("control(groups[group], 'moonray.ocean.preset ?', 'Preset',", read('tools/generate_entity_forms.py'))

    def test_the_command_sets_the_selected_oceans_undoably(self):
        command = read('kit/MoonRayForModo/lxserv/moonray_ocean_presets.py')
        self.assertIn("lx.bless(Preset, 'moonray.ocean.preset')", command)
        self.assertIn('lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO', command)
        # dwOcean items alone: nothing else selected is touched.
        self.assertIn('entities.class_of(item) == ocean_presets.CLASS', command)
        self.assertIn("[('custom', 'Custom')]", command)


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The atmospherics' presets (kit atmosphere_presets.py, the Preset popups moonray.fog.preset, moonray.ice.preset,
moonray.iridescent.preset and moonray.rain.preset; the user, 2026-12-19: "we need to have presets for the other
atmospherics", after dwOcean's)."""
import pathlib
import sys
import types
import unittest

for _name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(_name, types.ModuleType(_name))
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import atmosphere_presets, entities  # noqa: E402

CLASSES = ('FogVolume', 'IceCloudVolume', 'IridescentCloudVolume', 'RainVolume')
# Where the item stands and how big its box is, its sun, the overlay's switches and the bake: never a preset's.
LAYOUT = ('modo_size', 'modo_sun', 'infinite_depth', 'hide_drops', 'feather', 'bake_divisions', 'bake_resolution_mode',
          'bake_voxel_size', 'surface_opacity_threshold', 'label', 'model', 'density_grid', 'seed', 'patch_detail',
          'rainbow_table', 'fallback_anisotropy')
IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


class Presets(unittest.TestCase):
    def test_each_atmospheric_has_its_own(self):
        self.assertEqual(set(atmosphere_presets.PRESETS), set(CLASSES))
        self.assertEqual(atmosphere_presets.names('FogVolume')[:3], ['Thick Fog', 'Morning Fog', 'Glory and Fogbow'])
        self.assertIn('Sundogs', atmosphere_presets.names('IceCloudVolume'))
        self.assertIn('Pileus Cap', atmosphere_presets.names('IridescentCloudVolume'))
        self.assertIn('Supernumerary Bows', atmosphere_presets.names('RainVolume'))
        for cls in CLASSES:
            names = atmosphere_presets.names(cls)
            self.assertEqual(len(names), len(set(names)), cls)
            for name in names:
                self.assertTrue(atmosphere_presets.described(cls, name).endswith('.'), (cls, name))
                # The forms keep to ASCII (generate_entity_forms.plain): a name with a degree sign would lose it.
                self.assertEqual(name, name.encode('ascii', 'ignore').decode(), (cls, name))

    def test_what_it_is_made_of_alone_and_valid_values(self):
        for cls in CLASSES:
            spec = entities.catalog()[cls]['attributes']
            for name in atmosphere_presets.names(cls):
                for key, value in atmosphere_presets.values(cls, name).items():
                    self.assertIn(key, spec, (cls, name, key))
                    self.assertNotIn(key, LAYOUT, (cls, name, key))
                    if spec[key].get('enum'):
                        self.assertIn(value, spec[key]['enum'].values(), (cls, name, key))
                    low, high = spec[key].get('min'), spec[key].get('max')
                    if low is not None:
                        self.assertGreaterEqual(value, low, (cls, name, key))
                    if high is not None:
                        self.assertLessEqual(value, high, (cls, name, key))

    def test_in_the_ranges_their_tooltips_give(self):
        for name in atmosphere_presets.names('FogVolume'):
            v = atmosphere_presets.values('FogVolume', name)
            self.assertTrue(1 <= v['droplet_radius'] <= 25 if v['particles'] == 0 else 0.02 <= v['droplet_radius'] <= 5, name)
            self.assertGreater(v['visibility'], 0, name)
        for name in atmosphere_presets.names('IceCloudVolume'):
            v = atmosphere_presets.values('IceCloudVolume', name)
            self.assertTrue(0.05 <= v['crystal_shape'] <= 10 and 1 <= v['wobble'] <= 12 and 0 <= v['oriented_share'] <= 1, name)
        for name in atmosphere_presets.names('IridescentCloudVolume'):
            v = atmosphere_presets.values('IridescentCloudVolume', name)
            self.assertTrue(1 <= v['edge_droplet_size'] <= v['core_droplet_size'] <= 25, name)
        for name in atmosphere_presets.names('RainVolume'):
            v = atmosphere_presets.values('RainVolume', name)
            self.assertTrue(0.001 <= v['drop_radius'] <= 1 and v['rain_rate'] >= 0 and v['density'] > 0, name)
        # Plates for sundogs and pillars, columns for tangent arcs.
        self.assertLess(atmosphere_presets.values('IceCloudVolume', 'Sundogs')['crystal_shape'], 1)
        self.assertEqual(atmosphere_presets.values('IceCloudVolume', 'Sundogs')['crystal_orientation'], 1)
        self.assertGreater(atmosphere_presets.values('IceCloudVolume', 'Tangent Arcs')['crystal_shape'], 1)
        self.assertEqual(atmosphere_presets.values('IceCloudVolume', 'Tangent Arcs')['crystal_orientation'], 2)

    def test_iridescent_edges_leaves_the_clouds_shape(self):
        # A VDB cloud keeps its file and shape: Iridescent Edges sets the droplets alone.
        self.assertNotIn('shape', atmosphere_presets.values('IridescentCloudVolume', 'Iridescent Edges'))
        self.assertEqual(atmosphere_presets.values('IridescentCloudVolume', 'Pileus Cap')['shape'], 2)

    def test_set_as_the_items_channels(self):
        held = dict(atmosphere_presets.channels('FogVolume', 'Wildfire Smoke'))
        self.assertEqual(held['mr_particles'], 2)
        self.assertEqual(held['mr_visibility'], 2500.0)
        self.assertTrue(all(channel.startswith(entities.CHANNEL_PREFIX) for channel in held))
        self.assertIs(type(dict(atmosphere_presets.channels('IceCloudVolume', 'Sundogs'))['mr_crystal_orientation']), int)

    def test_the_popup_shows_the_preset_until_it_is_changed(self):
        held = dict(atmosphere_presets.channels('RainVolume', 'Heavy Downpour'))
        self.assertEqual(atmosphere_presets.matching('RainVolume', held.get), 'Heavy Downpour')
        held['mr_rain_rate'] = 30.0
        self.assertIsNone(atmosphere_presets.matching('RainVolume', held.get))
        self.assertIsNone(atmosphere_presets.matching('RainVolume', {}.get))
        # A cloud with the Pileus Cap's settings shows Pileus Cap, not Iridescent Edges, which sets fewer of them; with
        # Iridescent Edges' droplets on a VDB cloud, Iridescent Edges.
        cap = dict(atmosphere_presets.channels('IridescentCloudVolume', 'Pileus Cap'))
        self.assertEqual(atmosphere_presets.matching('IridescentCloudVolume', cap.get), 'Pileus Cap')
        vdb = dict(atmosphere_presets.channels('IridescentCloudVolume', 'Iridescent Edges'), mr_shape=0)
        self.assertEqual(atmosphere_presets.matching('IridescentCloudVolume', vdb.get), 'Iridescent Edges')

    def test_every_fog_preset_renders_as_rain(self):
        for name in atmosphere_presets.names('FogVolume'):
            fog = {'class': 'FogVolume', 'identity': 'f', 'name': 'Fog', 'matrix': list(IDENTITY), 'attributes': {},
                   'parameters': atmosphere_presets.values('FogVolume', name)}
            made = entities.fog_as_rain(fog)
            self.assertEqual(made['class'], 'RainVolume', name)
            self.assertGreater(made['parameters']['drop_radius'], 0, name)


class Form(unittest.TestCase):
    def test_each_form_opens_with_its_popup(self):
        form = (ROOT / 'kit/MoonRayForModo/entities.cfg').read_text(encoding='utf-8')
        for cls, command in atmosphere_presets.COMMANDS.items():
            self.assertEqual(form.count('cmd %s ?' % command), 1, cls)
            group = atmosphere_presets.GROUPS[cls]
            sheet = form[:form.index('cmd %s ?' % command)]
            self.assertIn('<atom type="Label">%s</atom>' % group, sheet[sheet.rindex('<hash type="Sheet"'):])
        commands = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_atmosphere_presets.py').read_text(encoding='utf-8')
        self.assertIn('lx.bless(preset_command(cls), command)', commands)
        self.assertIn('lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO', commands)


if __name__ == '__main__':
    unittest.main()

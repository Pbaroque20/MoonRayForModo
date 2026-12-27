# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""dwVintageCamera's and dwVintageFilter's presets (kit vintage_presets.py, the Preset popups moonray.lens.preset,
moonray.glass.preset and moonray.film.preset; the user, 2026-12-24: "we need to now have presets for the vintage cameras and
vintagefilters")."""
import math
import pathlib
import sys
import types
import unittest

for _name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(_name, types.ModuleType(_name))
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tests'))
from moonray_modo import entities, rdla, vintage_presets  # noqa: E402
from test_tilt_shift import scene  # noqa: E402

KINDS = ('lens', 'glass', 'film')
# The shot's, not a lens's or a film's: never a preset's.
SHOT = {'VintageCamera': {'dof_focus_distance', 'near', 'far', 'horizontal_film_offset', 'vertical_film_offset', 'pixel_aspect_ratio',
                          'pixel_sample_map', 'mb_shutter_open', 'mb_shutter_close', 'mb_shutter_bias', 'medium_geometry', 'medium_material',
                          'modo_render_camera', 'front_filter', 'front_filter_2', 'front_filter_3', 'front_filter_4', 'hood_length',
                          'hood_rear_diameter', 'hood_front_diameter', 'iris_rotation', 'physical_exposure', 'lens_dispersion',
                          'modo_lock_gate'},
        'VintageFilter': {'input', 'grain_motion', 'grain_period', 'seed'}}


def read(path):
    return (ROOT / path).read_text(encoding='utf-8')


def spec(kind):
    return entities.catalog()[vintage_presets.CLASSES[kind]]['attributes']


def fresh(cls):
    """A new item's channels, by name."""
    held = {}
    for key, channel, kind, default, choices in entities.channels(cls):
        held.update(zip([channel + s for s in ('.R', '.G', '.B')], default) if kind == 'color' else [(channel, default)])
    return held


class Presets(unittest.TestCase):
    def test_a_popup_for_the_lens_the_glass_and_the_film(self):
        self.assertEqual(tuple(vintage_presets.PRESETS), KINDS)
        self.assertIn('Swirly Portrait', vintage_presets.names('lens'))
        self.assertIn('Red for Black and White', vintage_presets.names('glass'))
        self.assertIn('Super 8 Home Movie', vintage_presets.names('film'))
        for kind in KINDS:
            names = vintage_presets.names(kind)
            self.assertEqual(len(names), len(set(names)), kind)
            for name in names:
                text = vintage_presets.described(kind, name)
                self.assertTrue(text.endswith('.'), (kind, name))
                self.assertRegex(vintage_presets.internal(name), '^[a-z][a-z0-9_]*$')
                # Modo's popups and forms showed stray characters for anything outside ASCII.
                self.assertEqual(name + text, (name + text).encode('ascii', 'ignore').decode(), (kind, name))

    def test_valid_values(self):
        for kind in KINDS:
            for name in vintage_presets.names(kind):
                for key, value in vintage_presets.values(kind, name).items():
                    held = spec(kind)[key]
                    if held.get('enum'):
                        self.assertIn(value, held['enum'].values(), (kind, name, key))
                    for part in value if isinstance(value, tuple) else (value,):
                        self.assertGreaterEqual(part, held.get('min', 0), (kind, name, key))
                        self.assertLessEqual(part, held.get('max', 1 if held['type'] == 'Rgb' else 100), (kind, name, key))

    def test_each_sets_all_its_popup_sets_and_nothing_of_the_shots(self):
        # One chosen after another leaves nothing of it.
        keys = {}
        for kind in KINDS:
            sets = {frozenset(vintage_presets.values(kind, name)) for name in vintage_presets.names(kind)}
            self.assertEqual(len(sets), 1, kind)
            keys[kind], = sets
            self.assertFalse(keys[kind] & SHOT[vintage_presets.CLASSES[kind]], kind)
        self.assertFalse(keys['glass'] & keys['film'])
        # Between them they are the item's settings: one added later is a preset's, or the shot's, by choice.
        self.assertEqual(keys['lens'] | SHOT['VintageCamera'], set(spec('lens')))
        self.assertEqual(keys['glass'] | keys['film'] | SHOT['VintageFilter'], set(spec('film')))

    def test_an_aperture_the_lens_has(self):
        for name in vintage_presets.names('lens'):
            held = vintage_presets.values('lens', name)
            self.assertTrue(entities.vintage_prime(held['lens_model'])[2] <= held['dof_aperture'] <= 16, name)
            self.assertIs(held['dof'], True)  # off, no glass is traced
        lenses = [vintage_presets.values('lens', name)['lens_model'] for name in vintage_presets.names('lens')]
        self.assertEqual(len(lenses), len(set(lenses)))

    def test_described_by_the_lens_and_aperture_they_set(self):
        for name in vintage_presets.names('lens'):
            held, text = vintage_presets.values('lens', name), vintage_presets.described('lens', name)
            prime, focal, _ = entities.vintage_prime(held['lens_model'])
            self.assertIn('%g mm' % focal, text, name)
            self.assertIn('f/%g' % held['dof_aperture'], text, name)
            self.assertIn(prime.split()[0].lower(), text.lower(), name)

    def test_the_twin_lens_reflex_takes_6_x_6_film(self):
        held = vintage_presets.values('lens', 'Twin-Lens Reflex')
        self.assertEqual(entities.vintage_prime(held['lens_model'])[0], 'US TLR Triplet')
        self.assertEqual((held['film_width_aperture'], held['modo_film_height']), (56, 56))
        self.assertIn('square', vintage_presets.described('lens', 'Twin-Lens Reflex'))
        # Every other one's film is as wide as it is tall and a half, but for the cine frame's four perforations.
        for name in vintage_presets.names('lens'):
            held = vintage_presets.values('lens', name)
            shape = held['film_width_aperture'] / held['modo_film_height']
            self.assertAlmostEqual(shape, {'Twin-Lens Reflex': 1.0, 'Super 35 Cinema': 24.89 / 18.66}.get(name, 1.5), 2, name)

    def test_films(self):
        stocks = spec('film')['stock']['enum']
        for name, stock in (('Soft Portrait', 'Portra 400'), ('Vivid Landscape', 'Ektar 100'), ('Family Album', 'Gold 200'),
                            ('Neon Night', 'Portra 400'), ('Super 8 Home Movie', 'Gold 200'), ('Fine Silver', 'Silver monochrome'),
                            ('Reportage', 'Silver monochrome'), ('16 mm Newsreel', 'Silver monochrome'), ('No Film', 'Bypass')):
            self.assertEqual(vintage_presets.values('film', name)['stock'], stocks[stock], name)
        # The small films by their width, which the rest take from the camera.
        self.assertEqual({name: vintage_presets.values('film', name)['film_width_mm'] for name in vintage_presets.names('film')
                          if vintage_presets.values('film', name)['film_width_mm']}, {'Super 8 Home Movie': 5.8, '16 mm Newsreel': 10.3})

    def test_a_filter_for_black_and_white_holds_blue_back(self):
        blue = [vintage_presets.values('glass', c + ' for Black and White')['transmission'] for c in ('Yellow', 'Orange', 'Red')]
        for r, g, b in blue:
            self.assertEqual(r, 1.0)
            self.assertLess(b, g)
        self.assertGreater(blue[0][1], blue[1][1])
        self.assertGreater(blue[1][1], blue[2][1])
        # What each takes from a grey, as the black and white film weighs the colours (film.isph), is what it says.
        self.assertIn('.27f*latent.r+.62f*latent.g+.11f*latent.b', read('vintage/film.isph'))
        for c, (r, g, b) in zip(('Yellow', 'Orange', 'Red'), blue):
            stops = -math.log2(.27 * r + .62 * g + .11 * b)
            self.assertIn('Takes %.1f stops' % stops, vintage_presets.described('glass', c + ' for Black and White'), c)

    def test_set_as_the_items_channels(self):
        held = dict(vintage_presets.channels('lens', 'Aerial Survey'))
        self.assertEqual(held['mr_lens_model'], 6)
        self.assertIs(type(held['mr_lens_model']), int)
        self.assertIs(held['mr_dof'], True)
        glass = dict(vintage_presets.channels('glass', 'Warm Diffusion'))
        self.assertEqual((glass['mr_transmission.R'], glass['mr_transmission.G'], glass['mr_transmission.B']), (1.0, .89, .70))
        for kind in KINDS:
            known = fresh(vintage_presets.CLASSES[kind])
            for name in vintage_presets.names(kind):
                self.assertFalse(set(dict(vintage_presets.channels(kind, name))) - set(known), (kind, name))

    def test_the_popup_shows_the_preset_until_it_is_changed(self):
        # A new item is one already: the popup says so.
        for kind, name in (('lens', 'Swirly Portrait'), ('glass', 'No Glass'), ('film', 'Warm Negative')):
            self.assertEqual(vintage_presets.matching(kind, fresh(vintage_presets.CLASSES[kind]).get), name)
        for kind in KINDS:
            for name in vintage_presets.names(kind):
                held = dict(fresh(vintage_presets.CLASSES[kind]), **dict(vintage_presets.channels(kind, name)))
                self.assertEqual(vintage_presets.matching(kind, held.get), name)
            self.assertIsNone(vintage_presets.matching(kind, {}.get))
        held = dict(vintage_presets.channels('film', 'Neon Night'), mr_grain=0.06)
        self.assertIsNone(vintage_presets.matching('film', held.get))

    def test_a_film_leaves_the_glass_and_the_other_way_round(self):
        held = fresh('VintageFilter')
        held.update(vintage_presets.channels('glass', 'Mist'))
        held.update(vintage_presets.channels('film', 'Reportage'))
        self.assertEqual((vintage_presets.matching('glass', held.get), vintage_presets.matching('film', held.get)), ('Mist', 'Reportage'))

    def test_moonray_is_given_them(self):
        made = scene(kind='VintageCamera')
        made['entities'][0]['parameters'] = dict(vintage_presets.values('lens', 'Twin-Lens Reflex'), modo_render_camera=True)
        text = rdla.scene_text(made, 64, 64, 1, 0.0, 'out.exr')
        camera = text[text.index('= VintageCamera('):]
        self.assertIn('["lens_model"] = 18', camera)
        self.assertIn('["film_width_aperture"] = 56', camera)
        self.assertIn('["dof_aperture"] = 3.5', camera)


class Popups(unittest.TestCase):
    def test_each_heads_its_settings(self):
        form = read('kit/MoonRayForModo/entities.cfg')
        for kind, command in vintage_presets.COMMANDS.items():
            self.assertEqual(form.count('cmd %s ?' % command), 1, kind)
            at = form.index('cmd %s ?' % command)
            sheet = form[form.rindex('<hash type="Sheet"', 0, at):form.index('</hash>', at)]
            self.assertIn('MoonRayEntity_%s_' % vintage_presets.CLASSES[kind], sheet)
            self.assertIn('<atom type="Label">%s</atom>' % vintage_presets.GROUPS[kind], sheet)
            self.assertLess(sheet.index(command), sheet.index('mr_'), kind)  # before every setting
            self.assertIn(vintage_presets.tip(kind), sheet)

    def test_the_commands_set_the_selected_items_undoably(self):
        command = read('kit/MoonRayForModo/lxserv/moonray_vintage_presets.py')
        self.assertIn('lx.bless(preset_command(kind), command)', command)
        self.assertIn('lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO', command)
        self.assertIn('entities.class_of(item) == vintage_presets.CLASSES[kind]', command)
        self.assertIn('return  # Custom: the settings as they are', command)
        self.assertIn('def uiv_PopToolTip(self, index):', command)


if __name__ == '__main__':
    unittest.main()

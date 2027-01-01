# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""An edit of a MoonRay display or light filter (another film stock, a Toon filter's lines, a barn door) is judged as a light's
is (incremental.classify): the scene around the meshes is read again, its meshes and materials kept. And a film set otherwise in a
preview rendered without its films is no edit of the render's at all (film_told.set_anew, panel._films_alone)."""
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tests'))
import moonray_modo  # noqa: E402
from moonray_modo import entities, film_told, incremental  # noqa: E402
from test_filter_over_denoised import functions  # noqa: E402


def scene(wears='', **kinds):
    items = {name: SimpleNamespace(id=name, type=kind, itemGraph=lambda graph: SimpleNamespace(forward=lambda: []),
                                   channel=lambda name: SimpleNamespace(get=lambda: wears)) for name, kind in kinds.items()}
    return SimpleNamespace(item=lambda identity: items[identity], items=lambda *a, **k: [])


class Filters(unittest.TestCase):
    def judged(self, *names, **kinds):
        return incremental.classify(scene(**kinds), set(names), {'meshes': [], 'materials': {}})

    def test_every_filter_s_edit_keeps_the_meshes_and_materials(self):
        kinds = [name for name, held in entities.catalog().items() if held.get('category') in ('displayfilter', 'lightfilter')]
        self.assertIn('VintageFilter', kinds)
        self.assertIn('BarnDoorLightFilter', kinds)
        for name in kinds:
            self.assertIs(self.judged('film', film=entities.item_type(name)), True, name)

    def test_with_other_edits(self):
        film = entities.item_type('VintageFilter')
        self.assertIs(self.judged('film', 'sun', film=film, sun='sunLight'), True)
        self.assertEqual(self.judged('film', 'paint', film=film, paint='advancedMaterial'), 'materials')
        self.assertIs(self.judged('film', 'group', film=film, group='groupLocator'), False)

    def test_what_makes_geometry_is_read_by_itself(self):
        # MoonRay's own balls and boxes, a *dwOcean: records of their own, no mesh's (2026-12-31). One that wears a material which nothing wore when
        # the scene was read has it read whole: that is not in the reading.
        for name, held in entities.catalog().items():
            if held.get('category') == 'geometry':
                self.assertIs(self.judged('it', it=entities.item_type(name)), True, name)
                self.assertIs(self.judged('it', wears='new', it=entities.item_type(name)), False, name)

    def test_a_volume_s_edit_keeps_them_too(self):
        # Read at each reading as the filters are, nothing of the meshes made from it: a fog, a cloud and a rain held against a whole reading
        # after each edit (tools/probe_cl_items_added.py).
        kinds = [name for name, held in entities.catalog().items() if held.get('category') == 'volume']
        self.assertIn('FogVolume', kinds)
        for name in kinds:
            self.assertIs(self.judged('it', it=entities.item_type(name)), True, name)


class Film:
    """A dwVintageFilter in Modo, its channels as set."""

    def __init__(self, name='Film', **channels):
        self.id, self.name, self.type, self.seen = 'film1', name, entities.item_type('VintageFilter'), True
        self.channels = {channel: default for _, channel, plan, default, _ in entities.channels('VintageFilter') if plan not in ('color', 'xy', 'xyz')}
        for _, channel, plan, default, _ in entities.channels('VintageFilter'):
            if plan == 'color':
                self.channels.update({channel + suffix: part for suffix, part in zip(entities.VECTORS['Rgb'][1:], default)})
        self.set(**channels)

    def set(self, **channels):
        for name, value in channels.items():
            assert entities.CHANNEL_PREFIX + name in self.channels, name
            self.channels[entities.CHANNEL_PREFIX + name] = value

    def channel(self, name):
        return SimpleNamespace(get=lambda: self.channels[name])


class Alone(unittest.TestCase):
    """film_told.set_anew: what the films edited are set to now, where nothing else of them was edited."""

    def setUp(self):
        self.bound = {}
        for name, held in (('host', SimpleNamespace(render_visible=lambda item: item.seen)), ('primitive_attributes', SimpleNamespace(read=lambda item: [])),
                           ('properties', SimpleNamespace(read=lambda item: dict(self.bound)))):
            for patch in (mock.patch.dict(sys.modules, {'moonray_modo.' + name: held}), mock.patch.object(moonray_modo, name, held, create=True)):
                patch.start()
                self.addCleanup(patch.stop)
        self.film = Film(input='Beauty', stock=3)
        self.items = [dict(identity='toon1', name='Toon', **{'class': 'ToonDisplayFilter'}, parameters={}), self.read()]

    def read(self):
        return {'identity': self.film.id, 'name': self.film.name, 'class': 'VintageFilter', 'matrix': 'here', 'attributes': [],
                'parameters': entities.from_channels('VintageFilter', lambda name: self.film.channel(name).get())}

    def anew(self, *items):
        def item(identity):
            if identity != self.film.id:
                raise LookupError(identity)
            return self.film
        return film_told.set_anew(SimpleNamespace(item=item), self.items, items or (self.film.id,))

    def test_what_its_film_is_set_to(self):
        for channel, value in (('stock', 4), ('exposure', -0.5), ('grain', 0.1), ('halation', 0.0), ('mix', 0.5), ('seed', 3)):
            self.film.set(**{channel: value})
            found = self.anew()
            self.assertEqual(list(found), ['film1'], channel)
            self.assertEqual(found['film1'], self.read(), channel)
            self.assertEqual(found['film1']['parameters'][channel], value, channel)
        self.film.set(stock=3)

    def test_an_input_left_empty_is_the_beauty_as_before(self):
        self.items[1] = entities.completed_filters([dict(self.read(), parameters={'stock': 3})], [])[0]
        self.film.set(input='', stock=5)
        self.assertEqual(self.anew()['film1']['parameters'], {'input': 'Beauty', 'stock': 5})

    def test_more_of_it_than_its_film(self):
        for channel, value in (('input', 'Toon'), ('diffusion', 4.0), ('glass_thickness', 2.0), ('ghosts', False), ('diffusion_profile', 1)):
            before = dict(self.film.channels)
            self.film.set(**{channel: value})
            self.assertIsNone(self.anew(), channel)
            self.film.channels = before
        self.assertIsNotNone(self.anew())
        self.film.name = 'Another name'
        self.assertIsNone(self.anew(), 'its buffer is listed by its name')
        self.film.name = 'Film'
        self.film.seen = False
        self.assertIsNone(self.anew(), 'it renders no more')
        self.film.seen = True
        self.bound['map_bindings'] = {'grain': 'a map'}
        self.assertIsNone(self.anew())
        self.bound.clear()
        self.film.set(grain=1e6)
        self.assertIsNone(self.anew(), 'a number out of its limits is said')

    def test_other_items(self):
        for items in (('toon1',), ('film1', 'toon1'), ('film1', 'a light'), ('a light',)):
            self.assertIsNone(self.anew(*items), items)
        self.items = self.items[:1]
        self.assertIsNone(self.anew(), 'a film the scene was read without')


class Panel(unittest.TestCase):
    """panel._films_alone: what is kept of the scene takes the film's settings, and nothing is read or sent."""

    def window(self, found, apart=True):
        film, light = {'identity': 'film1', 'parameters': {'stock': 3}}, {'identity': 'light1'}
        shared = [light, film]
        kept, read, moved, shown = {'entities': shared}, {'entities': [light, film]}, {'entities': shared}, {'entities': shared, 'meshes': 'as they are'}
        renderer = SimpleNamespace(films_apart=lambda: apart, active={'snapshot': shown}, told=[])
        renderer.films_set = lambda: renderer.told.append(renderer.active['snapshot']['entities'][1]['parameters']['stock'])
        window = SimpleNamespace(renderer=renderer, _kept_capture=kept, _geometry_cache=read, _ipr_refine_scene=kept, _drag_scene=None, _motion_kept=('still', moved),
                                 last_digest='before', later=[])
        window._digest_later = lambda: window.later.append(window.last_digest)
        with mock.patch.dict(sys.modules, {'modo': SimpleNamespace(Scene=lambda: 'the scene')}), \
                mock.patch.object(film_told, 'set_anew', lambda scene, held, items: found):
            done = functions('panel.py', '_films_alone')['_films_alone'](window, {'film1'})
        return done, window, (kept, read, moved, shown), light

    def test_every_scene_kept_takes_it(self):
        now = {'identity': 'film1', 'parameters': {'stock': 5}}
        done, window, scenes, light = self.window({'film1': now})
        self.assertTrue(done)
        for scene in scenes:
            self.assertIs(scene['entities'][0], light)
            self.assertIs(scene['entities'][1], now)
        kept, read, moved, shown = scenes
        # What a move of the camera is told by: the lists that were one still are.
        self.assertIs(kept['entities'], shown['entities'])
        self.assertIs(kept['entities'], moved['entities'])
        self.assertIsNot(kept['entities'], read['entities'])
        self.assertEqual(window.renderer.told, [5])
        self.assertEqual(window.later, [window.last_digest])
        self.assertNotEqual(window.last_digest, 'before')

    def test_else_nothing_is_touched(self):
        for found, apart in ((None, True), ({'film1': 'never asked for'}, False)):
            done, window, scenes, _ = self.window(found, apart)
            self.assertFalse(done)
            self.assertEqual([scene['entities'][1]['parameters'] for scene in scenes], [{'stock': 3}] * 4)
            self.assertEqual((window.renderer.told, window.last_digest), ([], 'before'))

    def test_before_anything_is_read(self):
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        tick = source[source.index('    def _live_tick(self):'):]
        asked = tick.index('if reuse is True and items and not settling and not released and self._films_alone(items):')
        self.assertLess(tick.index('(classify if held else together)(modo.Scene(),items,self._geometry_cache,self._drag_reshaped if held else None) if items else True'), asked)
        self.assertLess(asked, tick.index('scene = self._capture(reuse'))


if __name__ == '__main__':
    unittest.main()

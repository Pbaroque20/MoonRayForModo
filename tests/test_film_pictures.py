# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A dwVintageFilter's film made by the preview itself of the pictures it makes (the owner, 2026-12-25: the film in RT with
XPU2, and with MoonLightIPR): one film for MoonRay's display filter and for the previews (vintage/film.isph, film_settings.h),
which films a preview can make and what it is told of one (film_told), and what the window keeps and shows of them
(buffer_cache, render), over stand-ins for Qt. What the film looks like is checked by test_vintage_presets and in Modo."""
import json
import hashlib
import re
import shutil
import sys
import tempfile
import types
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tests'))
from moonray_modo import entities, film_told, film_view, outputs, rdla  # noqa: E402
from test_filter_over_denoised import BLUR, FILM, KEY, OVER, QT, Signal, functions, scene  # noqa: E402


def read(path):
    return (ROOT / path).read_text(encoding='utf-8')


def words(line):
    """A told line as (buffer, {setting: text}, the table's file)."""
    line, _, table = line.partition(' table=')
    key, *rest = line.split(' ')
    return key, dict(word.split('=') for word in rest), table


class OneFilm(unittest.TestCase):
    def test_the_display_filter_and_the_previews_have_the_same(self):
        for kernels in ('vintage/VintageFilter.ispc', 'vintage/film_picture.ispc'):
            self.assertIn('#include "film.isph"', read(kernels))
        for program in ('vintage/VintageFilter.cc', 'vintage/film_picture.h'):
            self.assertIn('#include "film_settings.h"', read(program))
            self.assertIn('filmParameters(', read(program))
        self.assertIn('#include "../vintage/film_picture.h"', read('native-port/modo_film_image.h'))

    def test_every_setting_of_the_film_is_told_and_read(self):
        film = [key for key, held in entities.catalog()['VintageFilter']['attributes'].items() if held.get('group') == 'Film']
        self.assertEqual(sorted(film_told.SETTINGS), sorted(film))
        settings = read('vintage/film_settings.h')
        taken = re.findall(r'\{"(\w+)",&(\w+)\}', settings) + re.findall(r'name=="(\w+)"\)\{(\w+)=v', settings)
        self.assertEqual(sorted(name for name, _ in taken), sorted(film + ['frame']))
        self.assertFalse([pair for pair in taken if pair[0] != pair[1]], 'each into its own')

    def test_what_a_filter_was_left_at_is_the_same_in_both(self):
        settings, held = read('vintage/film_settings.h'), entities.catalog()['VintageFilter']['attributes']
        for name in film_told.SETTINGS:
            written = re.search(r'\b%s=([-0-9.]+)f?[,;]' % name, settings).group(1)
            self.assertAlmostEqual(float(written), float(held[name]['default']), msg=name)

    def test_two_images_of_a_process_do_not_share_their_memory(self):
        # Each image counted its own: MoonLightIPR's two had mappings of one name, and so one memory.
        self.assertIn('static inline std::atomic<unsigned> serial{0};', read('native-port/modo_shared_image.h'))


class Told(unittest.TestCase):
    """film_told: which films a preview makes itself, and what it is told of one."""

    def filter(self, name='Film', identity='film1', **parameters):
        return {'identity': identity, 'name': name, 'class': 'VintageFilter', 'parameters': parameters}

    def test_one_that_reads_the_beauty(self):
        self.assertEqual(film_told.of(scene(FILM, BLUR), KEY)['name'], 'Film')
        self.assertEqual(film_told.of(scene(FILM), OVER)['name'], 'Film', 'over the denoised beauty too')
        for key in ('beauty', 'denoised_beauty', 'albedo', entities.filter_key(BLUR), entities.filter_key({'identity': 'another'})):
            self.assertIsNone(film_told.of(scene(FILM, BLUR), key), key)
        for nothing in (None, {}, scene()):
            self.assertIsNone(film_told.of(nothing, KEY))

    def test_not_one_made_of_anything_else(self):
        for held in (self.filter(input='Albedo'), self.filter(input='Blur'), self.filter(), self.filter(input='Beauty', stock='none such')):
            self.assertIsNone(film_told.of(scene(held, BLUR), KEY), held['parameters'])
        # Nor of a display filter that has the beauty's name.
        self.assertIsNone(film_told.of(scene(FILM, dict(BLUR, name='Beauty')), KEY))
        # Of films one over the other, the first alone.
        second = self.filter('Second', 'film2', input='Film')
        self.assertEqual(sorted(film_told.made([dict(FILM), second])), [KEY])

    def test_the_rest_of_the_scene_is_not_looked_over(self):
        # Asked at each step of a drag: a VDB's file looked for, or every item validated, would be felt.
        smoke = {'identity': 'smoke', 'name': 'Smoke', 'class': 'VdbGeometry', 'parameters': {'model': 'C:/none/such.vdb', 'unknown': 1}}
        with patch.object(entities, 'resolve_vdb', side_effect=AssertionError('looked over')):
            self.assertTrue(film_told.line(scene(FILM, smoke), KEY))

    def test_the_line(self):
        held = self.filter(input='Beauty', stock=3, grain=.05, exposure=-.5, seed=4)
        key, settings, table = words(film_told.line(scene(held, frame=24.4), KEY, Path('C:/Some folder/table=1.mlt')))
        self.assertEqual((key, Path(table)), (KEY, Path('C:/Some folder/table=1.mlt')))
        self.assertEqual({name: settings.pop(name) for name in ('stock', 'grain', 'exposure', 'seed', 'frame', 'own')},
                         {'stock': '3', 'grain': '0.05', 'exposure': '-0.5', 'seed': '4', 'frame': '24', 'own': '1'})
        self.assertEqual(settings.pop('film_width_mm'), '24', "the camera's film, by which its grain is sized")
        catalog = entities.catalog()['VintageFilter']['attributes']
        self.assertEqual(settings, {name: rdla.number(catalog[name]['default']) for name in ('mix', 'halation', 'halation_um', 'grain_size_um', 'grain_motion', 'grain_period')})

    def test_what_is_left_out(self):
        line = film_told.line(scene(FILM), KEY)
        self.assertNotIn('table=', line)
        self.assertNotIn('frame=', line, 'a scene with no frame of its own')
        self.assertEqual(film_told.line(scene(FILM, frame=-3), OVER).split(' ')[0], OVER, 'the buffer looked at')
        self.assertIn(' frame=0 ', film_told.line(scene(FILM, frame=-3), KEY))
        self.assertEqual(film_told.line(scene(FILM, BLUR), 'beauty'), '')
        self.assertEqual(film_told.line(scene(FILM, BLUR), entities.filter_key(BLUR)), '')

    def test_the_film_s_own_width_and_the_camera_looked_through(self):
        self.assertIn(' film_width_mm=70 ', film_told.line(scene(dict(FILM, parameters=dict(FILM['parameters'], film_width_mm=70.0))), KEY))
        lens = {'identity': 'c', 'name': 'Camera', 'class': 'PerspectiveCamera', 'parameters': {'film_width_aperture': 18.0, 'modo_render_camera': True}}
        self.assertIn(' film_width_mm=18 ', film_told.line(scene(FILM, lens), KEY))


class Pixels:
    """A picture's bytes, by their number alone."""
    def __init__(self, width, height): self.size = width * height * 12
    def __len__(self): return self.size


class Kept(unittest.TestCase):
    """buffer_cache: a film the renderer makes itself, drawn or in numbers, among a render's buffers."""

    def cache(self, making=(), **more):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        space = functions('buffer_cache.py', 'publish_memory', 'publish', '_held_bytes', '_on_disk', uuid=uuid, shutil=shutil, Path=Path, QtCore=QT)
        cache = SimpleNamespace(closed=False, ready_shown=False, worker=None, held_memory=None, process=QT.QProcess(), root=Path(folder.name), key=KEY, serial=0,
                                job=None, progressive_scene=None, progressive=None, progressive_frames={}, frame=None, asked=[], making=lambda key: key in making, folders=set(),
                                compositor=SimpleNamespace(again=lambda: None), films=SimpleNamespace(again=lambda: None), _prune=lambda: None)
        cache._request = lambda: cache.asked.append(cache.ready_shown)
        for name in ('publish_memory', 'publish', '_held_bytes', '_on_disk'):
            setattr(cache, name, types.MethodType(space[name], cache))
        cache.__dict__.update(more)
        return cache

    def file(self, cache):
        path = cache.root / 'beauty.exr'
        path.write_bytes(b'x' * 32)
        return path

    def test_a_large_film_and_the_beauty_it_was_made_from_are_shown(self):
        # Past 5.6 Mpx the two took more than the bound, and were let go of as they came.
        cache, snapshot, size = self.cache(), scene(FILM), (3840, 2160)
        cache.publish_memory('albedo', *size, Pixels(*size), 'runtime', snapshot, 'XPU2')
        beauty = size + (Pixels(*size),)
        cache.publish_memory(KEY, *size, Pixels(*size), 'runtime', snapshot, 'XPU2', beside={'beauty': beauty})
        self.assertEqual(sorted(cache.progressive_frames), ['beauty', KEY], 'the older one goes')
        self.assertIs(cache.progressive_frames['beauty']['linear']['beauty'][2], beauty[2])
        # What belongs together is counted once: smaller ones stay.
        cache, size = self.cache(), (1920, 1080)
        cache.publish_memory('albedo', *size, Pixels(*size), 'runtime', snapshot, 'XPU2')
        cache.publish_memory(KEY, *size, Pixels(*size), 'runtime', snapshot, 'XPU2', beside={'beauty': size + (Pixels(*size),)})
        self.assertEqual(sorted(cache.progressive_frames), ['albedo', 'beauty', KEY])

    def test_the_film_drawn_last_stays_up_as_a_render_ends(self):
        # Its files have no film in them: the numbers held, of a picture before, were shown for a moment.
        snapshot = scene(FILM)
        for making, partial, up in (((KEY,), False, True), ((), False, False), ((KEY,), True, False)):
            cache = self.cache(making, ready_shown=True)
            cache.publish({'beauty': self.file(cache)}, 'runtime', snapshot, 'XPU2', partial=partial)
            self.assertEqual((cache.ready_shown, cache.asked), (up, [up]), (making, partial))

    def test_its_numbers_go_on_to_the_finished_render(self):
        snapshot, film = scene(FILM), (4, 2, b'x' * 96)
        for scene_shown, held in ((snapshot, {KEY: film}), (scene(FILM), None)):
            cache = self.cache((KEY,))
            cache.publish_memory(KEY, *film, 'runtime', snapshot, 'XPU2', beside={'beauty': film})
            cache.publish({'beauty': self.file(cache)}, 'runtime', scene_shown, 'XPU2')
            self.assertEqual(cache.frame.get('linear'), held)
            self.assertEqual(cache.progressive_frames, {})

    def test_chosen_over_the_denoised_beauty_a_finished_render_shows_the_film_it_has(self):
        start = functions('buffer_cache.py', '_start', hashlib=hashlib, json=json, outputs=outputs)['_start']
        for frame, shown in (({'files': {'beauty': 'b.exr'}, 'linear': {KEY: (4, 2, b'')}}, KEY), ({'files': {'beauty': 'b.exr', KEY: 'f.exr'}}, KEY)):
            frame = dict(frame, folder=Path('.'), snapshot=scene(FILM), converted=True)
            cache = SimpleNamespace(key=OVER, display={}, serial=1, notice=Signal(), making=lambda key: False, progressive_frames={}, frame=frame, job=None,
                                    _prune=lambda: None, denoiser=SimpleNamespace(job=None), films=SimpleNamespace(job=None), shown=[],
                                    _display_of=lambda snapshot, key=None: {})
            cache._show = lambda: cache.shown.append(cache.job['key'])
            with patch.object(Path, 'is_file', lambda path: True):
                start(cache)
            self.assertEqual((cache.shown, cache.notice.heard), ([shown], []))


class Renderer(unittest.TestCase):
    """render.Renderer: what it asks of the session for a film, and what it makes of what comes."""
    NAMES = ('_film_told', '_film_table_due', '_film_looked', '_film_made', '_film_shown', '_film_beside', '_display_table', '_filtering')

    def renderer(self, snapshot, display, **more):
        r = SimpleNamespace(active={'snapshot': snapshot, 'runtime': 'the runtime'}, film_key='', film_beauty=None, film_srgb=False, film_late=False,
                            closed=False, canceled=False, using_moonlightipr=False, session=SimpleNamespace(running=lambda: True), backend_status='XPU2',
                            told=[], film_tables=SimpleNamespace(on=False))
        r.film_tables.start = lambda: setattr(r.film_tables, 'on', True)
        r.film_tables.stop = lambda: setattr(r.film_tables, 'on', False)
        r.buffers = SimpleNamespace(key=KEY, display=display, displayed=None, ready_shown=True)
        r.buffers._display_of = lambda snapshot, key=None: film_view.shown(r.buffers.display, snapshot, key) if key else r.buffers.display
        for name, function in functions('render.py', *self.NAMES).items():
            if name in self.NAMES:
                setattr(r, name, types.MethodType(function, r))
        r._select_view = lambda key: (r.told.append(r._film_told(key)), r._film_looked(key))
        r.__dict__.update(more)
        return r

    def test_the_table_a_film_is_drawn_through(self):
        made = []

        def table(display, runtime, folder):
            made.append((display['view'], display['exposure'], runtime))
            return Path('C:/tables/%s %g.mlt' % (display['view'], display['exposure']))
        with patch('moonray_modo.display_table.table', table):
            r = self.renderer(scene(FILM), {'view': 'aces', 'exposure': 0.0})
            r._select_view(KEY)
            self.assertTrue(r.told[-1].startswith(KEY + ' stock=4 '))
            self.assertEqual(words(r.told[-1])[2], str(Path('C:/tables/srgb 0.mlt')), 'in plain sRGB, whatever the view')
            self.assertEqual((made, r.film_tables.on, r.film_srgb), ([('srgb', 0.0, 'the runtime')], False, True))
            # The exposure dragged: a table is not made for each it passes, but for the one it is left at.
            for exposure in (.5, 1.0, 1.5):
                r.buffers.display = dict(r.buffers.display, exposure=exposure)
                r._select_view(KEY)
                self.assertNotIn('table=', r.told[-1])
            self.assertEqual((len(made), r.film_tables.on), (1, True))
            r._film_table_due()
            self.assertEqual((words(r.told[-1])[2], made[1:], r.film_tables.on), (str(Path('C:/tables/srgb 1.5.mlt')), [('srgb', 1.5, 'the runtime')], False))
            # A render begun again asks nothing of the display processor.
            r._select_view(KEY)
            self.assertEqual((r.told[-1], len(made)), (r.told[-2], 2))

    def test_one_that_cannot_be_drawn_comes_as_numbers(self):
        with patch('moonray_modo.display_table.table', lambda *asked: None):
            r = self.renderer(scene(FILM), {'view': 'aces', 'exposure': 0.0})
            for _ in range(2):
                r._select_view(KEY)
                self.assertEqual(('table=' in r.told[-1], r.told[-1].split(' ')[0], r.film_tables.on), (False, KEY, False))

    def test_what_is_no_film_of_its_own_is_told_nothing(self):
        with patch('moonray_modo.display_table.table', side_effect=AssertionError('no table is wanted')):
            r = self.renderer(scene(FILM, BLUR), {'view': 'aces'})
            self.assertEqual([r._film_told(key) for key in ('beauty', 'denoised_beauty', entities.filter_key(BLUR))], [''] * 3)
            for active in (None, {'snapshot': dict(scene(FILM), _draft=2), 'runtime': 'r'}):
                r.active = active
                self.assertEqual(r._film_told(KEY), '', "nor a draft's lines")

    def test_the_picture_it_was_made_from_is_kept_beside_it(self):
        r = self.renderer(scene(FILM), {}, film_key=KEY)
        beauty, film = b'the beauty', b'the film'
        self.assertIsNone(r._film_beside(7, 'beauty', 4, 2, beauty), 'by itself it is not shown')
        self.assertEqual(r._film_beside(7, KEY, 4, 2, film), {'beauty': (4, 2, beauty)})
        self.assertEqual(r._film_beside(8, KEY, 4, 2, film), {}, 'another render')
        self.assertEqual(r._film_beside(7, 'albedo', 4, 2, film), {})
        r._film_looked('')
        self.assertIsNone(r.film_beauty)

    def test_what_is_looked_at(self):
        r = self.renderer(scene(FILM), {})
        self.assertFalse(r._film_made(KEY))
        r._film_looked(KEY)
        self.assertTrue(r.buffers.ready_shown, 'the session draws it over what is up')
        self.assertEqual([r._film_made(key) for key in (KEY, OVER, 'beauty', 'denoised_beauty')], [True, True, False, False])
        self.assertFalse(r.film_late)
        # Gone, or stopped, it may draw none: what is held is shown.
        for gone in (dict(canceled=True), dict(session=SimpleNamespace(running=lambda: False)),
                     dict(using_moonlightipr=True, moonlightipr=SimpleNamespace(running=lambda: False))):
            r = self.renderer(scene(FILM), {}, film_key=KEY, **gone)
            r._film_looked(KEY)
            self.assertEqual((r.buffers.ready_shown, r.film_late), (False, False), gone)
            r._film_looked('')
            self.assertEqual(r.film_late, r.canceled, 'put away after Stop')
        r = self.renderer(scene(FILM), {}, film_key=KEY, film_srgb=True)
        r._film_shown('its scene')
        shown = r.buffers.displayed
        self.assertEqual((shown['key'], shown['film'], shown['snapshot'], shown['linear'], shown['files']), (KEY, True, 'its scene', {}, {}))


if __name__ == '__main__':
    unittest.main()

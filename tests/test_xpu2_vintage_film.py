# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A dwVintageFilter's film looked at in XPU2's realtime (the owner, 2026-12-25): XPU2 develops the pictures it makes, Rhea's
while the camera is dragged, its own frames and the one at rest, as the last thing done to them (native-port/modo_film_image.h).
Which films the window offers there, what the session is told and when, what becomes of the pictures that come, and that none of
it reaches a program of the graphics card. Over stand-ins for Qt; the pictures themselves are for a build of XPU2 to show."""
import json
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tests'))
import test_filter_over_denoised as over  # noqa: E402
from moonray_modo import denoised_filters, entities, film_view, native, outputs  # noqa: E402
from test_bucket_settings import persistent_session  # noqa: E402
from test_filter_over_denoised import BLUR, FILM, KEY, OVER, TOON, functions, scene  # noqa: E402

XPU2 = ROOT / 'xpu2/interactive'
KIT = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
DOF = entities.filter_key(BLUR)


def read(path):
    return Path(path).read_text(encoding='utf-8')


def part(source, first, last):
    at = source.index(first)
    return source[at:source.index(last, at)]


class Session(unittest.TestCase):
    """XPU2's session program: where the film is, and what is compiled again for it."""
    SOURCE = read(XPU2 / 'xpu2_session.cc')

    def test_the_last_thing_done_to_a_picture(self):
        # Every picture for the kit goes through FadingShared's image, after the denoiser, the upscaling and the screen's fade.
        fading = part(self.SOURCE, 'class FadingShared {', '\n};')
        self.assertIn('ModoFilmImage image;', fading)
        # (By itself, how deep the picture at rest lies: no picture.)
        self.assertEqual(re.findall(r'.*ModoSharedImage.*', self.SOURCE), ['    ModoSharedImage restingDepths;      // how deep the picture at rest lies (native-port/picture_depths.h), by itself'])
        # A fade begins from the session's own last picture, never from one that has the film's grain in it.
        self.assertIn('image.last(f.from, n * 3)', fading)
        self.assertNotIn('image.picture()', fading)
        self.assertIn('if (useShared) shared.image.watch(directory / "film.txt");', self.SOURCE)
        # A drag's picture is left in numbers, for the film to be drawn.
        self.assertIn('if (!displayHere || shared.image.films()) return false;', self.SOURCE)

    def test_no_program_of_the_graphics_card_is_made_from_it(self):
        headers = read(XPU2 / 'build_async.py').split('HEADERS')[1].split('\n\n')[0]
        # (The vintage lens's trace is among them, from the same folder: that one is the card's.)
        for name in ('film', 'VintageStocks', 'display_lut', 'modo_shared_image'):
            self.assertNotIn(name, headers)
        programs = [path for path in XPU2.glob('*.cu')]
        self.assertTrue(programs)
        for path in programs:
            self.assertNotIn('modo_film_image', read(path), path.name)

    def test_the_build_makes_its_kernels_and_says_so(self):
        build = read(XPU2 / 'build_session.py')
        self.assertIn("film, film_flags = film_kernels(source, work / 'film', target)", build)
        self.assertIn("*kernels, *film, '-lcfgmgr32'", build)
        self.assertIn('kernel_flags + film_flags)', build)
        self.assertIn("manifest['film'] = 1", build)
        self.assertLess(build.index("manifest['film'] = 1"), build.index("(rt / 'xpu2-runtime.json').write_text("))
        film = read(XPU2 / 'session_film.py')
        for name in ('vintage/film.isph', 'vintage/film_picture.ispc', 'vintage/film_picture.h', 'vintage/film_settings.h', 'vintage/VintageStocks.h',
                     'moonlightipr/session/display_lut.h'):
            self.assertIn("'%s'" % name, film)
            self.assertTrue((ROOT / name).is_file(), name)
        # The same film on every processor.
        self.assertIn("'--opt=disable-fma'", film)


class Runtime(unittest.TestCase):
    def shows(self, record):
        with tempfile.TemporaryDirectory() as folder:
            if record is not None:
                (Path(folder) / 'xpu2-runtime.json').write_text(record, encoding='utf-8')
            with patch.object(native, 'xpu2_runtime', lambda: Path(folder)):
                return native.xpu2_shows_film()

    def test_the_running_one_is_asked(self):
        self.assertTrue(self.shows(json.dumps({'programs': [], 'film': 1})))
        for older in (json.dumps({'programs': []}), None, '{', '[]'):
            self.assertFalse(self.shows(older), older)


class Told(unittest.TestCase):
    """persistent.Session: the film's line in the session's folder."""

    def test_in_the_session_s_folder(self):
        look = persistent_session().look_through
        with tempfile.TemporaryDirectory() as folder:
            state, said = SimpleNamespace(root=Path(folder)), Path(folder) / 'film.txt'
            for nothing in ('', None):
                look(state, nothing)
            self.assertFalse(said.exists(), 'nothing is written where no film is looked at')
            look(state, KEY + ' stock=3 own=1 table=C:/Users/Zoë/a table.mlt')
            self.assertEqual(said.read_text(encoding='utf-8'), KEY + ' stock=3 own=1 table=C:/Users/Zoë/a table.mlt')
            # The folder emptied as the session is started again (_launch, _none_written): said again.
            said.unlink()
            look.__globals__['_none_written'](Path(folder))
            look(state, state.film)
            self.assertTrue(said.read_text(encoding='utf-8').startswith(KEY))
            look(state, '')
            self.assertEqual((said.read_text(encoding='utf-8'), state.film), ('', ''))
        look(SimpleNamespace(root=None), KEY)       # no folder yet: said once there is one

    def test_again_as_it_is_started(self):
        launch = part(read(KIT / 'persistent.py'), '    def _launch(self', '    def _dispatch')
        self.assertLess(launch.index('path.unlink()'), launch.index("self.look_through(getattr(self,'film',''))"))
        self.assertLess(launch.index("self.look_through(getattr(self,'film',''))"), launch.index('self.process.start('))


class Listed(unittest.TestCase):
    """The preview window (panel): the films in the list while XPU2's realtime runs, and choosing one."""

    def window(self, films=(KEY,), running=True, **more):
        more.setdefault('following', True)
        more.setdefault('xpu2', True)
        held = over.Window('test_where_it_is_listed')
        window = held.window(_xpu2_films=lambda: set(films), _ipr_refine_scene={'entities': []}, **more)
        window.renderer.session = SimpleNamespace(running=lambda: running)
        held.limit(window)
        del window.said[:]
        return held, window

    def test_which_filters_it_can_be_seen_through(self):
        def item(entity):
            return entity['name'], entity['identity'], entity['class'], tuple((k, v) for k, v in entity['parameters'].items() if isinstance(v, str))
        second = dict(FILM, identity='film2', name='Second', parameters={'input': 'Film'})
        self.assertEqual(denoised_filters.films([item(e) for e in (TOON, FILM, BLUR, second)]), {KEY})
        self.assertEqual(denoised_filters.films([('Film', 'film1', 'VintageFilter', (('input', ''),))]), {KEY}, 'one left empty takes the beauty')
        self.assertEqual(denoised_filters.films([]), set())

    def test_only_in_a_realtime_of_an_xpu2_that_makes_them(self):
        films = functions('panel.py', '_xpu2_films')['_xpu2_films']
        found = (('Film', 'film1', 'VintageFilter', (('input', 'Beauty'),)),)
        for realtime, shows, expected in ((True, True, {KEY}), (False, True, set()), (True, False, set())):
            with patch.object(native, 'xpu2_shows_film', lambda: shows):
                self.assertEqual(films(SimpleNamespace(_xpu2_realtime=lambda: realtime, _filters_found=found)), expected)
                self.assertEqual(films(SimpleNamespace(_xpu2_realtime=lambda: realtime)), set(), 'none looked for yet')

    def test_the_list(self):
        self.assertEqual(self.window()[1].buffer.listed(), ['beauty', KEY, OVER], 'and over the denoised beauty: the choice stands as realtime goes off')
        self.assertEqual(self.window(denoiser='off')[1].buffer.listed(), ['beauty', KEY])
        self.assertEqual(self.window(films=())[1].buffer.listed(), ['beauty'])
        # With realtime off all is as it was.
        self.assertEqual(self.window(following=False)[1].buffer.listed(), over.Window('test_where_it_is_listed').window().buffer.listed())

    def test_one_chosen_stays_chosen(self):
        for key in (KEY, OVER):
            self.assertEqual(self.window(chosen=key)[1].buffer.currentData(), key)
        # But for one XPU2 cannot be seen through, and one that is no film of its own any more.
        held, window = self.window(chosen=KEY)
        window._xpu2_films = set
        held.limit(window)
        self.assertEqual(window.buffer.currentData(), 'beauty')
        self.assertEqual(self.window(chosen=entities.filter_key(TOON))[1].buffer.currentData(), 'beauty')
        self.assertEqual(self.window(chosen='denoised_beauty')[1].buffer.currentData(), 'beauty')

    def test_going_between_them_renders_nothing(self):
        held, window = self.window()
        for key in (KEY, OVER, KEY, 'beauty'):
            held.choose(window, key)
        self.assertEqual(window.said, [('show', key) for key in (KEY, OVER, KEY, 'beauty')])

    def test_but_where_xpu2_was_let_go_of(self):
        for key in (KEY, OVER):
            held, window = self.window(running=False)
            self.assertEqual(held.choose(window, key), [('show', key), ('render', key)], 'idle for long, its picture is gone')
        # A diagnostic realtime renders beside the beauty is rendered for as before.
        held, window = self.window()
        window.buffer.rows.append(['PBR validity', 'pbr_validity'])
        self.assertEqual(held.choose(window, 'pbr_validity'), [('show', 'pbr_validity'), ('render', 'pbr_validity')])


class Looked(unittest.TestCase):
    """render.Renderer: what XPU2's session is told of a film, and what is made of the pictures it sends."""
    NAMES = ('_xpu2_film', '_film_told', '_film_table_due', '_film_looked', '_film_made', '_film_shown', '_film_beside', '_display_table', '_filtering',
             '_select_view', '_picture_snapshot', '_persistent_memory', '_xpu2_fallback', '_film_by_moonray', '_gathered', 'keep_progress',
             'films_apart', 'films_set')

    def setUp(self):
        for held in (patch('moonray_modo.display_table.table', lambda display, runtime, folder: Path('C:/tables/%s.mlt' % display['view'])),
                     patch.dict(sys.modules, {'moonray_modo.property_notifications': SimpleNamespace(notify=lambda: None)}),
                     patch.object(native, 'xpu2_shows_film', lambda: self.shows)):
            held.start()
            self.addCleanup(held.stop)
        self.shows, self.later = True, []

    def renderer(self, held=None, realtime=True, **more):
        session = SimpleNamespace(film=None, view=None, xpu2_refused=None, there=True)
        session.running = lambda: session.there
        session.look_through = lambda line: setattr(session, 'film', line)
        session.select_view = lambda key: setattr(session, 'view', key)
        timer = SimpleNamespace(singleShot=lambda wait, call: self.later.append(call))
        space = functions('render.py', *self.NAMES, native=native, outputs=outputs, QtCore=SimpleNamespace(QTimer=timer), _DRAG=None,
                          xpu2_refusal=functions('persistent.py', 'refusal', VINTAGE_OPTICS='its optics')['refusal'])
        r = SimpleNamespace(session=session, active=dict(snapshot=dict(held or scene(FILM, BLUR), **({'_realtime': True} if realtime else {})), runtime='the runtime',
                                                         output=None, moonlightipr=False, width=4, height=2, generation=3),
                            pass_xpu2=True, using_session=True, using_moonlightipr=False, session_serial=9, shown_serial=0, drag_steps={}, gather=None, passes=[],
                            film_key='', film_beauty=None, film_srgb=False, film_late=False, closed=False, canceled=False, pending=None, phase='render', smart=None,
                            generation=3, begun=[], backend_status='XPU2', backend_log='', frames_shown=0, _picture_seen=lambda *seen: None, denoise_guides={},
                            status=SimpleNamespace(emit=self.fail), film_tables=SimpleNamespace(start=lambda: None, stop=lambda: None),
                            xpu2_fell_back=SimpleNamespace(emit=lambda reason: None), kept=SimpleNamespace(emit=lambda done: None))
        r._begin_pending = lambda: r.begun.append(r.pending)
        r.stop = lambda keep=False: setattr(r, 'canceled', True)
        buffers = r.buffers = SimpleNamespace(key=KEY, display={'view': 'aces', 'exposure': 0.0}, displayed=None, ready_shown=False, drawn=[], kept=[], progressive='a picture',
                                              keep=lambda *pictures: True)
        buffers._display_of = lambda snapshot, key=None: film_view.shown(buffers.display, snapshot, key) if key else buffers.display

        def show(width, height, pixels):
            buffers.ready_shown = True
            buffers.drawn.append(pixels)

        def publish(key, width, height, pixels, runtime, snapshot, backend, beside=None):
            buffers.ready_shown = False
            buffers.kept.append((key, pixels, {name: other[2] for name, other in (beside or {}).items()}))
        buffers.show_ready, buffers.publish_memory = show, publish
        for name in self.NAMES:
            setattr(r, name, types.MethodType(space[name], r))
        r.__dict__.update(more)
        return r

    def look(self, r, key):
        """As the list has the preview look at a buffer (buffer_cache.select)."""
        r.buffers.key = key
        r._select_view(key)
        return r.session

    def take(self, r, serial, key, pixels=b''):
        r._persistent_memory((serial, key, 4, 2, pixels))

    def test_the_film_is_told_and_the_view_stays_the_beauty(self):
        r = self.renderer()
        for key in (KEY, OVER):
            session = self.look(r, key)
            self.assertTrue(session.film.startswith(KEY + ' stock=4 '), 'over the denoised beauty it is the same picture')
            self.assertTrue(session.film.endswith(' own=1 table=' + str(Path('C:/tables/srgb.mlt'))))
            self.assertEqual((session.view, r.film_key, r._film_made(key)), ('beauty', KEY, True))
        for key, view in (('beauty', 'beauty'), (DOF, DOF)):
            session = self.look(r, key)
            self.assertEqual((session.film, session.view, r.film_key), ('', view, ''))

    def test_a_film_set_otherwise_is_told_again_alone(self):
        for key, told in ((KEY, True), (OVER, True), ('beauty', False)):
            r = self.renderer(preview_files={'beauty': 'a file'})
            self.look(r, key)
            self.assertTrue(r.films_apart(), key)
            r.active['snapshot']['entities'] = [dict(FILM, parameters=dict(FILM['parameters'], stock=2, grain=0.5)), BLUR]
            r.films_set()
            self.assertEqual(r.session.film.startswith(KEY + ' stock=2 ') and ' grain=0.5 ' in r.session.film, told, key)
            self.assertEqual(r.begun, [])

    def test_where_the_render_has_its_films(self):
        """Rendered again then, as for any edit: a film among MoonRay's outputs, another filter looked at, a render to a file, one
        about to begin or being written, one stopped."""
        for name, more in {'an output': dict(preview_files={'beauty': 'a file', KEY: 'another'}), 'to begin': dict(pending={'a': 'request'}), 'being written': dict(writer='a thread'),
                           'stopped': dict(canceled=True), 'closed': dict(closed=True), 'nothing yet': dict(active=None), 'no session': dict(using_session=False)}.items():
            r = self.renderer(preview_files={'beauty': 'a file'})
            r.buffers.key = 'beauty'
            self.assertTrue(r.films_apart())
            r.__dict__.update(more)
            self.assertFalse(r.films_apart(), name)
        r = self.renderer(preview_files={'beauty': 'a file'})
        self.look(r, DOF)
        self.assertFalse(r.films_apart(), 'a filter the session does not make')
        r = self.renderer(preview_files={'beauty': 'a file'})
        r.active['output'] = 'C:/frame.exr'
        r.buffers.key = 'beauty'
        self.assertFalse(r.films_apart())
        # MoonLightIPR has none in its scene at all.
        r = self.renderer(using_moonlightipr=True, moonlightipr=SimpleNamespace(running=lambda: True, stopping=False), film_key=KEY)
        self.assertTrue(r.films_apart())
        r.buffers.key = DOF
        self.assertFalse(r.films_apart())

    def test_whose_the_film_is_to_make(self):
        # A render, one to a file, MoonRay's realtime, a scene XPU2 left to it: a display filter is one of the outputs there.
        for name, r in {'a render': self.renderer(realtime=False), 'MoonRay': self.renderer(pass_xpu2=False), 'nothing yet': self.renderer(active=None),
                        'stopped, and gone': self.renderer(canceled=True)}.items():
            r.session.there = name != 'stopped, and gone'
            session = self.look(r, KEY)
            self.assertEqual((session.film, session.view, r.film_key), ('', KEY, ''), name)
        r = self.renderer()
        r.active['output'] = 'C:/frame.exr'
        self.assertEqual(self.look(r, KEY).film, '')
        r = self.renderer()
        r.session.xpu2_refused = 'no room for the scene'
        self.assertEqual(self.look(r, KEY).film, '')
        self.shows = False
        self.assertEqual(self.look(self.renderer(), KEY).film, '', 'an XPU2 built before it')

    def test_the_pictures_that_come(self):
        r = self.renderer()
        r.drag_steps = {7: dict(r.active['snapshot'], step=7), 8: dict(r.active['snapshot'], step=8)}
        self.look(r, KEY)
        # A drag: each step's picture drawn with its film. One drawn without, on its way as the film was chosen, is not shown.
        self.take(r, 7, 'display8_beauty', b'without')
        self.take(r, 7, 'display8_film', b'seven')
        self.assertEqual((r.buffers.drawn, r.buffers.displayed['key'], r.buffers.displayed['snapshot']['step']), ([b'seven'], KEY, 7))
        # At rest: drawn, and then in numbers, with the picture it was made of. That one by itself is not shown.
        self.take(r, 9, 'display8_film', b'nine')
        self.take(r, 9, 'beauty', b'its beauty')
        self.assertTrue(r.buffers.ready_shown)
        self.take(r, 9, KEY, b'its numbers')
        self.assertEqual((r.buffers.drawn, r.buffers.kept, r.frames_shown), ([b'seven', b'nine'], [(KEY, b'its numbers', {'beauty': b'its beauty'})], 2))
        # The film put away: the session gives its picture as it was, and draws a drag's through the display's table.
        self.look(r, 'beauty')
        self.take(r, 9, 'display8_film', b'late')
        self.take(r, 9, 'beauty', b'its beauty')
        self.take(r, 9, 'display8_beauty', b'without')
        self.assertEqual((r.buffers.drawn, r.buffers.kept[1:]), ([b'seven', b'nine', b'without'], [('beauty', b'its beauty', {})]))

    def test_after_stop(self):
        # Stopped, its session at rest with the last picture: seen through a film chosen then, and as it was once that is put away.
        r = self.renderer(shown_serial=9)
        self.take(r, 9, 'beauty', b'the last')
        r.canceled = True
        self.take(r, 9, 'beauty', b'none after a stop')
        self.assertEqual([kept[1] for kept in r.buffers.kept], [b'the last'])
        self.look(r, KEY)
        self.take(r, 8, 'display8_film', b'an older one')
        self.take(r, 9, 'display8_film', b'developed')
        self.look(r, 'beauty')
        self.take(r, 9, 'beauty', b'the last')
        self.assertEqual((r.buffers.drawn, [kept[1] for kept in r.buffers.kept]), ([b'developed'], [b'the last', b'the last']))

    def test_left_to_moonray_the_film_is_rendered(self):
        r = self.renderer()
        r.active['snapshot'].update(_camera_delta='moved', _xpu2_drag=True, _moved_alone=True, preview_buffer='beauty')
        self.look(r, OVER)
        r._xpu2_fallback('no room for the scene')
        self.assertEqual((r.session.film, r.film_key, r.begun), ('', '', []), 'once the session is done with what it reads')
        self.later.pop()()
        begun, = r.begun
        self.assertEqual((begun['generation'], r.generation, begun['snapshot']['preview_buffer']), (4, 4, OVER))
        self.assertFalse({'_camera_delta', '_xpu2_drag', '_moved_alone'} & set(begun['snapshot']))
        # Nothing of the sort where the beauty was looked at, nor after a stop, nor with a newer render on its way.
        for change in (dict(key='beauty'), dict(canceled=True), dict(pending={'newer': True})):
            r = self.renderer()
            self.look(r, KEY)
            r._xpu2_fallback('no room for the scene')
            r.buffers.key = change.pop('key', KEY)
            r.__dict__.update(change)
            self.later.pop()()
            self.assertEqual(r.begun, [])
        r = self.renderer()
        self.look(r, 'beauty')
        r._xpu2_fallback('no room for the scene')
        self.assertEqual(self.later, [])

    def test_a_render_begun_says_it_again(self):
        begin = part(read(KIT / 'render.py'), '    def _begin_pass', '    def hold_work')
        told = "if self.film_key or (self.pass_xpu2 and snapshot.get('_realtime') and self._filtering(self.buffers.key)):self._select_view(self.buffers.key)"
        self.assertLess(begin.index("self.pass_xpu2=snapshot['_xpu2']"), begin.index(told))
        # Made of the beauty, it is no output of the scene XPU2 is handed: that is the same text whichever is looked at.
        asked = "asked=dict(snapshot,preview_buffer='beauty' if self.film_key else request['snapshot'].get('preview_buffer','beauty'))"
        self.assertLess(begin.index(told), begin.index(asked))
        self.assertLess(begin.index(asked), begin.index('outputs.preview(asked)'))
        held = dict(scene(FILM), _realtime=True, _geometry_detail='fine')
        self.assertEqual(set(outputs.preview(dict(held, preview_buffer='beauty'))), {'beauty'})
        self.assertEqual(set(outputs.preview(dict(held, preview_buffer=KEY))), {'beauty', KEY}, "MoonRay's realtime renders it")

    def test_kept_as_it_is_stopped(self):
        # What is asked of the session as a render is kept are its own pictures, not the film's.
        r = self.renderer(safe_files=['saves'])
        self.look(r, KEY)
        with patch.object(native, 'drain_tiles', lambda: False), patch.dict(sys.modules, {
                'moonray_modo.persistent': SimpleNamespace(holds=lambda runtime: False, drains=lambda runtime: False)}):
            self.assertTrue(r.keep_progress())
        self.assertEqual((r.session.film, r.film_key), ('', ''))
        gather = r.gather
        for _ in range(5):
            for key in ('denoise_albedo', 'denoise_normal', 'beauty'):
                self.take(r, 9, key, b'x')
        while r.gather is not None:
            self.take(r, 9, r.gather['want'][0], b'x')
        self.assertIn('beauty', gather['got'])
        # Then the film over what is kept.
        self.assertTrue(r.canceled)
        self.assertEqual((r.session.film.split(' ')[0], r.film_key, r.film_late), (KEY, KEY, True))


if __name__ == '__main__':
    unittest.main()

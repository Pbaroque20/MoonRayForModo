# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A dwVintageFilter's film looked at in MoonLightIPR (the owner, 2026-12-25: there as in XPU2's realtime): its session puts the
pictures it has in memory through the film itself (native-port/modo_film_image.h), while the view is dragged, as a render
settles and at rest. Until then each went through files and a program of its own (live_filters), as every other display filter
still does, and the films of a session built before this one. What the session is told and when, which of its pictures are
shown, and what Stop, another renderer and Export AOVs make of it: the kit's own session and renderer over stand-ins for Qt,
with a made-up session program at the other end. The pictures themselves are for a build of MoonLightIPR to show."""
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import types
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tests'))
import test_filter_over_denoised as over  # noqa: E402
from moonray_modo import entities, film_view, native  # noqa: E402
from test_filter_over_denoised import BLUR, DOF, FILM, KEY, OVER, functions, qt_class, scene  # noqa: E402


class Timer(over.Timer):
    singleShot = staticmethod(lambda wait, call: None)


QT = SimpleNamespace(**dict(vars(over.QT), QTimer=Timer, QThread=object, QCoreApplication=SimpleNamespace(instance=lambda: None)))
SESSION = qt_class('moonlightipr_session.py', 'Session', QtCore=QT)
MODULE = SESSION.__init__.__globals__


def read(path):
    return (ROOT / path).read_text(encoding='utf-8')


def value(pixels):
    return round(struct.unpack_from('<f', pixels)[0])


class Program(unittest.TestCase):
    """The session program and its build."""
    SOURCE = read('moonlightipr/session/moonlightipr_session.cpp')

    def test_the_last_thing_done_to_a_picture(self):
        self.assertIn('ModoFilmImage sharedImage;', self.SOURCE)
        # Made of the picture as it is read for the kit, after the denoiser; an AOV has a name of its own, and passes by it.
        read = self.SOURCE.index('if (showDenoised) renderer.readDenoised(to); else renderer.readBeauty(to);')
        read = self.SOURCE[read:self.SOURCE.index('auto interrupted = [&]() {', read)]
        # (Between the two, in realtime, what a hazy lens spreads: rhea/lens_glow.h, over the denoised picture and before the film.)
        self.assertIn('if (settings.glow && lensGlow.of(*settings.glow, to, 3, settings.width, settings.height, several))', read)
        self.assertEqual(read.count('renderer.'), 2)
        # Handed over as numbers in one place, for the film to take; a drag's picture drawn on the card is handed over only where there is none.
        self.assertEqual(self.SOURCE.count('sharedImage.publishBytes(generation, pictureName(), settings.width, settings.height, 3 * sizeof(float),'), 1)
        self.assertIn('const auto drawsItself = [&] { return displayTable.ready() && aovShown < 0 && !passShown && !sharedImage.films(); };', self.SOURCE)
        self.assertIn('if (settings.drag && drawsItself()) {', self.SOURCE)
        # Another film is heard in the middle of a render, which goes on, and between two.
        self.assertIn('if (line.rfind("film ", 0) == 0) {', self.SOURCE)
        self.assertIn('if (verb == "film") {', self.SOURCE)
        # A picture is done once it is with the kit through its film: at a render's end, and as one is stopped.
        self.assertEqual(self.SOURCE.count('sharedImage.settled()) break;'), 2)

    def test_the_word_the_kit_looks_for(self):
        self.assertIn('if (word == "%s") image.look(film);' % MODULE['FILMS'].decode(), self.SOURCE)
        # And in a line of text as well, which no compiler takes apart.
        self.assertIn('"MoonLightIPR ignored a film not told as %s"' % MODULE['FILMS'].decode(), self.SOURCE)

    def test_the_build_makes_its_kernels(self):
        cmake, build = read('moonlightipr/CMakeLists.txt'), read('tools/build_moonlightipr.py')
        self.assertIn('session/subdivide.cpp ${filmObjects})', cmake)
        self.assertIn("FILM_ISPC = [ROOT / 'vintage' / name for name in ('film_picture.ispc', 'film.isph')]", build)
        # The same film on every processor, and there before the program is linked.
        self.assertIn("'--opt=disable-fma', '--pic', '--woff'], 'film')", build)
        self.assertLess(build.index("'--woff'], 'film')"), build.index("BIN / 'cmake.exe'"))
        for name in ('film_picture.ispc', 'film.isph', 'film_picture.h', 'film_settings.h'):
            self.assertTrue((ROOT / 'vintage' / name).is_file(), name)

    def test_no_kernel_of_the_graphics_card_knows_of_it(self):
        for path in sorted((ROOT / 'moonlightipr/src').rglob('*')):
            if path.suffix in ('.cu', '.h', '.cpp'):
                text = path.read_text(encoding='utf-8')
                self.assertFalse([name for name in ('modo_film_image', 'vintage/film', 'vintage/VintageStocks') if name in text], path.name)


class Asked(unittest.TestCase):
    """moonlightipr_session.shows_film: what the MoonLightIPR that runs can do."""

    def test_read_off_the_program(self):
        shows = MODULE['shows_film']
        with tempfile.TemporaryDirectory() as folder:
            self.assertFalse(shows(folder), 'none there')
            program = Path(folder) / MODULE['EXECUTABLE']
            program.write_bytes(b'MZ an older one, with its display command')
            self.assertFalse(shows(folder))
            program.write_bytes(b'MZ ' + b'\0' * 5000 + MODULE['FILMS'] + b'\0')
            self.assertTrue(shows(folder), 'and another put in its place is read again')
            with patch.object(Path, 'read_bytes', side_effect=AssertionError('read again')):
                self.assertTrue(shows(folder))


class MadeUp:
    """MoonLightIPR's session program as the kit sees it (moonlightipr_session.cpp, modo_film_image.h): it does what it was told
    since it was last read, and hands over the picture then looked at, of the scene it has. A picture is one number: a hundred
    for each scene, 1 as rendered, 2 denoised, 3 an AOV, and 10 more through a film."""

    def __init__(self):
        self.lines, self.waiting, self.said, self.up = [], [], [], True
        # The scene it has, what of it is looked at, and the last beauty it handed over.
        self.number, self.denoised, self.aov, self.film, self.last = 0, True, '', '', None

    def write(self, data):
        lines = data.decode('utf-8').splitlines()
        self.lines += lines
        self.waiting += lines

    def read(self):
        wanted = False
        while self.waiting:
            verb, _, rest = self.waiting.pop(0).partition(' ')
            if verb in ('scene', 'aov', 'view', 'film'):
                wanted = getattr(self, 'take_' + verb)(rest) or wanted
            else:
                wanted = False      # something else to do before the picture there is is sent again
        if wanted and self.number:
            self.picture()
        return self.said.pop(0).encode() if self.said else b''

    def take_scene(self, rest):
        self.number = int(rest.split(' ')[0])
        self.said.append('@@MODO_SESSION APPLIED %d\n' % self.number)
        return True

    def take_aov(self, rest):
        number, name = rest.split(' ')
        self.aov = name if int(number) else ''
        return True

    def take_view(self, rest):
        was, self.denoised = self.denoised, not rest.endswith(' beauty')
        return was != self.denoised

    def take_film(self, rest):
        word, _, film = rest.partition(' ')
        assert word == 'modo-film-v1', word
        was, self.film = self.film, film
        if self.film != was and self.last:
            self.beauty()
        return False                # made of the last beauty there, with nothing sent again

    def hand(self, key, number):
        self.said.append('@@MODO_SHARED %d %s 4 2 %d\n' % (number // 100, key, number))

    def picture(self):
        if self.aov:
            self.hand(self.aov, self.number * 100 + 3)
            self.last = self.last if self.film else None
        else:
            self.last = self.number * 100 + (2 if self.denoised else 1)
            self.beauty()

    def beauty(self):
        if self.film:
            self.hand('display8_film' if ' table=' in self.film else self.film.split(' ')[0], self.last + 10)
        else:
            self.hand('beauty', self.last)

    def rest(self):
        """No picture has come for a moment: the numbers of the last, its own first."""
        if self.film and self.last:
            self.hand('beauty', self.last)
            self.hand(self.film.split(' ')[0], self.last + 10)


class Preview(unittest.TestCase):
    """The preview window's renderer with MoonLightIPR's session, and what is on screen."""
    RENDERER = ('_moonlightipr_film', '_moonlightipr_look', '_moonlightipr_making', '_moonlightipr_memory', '_moonlightipr_shown', '_moonlightipr_flush',
                '_moonlightipr_filtered', '_moonlightipr_hold_first', '_moonlightipr_display_table', '_begin_moonlightipr', '_select_view', '_filtering',
                '_film_told', '_film_table_due', '_film_looked', '_film_made', '_film_shown', '_film_beside', '_display_table')
    TOOLS = ('_moonlightipr_linear', '_moonlightipr_scene', '_moonlightipr_listing', '_moonlightipr_fetch')

    def setUp(self):
        self.makes = True               # the session's program makes films
        idle = SimpleNamespace(IdleRelease=lambda *asked: SimpleNamespace(arm=lambda: None, cancel=lambda: None))

        def receive(line, pid, room=None):
            _, generation, key, width, height, number = line.split()
            count = int(width) * int(height) * (1 if key.startswith('display8_') else 3)
            return int(generation), key, int(width), int(height), struct.pack('<%df' % count, *[float(number)] * count)
        for held in (patch('moonray_modo.display_table.table', lambda display, runtime, folder: Path('C:/tables/%s.mlt' % display['view'])),
                     patch.dict(sys.modules, {'moonray_modo.idle_release': idle,
                                              'moonray_modo.picture_room': SimpleNamespace(Room=lambda: SimpleNamespace(let_go=lambda: None))}), patch('moonray_modo.shared_image.receive', receive),
                     patch.object(native, '_gpu', lambda: 'a card')):
            held.start()
            self.addCleanup(held.stop)
        for signal in ('output', 'ready', 'memory_image', 'acknowledged', 'warnings', 'failed', 'status', 'compiling', 'texture_demand'):
            getattr(SESSION, signal).to.clear()
            getattr(SESSION, signal).heard.clear()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.renderer = self.made()

    def made(self):
        program = self.program = MadeUp()
        session = SESSION(None)
        self.addCleanup(session.workspace.cleanup)
        session.process = SimpleNamespace(write=program.write, waitForBytesWritten=lambda most: True, state=lambda: int(program.up), processId=lambda: 1,
                                          readAllStandardOutput=lambda: SimpleNamespace(data=program.read))

        def submit(snapshot, directory, width, height, environment, generation, samples, denoise, runtime):
            session.directory, session.packed = directory, dict(id=generation, snapshot=snapshot)
        session.submit = submit
        QT.QProcess.NotRunning = 0
        space = functions('render.py', *self.RENDERER, DRAG_SAMPLES=1, MOONLIGHTIPR_SAMPLES=256, MOONLIGHTIPR_STATUS='MoonLightIPR', time=time, native=native,
                          moonlightipr_directory=lambda runtime: Path('its folder'), moonlightipr_supported=lambda directory: True,
                          moonlightipr_shows_film=lambda directory: self.assertEqual(directory, Path('its folder')) or self.makes)
        filters = SimpleNamespace(key=None, refused=None, chosen=[], taken=[], held=False, done=lambda serial: None, begin=lambda: 'beauty')

        def choose(key, *scene):
            filters.key = key
            filters.chosen.append(key)

        def take(packet):
            if filters.key is None or filters.held or packet[1] != 'beauty':
                return False
            filters.taken.append(value(packet[4]))
            r._moonlightipr_filtered((packet[0], filters.key) + tuple(packet[2:4]) + (struct.pack('<24f', *[value(packet[4]) + 50.0] * 24), {'beauty': tuple(packet[2:])}))
            return True
        filters.choose, filters.take, filters.hold = choose, take, lambda held: setattr(filters, 'held', held)
        r = SimpleNamespace(moonlightipr=session, live_filters=filters, active=None, closed=False, canceled=False, using_moonlightipr=False, moonlightipr_serial=0,
                            moonlightipr_frame=None, film_key='', film_beauty=None, film_srgb=False, film_late=False, backend_status='MoonLightIPR',
                            session=SimpleNamespace(running=lambda: False, select_view=lambda key: None), status=over.Signal(), failed=over.Signal(),
                            film_tables=SimpleNamespace(start=lambda: None, stop=lambda: None), _held_notes=lambda: '', _progress_tick=lambda: None,
                            _picture_seen=lambda *seen: None)
        r.buffers = self.cache(r)
        for name in self.RENDERER:
            setattr(r, name, types.MethodType(space[name], r))
        r.buffers.making = r._moonlightipr_making
        session.memory_image.connect(r._moonlightipr_memory)
        return r

    def cache(self, r):
        space = functions('buffer_cache.py', 'publish_memory', '_held_bytes', uuid=uuid, shutil=shutil, Path=Path, QtCore=QT)
        cache = SimpleNamespace(closed=False, ready_shown=False, worker=None, held_memory=None, process=SimpleNamespace(state=lambda: 0), root=self.folder, key='beauty',
                                serial=0, progressive_scene=None, progressive=None, progressive_frames={}, displayed=None, display={'view': 'aces', 'exposure': 0.0},
                                _prune=lambda: None, busy=lambda: False, screen=[])
        cache._display_of = lambda snapshot, key=None: film_view.shown(cache.display, snapshot, key) if key else cache.display

        def show_ready(width, height, data):
            cache.ready_shown = True
            cache.screen.append(value(data))

        def request():
            # (The denoised beauty comes under the beauty's name: buffer_cache._start.)
            key = 'beauty' if cache.key == 'denoised_beauty' else cache.key
            held = (cache.progressive_frames.get(key) or {}).get('linear', {}).get(key)
            if held and not cache.ready_shown and cache.screen[-1:] != [value(held[2])]:
                cache.screen.append(value(held[2]))
        cache.show_ready, cache._request = show_ready, request
        for name in ('publish_memory', '_held_bytes'):
            setattr(cache, name, types.MethodType(space[name], cache))
        return cache

    # ---- what is done to it
    def choose(self, key):
        """A buffer chosen in the list (buffer_cache.select)."""
        r = self.renderer
        shown = len(r.buffers.screen)
        r.buffers.key = key
        r._select_view(key)
        r.buffers._request()
        self.read()
        return r.buffers.screen[shown:]

    def render(self, snapshot, key=None):
        """A scene handed over (render.submit, _begin_pending)."""
        r = self.renderer
        if key:
            r.buffers.key = key
        r._told_with_the_scene = True
        if r.using_moonlightipr:
            r._select_view(r.buffers.key)
        r._told_with_the_scene = False
        r.active = dict(snapshot=snapshot, runtime='the runtime', width=4, height=2, environment=1.0, output=None)
        r._moonlightipr_display_table(snapshot, r.buffers.display)
        r.canceled, r.film_late, r.using_moonlightipr = False, False, True
        r._begin_moonlightipr()
        self.send(r.moonlightipr.packed)
        return self.read()

    def send(self, request):
        """A scene made ready, on a thread of its own, is sent (Session._packed)."""
        self.renderer.moonlightipr._send(request, self.folder / 'a scene.mls', {}, [])

    def read(self):
        """Whatever the session has said is read; the numbers on screen since."""
        shown = len(self.renderer.buffers.screen)
        while self.program.waiting or self.program.said:
            self.renderer.moonlightipr._read()
        return self.renderer.buffers.screen[shown:]

    def rest(self):
        self.program.rest()
        return self.read()

    def told(self, verb):
        """What the session has been told of this since it was last asked."""
        lines, self.program.lines = [line for line in self.program.lines if line.split(' ')[0] == verb], [line for line in self.program.lines if line.split(' ')[0] != verb]
        return lines

    def linear(self, key):
        held = (self.renderer.buffers.progressive_frames.get(key) or {}).get('linear', {}).get(key)
        return held and value(held[2])


class Looked(Preview):
    def test_the_film_is_told_and_its_pictures_are_shown_as_they_come(self):
        self.assertEqual(self.render(scene(FILM)), [101])
        self.assertEqual((self.told('film'), self.told('scene')), ([], ['scene 1 ' + str(self.folder / 'a scene.mls')]), 'nothing is said of films until one is looked at')
        self.assertEqual(self.choose(KEY), [111])
        line, = self.told('film')
        self.assertTrue(line.startswith('film modo-film-v1 %s stock=4 ' % KEY), line)
        self.assertTrue(line.endswith(' own=1 table=' + str(Path('C:/tables/srgb.mlt'))), 'drawn in plain sRGB, as a film is shown')
        self.assertEqual((self.renderer.buffers.displayed['key'], self.renderer.buffers.displayed['film']), (KEY, True))
        # Left alone, the numbers: the film's, and with them the beauty's, which choosing Beauty shows and Export AOVs writes.
        self.assertEqual(self.rest(), [])
        self.assertEqual((self.linear(KEY), self.linear('beauty'), self.renderer.buffers.ready_shown), (111, 101, False))
        # Beauty again, from the picture there is.
        self.assertEqual(self.choose('beauty'), [101])
        self.assertEqual((self.told('film'), self.told('scene')), (['film modo-film-v1 '], []), 'nothing was rendered for it')
        self.assertEqual(self.renderer.live_filters.taken, [], 'and no program of its own was run')

    def test_a_drags_steps_ask_for_the_picture_looked_at_alone(self):
        # The denoised beauty comes under the beauty's name. Each step asked for the beauty first and for the denoised one after it: the
        # session sent the undenoised picture in between, and could not tell how the step's own was looked at (2026-12-31).
        self.renderer.moonlightipr_wanted = True
        self.render(scene(), 'beauty')
        self.told('view')
        for _ in range(3):
            self.render(dict(scene(), _drag=True), 'beauty')
        said = [line.split(' ')[2] for line in self.told('view')]
        self.assertEqual(said, ['denoised'] * len(said))
        self.assertGreaterEqual(len(said), 3)
        # And chosen in the list, the beauty is what is asked for.
        self.choose('beauty')
        self.assertEqual([line.split(' ')[2] for line in self.told('view')], ['beauty'])
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/render.py').read_text(encoding='utf-8')
        self.assertIn('self._told_with_the_scene=moonlightipr\n', source)
        self.assertIn('finally:self._told_with_the_scene=False\n', source)

    def test_over_the_denoised_beauty(self):
        self.render(scene(FILM), OVER)
        self.assertEqual(self.renderer.buffers.screen[-1], 112)
        self.assertTrue(self.renderer.moonlightipr_denoises)
        self.assertEqual(self.choose(KEY)[-1:], [111])
        self.assertEqual(self.choose(OVER)[-1:], [112])
        self.assertEqual(self.choose('denoised_beauty')[-1:], [102])
        self.assertEqual(self.choose(OVER)[-1:], [112])
        self.assertEqual(self.choose('beauty')[-1:], [101])
        # From an AOV, and back.
        self.assertEqual([self.choose(key)[-1:] for key in ('alpha', KEY, 'alpha', OVER)], [[103], [111], [103], [112]])
        self.assertEqual(len(self.told('scene')), 1)

    def test_a_drag_goes_through_it_step_by_step(self):
        self.render(scene(FILM), KEY)
        self.told('film'), self.told('display')
        steps = []
        for step in range(3):
            steps += self.render(scene(FILM, _drag=True))
        self.assertEqual(steps, [211, 311, 411])
        self.assertEqual(set(self.told('display')), {'display 0 '}, 'not drawn through the table the beauty is')
        # Said with each scene, as the AOV is: a session started anew has not been told.
        lines = [line.split(' ')[0] for line in self.program.lines]
        self.assertEqual(len(self.told('film')), 3)
        self.assertNotIn('film', lines[:lines.index('scene')])

    def test_a_film_changed_is_another_picture_at_once(self):
        self.render(scene(FILM), KEY)
        self.told('film')
        self.renderer.active['snapshot'] = scene(dict(FILM, parameters={'input': 'Beauty', 'stock': 2}))
        self.assertEqual(self.choose(KEY), [111])
        line, = self.told('film')
        self.assertIn(' stock=2 ', line)

    def test_said_before_the_scene_and_so_of_its_first_picture(self):
        self.render(scene(FILM), KEY)
        # The session started anew, as after it was let go of: it has not been told.
        self.program.film, self.program.last = '', None
        self.program.lines.clear()
        self.send(dict(id=2, snapshot=scene(FILM)))
        verbs = [line.split(' ')[0] for line in self.program.lines]
        self.assertLess(verbs.index('film'), verbs.index('scene'))
        self.renderer.moonlightipr_serial = 2
        self.assertEqual(self.read(), [211])

    def test_an_older_session_and_the_other_filters_go_the_way_they_did(self):
        self.makes = False
        for key, films in ((KEY, False), (OVER, False), (DOF, True)):
            self.makes = films
            self.renderer = self.made()
            self.render(scene(FILM, BLUR))
            screen = self.choose(key)
            beauty = 102 if key == OVER else 101
            self.assertEqual((screen[-1], self.renderer.live_filters.taken[-1], self.renderer.live_filters.key), (beauty + 50, beauty, key))
            self.assertEqual((self.told('film'), self.renderer.film_key), ([], ''))
            self.assertTrue(self.renderer._moonlightipr_making(key))
        # From a film the session makes to a filter it cannot run, and back.
        self.assertEqual(self.choose(KEY)[-1], 111)
        self.assertIsNone(self.renderer.live_filters.key)
        self.assertEqual(self.choose(DOF)[-1], 151)
        self.assertEqual(self.told('film')[-1], 'film modo-film-v1 ')

    def test_one_of_either_kind_on_its_way_as_the_other_was_chosen(self):
        self.render(scene(FILM, _drag=True))
        r = self.renderer
        drawn = struct.pack('<8f', *[7.0] * 8)
        r._moonlightipr_memory((1, 'display8_film', 4, 2, drawn))
        self.assertNotIn(7, r.buffers.screen)
        self.choose(KEY)
        r._moonlightipr_memory((1, 'display8_beauty', 4, 2, drawn))
        self.assertNotIn(7, r.buffers.screen)
        r._moonlightipr_memory((1, 'beauty', 4, 2, drawn * 3))
        self.assertTrue(r.buffers.ready_shown, 'nor its own numbers by themselves, nor what was held of the film before them')

    def test_held_at_its_first_samples(self):
        # Preview Preferences > Hold at first samples: the film's first picture holds the render as any other's does.
        self.renderer.moonlightipr_hold_wanted = True
        self.render(scene(FILM), KEY)
        self.assertEqual((self.told('pause'), self.renderer.moonlightipr_first), (['pause'], 1))
        self.program.beauty()
        self.assertEqual((self.read(), self.told('pause')), ([111], []))

    def test_whose_the_film_is_to_make(self):
        self.render(scene(FILM), KEY)
        r = self.renderer
        self.assertTrue(r._film_made(KEY) and r._film_made(OVER) and r._moonlightipr_making(OVER))
        self.assertFalse(r._film_made(DOF) or r._film_made('beauty'))
        self.assertTrue(r._moonlightipr_film(KEY))
        self.assertEqual([r._moonlightipr_film(key) for key in ('beauty', 'denoised_beauty', 'albedo', DOF)], [''] * 4)
        # A draft's lines have none; nor has a session let go of, or being let go of, any picture to make one of.
        r.active['snapshot'] = scene(FILM, _draft=2)
        self.assertEqual(r._moonlightipr_film(KEY), '')
        r.active['snapshot'] = scene(FILM)
        r.moonlightipr.stopping = True
        self.assertEqual(r._moonlightipr_film(KEY), '')
        r.moonlightipr.stopping, self.program.up = False, False
        self.assertEqual(r._moonlightipr_film(KEY), '')
        r.moonlightipr.latest = {'directory': Path('its folder')}
        self.assertTrue(r._moonlightipr_film(KEY), 'but one about to be started')

    def test_let_go_of_what_it_made_stays(self):
        self.render(scene(FILM), KEY)
        self.rest()
        r = self.renderer
        self.program.up = False
        self.assertEqual(self.choose(KEY), [], 'looked at again: what is held of it')
        self.assertEqual((r.live_filters.taken, r.live_filters.key, r.buffers.ready_shown), ([], KEY, False))
        self.assertEqual(self.choose('beauty'), [101])
        # Chosen then, the beauty held goes through the program of its own.
        r.moonlightipr_beauty_denoised = False
        self.assertEqual((self.choose(KEY), r.live_filters.taken), ([151], [101]))


class Stopped(Preview):
    def stop(self):
        """render.stop: where a render cannot be brought to its end (settle)."""
        self.renderer.moonlightipr.stop()
        self.renderer.canceled = True

    def test_after_a_stop_the_last_picture_through_a_film_and_as_it_was(self):
        self.render(scene(FILM))
        self.stop()
        self.assertEqual(self.choose(KEY), [111])
        self.assertEqual(self.choose('beauty'), [101])
        self.assertEqual(self.choose(OVER)[-1:], [112])
        # Any other picture of a render that was stopped is not shown.
        r = self.renderer
        r.moonlightipr_serial = 3
        self.assertEqual([r._moonlightipr_shown((serial, OVER)) for serial in range(5)], [False, True, False, False, False])

    def test_a_film_put_away_after_a_stop_whose_beauty_never_came(self):
        self.render(scene(FILM), KEY)
        self.stop()
        self.assertEqual(self.choose('beauty'), [101])

    def test_with_no_film_nothing_comes_after_it(self):
        self.render(scene(FILM))
        self.stop()
        self.program.picture()
        self.assertEqual(self.read(), [])
        self.renderer.film_late = True
        self.assertEqual(self.read(), [])

    def test_the_picture_shown_last_comes_again_while_the_next_scene_loads(self):
        # Sent and not applied yet: the film chosen then is made of the picture on screen.
        self.render(scene(FILM))
        r = self.renderer
        take_scene, self.program.take_scene = self.program.take_scene, lambda rest: False
        self.render(scene(FILM))
        self.assertEqual(r.moonlightipr.current, 2)
        # (With no film ever looked at, it is passed over as it was.)
        came = len(SESSION.memory_image.heard)
        self.program.picture()
        self.read()
        self.assertEqual(len(SESSION.memory_image.heard), came)
        self.assertEqual(self.choose(KEY), [111])
        take_scene('2 a scene.mls')
        self.program.picture()
        self.assertEqual(self.read(), [211])
        # But not one of a scene before it.
        self.program.number = 1
        self.program.picture()
        self.assertEqual(self.read(), [])

    def test_another_renderer_s_picture_is_not_kept_from_view(self):
        begin = read('kit/MoonRayForModo/python/moonray_modo/render.py')
        begin = begin[begin.index('    def _begin_pending'):begin.index('    def _begin_moonlightipr')]
        for before, after in (("was=getattr(self,'using_moonlightipr',False)", "self.using_moonlightipr=self.active['moonlightipr']"),
                              ('self._begin_moonlightipr();return', "if was and getattr(self,'film_key',''):self._film_looked('')"),
                              ("if was and getattr(self,'film_key',''):self._film_looked('')", "self._begin_pass(self.active['generation'])")):
            self.assertLess(begin.index(before), begin.index(after))
        # The film drawn last has gone from the session's care with it: MoonRay's own is converted as it comes.
        self.render(scene(FILM), KEY)
        r = self.renderer
        r.using_moonlightipr = False
        r._film_looked('')
        self.assertEqual((r.buffers.ready_shown, r._film_made(KEY), r._moonlightipr_making(KEY)), (False, False, False))


class Exported(Preview):
    """Export AOVs and Save Image's alpha (panel_tools): each output asked of the session, and the preview left as it was."""

    def tools(self, denoiser=True):
        r = self.renderer

        def converted(command, **how):
            shutil.copyfile(command[1], command[3])
            return SimpleNamespace(returncode=0)

        def events():
            self.renderer.moonlightipr._read()
        for held in (patch.object(subprocess, 'run', converted), patch.object(native, 'environment', lambda runtime: {}), patch.object(time, 'sleep', self.waited)):
            held.start()
            self.addCleanup(held.stop)
        application = SimpleNamespace(QApplication=SimpleNamespace(processEvents=events))
        rows = [('Beauty', 'beauty'), ('Denoised Beauty', 'denoised_beauty'), ('Film', KEY), ('Film + Denoise', OVER), ('Blur', DOF), ('Alpha', 'alpha')]
        listed = SimpleNamespace(count=lambda: len(rows), itemData=lambda i: rows[i][1], itemText=lambda i: rows[i][0])
        tools = SimpleNamespace(renderer=r, buffer=listed, _denoiser_on=lambda: denoiser)
        space = functions('panel_tools.py', *self.TOOLS, QtWidgets=application, Path=Path)
        for name in self.TOOLS:
            setattr(tools, name, types.MethodType(space[name], tools))
        return tools

    waits = 0

    def waited(self, seconds):
        self.waits += 1
        self.assertLess(self.waits, 200, 'a picture that does not come')

    def fetched(self, tools, *keys):
        frame, folder = tools._moonlightipr_fetch(list(keys))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        return {key: value(Path(path).read_bytes()[-96:]) for key, path in frame['files'].items()}, tools._moonlightipr_skipped

    def test_every_output_whatever_is_looked_at(self):
        wanted = ('beauty', OVER, KEY, 'alpha', 'denoised_beauty', DOF)
        expected = {'beauty': 101, KEY: 111, 'alpha': 103, OVER: 112, 'denoised_beauty': 102, DOF: 151}
        for looked, shown in (('beauty', 101), (KEY, 111), (OVER, 112), ('denoised_beauty', 102)):
            for rested in (False, True):
                self.renderer = self.made()
                self.render(scene(FILM, BLUR))
                self.choose(looked)
                if rested:
                    self.rest()
                tools = self.tools()
                self.assertEqual(self.fetched(tools, *wanted), (expected, []), (looked, rested))
                self.assertEqual(len(self.told('scene')), 1, 'nothing rendered again')
                # What was looked at is looked at still.
                self.read(), self.rest()
                r = self.renderer
                self.assertEqual((r.buffers.screen[-1], r.film_key, r.live_filters.held), (shown, looked if looked in (KEY, OVER) else '', False))
                self.assertEqual((self.program.aov, self.program.denoised), ('', looked in (OVER, 'denoised_beauty')))
                self.assertEqual(r.buffers.making, r._moonlightipr_making)

    def test_the_newest_picture_and_the_film_again_after_it(self):
        # The film left alone once, and its scene rendered again since: the numbers held are not of the picture shown.
        snapshot = scene(FILM)
        self.render(snapshot, KEY)
        self.rest()
        self.render(snapshot)
        self.assertEqual((self.linear(KEY), self.renderer.buffers.screen[-1]), (111, 211))
        tools = self.tools()
        self.assertEqual(self.fetched(tools, KEY), ({KEY: 211}, []))
        # Nor is it left without its film by outputs that have none.
        self.assertEqual(self.fetched(tools, 'beauty', 'alpha'), ({'beauty': 201, 'alpha': 203}, []))
        self.read()
        self.assertEqual((self.renderer.film_key, self.renderer.buffers.screen[-1], bool(self.program.film)), (KEY, 211, True))

    def test_an_older_session_s(self):
        self.makes = False
        self.render(scene(FILM, BLUR), KEY)
        self.assertEqual(self.fetched(self.tools(), 'beauty', KEY, 'alpha'), ({'beauty': 101, KEY: 151, 'alpha': 103}, []))
        self.assertEqual((self.told('film'), self.renderer.live_filters.key), ([], KEY))

    def test_what_does_not_come_is_said(self):
        self.render(scene(FILM), KEY)
        tools = self.tools()
        clock = iter(range(10 ** 6))
        hand = self.program.hand
        self.program.hand = lambda key, number: hand(key, number) if key not in (OVER, 'alpha') else None
        with patch.object(time, 'monotonic', lambda: next(clock)):
            pictures, skipped = self.fetched(tools, OVER, 'alpha', 'beauty')
        self.assertEqual((pictures, skipped), ({'beauty': 101}, [OVER + ' (not made)', 'alpha (not sent)']))

    def test_what_is_offered(self):
        r = self.renderer
        tools = self.tools()
        with self.assertRaises(ValueError):
            tools._moonlightipr_listing()
        # A film alone has come, drawn: the session has every picture of it.
        snapshot = scene(FILM, BLUR)
        self.render(snapshot, KEY)
        self.assertEqual((self.linear('beauty'), r.buffers.progressive_scene), (None, None))
        held, names = tools._moonlightipr_listing()
        self.assertIs(held, snapshot)
        self.assertEqual([name for _, name in names], ['Beauty', 'Denoised Beauty', 'Film', 'Film + Denoise', 'Blur', 'Alpha'])
        self.assertEqual([name for _, name in self.tools(denoiser=False)._moonlightipr_listing()[1]], ['Beauty', 'Film', 'Blur', 'Alpha'])


del Preview     # (what the classes above are made of, with no test of its own)

if __name__ == '__main__':
    unittest.main()

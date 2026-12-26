# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A display filter over the denoised beauty is a buffer of its own, "dwVintageFilter + Denoise", beside the one the render
makes (the user, 2026-12-24: "for denoised version, we should add another denoiser pass, something like dwVintageFilter +
Denoise"). How it is named and listed, made and kept beside the render's, chosen while a render goes on, and asked of each
renderer. The code that needs Qt runs over stand-ins; the pictures themselves are checked by test_denoised_filters, and in
Modo by tools/probe_gui_film_denoise.py."""
import ast
import hashlib
import json
import mmap
import struct
import sys
import tempfile
import textwrap
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python'
sys.path.insert(0, str(KIT))
from moonray_modo import (compositor, denoised_filters, denoising, display, entities, film_view, moonlightipr_aovs,  # noqa: E402
                          native, options, outputs, rdla)

FILM = {'identity': 'film1', 'name': 'Film', 'class': 'VintageFilter', 'matrix': rdla.IDENTITY, 'parameters': {'input': 'Beauty', 'stock': 4}}
BLUR = {'identity': 'dof1', 'name': 'Blur', 'class': 'DofDisplayFilter', 'matrix': rdla.IDENTITY, 'parameters': {'input': 'Beauty', 'depth': 'Camera depth'}}
TOON = {'identity': 'toon1', 'name': 'Toon', 'class': 'ToonDisplayFilter', 'matrix': rdla.IDENTITY,
        'parameters': {'input_albedo': 'Albedo', 'input_depth': 'Camera depth', 'input_diffuse': 'Direct diffuse',
                       'input_glossy': 'Direct glossy', 'input_normal': 'Shading normal'}}
KEY, DOF = entities.filter_key(FILM), entities.filter_key(BLUR)
OVER, DOF_OVER = entities.denoised_key(KEY), entities.denoised_key(DOF)


def scene(*filters, **extra):
    return dict({'camera': {'matrix': rdla.IDENTITY, 'focal_mm': 35, 'film_mm': 24.0}, 'meshes': [], 'entities': list(filters)}, **extra)


def functions(module, *names, **given):
    """These functions of a module that needs Qt, over what is given in place of what it imports."""
    path = KIT / 'moonray_modo' / module
    held = [node for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))) if isinstance(node, ast.FunctionDef) and node.name in names]
    assert sorted(node.name for node in held) == sorted(names), (names, [node.name for node in held])
    for node in held:
        node.decorator_list = []
    space = dict({'__package__': 'moonray_modo', '__name__': 'moonray_modo.' + path.stem}, **given)
    exec(compile(ast.Module(body=held, type_ignores=[]), str(path), 'exec'), space)
    return space


class Signal:
    def __init__(self, *kinds):
        self.heard, self.to = [], []

    def connect(self, function):
        self.to.append(function)

    def emit(self, *said):
        self.heard.append(said[0] if len(said) == 1 else said)
        for function in self.to:
            function(*said)


class Process:
    """Qt's process: started, and ended by the test."""
    NotRunning, Running, NormalExit, FailedToStart, MergedChannels = range(5)

    def __init__(self, parent=None):
        self.readyReadStandardOutput, self.finished, self.errorOccurred = Signal(), Signal(), Signal()
        self.running, self.output, self.written, self.started = False, b'', b'', []

    def setProcessChannelMode(self, mode): pass
    def setProcessEnvironment(self, environment): pass
    def setProgram(self, program): self.program = program
    def setArguments(self, arguments): self.arguments = [str(a) for a in arguments]
    def state(self): return self.Running if self.running else self.NotRunning
    def readAllStandardOutput(self): return SimpleNamespace(data=lambda: self.output)
    def errorString(self): return 'no such program'
    def write(self, data): self.written += data
    def kill(self): self.end(62097, pictures=False)

    def start(self):
        self.running = True
        self.started.append(self.arguments)

    def end(self, code=0, pictures=True):
        """The program ends, having written the pictures it was asked for."""
        said = self.arguments
        if pictures:
            for at in [i for i, word in enumerate(said) if word == '--output']:
                Path(said[at + 2]).write_bytes(b'picture of ' + said[at + 1].encode())
        self.running = False
        self.finished.emit(code, self.NormalExit)


class Environment:
    def insert(self, key, value): pass


class Timer:
    def __init__(self, parent=None): self.timeout = Signal()
    def setSingleShot(self, on): pass
    def setInterval(self, wait): pass
    def start(self, wait=None): self.waiting = wait
    def stop(self): self.waiting = None


QT = SimpleNamespace(QObject=object, QProcess=Process, QProcessEnvironment=Environment, QTimer=Timer, Signal=Signal,
                     Qt=SimpleNamespace(ToolTipRole=3))


def qt_class(module, name, **given):
    """A class of a module that needs Qt, whole, over the stand-ins above."""
    source = (KIT / 'moonray_modo' / module).read_text(encoding='utf-8')
    lines = [line for line in source.splitlines() if not line.startswith('from PySide2') and not line.strip().startswith('super().__init__(')]
    source = '\n'.join(line.replace('native, terminal', 'native') for line in lines if line != 'from . import terminal')
    space = dict({'__package__': 'moonray_modo', '__name__': 'moonray_modo.' + Path(module).stem, 'QtCore': QT,
                  'terminal': SimpleNamespace(watch=lambda *watched, **how: None)}, **given)
    exec(compile(source, module, 'exec'), space)
    return space[name]


class Names(unittest.TestCase):
    def test_which_buffers_are_a_filter_s(self):
        self.assertEqual(OVER, 'denoised_' + KEY)
        self.assertEqual([entities.filter_buffer(key) for key in (KEY, OVER)], [KEY, KEY])
        for key in ('beauty', 'denoised_beauty', 'composite', 'denoise_albedo', 'denoised_albedo', 'moonlightipr_diffuse', None):
            self.assertIsNone(entities.filter_buffer(key), key)
            self.assertFalse(entities.over_denoised(key), key)
        self.assertEqual((entities.over_denoised(KEY), entities.over_denoised(OVER)), (False, True))

    def test_one_made_from_the_beauty_is_listed_twice(self):
        item = lambda entity: (entity['name'], entity['identity'], entity['class'], tuple(sorted(entity['parameters'].items())))
        on_film = dict(FILM, identity='grey1', name='Grey', **{'class': 'ColorCorrectDisplayFilter', 'parameters': {'input': 'Film'}})
        listed = denoised_filters.buffers([item(dict(e, parameters={k: v for k, v in e['parameters'].items() if isinstance(v, str)}))
                                           for e in (TOON, on_film, FILM, BLUR)])
        self.assertEqual(listed, (('Blur', DOF), ('Blur + Denoise', DOF_OVER), ('Film', KEY), ('Film + Denoise', OVER),
                                  ('Grey', entities.filter_key(on_film)), ('Grey + Denoise', entities.denoised_key(entities.filter_key(on_film))),
                                  ('Toon', entities.filter_key(TOON))), 'the toon is drawn from light passes, not the beauty')
        self.assertEqual(denoised_filters.buffers([]), ())

    def test_an_input_left_empty_is_the_one_it_starts_on(self):
        # As the render takes it (entities.completed_filters).
        inputs = tuple((key, '') for key in ('input',))
        self.assertEqual([name for name, _ in denoised_filters.buffers([('Film', 'film1', 'VintageFilter', inputs)])], ['Film', 'Film + Denoise'])
        self.assertEqual([name for name, _ in denoised_filters.buffers([('Film', 'film1', 'VintageFilter', (('input', 'Albedo'),))])], ['Film'])

    def test_the_inputs_are_read_off_the_item(self):
        held = {'mr_input': 'Beauty', 'mr_aperture': 2.8}
        item = SimpleNamespace(channel=lambda name: SimpleNamespace(get=lambda: held.get(name)))
        self.assertEqual(denoised_filters.item_inputs('DofDisplayFilter', item), (('depth', ''), ('input', 'Beauty'), ('mask', '')))


class Shown(unittest.TestCase):
    def test_as_the_filter_s_own_buffer_is(self):
        self.assertEqual(outputs.display_kind(scene(FILM), OVER), outputs.display_kind(scene(FILM), KEY))
        chosen = display.values({'view': 'aces', 'working_space': 'rec709'})
        self.assertEqual(film_view.shown(chosen, scene(FILM), OVER), film_view.shown(chosen, scene(FILM), KEY))
        self.assertEqual(film_view.shown(chosen, scene(FILM), OVER)['view'], 'srgb')
        self.assertIs(film_view.shown(chosen, scene(BLUR), DOF_OVER), chosen, 'a blur is no film')
        self.assertEqual(film_view.among(scene(FILM, BLUR), ['beauty', KEY, OVER, DOF, DOF_OVER]), {KEY, OVER})

    def test_realtime_renders_the_filter_it_is_made_with(self):
        self.assertEqual(set(outputs.preview(dict(scene(FILM, BLUR), _geometry_detail='fine', preview_buffer=OVER))), {'beauty', KEY})
        self.assertNotIn(OVER, outputs.preview(scene(FILM)), 'made after the render, not by it')

    def test_a_graph_may_take_it(self):
        graph = {'nodes': {'in': {'type': 'input', 'parameters': {'buffer': OVER}, 'inputs': {}},
                           'out': {'type': 'output', 'parameters': {}, 'inputs': {'image': 'in'}}}, 'root': 'out'}
        self.assertEqual(set(compositor.buffers(graph)), {OVER})


class Guides(unittest.TestCase):
    """What the denoiser needs beside the beauty, in MoonRay's realtime."""

    def required(self, xpu2, **snapshot):
        with patch.object(native, 'xpu2', lambda *a: xpu2):
            return denoising.guides_required(dict(scene(FILM, denoising={'engine': 'optix'}), **snapshot))

    def test_a_scene_xpu2_leaves_to_moonray_has_them_while_a_denoised_picture_is_looked_at(self):
        for key in ('denoised_beauty', OVER):
            self.assertTrue(self.required(True, _realtime=True, _xpu2=False, preview_buffer=key), key)
            self.assertFalse(self.required(True, _realtime=True, _xpu2=True, preview_buffer=key), 'XPU2 renders it')
            self.assertFalse(self.required(True, _realtime=True, preview_buffer=key), 'not known yet')
        for key in ('beauty', KEY):
            self.assertFalse(self.required(True, _realtime=True, _xpu2=False, preview_buffer=key), key)

    def test_moonray_xpu_s_realtime_and_a_render_have_them_as_before(self):
        for key in ('beauty', KEY, OVER):
            self.assertTrue(self.required(False, _realtime=True, preview_buffer=key))
            self.assertTrue(self.required(True, preview_buffer=key))
        self.assertFalse(self.required(True, _ipr=True, preview_buffer=OVER))


class Made(unittest.TestCase):
    """cached_filters: a kept frame's filters over its denoised beauty."""

    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder = Path(held.name)
        self.runtime = self.folder / 'runtime'
        self.runtime.mkdir()
        (self.runtime / denoised_filters.PROGRAM).write_bytes(b'')
        environment = patch.object(native, 'environment', lambda runtime: {})
        environment.start()
        self.addCleanup(environment.stop)

    def picture(self, name):
        path = self.folder / name
        path.write_bytes(b'PF\n4 2\n-1.0\n' + struct.pack('<24f', *range(24)))
        return path

    def frame(self, *filters, **files):
        folder = self.folder / ('frame%d' % len(list(self.folder.iterdir())))
        folder.mkdir()
        return {'folder': folder, 'files': dict({'beauty': self.picture('beauty.pfm')}, **files), 'runtime': self.runtime,
                'snapshot': scene(*filters), 'partial': False}

    def cache(self, frame, key='beauty'):
        cache = SimpleNamespace(frame=frame, closed=False, serial=0, key=key, notice=Signal(), shown=0, graphs=0)
        cache.ready = cache.notice.emit
        cache._request = lambda: setattr(cache, 'shown', cache.shown + 1)
        cache.compositor = SimpleNamespace(again=lambda: setattr(cache, 'graphs', cache.graphs + 1))
        cache.films = qt_class('cached_filters.py', 'CachedFilters')(cache)
        return cache

    def test_beside_the_picture_the_render_made(self):
        rendered = self.picture('film.pfm')
        frame = self.frame(FILM, TOON, **{KEY: rendered, entities.filter_key(TOON): rendered})
        cache = self.cache(frame, OVER)
        cache.films.again()
        self.assertEqual(cache.films.process.started, [], 'nothing before the denoiser has made its picture')
        frame['files']['denoised_beauty'] = self.picture('denoised.pfm')
        cache.films.again()
        said = cache.films.process.arguments
        self.assertIn(str(frame['files']['denoised_beauty']), said)
        self.assertEqual([word for word in said if word.startswith(denoised_filters.OUTPUT_PREFIX)], [denoised_filters.OUTPUT_PREFIX + KEY])
        cache.films.process.end()
        self.assertEqual(frame['files'][KEY], rendered, 'the render\'s own stays')
        self.assertEqual(Path(frame['files'][OVER]).read_bytes(), b'picture of ' + (denoised_filters.OUTPUT_PREFIX + KEY).encode())
        self.assertEqual((cache.notice.heard, cache.shown, cache.graphs), (['Film + Denoise ready'], 1, 1))
        cache.films.again()
        self.assertEqual(len(cache.films.process.started), 1, 'once')

    def test_made_with_the_render_whatever_is_looked_at_and_said_of_the_one_looked_at(self):
        frame = self.frame(FILM, **{KEY: self.picture('film.pfm'), 'denoised_beauty': self.picture('denoised.pfm')})
        cache = self.cache(frame, KEY)
        cache.films.again()
        cache.films.process.end()
        self.assertIn(OVER, frame['files'])
        self.assertEqual(cache.notice.heard, [])

    def test_again_over_another_denoiser_s_picture(self):
        frame = self.frame(FILM, **{KEY: self.picture('film.pfm'), 'denoised_beauty': self.picture('optix.pfm')})
        cache = self.cache(frame, OVER)
        cache.films.again()
        cache.films.process.end()
        first = frame['files'][OVER]
        frame['files']['denoised_beauty'] = self.picture('oidn.pfm')
        cache.films.again()
        cache.films.process.end()
        self.assertNotEqual(frame['files'][OVER], first)
        self.assertEqual(len(cache.films.process.started), 2)

    def test_realtime_makes_the_one_looked_at(self):
        # Its frame has the beauty and the buffer looked at alone (outputs.preview).
        frame = self.frame(FILM, dict(FILM, identity='film2', name='Second'), **{'denoised_beauty': self.picture('denoised.pfm')})
        cache = self.cache(frame, 'denoised_beauty')
        cache.films.again()
        self.assertEqual(cache.films.process.started, [])
        for key, count in ((OVER, 1), (entities.denoised_key(entities.filter_key({'identity': 'film2'})), 2), (OVER, 2)):
            cache.key = key
            cache.films.again()
            self.assertEqual(len(cache.films.process.started), count)
            if cache.films.process.running:
                cache.films.process.end()
            self.assertIn(key, frame['files'])

    def test_one_that_cannot_be_made_is_said_once_and_the_render_s_stays(self):
        rendered = self.picture('film.pfm')
        frame = self.frame(FILM, **{KEY: rendered, OVER: self.picture('older.pfm'), 'denoised_beauty': self.picture('denoised.pfm')})
        cache = self.cache(frame, OVER)
        cache.films.again()
        cache.films.process.end(code=1, pictures=False)
        self.assertEqual(len(cache.notice.heard), 1)
        self.assertIn('not made over the denoised beauty', cache.notice.heard[0])
        self.assertEqual((frame['files'][KEY], OVER in frame['files']), (rendered, False), 'nor one over another denoiser\'s picture')
        self.assertEqual(cache.shown, 1, 'the render\'s own is shown for it')
        cache.films.again()
        self.assertEqual((len(cache.films.process.started), len(cache.notice.heard)), (1, 1))

    def test_a_program_that_does_not_start_is_one(self):
        frame = self.frame(FILM, **{KEY: self.picture('film.pfm'), 'denoised_beauty': self.picture('denoised.pfm')})
        cache = self.cache(frame, OVER)
        cache.films.again()
        cache.films.process.running = False
        cache.films.process.errorOccurred.emit(Process.FailedToStart)
        self.assertIn('Cannot start the display filters', cache.notice.heard[0])
        cache.films.again()
        self.assertEqual(len(cache.films.process.started), 1)

    def test_why_there_is_none_is_said_once(self):
        denoised = self.picture('denoised.pfm')
        ones = [('no modo_display_filters.exe', FILM, OVER, self.folder), ('kept none of the other outputs', BLUR, DOF_OVER, self.runtime),
                ('made without the filter', FILM, DOF_OVER, self.runtime)]
        for words, entity, key, runtime in ones:
            with self.subTest(words):
                frame = dict(self.frame(entity, denoised_beauty=denoised), runtime=runtime)
                cache = self.cache(frame, key)
                cache.films.again()
                cache.films.again()
                self.assertEqual(len(cache.notice.heard), 1)
                self.assertIn(words, cache.notice.heard[0])
        # Nothing to say of a render under way, one with no denoised beauty, or another buffer.
        for more, key in ((dict(partial=True), OVER), (dict(files={}), OVER), ({}, KEY), ({}, 'beauty')):
            cache = self.cache(dict(self.frame(FILM, denoised_beauty=denoised), runtime=self.folder, **more), key)
            cache.films.again()
            self.assertEqual(cache.notice.heard, [])

    def test_a_newer_render_does_not_get_the_one_before_s(self):
        older = self.frame(FILM, **{KEY: self.picture('film.pfm'), 'denoised_beauty': self.picture('older.pfm')})
        newer = self.frame(FILM, **{KEY: self.picture('film.pfm'), 'denoised_beauty': self.picture('newer.pfm')})
        cache = self.cache(older, OVER)
        cache.films.again()
        cache.frame = newer
        cache.films.process.end()
        self.assertNotIn(OVER, older['files'])
        self.assertNotIn(OVER, newer['files'])
        self.assertIn(str(newer['files']['denoised_beauty']), cache.films.process.arguments, 'its own is begun')
        cache.films.process.end()
        self.assertIn(OVER, newer['files'])


class Chosen(unittest.TestCase):
    """buffer_cache: what the window shows for the buffer chosen."""

    def shown(self, key, progressive=(), files=None, denoising_now=False, filtering_now=False, **frame):
        """(the buffer shown, the name its converted picture is kept by), or the words said instead."""
        named = []

        class Folder:
            def __truediv__(self, name):
                named.append(name)
                return SimpleNamespace(is_file=lambda: True)
        start = functions('buffer_cache.py', '_start', hashlib=hashlib, json=json, outputs=outputs)['_start']
        held = lambda names: dict({'folder': Folder(), 'files': dict.fromkeys(names, 'x.exr'), 'snapshot': scene(FILM), 'converted': True}, **frame)
        coming = held(progressive)
        cache = SimpleNamespace(key=key, display={}, serial=1, notice=Signal(), making=lambda key: False, progressive_frames=dict.fromkeys(progressive, coming),
                                frame=None if files is None else held(files), job=None, _prune=lambda: None, showed=None,
                                denoiser=SimpleNamespace(job=1 if denoising_now else None), films=SimpleNamespace(job=1 if filtering_now else None))
        cache._display_of = lambda snapshot, key=None: {}
        cache._show = lambda: setattr(cache, 'showed', (cache.job['key'], cache.job['frame'] is coming))
        start(cache)
        if cache.showed is None:
            return cache.notice.heard[-1]
        return cache.showed + (named[-1],)

    def test_once_made(self):
        key, coming, _ = self.shown(OVER, files=('beauty', KEY, 'denoised_beauty', OVER))
        self.assertEqual((key, coming), (OVER, False))

    def test_until_then_as_the_render_makes_it(self):
        for denoising_now, filtering_now in ((False, False), (True, False), (False, True)):
            self.assertEqual(self.shown(OVER, files=('beauty', KEY), denoising_now=denoising_now, filtering_now=filtering_now)[0], KEY)

    def test_while_a_render_goes_on_that_render_s_film_and_not_the_one_before_s(self):
        self.assertEqual(self.shown(OVER, ('beauty', KEY), ('beauty', KEY, 'denoised_beauty', OVER))[:2], (KEY, True))
        self.assertEqual(self.shown(OVER, ('beauty', KEY))[:2], (KEY, True))

    def test_moonlightipr_s_own_as_it_comes(self):
        # It is made as MoonLightIPR renders, and comes under its own name (live_filters).
        self.assertEqual(self.shown(OVER, ('beauty', OVER))[:2], (OVER, True))

    def test_a_frame_with_neither_says_what_is_going_on(self):
        self.assertEqual(self.shown(OVER, files=('beauty',), denoising_now=True), 'Denoising...')
        self.assertEqual(self.shown(OVER, files=('beauty', 'denoised_beauty'), filtering_now=True), 'Denoising...')
        self.assertIn('Choose a Denoiser', self.shown(OVER, files=('beauty',)))
        self.assertIn('available after a preview', self.shown(KEY, files=('beauty',)))

    def test_the_denoised_beauty_as_before(self):
        self.assertEqual(self.shown('denoised_beauty', ('beauty',), ('beauty', 'denoised_beauty'))[:2], ('beauty', True))
        self.assertEqual(self.shown('denoised_beauty', files=('beauty',), denoising_now=True), 'Denoising...')

    def test_one_over_another_denoiser_s_picture_is_converted_anew(self):
        files = ('beauty', KEY, 'denoised_beauty', OVER)
        names = {made: self.shown(OVER, files=files, denoised_filters=made)[2] for made in ('optix.exr', 'oidn.exr')}
        self.assertEqual(len(set(names.values())), 2)
        self.assertEqual(self.shown(OVER, files=files, denoised_filters='optix.exr')[2], names['optix.exr'])
        self.assertEqual(self.shown(KEY, files=files, denoised_filters='optix.exr')[2], self.shown(KEY, files=files, denoised_filters='oidn.exr')[2],
                         'the render\'s own is the same picture')


class Live(unittest.TestCase):
    """MoonLightIPR: the filter over its denoised picture or the one it renders (live_filters, render)."""

    def filters(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        runtime = Path(held.name)
        (runtime / denoised_filters.PROGRAM).write_bytes(b'')
        environment = patch.object(native, 'environment', lambda runtime: {})
        environment.start()
        self.addCleanup(environment.stop)
        looked = []
        made = qt_class('live_filters.py', 'LiveFilters')(None, looked.append)
        made.made.to.clear(), made.made.heard.clear()
        self.addCleanup(lambda: made.directory and made.directory.cleanup())
        return made, runtime, looked

    def packet(self, value, render=1):
        return render, 'beauty', 2, 1, struct.pack('<6f', *[value] * 6)

    def places(self, filters):
        """Where the program's last command says its pictures are: the one it reads, the one it makes."""
        said = filters.process.written.decode().splitlines()[-1].split('\t')
        return said[said.index('--input') + 2], said[said.index('--output') + 2]

    def held(self, place, size=len(b'PF\n2 1\n-1.0\n') + 24):
        self.assertTrue(place.startswith('memory:'), place)
        memory = mmap.mmap(-1, size, tagname=place[len('memory:'):])
        self.addCleanup(memory.close)
        return memory

    def answer(self, filters, line):
        filters.process.output = (line + '\n').encode()
        filters._read()

    def finish(self, filters, value):
        self.held(self.places(filters)[1])[:] = b'PF\n2 1\n-1.0\n' + struct.pack('<6f', *[value] * 6)
        self.answer(filters, '@@MODO_FILTERS DONE %d' % filters.number)

    def test_the_pictures_go_by_memory_and_no_file(self):
        # They went through files, written and read back on Modo's own thread: 0.7 s a picture of 1920 by 1080 on a hard disk (the
        # user, 2026-12-25: "moonlightIPR seems to hang with vintagefilter AOV active").
        filters, runtime, _ = self.filters()
        filters.choose(KEY, scene(FILM), runtime)
        filters.take(self.packet(.25))
        given, made = self.places(filters)
        self.assertEqual(self.held(given)[:], b'PF\n2 1\n-1.0\n' + struct.pack('<6f', *[.25] * 6))
        self.assertNotEqual(given, made)
        self.finish(filters, .5)
        self.assertEqual([path.name for path in Path(filters.directory.name).iterdir()], ['filters.rdla'])
        filters.take(self.packet(.75, 2))
        self.assertEqual(self.places(filters), (given, made), 'the same places for the next of its size')
        self.finish(filters, 1.0)
        filters.take((3, 'beauty', 1, 1, struct.pack('<3f', *[.5] * 3)))
        self.assertFalse(set(self.places(filters)) & {given, made}, 'others for a picture of another size')
        filters.end()
        self.assertEqual(filters.shared, {})

    def test_a_runtime_older_than_the_kit_is_given_files(self):
        filters, runtime, _ = self.filters()
        filters.choose(KEY, scene(FILM), runtime)
        filters.take(self.packet(.25))
        self.answer(filters, '@@MODO_FILTERS FAILED %d cannot open %s: no such file' % (filters.number, self.places(filters)[0]))
        self.assertIsNone(filters.refused)
        given, made = map(Path, self.places(filters))
        self.assertEqual(given.read_bytes(), b'PF\n2 1\n-1.0\n' + struct.pack('<6f', *[.25] * 6))
        made.write_bytes(b'PF\n2 1\n-1.0\n' + struct.pack('<6f', *[.5] * 6))
        self.answer(filters, '@@MODO_FILTERS DONE %d' % filters.number)
        self.assertEqual(struct.unpack('<6f', filters.made.heard[-1][4])[0], .5)

    def test_a_program_that_never_answers_is_begun_again_and_then_said(self):
        # Nothing said how long it might take: the last picture stood for good.
        filters, runtime, _ = self.filters()
        filters.choose(KEY, scene(FILM), runtime)
        filters.take(self.packet(.25))
        self.assertEqual(filters.slow.waiting, 90000, 'its first picture waits on its start too')
        self.finish(filters, .5)
        self.assertIsNone(filters.slow.waiting)
        filters.take(self.packet(.75, 2))
        self.assertEqual(filters.slow.waiting, 30000)
        for started in (2, 3):
            filters._no_answer()
            self.assertEqual((len(filters.process.started), filters.refused, filters.busy is None), (started, None, False))
        filters._no_answer()
        self.assertEqual(filters.refused, 'MoonLightIPR shows the beauty for Film: the display filters did not answer')
        self.assertEqual(struct.unpack('<6f', filters.made.heard[-1][4])[0], .75, 'the beauty in its place')
        self.assertIsNone(filters.slow.waiting)
        filters._no_answer()
        self.assertEqual(len(filters.process.started), 3, 'nothing is waited for any more')

    def test_the_filter_runs_and_its_picture_comes_under_the_buffer_chosen(self):
        filters, runtime, _ = self.filters()
        snapshot = scene(FILM)
        for number, key in enumerate((KEY, OVER)):
            filters.choose(key, snapshot, runtime)
            self.assertEqual((filters.filter, filters.name, filters.inputs), (KEY, 'Film', {'Beauty': ('beauty', '-')}))
            filters.process.written = b''
            self.assertTrue(filters.take(self.packet(.25 + number)))
            self.assertIn((denoised_filters.OUTPUT_PREFIX + KEY + '\t').encode(), filters.process.written)
            self.assertNotIn(OVER.encode(), filters.process.written)
            self.finish(filters, .5 + number)
            render, named, width, height, pixels, beside = filters.made.heard[-1]
            self.assertEqual((named, struct.unpack('<6f', pixels)[0], struct.unpack('<6f', beside['beauty'][2])[0]), (key, .5 + number, .25 + number))

    def test_a_picture_under_way_for_the_other_is_dropped(self):
        filters, runtime, _ = self.filters()
        snapshot = scene(FILM)
        filters.choose(KEY, snapshot, runtime)
        filters.take(self.packet(.25))
        filters.choose(OVER, snapshot, runtime)
        self.assertEqual(filters.pictures, {}, 'the rendered beauty is not the denoised one')
        self.finish(filters, .5)
        self.assertEqual(filters.made.heard, [])

    def look(self, key, held=None, held_denoised=None, before=None):
        """What render._moonlightipr_look asks of the session and the filters as a buffer is chosen."""
        said = []
        space = functions('render.py', '_filtering', '_moonlightipr_look')
        filters = SimpleNamespace(key=before, choose=lambda key, *scene: said.append(('choose', key)), begin=lambda: 'beauty',
                                  take=lambda packet: said.append(('take', packet[2:])))
        # (A session that makes no film of its own: test_moonlightipr_film has one that does.)
        session = SimpleNamespace(view=lambda denoised: said.append(('view', denoised)), aov=lambda *aov: said.append(('aov',) + aov),
                                  again=lambda: said.append(('again',)), film=lambda told: self.assertEqual(told, ''))
        renderer = SimpleNamespace(live_filters=filters, moonlightipr=session, moonlightipr_serial=3, active={'snapshot': scene(FILM), 'runtime': 'r'},
                                   buffers=SimpleNamespace(progressive_frames={'beauty': {'linear': {'beauty': held}}} if held else {}))
        if held_denoised is not None:
            renderer.moonlightipr_beauty_denoised = held_denoised
        renderer._filtering = lambda key: space['_filtering'](renderer, key)
        renderer._moonlightipr_film = lambda key: ''
        return space['_moonlightipr_look'](renderer, key, again=True), said

    def test_the_session_sends_the_picture_the_filter_goes_over(self):
        self.assertEqual(self.look(KEY), (True, [('choose', KEY), ('view', False), ('aov', 0, 'beauty'), ('again',)]))
        self.assertEqual(self.look(OVER), (True, [('choose', OVER), ('view', True), ('aov', 0, 'beauty'), ('again',)]))
        self.assertEqual(self.look('beauty'), (False, [('choose', None)]))
        self.assertEqual(self.look('denoised_beauty'), (False, [('choose', None)]))

    def test_the_beauty_held_goes_through_at_once_where_it_is_that_one(self):
        held = (2, 1, b'x')
        for key, denoised in ((KEY, False), (OVER, True)):
            self.assertIn(('take', held), self.look(key, held, denoised)[1])
            self.assertNotIn(('take', held), self.look(key, held, not denoised)[1])
            self.assertNotIn(('take', held), self.look(key, held)[1], 'not known')
            self.assertNotIn(('again',), self.look(key, held, denoised, before=key)[1], 'looked at already')

    def test_moonray_kept_loaded_is_asked_for_the_filter_s_own(self):
        with tempfile.TemporaryDirectory() as folder:
            swaps = lambda source, target: Path(source).replace(target)
            select = functions('persistent.py', 'select_view', swap_in=swaps)['select_view']
            session = SimpleNamespace(root=Path(folder))
            for key in (KEY, OVER):
                select(session, key)
                self.assertEqual((session.view, (Path(folder) / 'view.txt').read_text()), (KEY, KEY))


class List:
    """The preview's buffer list, as much of a combo box as its rules use."""

    def __init__(self, *rows):
        self.rows, self.row, self.hidden, self.changed = [list(row) for row in rows], 0, set(), None

    def view(self): return self
    def count(self): return len(self.rows)
    def itemData(self, row): return self.rows[row][1]
    def itemText(self, row): return self.rows[row][0]
    def setItemText(self, row, text): self.rows[row][0] = text
    def findData(self, key): return next((row for row, held in enumerate(self.rows) if held[1] == key), -1)
    def currentIndex(self): return self.row
    def currentData(self): return self.rows[self.row][1]
    def isRowHidden(self, row): return row in self.hidden
    def setRowHidden(self, row, hidden): (self.hidden.add if hidden else self.hidden.discard)(row)

    def setCurrentIndex(self, row):
        assert 0 <= row < len(self.rows), row
        if row != self.row:
            self.row = row
            if self.changed:
                self.changed(row)

    def listed(self):
        return [key for row, (_, key) in enumerate(self.rows) if row not in self.hidden]


class Window(unittest.TestCase):
    """The preview window's list of buffers and what choosing one asks for (panel)."""
    METHODS = ('_denoised_chosen', '_undenoised_row', '_limit_buffers', '_preview_denoiser', '_denoising_changed', '_buffer_changed',
               '_realtime_has', '_moonlightipr_denoises')

    def window(self, engine='moonray', denoiser='optix', chosen='beauty', following=False, xpu2=False, rendering=False, frame=None, **more):
        settings = {'denoising': {'engine': denoiser}, 'display': {}, 'compositor': None, 'custom_aovs': []}
        space = functions('panel.py', *self.METHODS, options=options, NO_COMPOSITE='none', scene_settings=SimpleNamespace(complete=lambda held, copied: {}))
        said = []
        window = SimpleNamespace(
            buffer=List(('Beauty', 'beauty'), ('Denoised Beauty', 'denoised_beauty'), ('Composite', 'composite'), ('Alpha', 'alpha'),
                        ('Film', KEY), ('Film + Denoise', OVER), ('Toon', entities.filter_key(TOON))),
            said=said, disposed=False, _following=following, _rendering=rendering, _buffer_picked=None, _ipr_refine_scene=None,
            status=SimpleNamespace(setText=lambda words: said.append(('status', words))), preview=SimpleNamespace(set_overlay=lambda held: None),
            ipr_mode=SimpleNamespace(isChecked=lambda: following), _rt_capable=lambda: True, _engine=lambda: engine, _low=lambda: engine == 'moonray_ls',
            _xpu2_realtime=lambda: xpu2 and following, _xpu2_films=set, _denoiser_on=lambda: settings['denoising']['engine'] != 'off', _order_buffers=lambda only: None,
            _settings_values=lambda: settings, _settings_values_stored=lambda: settings, _add_cryptomatte=lambda key, stored: False,
            _crypto_ready=lambda: None, _playblasting=lambda: None, _submit=lambda held: said.append(('render', held['preview_buffer'])),
            renderer=SimpleNamespace(buffers=SimpleNamespace(frame=frame, select=lambda key, display: said.append(('show', key)),
                                                             denoiser=SimpleNamespace(request=lambda engine: said.append(('denoise', engine)))),
                                     denoise_guides={}, preview_files={}, moonlightipr_denoises=False))
        for name in self.METHODS:
            setattr(window, name, types.MethodType(space[name], window))
        window.settings = settings
        window.buffer.changed = window._buffer_changed
        with patch.object(native, 'pbr_validity', lambda: False):
            window._limit_buffers()
        window.buffer.row = window.buffer.findData(chosen)
        window.renderer.moonlightipr_denoises = False
        for name, value in more.items():
            setattr(window, name, value)
        del said[:]
        return window

    def limit(self, window):
        with patch.object(native, 'pbr_validity', lambda: False):
            window._limit_buffers()

    def choose(self, window, key):
        window.buffer.setCurrentIndex(window.buffer.findData(key))
        return window.said

    def test_where_it_is_listed(self):
        films = {KEY, OVER}
        for engine in ('moonray', 'moonlightipr'):
            self.assertLessEqual(films, set(self.window(engine).buffer.listed()), engine)
            listed = set(self.window(engine, denoiser='off').buffer.listed())
            self.assertEqual(listed & (films | {'denoised_beauty'}), {KEY}, 'no denoiser, no denoised picture: ' + engine)
        self.assertEqual(self.window('moonray_ls').buffer.listed(), ['beauty'])
        self.assertEqual(self.window(following=True, xpu2=True).buffer.listed(), ['beauty'], 'an XPU2 with no film of its own in realtime')
        self.assertLessEqual(films, set(self.window(following=True).buffer.listed()), 'MoonRay in realtime: a dwVintageCamera\'s scene')

    def test_with_the_denoiser_off_it_is_the_filter_as_rendered(self):
        for engine in ('moonray', 'moonlightipr'):
            window = self.window(engine, chosen=OVER)
            window.settings['denoising']['engine'] = 'off'
            self.limit(window)
            self.assertEqual(window.buffer.currentData(), KEY, engine)
        window = self.window(chosen='denoised_beauty')
        window.settings['denoising']['engine'] = 'off'
        self.limit(window)
        self.assertEqual(window.buffer.currentData(), 'beauty')

    def test_moonray_ls_and_xpu2_s_realtime_show_the_beauty(self):
        window = self.window(chosen=OVER)
        window._low = lambda: True
        self.limit(window)
        self.assertEqual(window.buffer.currentData(), 'beauty')
        window = self.window(chosen=OVER, _following=True, _xpu2_realtime=lambda: True)
        self.limit(window)
        self.assertEqual(window.buffer.currentData(), 'beauty')

    def test_moonlightipr_leaves_either_chosen(self):
        for key in (KEY, OVER):
            window = self.window('moonlightipr', chosen=key)
            self.limit(window)
            self.assertEqual(window.buffer.currentData(), key)

    def test_the_denoiser_changed_with_a_film_looked_at(self):
        window = self.window(chosen=KEY)
        with patch.object(native, 'pbr_validity', lambda: False):
            window._denoising_changed()
            self.assertEqual(window.buffer.currentData(), OVER, 'a denoiser chosen: the film over the denoised picture')
            self.assertIn(('denoise', 'optix'), window.said)
            window.settings['denoising']['engine'] = 'off'
            window._denoising_changed()
            self.assertEqual(window.buffer.currentData(), KEY, 'none: as rendered')
            window.settings['denoising']['engine'] = 'oidn_cpu'
            window.buffer.row = window.buffer.findData(entities.filter_key(TOON))
            window._denoising_changed()
            self.assertEqual(window.buffer.currentData(), entities.filter_key(TOON), 'one with no picture over the denoised beauty stays')
            window.buffer.row = 0
            window._denoising_changed()
            self.assertEqual(window.buffer.currentData(), 'denoised_beauty', 'the beauty as before')

    def test_what_is_denoised_in_realtime(self):
        engine = lambda chosen, **more: self.window(chosen=chosen, **more)._preview_denoiser()
        for key in ('beauty', KEY, 'denoised_beauty', OVER):
            self.assertEqual(engine(key), 'optix', 'a render')
            self.assertEqual(engine(key, following=True), 'optix' if key in ('denoised_beauty', OVER) else 'off', 'MoonRay\'s, once at rest')
            self.assertEqual(engine(key, following=True, xpu2=True), 'off')
            self.assertEqual(engine(key, engine='moonlightipr', following=True), 'off')
            self.assertEqual(engine(key, engine='moonray_ls'), 'off')

    def test_choosing_it_in_a_finished_render(self):
        guides = dict.fromkeys(('beauty', 'denoise_albedo', 'denoise_normal'), 'x.exr')
        self.assertEqual(self.choose(self.window(frame={'files': guides}), OVER), [('denoise', 'optix'), ('show', OVER)])
        self.assertEqual(self.choose(self.window(frame={'files': {'beauty': 'x.exr'}}), OVER), [('show', OVER)], 'nothing for a denoiser to go by')
        self.assertEqual(self.choose(self.window(frame={'files': guides}, rendering=True), OVER), [('show', OVER)], 'it is denoised as it finishes')
        self.assertEqual(self.choose(self.window(frame={'files': guides}, denoiser='off'), OVER), [('show', KEY)])

    def test_choosing_it_in_moonray_s_realtime(self):
        held, guides = {'entities': []}, dict.fromkeys(('beauty', 'denoise_albedo', 'denoise_normal'), 'x.exr')
        window = self.window(following=True, _ipr_refine_scene=held, frame={'files': {'beauty': 'x.exr'}})
        self.assertEqual(self.choose(window, OVER), [('show', OVER), ('render', OVER)], 'rendered with what the denoiser needs')
        # MoonRay XPU chosen: its realtime always has it.
        window = self.window(following=True, _ipr_refine_scene=held, frame={'files': guides})
        window.renderer.denoise_guides = {'albedo': 'x'}
        self.assertEqual(self.choose(window, OVER), [('denoise', 'optix'), ('show', OVER)], 'at rest: denoised as it stands')
        window = self.window(following=True, _ipr_refine_scene=held, frame={'files': guides}, rendering=True)
        window.renderer.denoise_guides = {'albedo': 'x'}
        self.assertEqual(self.choose(window, OVER), [('show', OVER), ('render', OVER)], 'the film shown till then is not among its buffers')
        self.assertEqual(self.choose(self.window(following=True, _ipr_refine_scene=held, chosen=OVER), KEY), [('show', KEY), ('render', KEY)])

    def test_moonlightipr_denoises_the_picture_it_has(self):
        window = self.window('moonlightipr')
        self.assertEqual(self.choose(window, OVER), [('show', OVER)])
        self.assertTrue(window.renderer.moonlightipr_denoises)
        window = self.window('moonlightipr')
        self.choose(window, KEY)
        self.assertFalse(window.renderer.moonlightipr_denoises)

    def test_the_foot_names_the_film_s_colours_while_the_render_s_own_stands_in(self):
        source = textwrap.dedent((KIT / 'moonray_modo/panel.py').read_text(encoding='utf-8'))
        self.assertIn("if seen.get('film') and filter_buffer(seen.get('key'))==filter_buffer(self.buffer.currentData()):", source)

    def test_the_list_follows_the_scene_s_filters(self):
        listed = List(*[('row', 'row%d' % row) for row in range(2 + len(options.AOVS) + len(moonlightipr_aovs.OWN))])
        listed.addItem = lambda label, key: listed.rows.append([label, key])
        listed.removeItem = lambda row: listed.rows.pop(row)
        tips, changed = {}, []
        listed.setItemData = lambda row, words, role: tips.update({listed.rows[row][0]: words})
        qt = SimpleNamespace(QSignalBlocker=lambda combo: None, Qt=QT.Qt)
        window = SimpleNamespace(buffer=listed, _limit_buffers=lambda: None, _buffer_changed=changed.append)
        fill = functions('panel.py', '_sync_output_menu', options=options, QtCore=qt, CRYPTOMATTES=())['_sync_output_menu']
        both = (('Film', KEY), ('Film + Denoise', OVER))
        fill(window, [], both)
        self.assertEqual([tuple(row) for row in listed.rows[-3:]], [('Composite', 'composite')] + list(both))
        self.assertEqual(set(tips), {'Film + Denoise'})
        # Looked at while the film is given another input than the beauty, or is deleted.
        for filters, left in ((both[:1], KEY), ((), 'row0')):
            fill(window, [], both)
            listed.row = listed.findData(OVER)
            del changed[:]
            fill(window, [], filters)
            self.assertEqual((listed.currentData(), changed), (left, [listed.row]))


if __name__ == '__main__':
    unittest.main()

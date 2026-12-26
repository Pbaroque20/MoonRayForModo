# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A film's picture and the view transform (film_view). The user, 2026-12-24: the filter should bypass the view chosen, for
accurate readings, with care taken when compositing. Which buffers are a film's and how each is shown is checked as it is
chosen; with a runtime's image tool, that a film looks the same in the Composite as by itself, whatever the view."""
import os
import struct
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python'
sys.path.insert(0, str(KIT))
from moonray_modo import (composite_output, compositor, compositor_probe, display, entities, film_view, native,  # noqa: E402
                          outputs, rdla)

KEY = entities.filter_key({'identity': 'film1'})
OVER = entities.denoised_key(KEY)   # the same film over the denoised beauty
GREY = {'identity': 'grey1', 'name': 'Grey', 'class': 'ColorCorrectDisplayFilter', 'parameters': {'input': 'Beauty', 'saturation': 0.0}}
# A print's greys and colours: skin, foliage, sky, the reds and yellows of the stocks.
PRINT = [(v, v, v) for v in (0.0, 0.002, 0.02, 0.18, 0.5, 0.9, 1.0)] + [
    (0.55, 0.31, 0.22), (0.12, 0.25, 0.07), (0.16, 0.3, 0.52), (0.48, 0.05, 0.04), (0.7, 0.45, 0.06), (0.05, 0.07, 0.35), (0.4, 0.12, 0.3)]


def film(identity='film1', name='Film', **parameters):
    return {'identity': identity, 'name': name, 'class': 'VintageFilter', 'parameters': dict({'input': 'Beauty'}, **parameters)}


def scene(*filters, **extra):
    return dict({'camera': {'matrix': rdla.IDENTITY, 'focal_mm': 35, 'film_mm': 24.0}, 'meshes': [], 'entities': list(filters)}, **extra)


def view(name, space='rec709', **more):
    """Display settings as the preview hands them on: the view found, its source the scene's own space (buffer_cache)."""
    held = display.values(dict({'view': name, 'working_space': space}, **more))
    if space == 'acescg' and held['view'] == 'ocio' and held['source'] == 'Linear Rec.709 (sRGB)' and not more.get('source'):
        held['source'] = 'ACEScg'
    return held


class Films(unittest.TestCase):
    def test_a_stock_is_a_film_and_the_glass_alone_is_not(self):
        self.assertEqual(film_view.films(scene(film(stock=3))), {KEY})
        self.assertEqual(film_view.films(scene(film())), {KEY}, 'the stock it starts on')
        self.assertEqual(film_view.films(scene(film(stock=0))), set())
        self.assertEqual(film_view.films(scene(film(stock=3, mix=0.0))), set(), 'none of the film mixed in')
        self.assertEqual(film_view.films(scene(film(stock=3, mix=0.4))), {KEY})
        for nothing in (None, {}, scene(), scene(GREY)):
            self.assertEqual(film_view.films(nothing), set())

    def test_what_is_made_from_a_film_is_one(self):
        on_film = dict(GREY, parameters={'input': 'Film'})
        grey = entities.filter_key(GREY)
        self.assertEqual(film_view.films(scene(film(), on_film)), {KEY, grey}, 'read by its name')
        self.assertEqual(film_view.films(scene(film(), dict(GREY, parameters={'input': 'film1'}))), {KEY, grey}, 'and by its identity')
        self.assertEqual(film_view.films(scene(film(), GREY)), {KEY}, 'the beauty in grey is the beauty')
        self.assertEqual(film_view.films(scene(film(input='Grey'), GREY)), {KEY}, 'the film of a grey picture; the grey is none')
        glass = film('glass1', 'Glass', input='Grey', stock=0)
        self.assertEqual(film_view.films(scene(film(), on_film, glass)), {KEY, grey, entities.filter_key(glass)}, 'glass over a film')

    def test_filters_that_read_each_other_end(self):
        self.assertEqual(film_view.films(scene(film(stock=0, input='Grey'), dict(GREY, parameters={'input': 'Film'}))), set())


class Shown(unittest.TestCase):
    def test_a_film_in_plain_srgb_and_every_other_buffer_through_the_view(self):
        snapshot = scene(film(), GREY)
        for name in ('aces', 'aces2', 'reinhard', 'srgb'):
            chosen = view(name, exposure=0.5)
            self.assertEqual(film_view.shown(chosen, snapshot, KEY), dict(chosen, view='srgb'), 'the exposure stays')
            for key in ('beauty', 'denoised_beauty', 'composite', 'albedo', entities.filter_key(GREY)):
                self.assertIs(film_view.shown(chosen, snapshot, key), chosen)
        self.assertIs(film_view.shown(view('aces'), scene(film(stock=0)), KEY)['view'], 'ocio')

    def test_raw_shows_the_numbers_of_any_buffer(self):
        raw = view('raw')
        self.assertIs(film_view.shown(raw, scene(film()), KEY), raw)

    def test_a_monitor_lut_stays_and_one_for_linear_numbers_goes(self):
        for space, kept in (('display', 'monitor.cube'), ('linear', '')):
            chosen = view('aces', lut='monitor.cube', lut_space=space)
            self.assertEqual(film_view.shown(chosen, scene(film()), KEY)['lut'], kept)

    def test_nothing_is_undone_where_the_film_is_shown_as_it_is(self):
        self.assertEqual(film_view.undone(view('srgb')), [])
        self.assertEqual(film_view.undone(view('raw')), [])
        self.assertEqual(film_view.undone(view('srgb', 'acescg')), [])
        self.assertEqual(film_view.back([KEY], {KEY: 'a.exr'}, {}, view('srgb'), 'work'), ([], {}))
        self.assertEqual(film_view.back([], {}, {}, None, 'work'), ([], {}))

    def test_an_exposure_does_not_make_another_composite(self):
        self.assertEqual(film_view.undone(view('aces')), film_view.undone(view('aces', exposure=2.0)))
        self.assertNotEqual(film_view.undone(view('aces')), film_view.undone(view('aces2')))


def runtime():
    for candidate in (os.environ.get('MOONRAY_TEST_RUNTIME'), ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime', ROOT / 'runtime/native-avx'):
        if candidate and (Path(candidate) / 'oiiotool.exe').is_file():
            return Path(candidate)
    return None


class Signal:
    def __init__(self):
        self.heard, self.to = [], []

    def connect(self, function):
        self.to.append(function)

    def emit(self, *said):
        self.heard.append(said[0] if len(said) == 1 else said)
        for function in self.to:
            function(*said)


class Process:
    """Qt's process, run to its end as it is started."""
    NotRunning, NormalExit, FailedToStart, MergedChannels = range(4)

    def __init__(self, parent=None):
        self.readyReadStandardOutput, self.finished, self.errorOccurred, self.output = Signal(), Signal(), Signal(), b''

    def setProcessChannelMode(self, mode): pass
    def setProcessEnvironment(self, environment): self.environment = environment.held
    def setProgram(self, program): self.program = program
    def setArguments(self, arguments): self.arguments = list(arguments)
    def state(self): return self.NotRunning
    def readAllStandardOutput(self): return types.SimpleNamespace(data=lambda: self.output)

    def start(self):
        done = subprocess.run([self.program] + self.arguments, env=self.environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.output = done.stdout
        self.finished.emit(done.returncode, self.NormalExit)


class Environment:
    def __init__(self): self.held = {}
    def insert(self, key, value): self.held[key] = value


@unittest.skipIf(runtime() is None, 'No runtime with the image tool')
class Pictures(unittest.TestCase):
    def setUp(self):
        self.runtime = runtime()
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder, self.count = Path(held.name), 0
        # The image tool alone: no compositor program, which may take the graphics card.
        program = mock.patch.object(compositor, 'program', return_value=None)
        program.start()
        self.addCleanup(program.stop)

    def path(self, ending):
        self.count += 1
        return self.folder / ('%d.%s' % (self.count, ending))

    def tool(self, *arguments):
        target = Path(arguments[-1])
        done = subprocess.run([str(self.runtime / 'oiiotool.exe'), '--no-autopremult'] + [str(a) for a in arguments], env=native.environment(self.runtime),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(done.returncode, 0, done.stdout.decode(errors='replace')[-400:])
        return target

    def picture(self, pixels):
        path = self.path('pfm')
        path.write_bytes(b'PF\n%d 1\n-1.0\n' % len(pixels) + struct.pack('<%df' % (3 * len(pixels)), *(v for rgb in pixels for v in rgb)))
        return path

    def seen(self, path, settings, *before):
        """A picture as display settings show it, its numbers 0 to 1."""
        made = self.tool(path, '--ch', '0,1,2', *before, *display.arguments(settings), '--clamp:min=0:max=1', '-d', 'float', '-o', self.path('pfm'))
        width, height, values = compositor_probe._read_pfm(made)
        return [tuple(values[3 * i:3 * i + 3]) for i in range(width)]

    def same(self, path, settings, wanted, within=1.5 / 255):
        for want, got, colour in zip(wanted, self.seen(path, settings), PRINT):
            self.assertLessEqual(max(abs(a - b) for a, b in zip(want, got)), within, (colour, want, got))

    def alone(self, chosen, pixels=PRINT):
        """The film's own buffer as the preview shows it under this view."""
        return self.seen(self.picture(pixels), film_view.shown(chosen, scene(film()), KEY))

    def test_a_film_is_the_same_through_the_view_once_taken_back(self):
        ones = [(name, space, {}) for name in ('aces', 'aces2', 'reinhard') for space in ('rec709', 'acescg')]
        # A view whose linear is Rec.709 in an ACEScg scene (Modo's own configuration): taken to Rec.709 before the view.
        ones.append(('ocio', 'acescg', dict(display.ACES, source='Linear Rec.709 (sRGB)')))
        for name, space, more in ones:
            with self.subTest(view=name, space=space, more=bool(more)):
                chosen = view(name, space, **more)
                source = self.picture(PRINT)
                back = self.tool(source, *film_view.undone(chosen), '-d', 'float', '-o', self.path('exr'))
                self.same(back, chosen, self.alone(chosen))
                # Left as it is, the view darkens its mid grey: what this is for.
                if space == 'rec709' and name != 'reinhard':
                    self.assertLess(self.seen(source, chosen)[3][1], self.alone(chosen)[3][1] - 0.05)

    # ---- a render's composite written beside it
    def render(self, beauty, *layers, parts=False):
        """An EXR as a render writes it: the beauty, and each (name, pixels) a layer or a part of it."""
        arguments = [self.picture(beauty)]
        for name, pixels in layers:
            arguments += [self.picture(pixels), '--chnames', ','.join('%s.%s' % (name, c) for c in 'RGB'), '--siappend' if parts else '--chappend']
        return self.tool(*arguments, '-d', 'float', '-o', self.path('exr'))

    def graph(self, *buffers):
        nodes = {'n%d' % i: {'type': 'input', 'parameters': {'buffer': key}, 'inputs': {}} for i, key in enumerate(buffers)}
        last = 'n0'
        if len(buffers) > 1:
            nodes['sum'] = {'type': 'merge', 'parameters': {'mode': 'add', 'mix': 1.0}, 'inputs': {'a': 'n0', 'b': 'n1'}}
            last = 'sum'
        return {'nodes': dict(nodes, out={'type': 'output', 'parameters': {}, 'inputs': {'image': last}}), 'root': 'out'}

    def numbers(self, path):
        width, height, values = compositor_probe._read_pfm(self.tool(path, '--ch', '0,1,2', '-d', 'float', '-o', self.path('pfm')))
        return [tuple(values[3 * i:3 * i + 3]) for i in range(width)]

    def test_a_render_composite_has_the_film_as_by_itself(self):
        # Asked for by its buffer's name it was not found in the EXR, where it is under its item's: no composite at all.
        other = [(0.3, 0.3, 0.3)] * len(PRINT)
        named = film(name='dwVintageFilter (2)')
        for parts in (False, True):
            for name in ('aces', 'srgb'):
                with self.subTest(parts=parts, view=name):
                    chosen = view(name)
                    rendered = self.render(other, ('albedo', other), ('dwVintageFilter (2)', PRINT), parts=parts)
                    made = composite_output.write(self.runtime, self.graph(KEY), rendered, scene=scene(named, display=chosen))
                    self.same(made, chosen, self.alone(chosen))

    def test_and_the_one_made_over_the_denoised_beauty(self):
        # Each by its own buffer: the render's in the render's file, the other in the denoised one, by the same name.
        dark = [(0.01, 0.01, 0.01)] * len(PRINT)
        chosen = view('aces2')
        for key, layers in ((OVER, (dark, PRINT)), (KEY, (PRINT, dark))):
            rendered, denoised = (self.render(dark, ('Film', pixels)) for pixels in layers)
            self.same(composite_output.write(self.runtime, self.graph(key), rendered, denoised, scene(film(), display=chosen)), chosen, self.alone(chosen))

    def test_one_over_the_denoised_beauty_needs_a_denoised_render(self):
        dark = [(0.01, 0.01, 0.01)] * len(PRINT)
        rendered = self.render(dark, ('Film', PRINT))
        # Not denoised, or with no film made over it (a runtime before that program): not the render's own in its place.
        for denoised in (None, self.render(dark)):
            with self.assertRaisesRegex(ValueError, r'Film \+ Denoise.*not denoised'):
                composite_output.write(self.runtime, self.graph(OVER), rendered, denoised, scene(film(), display=view('aces')))

    def test_other_buffers_keep_their_numbers(self):
        bright = [(4.0, 2.0, 0.5)] * len(PRINT)
        rendered = self.render(bright, ('Grey', PRINT))
        made = composite_output.write(self.runtime, self.graph('beauty', entities.filter_key(GREY)), rendered, scene=scene(GREY, display=view('aces')))
        for got, a, b in zip(self.numbers(made), bright, PRINT):
            for x, y, z in zip(got, a, b):
                self.assertAlmostEqual(x, y + z, places=4)

    def test_a_film_adds_to_the_beauty_as_light(self):
        # As the view undone, not as the print's own numbers: a mid grey print is 0.26 of light under ACES 1.3.
        rendered = self.render([(1.0, 1.0, 1.0)] * len(PRINT), ('Film', PRINT))
        made = self.numbers(composite_output.write(self.runtime, self.graph('beauty', KEY), rendered, scene=scene(film(), display=view('aces'))))
        self.assertAlmostEqual(made[3][1], 1.2647, places=2)

    def test_a_view_that_cannot_be_taken_back_is_said(self):
        chosen, said = view('ocio', **dict(display.ACES, ocio_view='No such view')), []
        rendered = self.render(PRINT, ('Film', PRINT))
        made = composite_output.write(self.runtime, self.graph(KEY), rendered, scene=scene(film(), display=chosen), said=said.append)
        self.assertEqual(said, [film_view.NOT_UNDONE])
        for got, want in zip(self.numbers(made), PRINT):
            self.assertLess(max(abs(a - b) for a, b in zip(got, want)), 1e-5)

    def test_a_filter_the_render_has_not_is_named(self):
        with self.assertRaisesRegex(ValueError, 'no Film buffer'):
            composite_output.write(self.runtime, self.graph(KEY), self.render(PRINT), scene=scene(film(), display=view('aces')))

    # ---- the preview's Composite
    def cached(self, frame, chosen):
        """The preview's own maker of the Composite over a stand-in for its buffers and for Qt, by files (the program kept
        running is tested in test_live_composite)."""
        patch = mock.patch.dict(os.environ, MOONRAY_MODO_LIVE_COMPOSITE='0')
        patch.start()
        self.addCleanup(patch.stop)
        qt = types.SimpleNamespace(QObject=object, QProcess=Process, QProcessEnvironment=Environment,
                                   QTimer=types.SimpleNamespace(singleShot=lambda wait, function: function()))
        source = (KIT / 'moonray_modo/cached_composite.py').read_text(encoding='utf-8')
        for line in ('from PySide2 import QtCore\n', 'from . import terminal\n', '        super().__init__(cache)\n'):
            self.assertEqual(source.count(line), 1)
            source = source.replace(line, '')
        space = {'__name__': 'moonray_modo.cached_composite', '__package__': 'moonray_modo', 'QtCore': qt,
                 'terminal': types.SimpleNamespace(watch=lambda *watched: None)}
        exec(compile(source, 'cached_composite.py', 'exec'), space)
        cache = types.SimpleNamespace(frame=frame, closed=False, serial=0, notice=Signal(), _request=lambda: None, display=chosen)
        cache._display_of = lambda snapshot, key=None: cache.display
        return cache, space['CachedComposite'](cache)

    def frame(self, **files):
        folder = self.folder / 'frame'
        folder.mkdir()
        return {'folder': folder, 'files': files, 'runtime': self.runtime, 'snapshot': scene(film(), GREY), 'partial': False}

    def test_the_preview_composite_is_made_again_for_another_view(self):
        frame = self.frame(**{'beauty': self.picture(PRINT[::-1]), KEY: self.picture(PRINT)})
        cache, made = self.cached(frame, view('aces'))
        made.request(self.graph(KEY))
        self.assertEqual(cache.notice.heard, ['Composite ready'])
        first = frame['files']['composite']
        self.same(first, view('aces'), self.alone(view('aces')))
        cache.display = view('aces', exposure=1.0)
        made.again()
        self.assertEqual(len(cache.notice.heard), 1, 'an exposure is laid over it')
        for name in ('aces2', 'srgb'):
            cache.display = view(name)
            made.again()
            self.assertNotEqual(frame['files']['composite'], first)
            self.same(frame['files']['composite'], view(name), self.alone(view(name)))
        self.assertEqual(len(cache.notice.heard), 3)

    def test_one_without_a_film_is_not(self):
        frame = self.frame(**{'beauty': self.picture(PRINT), entities.filter_key(GREY): self.picture(PRINT)})
        cache, made = self.cached(frame, view('aces'))
        made.request(self.graph('beauty', entities.filter_key(GREY)))
        cache.display = view('aces2')
        made.again()
        self.assertEqual(cache.notice.heard, ['Composite ready'])

    def test_one_with_the_film_over_the_denoised_beauty_waits_for_it(self):
        frame = self.frame(**{'beauty': self.picture(PRINT), KEY: self.picture(PRINT[::-1])})
        cache, made = self.cached(frame, view('aces'))
        made.request(self.graph(OVER))
        self.assertNotIn('composite', frame['files'], 'not the film as rendered in its place')
        # Made (cached_filters), and made again over another denoiser's picture.
        for name, pixels in (('optix.exr', PRINT), ('oidn.exr', PRINT[::-1])):
            frame['files'][OVER], frame['denoised_filters'] = self.picture(pixels), name
            made.again()
            self.same(frame['files']['composite'], view('aces'), self.alone(view('aces'), pixels))
        self.assertEqual(cache.notice.heard, ['Composite ready'] * 2)

    def test_the_film_as_rendered_is_not_made_again_for_the_other(self):
        frame = self.frame(**{'beauty': self.picture(PRINT), KEY: self.picture(PRINT)})
        cache, made = self.cached(frame, view('aces'))
        made.request(self.graph(KEY))
        frame['files'][OVER], frame['denoised_filters'] = self.picture(PRINT[::-1]), 'denoised.exr'
        made.again()
        self.assertEqual(cache.notice.heard, ['Composite ready'])

    def test_the_preview_says_where_a_view_cannot_be_taken_back(self):
        frame = self.frame(**{'beauty': self.picture(PRINT), KEY: self.picture(PRINT)})
        cache, made = self.cached(frame, view('ocio', **dict(display.ACES, ocio_view='No such view')))
        made.request(self.graph(KEY))
        self.assertEqual(cache.notice.heard, [film_view.NOT_UNDONE, 'Composite ready'])
        for got, want in zip(self.numbers(frame['files']['composite']), PRINT):
            self.assertLess(max(abs(a - b) for a, b in zip(got, want)), 1e-5)

    def test_the_probe_reads_a_film_as_the_compositor_takes_it(self):
        frame = self.frame(**{'beauty': self.picture(PRINT), KEY: self.picture(PRINT)})
        read = lambda key, chosen: compositor_probe.value(frame, key, 3, 0, chosen)[1]
        self.assertAlmostEqual(read(KEY, view('aces')), 0.2647, places=3)
        self.assertAlmostEqual(read(KEY, view('aces2')), 0.3084, places=3)
        self.assertAlmostEqual(read(KEY, view('srgb')), 0.18, places=5)
        self.assertAlmostEqual(read('beauty', view('aces')), 0.18, places=5)
        self.assertAlmostEqual(read(KEY, view('ocio', **dict(display.ACES, ocio_view='No such view'))), 0.18, places=5)


class SavedAndShown(unittest.TestCase):
    """The preview window's own two places, by their text: Qt is not here to run them."""

    def test_the_preview_and_the_files_it_writes_go_by_the_buffer(self):
        cache = (KIT / 'moonray_modo/buffer_cache.py').read_text(encoding='utf-8')
        self.assertIn("return shown(display,snapshot,key)", cache)
        self.assertIn("self.stream.expect(kind,self._display_of(snapshot,self.key),runtime)", cache)
        saved = (KIT / 'moonray_modo/panel_tools.py').read_text(encoding='utf-8')
        self.assertIn("display = shown(display, frame['snapshot'], key)", saved)
        self.assertEqual(outputs.display_kind(scene(film()), KEY), 'beauty', 'converted as the beauty is, by what it is shown through')


if __name__ == '__main__':
    unittest.main()

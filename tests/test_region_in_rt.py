# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A region drawn while RT runs (the user, 2026-12-31: "drawing a region mid-RT doesn't need RT to be stopped and restarted but should keep what was
rendered and thus refines the region from what was drawn"): every sample goes into it from then on, each part of the picture from the samples it
has, and the rest stays. Told to XPU2 as a command of its own (persistent.Session.region), to MoonLightIPR as a line (moonlightipr_session), and
never as an edit of the scene (panel._followed_settings). MoonLightIPR's squares are counted here as its renderer counts them."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import MethodType, SimpleNamespace
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tests'))
import test_measuring  # noqa: E402
from test_filter_over_denoised import functions  # noqa: E402

REGION, WHOLE = (0.25, 0.5, 0.75, 1.0), (0.0, 0.0, 1.0, 1.0)
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'


def source(name):
    return (ROOT / name).read_text(encoding='utf-8')


class Xpu2(unittest.TestCase):
    """The session of test_measuring: the scene of picture 7 loaded, and its picture finished."""
    request, says = test_measuring.Measuring.request, test_measuring.Measuring.says

    def setUp(self):
        test_measuring.Measuring.setUp(self)
        self.session.scene_memory = True

    def told(self):
        file = self.session.root / 'command.txt'
        text = file.read_text(encoding='utf-8') if file.is_file() else ''
        file.unlink(missing_ok=True)
        return text

    def region(self):
        return (self.session.root / 'region.txt').read_text(encoding='ascii')

    def test_the_picture_there_is_goes_on_with_it(self):
        one = self.session
        self.says('@@MODO_XPU2 TAKES lists region')
        one.region(REGION)
        self.assertEqual(self.region(), '0.25000 0.50000 0.75000 1.00000')
        # Under the number of the picture it is, so that what comes of it is that render's: nothing of the scene goes with it.
        self.assertEqual(self.told(), '7\nregion\nnone\nnone\n')
        one.region(REGION)
        self.assertEqual(self.told(), '')
        one.region(None)
        self.assertEqual((self.region(), self.told()), ('none', '7\nregion\nnone\nnone\n'))

    def test_a_scene_on_its_way_goes_first(self):
        one = self.session
        self.says('@@MODO_XPU2 TAKES lists region')
        one.latest = one.sent = self.request(8, 'the scene after an edit')
        one.region(REGION)
        self.assertEqual((self.region(), self.told()), ('0.25000 0.50000 0.75000 1.00000', ''))
        self.says('@@MODO_SESSION APPLIED 8')
        self.assertEqual(self.told(), '8\nregion\nnone\nnone\n')

    def test_one_that_takes_none_is_sent_no_such_command(self):
        self.says('@@MODO_XPU2 TAKES lists cuts')
        self.session.region(REGION)
        self.assertEqual(self.told(), '')

    def test_the_renderer_reads_it_there(self):
        session = source('xpu2/interactive/xpu2_session.cc')
        self.assertIn('directory / "region.txt"', session)
        self.assertRegex(session, r'TAKES [a-z ]*\bregion\b')
        self.assertIn('partTold = mode_ == "region";', session)
        # A frame that goes on has the film the last one left, where no other frame has begun on the card since.
        render = source('xpu2/interactive/async_render.h')
        self.assertIn('held_ && (!useGpu || gpu_->filmStands())', render)
        begin = source('xpu2/interactive/async_gpu.h').split('bool halves = false, bool keep = false) {')[1].split('\n    }\n')[0]
        self.assertIn('if (!keep) clearBand(scene_.sums, 8), clearBand(scene_.odd, 8), clearBand(scene_.counts, 1);', begin)
        self.assertIn('if (!keep && (aovChannels_', begin)
        self.assertIn('filmOf_ = plan_;', begin)


class MoonLightIPR(unittest.TestCase):
    def test_told_as_a_line_and_to_a_new_process_again(self):
        lines = []
        one = SimpleNamespace(region_now=None, stopping=False, closed=False, done=7, idle=Mock(), _push=lambda: None, running=lambda: True,
                              process=SimpleNamespace(write=lines.append))
        for name, function in functions('moonlightipr_session.py', 'region', '_tell_region', REGIONS=b'modo-region-v1').items():
            if name in ('region', '_tell_region'):
                setattr(one, name, MethodType(function, one))
        one.region(REGION)
        one.region(REGION)
        self.assertEqual(lines, [b'region modo-region-v1 0.25000 0.50000 0.75000 1.00000\n'])
        self.assertIsNone(one.done)     # (there is something to hold again)
        one.region(None)
        self.assertEqual(lines[1:], [b'region modo-region-v1\n'])
        session = source('kit/MoonRayForModo/python/moonray_modo/moonlightipr_session.py')
        self.assertIn('if self.region_now: self._tell_region()\n        self._dispatch()', session)
        # The word stands in the program that takes one, as the kit looks for it there.
        self.assertIn('"modo-region-v1"', source('moonlightipr/session/moonlightipr_session.cpp'))

    @unittest.skipUnless(COMPILER.is_file(), 'the MSYS2 compiler of the native build')
    def test_every_square_counts_its_own_samples(self):
        """The renderer's own choosing (Renderer::Impl), a picture of 40 x 24 pixels rendered by it: what a launch renders has as many samples as it is
        told (the weight and the place of the next one go by that), and the region's alone are more while it is there."""
        text = source('moonlightipr/src/renderer.cpp')
        at = text.index('    void restart() {\n        samples = 0;')
        choosing = text[at:text.index('    // Keep Metallic Flakes, as a render starts', at)]
        fields = text[text.index('    float focus[4] = {0, 0, 1, 1};'):text.index('    // The last sample sent to the graphics card')]
        focus = text[text.index('void Renderer::setFocus('):]
        focus = focus[focus.index('{') + 1:focus.index('\n}\n')].replace('impl->', '')
        after = text[text.index('    ++impl->samples;'):text.index('void Renderer::setFocus(')]
        after = after[:after.rindex('}')].replace('impl->', '').replace('Impl::', '')
        code = TRY.replace('@FIELDS@', fields).replace('@CHOOSING@', choosing).replace('@FOCUS@', focus).replace('@AFTER@', after)
        with tempfile.TemporaryDirectory() as folder:
            file, program = Path(folder) / 'try.cpp', Path(folder) / 'try.exe'
            file.write_text(code, encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ['PATH'])
            made = subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-static', '-o', str(program), str(file)], capture_output=True, text=True, env=env)
            self.assertEqual(made.returncode, 0, made.stderr[-3000:])
            ran = subprocess.run([str(program)], capture_output=True, text=True, timeout=60)
            self.assertEqual((ran.returncode, ran.stdout.strip().splitlines()[-1:]), (0, ['all as it should be']), ran.stdout[-2000:] + ran.stderr[-500:])


TRY = r'''
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <vector>
const unsigned CLEAN_TILE = 8;
constexpr uint32_t FOCUS_FROM = 1;
struct Buffer {
    unsigned long long ptr = 1;
    std::vector<uint8_t> held;
    void upload(const std::vector<uint8_t>& v) { held = v; }
};
int wrong = 0;
void expect(bool so, const char* what) { if (!so) ++wrong, std::printf("NOT SO: %s\n", what); }
struct Impl {
    struct { uint32_t width = 40, height = 24, doneColumns = 5; unsigned long long done = 0, half = 0; } params;
    Buffer done;
    uint32_t nextCheck = 0, samples = 0;
    std::vector<uint8_t> tileDone, tilePassed;
    std::vector<uint32_t> tileSamples;
    bool clean = false, passing = false, validated = false;
    std::vector<uint32_t> truth = std::vector<uint32_t>(15, 0);   // each square's samples, as the kernel has them
    std::vector<uint8_t> quiet = std::vector<uint8_t>(15, 0);     // the squares that converge finds clean
@FIELDS@
@CHOOSING@
    void converge() {
        for (size_t t = 0; t < tileDone.size(); ++t) {
            if (tileDone[t] || (!passed.empty() && passed[t])) continue;
            if (quiet[t] && tilePassed[t]) tileDone[t] = 1, tileSamples[t] = samples;
            tilePassed[t] = quiet[t];
        }
        if (!squareTaken.empty()) return countSquares(), choose();
        done.upload(tileDone);
        clean = std::all_of(tileDone.begin(), tileDone.end(), [](uint8_t d) { return d; });
    }
    void begin(bool judged) {
        restart();
        std::fill(truth.begin(), truth.end(), 0u);
        params.half = judged, params.done = 0;
        if (judged) {
            tileDone.assign(15, 0), tilePassed.assign(15, 0), tileSamples.assign(15, 0);
            done.upload(tileDone), params.done = done.ptr, nextCheck = checkAfter(0);
        }
    }
    void render() {
        for (size_t t = 0; t < 15; ++t) {
            if (params.done && done.held[t]) continue;
            if (truth[t] != samples) ++wrong, std::printf("square %zu has %u samples and is told %u\n", t, truth[t], samples);
            ++truth[t];
        }
@AFTER@
    }
    void setFocus(const float* region) {
@FOCUS@
    }
    bool inside(size_t t) const { return t == 6 || t == 7; }      // columns 1 and 2 of the middle row
};
int main() {
    const float region[4] = {0.25f, 0.4f, 0.55f, 0.6f};
    {   // drawn into a picture of 20 samples, taken away after 30 more
        Impl r;
        r.begin(false);
        for (int i = 0; i < 20; ++i) r.render();
        r.setFocus(region);
        for (int i = 0; i < 30; ++i) r.render();
        for (size_t t = 0; t < 15; ++t) expect(r.truth[t] == (r.inside(t) ? 50u : 20u), "the region alone goes on, from the samples it had");
        expect(r.samples == 50 && r.least() == 50, "the samples told, and the fewest of the region's");
        expect(r.otherwise(0) == 20 && r.otherwise(6) == 0, "a square that waits says its own");
        r.setFocus(nullptr);
        for (int i = 0; i < 30; ++i) r.render();
        for (size_t t = 0; t < 15; ++t) expect(r.truth[t] == 50u, "the rest comes up to the region first");
        for (int i = 0; i < 10; ++i) r.render();
        for (size_t t = 0; t < 15; ++t) expect(r.truth[t] == 60u, "and then all go on together");
    }
    {   // drawn before there is a picture to speak of: a sample of all of it first
        Impl r;
        r.begin(false);
        r.setFocus(region);
        for (int i = 0; i < 3; ++i) r.render();
        r.setFocus(region);
        for (int i = 0; i < 37; ++i) r.render();
        for (size_t t = 0; t < 15; ++t) expect(r.truth[t] == (r.inside(t) ? 40u : 1u), "one everywhere, then the region");
        // A new picture, as after a drag: the same again.
        r.begin(false);
        for (int i = 0; i < 20; ++i) r.render();
        for (size_t t = 0; t < 15; ++t) expect(r.truth[t] == (r.inside(t) ? 20u : 1u), "and so for each new picture");
        // But a drag's own pictures are whole.
        r.passing = true, r.begin(false);
        for (int i = 0; i < 20; ++i) r.render();
        for (size_t t = 0; t < 15; ++t) expect(r.truth[t] == 20u, "a drag's are not parted");
    }
    {   // one region after another
        const float other[4] = {0.0f, 0.0f, 0.1f, 0.2f};
        Impl r;
        r.begin(false);
        for (int i = 0; i < 20; ++i) r.render();
        r.setFocus(region);
        for (int i = 0; i < 20; ++i) r.render();
        r.setFocus(other);
        for (int i = 0; i < 5; ++i) r.render();
        // (The picture's upper left square: the last row of them, which count up from its foot.)
        for (size_t t = 0; t < 15; ++t) expect(r.truth[t] == (r.inside(t) ? 40u : t == 10 ? 25u : 20u), "the next region from what it has");
    }
    {   // judged: squares found clean stop, each with its own count, and go on where the region shows them
        Impl r;
        r.begin(true);
        std::fill(r.quiet.begin(), r.quiet.end(), 1);
        for (int i = 0; i < 40; ++i) if (!r.clean) r.render();
        expect(r.clean, "a quiet picture is clean");
        const unsigned at = r.truth[0];
        r.setFocus(region);
        expect(!r.clean, "a region goes on past that");
        for (int i = 0; i < 200; ++i) if (!r.clean) r.render();
        for (size_t t = 0; t < 15; ++t) expect(r.inside(t) ? r.truth[t] > at : r.truth[t] == at, "and it alone");
        expect(r.clean, "until it is clean again");
    }
    if (!wrong) std::puts("all as it should be");
    return wrong != 0;
}
'''


class Window(unittest.TestCase):
    """The preview window's own part, run on a stand-in for it."""

    def window(self, following=True, live=True, engine='moonray', samples=54):
        settings = dict(region=list(WHOLE), region_enabled=False, execution_mode='auto', samples=4, display={}, preview_buffer='beauty', aovs=[], moonlightipr_aovs=[], recovery={},
                        denoising={}, compositor=None)
        told = []
        renderer = SimpleNamespace(refines_region=lambda engine, runtime, mode: live, region_now=None, moonlightipr_serial=7, moonlightipr_gathering=None,
                                   moonlightipr=SimpleNamespace(samples_now=(7, samples)))

        def region(where):
            renderer.region_now = where
            told.append(where)
        renderer.region = region
        one = SimpleNamespace(_following=following, renderer=renderer, draft=SimpleNamespace(isChecked=lambda: False), preview=Mock(), status=Mock(), told=told, settings=settings,
                              _settings_values=lambda: settings, _engine=lambda: engine, runtime_path=lambda: 'r', _store=lambda **values: settings.update(values),
                              preferences=SimpleNamespace(get=lambda name: {'moonlightipr/samples': 256}[name]),
                              _paste=Mock(), preview_timer=Mock(), render_once=Mock(), _region_armed=False)
        one._follow = Mock(side_effect=lambda on: setattr(one, '_following', on))
        names = ('_region_drawn', '_region_toggled', '_region_live', '_followed_settings', '_region_set', '_settled', '_region_full')
        for name, function in functions('panel.py', *names).items():
            if name in names:
                setattr(one, name, MethodType(function, one))
        one._settled()
        return one

    def test_rt_goes_on_with_a_region_as_it_is_drawn(self):
        one = self.window()
        before = one._live_settings
        one._region_toggled(True)
        one._region_drawn(*REGION)
        one._follow.assert_not_called()
        self.assertEqual(one.told, [REGION])
        # Not an edit: what realtime follows is as it was.
        self.assertEqual(one._followed_settings(), before)
        self.assertEqual(one.told, [REGION])
        one._region_toggled(False)
        self.assertEqual(one.told, [REGION, None])
        one._paste.assert_not_called()
        self.assertEqual(one._followed_settings(), before)

    def test_a_region_has_no_more_samples_than_the_picture_may(self):
        # The user, 2026-12-31: "moonlightIPR went over the 256 pixel sample limit when region view was turned on".
        said = lambda one: one.status.setText.call_args[0][0]
        for samples, words in ((54, 'it alone is rendered now'), (256, 'all 256 samples already')):
            one = self.window(engine='moonlightipr', samples=samples)
            one._region_drawn(*REGION)
            self.assertIn(words, said(one))
        # (What there is of it is the first region's: the next one has fewer.)
        one._region_drawn(.1, .1, .2, .2)
        self.assertIn('it alone is rendered now', said(one))
        session = source('moonlightipr/session/moonlightipr_session.cpp')
        self.assertIn('if (renderer.sampleCount() >= settings.targetSamples || renderer.converged()) break;', session)
        self.assertIn('samplesLeft(), plan.maxSamples, noise}', source('xpu2/interactive/async_render.h'))

    def test_nothing_is_read_for_it(self):
        store = source('kit/MoonRayForModo/python/moonray_modo/panel_tools.py')
        self.assertIn("(set(changes) <= {'region', 'region_enabled'} and self._region_live())", store)
        self.assertIn('with nothing_to_render() if quiet else contextlib.nullcontext():', store)
        # Undone or typed, the renderer is told of it, and the look at the scene that found it goes no further.
        one = self.window()
        one.settings.update(region=list(REGION), region_enabled=True)
        one._followed_settings()
        self.assertTrue(one._region_told)
        tick = source('kit/MoonRayForModo/python/moonray_modo/panel.py').split('    def _live_tick(self):')[1]
        self.assertLess(tick.index("self.__dict__.pop('_region_told',False)"), tick.index('if not (full or items or gone or seen or tree or changed or settling or released):'))

    def test_a_region_typed_in_the_settings_or_undone_is_told_of_too(self):
        one = self.window()
        one.settings.update(region=list(REGION), region_enabled=True)
        one._followed_settings()
        one.settings.update(region=list(WHOLE))
        one._followed_settings()
        self.assertEqual(one.told, [REGION, None])

    def test_a_realtime_that_cannot_go_on_renders_it_as_it_follows_any_edit(self):
        # MoonRay's own: on all the same (the user, 2026-12-31: "it shouldn't turn off RT"), and what it follows is another.
        one = self.window(live=False)
        before = one._live_settings
        self.assertIn('region', before)
        one._region_toggled(True)
        one._region_drawn(*REGION)
        self.assertNotEqual(one._followed_settings(), before)
        one._region_toggled(False)
        self.assertEqual(one._followed_settings(), before)
        one._follow.assert_not_called()
        one._paste.assert_not_called()
        self.assertEqual((one.told, one._live_settings), ([], before))

    def test_over_a_drafts_lines_it_is_marked_alone(self):
        one = self.window()
        one.draft.isChecked = lambda: True
        one._region_toggled(True)
        one._follow.assert_called_once_with(False)

    def test_with_rt_off_a_region_is_marked_alone(self):
        one = self.window(following=False)
        one._region_toggled(True)
        one._region_drawn(*REGION)
        self.assertEqual((one.told, one.settings['region_enabled']), ([], True))
        one._region_toggled(False)
        one._paste.assert_called_once_with()

    def test_the_scene_sent_has_the_whole_frame(self):
        submit = source('kit/MoonRayForModo/python/moonray_modo/panel.py').split('    def _submit(self, scene, output=None')[1]
        self.assertLess(submit.index("if live and 'region' in scene:"), submit.index('self._kept_capture='))
        self.assertIn('self.renderer.region(self._region_set(values) if live else None)', submit)


if __name__ == '__main__':
    unittest.main()

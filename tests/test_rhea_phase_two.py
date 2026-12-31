# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Rhea's phase two in passes (rhea/phase_two.h, rhea/DESIGN.md 53; the user, 2026-12-23: "from that 30 percent, lets split
this into five smaller passes"): a region's new pass is hidden until all of it is in, then fades in; Rhea's picture stands in
for the samples still to come, so each of five passes lets go of a fifth of it and the last is XPU2's own."""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
XPU2 = ROOT / 'xpu2/interactive'
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
CHECK = r'''
#include <cstdio>
#include <limits>
#include "phase_two.h"
int bad = 0;
static void expect(const char* what, bool ok) { std::printf("%-78s %s\n", what, ok ? "ok" : "BAD"); bad += !ok; }
static bool near(double a, double b, double e = 1e-4) { return std::fabs(a - b) <= e; }
int main() {
    // 64 x 32 pixels, 8 x 4 tiles in two regions (left, right), five passes of a sample each; Rhea's picture 1, XPU2's 1.1.
    const unsigned W = 64, H = 32, N = W * H;
    std::vector<std::uint16_t> batch(8 * 4);
    for (unsigned t = 0; t < 32; ++t) batch[t] = t % 8 < 4 ? 0 : 1;
    const std::vector<unsigned> after{1, 2, 3, 4, 5};
    std::vector<float> rhea(N * 3, 1.0f), rgba(N * 4, 1.1f), out(N * 4, -7.0f);
    std::vector<std::uint32_t> counts(N, 0);
    auto sampled = [&](unsigned left, unsigned right) {
        for (unsigned i = 0; i < N; ++i) counts[i] = i % W < 32 ? left : right;
    };
    auto at = [&](unsigned x, unsigned y) { return double(out[(size_t(y) * W + x) * 4]); };
    rhea::PhaseTwo two;
    two.op.fadeSeconds = 0.5;
    expect("nothing before it begins", !two.active() && !two.land(rgba.data(), counts.data(), 1, 0));
    two.begin(W, H, batch, 2, after, 5, rhea.data(), std::vector<float>(N, 1.0f));
    expect("begun: five passes of two regions", two.active() && two.passes() == 5 && two.regions() == 2);
    two.show(0, out.data());
    expect("Rhea's picture first", near(at(3, 3), 1) && near(at(60, 3), 1));
    expect("a picture's alpha left as it is", out[3] == -7.0f);

    // Samples there, no pass whole: nothing taken.
    sampled(1, 0);
    expect("samples of a pass not whole stay hidden", !two.land(rgba.data(), counts.data(), 0, 1.0));
    // The left region's first pass.
    expect("a region's pass taken once whole", two.land(rgba.data(), counts.data(), 1, 1.0));
    two.show(1.0, out.data());
    expect("no jump when it comes", near(at(3, 3), 1) && near(at(60, 3), 1));
    two.show(1.25, out.data());
    const double half = at(3, 16);
    two.show(1.5, out.data());
    expect("it fades in", half > 1.0 && half < at(3, 16));
    expect("one sample of five: a fifth of the way", near(at(3, 16), 1.02, 1e-3));
    expect("a region with no pass in: Rhea's picture alone", near(at(40, 16), 1) && near(at(33, 16), 1));
    expect("the view is not whole yet", two.wholeAt()[0] < 0);
    expect("not the same pass twice", !two.land(rgba.data(), counts.data(), 1, 1.6));
    expect("still again once faded", !two.fading(1.6) && two.fading(1.2));

    // The other region's first, then every pass over the view.
    sampled(1, 1);
    two.land(rgba.data(), counts.data(), 2, 2.0);
    expect("the first pass over the whole view", near(two.wholeAt()[0], 2.0) && two.wholeAt()[1] < 0);
    double last = 0;
    bool grows = true, fifths = true, even = true;
    for (unsigned p = 1; p <= 5; ++p) {
        if (p > 1) sampled(p, p), two.land(rgba.data(), counts.data(), 2 * p, 2.0 + p);
        two.show(2.9 + p, out.data());
        grows = grows && at(3, 16) > last, last = at(3, 16);
        fifths = fifths && near(at(3, 16), 1 + 0.1 * p / 5, 1e-3) && near(at(60, 16), 1 + 0.1 * p / 5, 1e-3);
        for (unsigned x = 0; x < W; ++x) even = even && near(at(x, 16), at(3, 16), 1e-3);
    }
    expect("each pass closer", grows);
    expect("each of five lets go of a fifth of Rhea's picture", fifths);
    expect("no seam between the regions", even);
    expect("the last is XPU2's own", near(at(3, 16), 1.1, 1e-6));
    expect("all of it in", near(two.complete(9), 1) && near(two.reachedShare(9), 1));

    // A pass ahead on one side (never more: they come in order): a step between two pixels no greater than the way across the
    // tiles.
    two.begin(W, H, batch, 2, after, 5, rhea.data(), std::vector<float>(N, 1.0f));
    sampled(1, 1), two.land(rgba.data(), counts.data(), 2, 0);
    sampled(3, 2), two.land(rgba.data(), counts.data(), 5, 1);
    two.show(3, out.data());
    double step = 0;
    for (unsigned x = 1; x < W; ++x) step = std::max(step, std::fabs(at(x, 16) - at(x - 1, 16)));
    expect("a pass ahead of its neighbour: no edge", near(at(3, 16), 1.06, 1e-3) && near(at(60, 16), 1.04, 1e-3) && step < 0.00125);

    // No sample, or one that is no number: Rhea's colour. XPU2 far from Rhea over a patch (a highlight): XPU2's.
    two.begin(W, H, batch, 2, after, 5, rhea.data(), std::vector<float>(N, 1.0f));
    std::vector<float> odd = rgba;
    odd[(16 * W + 10) * 4] = std::numeric_limits<float>::quiet_NaN();
    sampled(1, 1), counts[16 * W + 20] = 0;
    for (unsigned y = 20; y < 28; ++y)
        for (unsigned x = 40; x < 48; ++x)
            for (int c = 0; c < 3; ++c) odd[(size_t(y) * W + x) * 4 + c] = 30.0f;
    two.land(odd.data(), counts.data(), 2, 0);
    two.show(1, out.data());
    expect("no number there: Rhea's colour", near(at(10, 16), 1));
    expect("no sample there: Rhea's colour", near(at(20, 16), 1));
    expect("a highlight Rhea does not have: XPU2's at once", near(at(44, 24), 30, 1e-3));

    // A moderate difference (the cache a third too bright) goes a fifth a pass as all of the picture does, at no pass at once.
    std::vector<float> dimmer(N * 4, 0.75f);
    two.begin(W, H, batch, 2, after, 5, rhea.data(), std::vector<float>(N, 1.0f));
    bool steady = true;
    for (int p = 1; p <= 4; ++p) {
        sampled(p, p), two.land(dimmer.data(), counts.data(), 2 * p, p);
        two.show(p + 0.5, out.data());
        steady = steady && near(at(3, 16), 1 - 0.25 * p / 5, 1e-3) && near(at(60, 16), 1 - 0.25 * p / 5, 1e-3);
    }
    expect("a third too bright: a fifth of it goes a pass", steady);

    // One stray bright sample: the pixels about it go on as they were, not in a block of XPU2's own noise. And no speck where
    // the two part by about as much as XPU2's noise allows: the weights of neighbours close to one another.
    two.begin(W, H, batch, 2, after, 5, rhea.data(), std::vector<float>(N, 1.0f));
    std::vector<float> stray = rgba;
    for (int c = 0; c < 3; ++c) stray[(16 * W + 20) * 4 + c] = 5000.0f;
    sampled(1, 1), two.land(stray.data(), counts.data(), 2, 0);
    two.show(1, out.data());
    expect("a stray sample leaves its neighbours alone", near(at(21, 16), 1.02, 1e-3) && near(at(19, 15), 1.02, 1e-3));
    std::vector<float> noisy = rgba, weights;
    unsigned seed = 7;
    for (unsigned i = 0; i < N; ++i) {
        seed = seed * 1664525u + 1013904223u;
        const float v = 0.45f * (0.2f + 1.6f * float(seed >> 8) / 16777216.0f);
        for (int c = 0; c < 3; ++c) noisy[i * 4 + c] = v;
    }
    two.begin(W, H, batch, 2, after, 5, rhea.data(), std::vector<float>(N, 1.0f));
    sampled(2, 2), two.land(noisy.data(), counts.data(), 4, 0);
    two.show(1, out.data(), &weights);
    double jump = 0, least = 1, most = 0;
    for (unsigned y = 4; y < H - 4; ++y)
        for (unsigned x = 5; x < W - 4; ++x) {
            const double v = weights[size_t(y) * W + x], u = weights[size_t(y) * W + x - 1];
            jump = std::max(jump, std::fabs(v - u)), least = std::min(least, v), most = std::max(most, v);
        }
    std::printf("weights %.3f to %.3f, a step between neighbours at most %.3f ok\n", least, most, jump);
    expect("Rhea's part let go gradually, no specks", most > least + 0.1 && jump < 0.25 * (most - least) + 0.03);

    // Rhea unsure of a pixel: XPU2's there sooner. Not sure at all: at once.
    std::vector<float> sure(N, 1.0f);
    sure[16 * W + 3] = 0.5f, sure[16 * W + 5] = 0.0f;
    two.begin(W, H, batch, 2, after, 5, rhea.data(), std::move(sure));
    sampled(1, 1), two.land(rgba.data(), counts.data(), 2, 0);
    std::vector<float> share;
    const double mean = two.show(1, out.data(), &share);
    expect("half as sure: a third of the way after one of five", near(at(3, 16), 1 + 0.1 / 3, 1e-3));
    expect("not sure at all: XPU2's", near(at(5, 16), 1.1, 1e-6));
    expect("the weights told", near(share[16 * W + 5], 1, 1e-6) && near(share[16 * W + 30], 0.2, 1e-2) && mean > 0.15 && mean < 0.25);

    // More samples after the passes (Generation Samples above the seed): Rhea's part goes on falling, the end is XPU2's.
    two.begin(W, H, batch, 2, after, 10, rhea.data(), std::vector<float>(N, 1.0f));
    sampled(5, 5), two.land(rgba.data(), counts.data(), 10, 0);
    two.show(1, out.data());
    expect("five samples of ten: half the way", near(at(3, 16), 1.05, 1e-3));
    sampled(8, 8);
    expect("later pictures taken whole", two.land(rgba.data(), counts.data(), 11, 1));
    two.show(1, out.data());
    expect("no jump there either", near(at(3, 16), 1.05, 1e-3));
    two.show(2, out.data());
    expect("eight samples of ten", near(at(3, 16), 1.08, 1e-3));
    two.end(rgba.data(), counts.data(), 2);
    two.show(2, out.data());
    expect("no jump at the end", near(at(3, 16), 1.08, 1e-3));
    two.show(3, out.data());
    expect("the end: XPU2's own", near(at(3, 16), 1.1, 1e-6));

    // The end told before any pass was shown; and a stop.
    two.begin(W, H, batch, 2, after, 5, rhea.data(), std::vector<float>(N, 1.0f));
    sampled(5, 5), two.end(rgba.data(), counts.data(), 0);
    two.show(1, out.data());
    expect("the end alone will do", near(at(3, 16), 1.1, 1e-6) && two.wholeAt()[4] == 0);
    two.stop();
    expect("stopped", !two.active() && !two.fading(0.1));
    two.begin(W, H, std::vector<std::uint16_t>(3), 2, after, 5, rhea.data(), std::vector<float>(N, 1.0f));
    expect("tiles that do not fit the picture: not begun", !two.active());

    // Split over threads or not, the same.
    std::vector<float> one(N * 4), many(N * 4);
    for (int k = 0; k < 2; ++k) {
        if (k) two.op.over = [](size_t n, const std::function<void(size_t)>& f) { for (size_t i = n; i-- > 0;) f(i); };
        two.begin(W, H, batch, 2, after, 5, rhea.data(), std::vector<float>(N, 1.0f));
        sampled(1, 1), two.land(odd.data(), counts.data(), 1, 0), two.land(odd.data(), counts.data(), 2, 0.2);
        two.show(0.4, k ? many.data() : one.data());
    }
    expect("in any order, the same picture", one == many);
    std::printf("%d bad\n", bad);
    return bad ? 1 : 0;
}
'''


def text(path):
    return Path(path).read_text(encoding='utf-8')


class Shown(unittest.TestCase):
    @unittest.skipUnless(COMPILER.exists(), 'needs the toolchain')
    def test_what_is_shown_of_each_pass(self):
        environment = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'check.cc', Path(folder) / 'check.exe'
            source.write_text(CHECK, encoding='utf-8')
            built = subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-Wall', '-Wextra', '-I', str(ROOT / 'rhea'), str(source), '-o', str(program)],
                                   capture_output=True, text=True, env=environment)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            self.assertNotIn('phase_two.h', built.stderr)      # no warning of its own
            ran = subprocess.run([str(program)], capture_output=True, text=True, env=environment)
        self.assertEqual(ran.returncode, 0, '\n'.join(line for line in ran.stdout.splitlines() if not line.endswith('ok')))


class Wiring(unittest.TestCase):
    def test_five_passes_unless_told_otherwise(self):
        session = text(XPU2 / 'xpu2_session.cc')
        self.assertRegex(session, r'getenv\("XPU2_SESSION_RHEA_PASSES"\);\s*return v \? [^;]*: 5u;')
        self.assertIn('o.regionalRounds = passesWanted;', session)

    def test_the_card_is_fed_while_pictures_are_made(self):
        # The user's Cobra: a picture took half a second on the thread that feeds the card, which had 1.5 s of work in 12.
        session, render = text(XPU2 / 'xpu2_session.cc'), text(XPU2 / 'async_render.h')
        self.assertIn('o.picturesAside = true;', session)
        self.assertLess(render.index('aside.end();'), render.index('cpuLane.finish();'))
        # The card's context is the feeder's: the store goes to it from there alone.
        aside = session[session.index('auto takeTwo = '):session.index('rest.previewResult = ')]
        self.assertNotIn('rheaStoreAhead', aside)
        self.assertRegex(session, r'rest\.turn = \[&\] \{[^}]*storeDue')
        # Nor does the store's learning hold up a fade (0.33 s of one gone by in a step of the picture).
        self.assertRegex(aside, r'std::async\(std::launch::async, \[&\] \{\s*std::lock_guard<std::mutex> lock\(storeLock\);\s*return rheaView\.learn\(')
        self.assertRegex(aside, r'learning\.wait_for\([^;]*\n\s*if \(!settled && !waiting\(\)\) showTwo\(fadeNow\(\)\);')

    def test_no_picture_waits_for_the_one_being_denoised(self):
        # Asked at each picture whether the denoiser had failed, it answered once the picture in hand was done: 0.24 s a picture
        # where 0.09 was the work, and 4 s at the session's first, OptiX's denoiser being made.
        session = text(XPU2 / 'xpu2_session.cc')
        asked = session[session.index('std::string error() {'):session.index('double milliseconds() const')]
        self.assertLess(asked.index('if (!failed_.load(std::memory_order_acquire)) return {};'), asked.index('deviceMutex_'))
        self.assertRegex(session, r'p\.width, p\.height, error_\)\) \{\s*failed_\.store\(!error_\.empty\(\), std::memory_order_release\);\s*return false;')

    def test_a_launch_is_sized_by_what_its_chunks_hold(self):
        # Sized as if each chunk held four samples a pixel, launches went out 2.5 to 4 times too small: the user's Cobra took
        # 13 s for the work of 7, and 17 in five passes.
        render = re.sub(r'\s+', ' ', text(XPU2 / 'async_render.h'))
        sized = 'realtimeItems = !adaptive ? 0.0 : state.coarse() ? state.coarseItems() : state.regionalItems(gridOptions.samplesPerChunk);'
        self.assertEqual(render.count(sized), 2)     # each card's
        self.assertIn('return chunks ? double(TilePixels) * samples / chunks : 0;', render)

    def test_a_region_is_one_full_launch(self):
        session, render = text(XPU2 / 'xpu2_session.cc'), re.sub(r'\s+', ' ', text(XPU2 / 'async_render.h'))
        self.assertIn('o.fullLaunches = envOn("XPU2_SESSION_RHEA_FULL_LAUNCHES", true);', session)
        self.assertRegex(re.sub(r'\s+', ' ', session), r'want = unsigned\(std::clamp\(std::lround\([^;]*/ gpu->fullLaunch\(\)\), 2l, 16l\)\);')
        # The passes' own samples: of sixteen a pixel the five passes hold five, and XPU2's further generations the rest.
        self.assertIn('renderer->seedSamples(base) / passesWanted', session)
        # One out at a time, so a stop has one to cut short, and what it completed is copied for its picture before the next.
        self.assertIn('(o.cutShortOnCancel || (full && state.inOrder())) && gpu_->inFlight()', render)
        turn = render[render.index('if (full && !held && !draining && failure.empty() && !gpu_->inFlight()) {'):]
        self.assertLess(turn.index('state.advance('), turn.index('preview();'))
        self.assertLess(turn.index('preview();'), turn.index('state.open('))
        self.assertLess(turn.index('state.open('), turn.index('gpu_->launch('))
        self.assertIn('bool fullLaunches = false;', render)      # every other frame as before

    def test_no_picture_and_no_stop_waits_for_the_disk(self):
        # Ten texture tiles, read from a busy hard disk where they were asked for, held a drag's picture 0.65 s and kept a stop
        # from being seen for 0.4.
        gpu, render = text(XPU2 / 'async_gpu.h'), re.sub(r'\s+', ' ', text(XPU2 / 'async_render.h'))
        light = gpu[gpu.index('const void* rheaLaunch('):gpu.index('std::string rheaLightTimes()')]
        self.assertNotIn('commitTiles();', light)
        self.assertEqual(light.count('landHeld(false);'), 2)          # before its launch and after it
        # A render's frame neither (the user, 2026-12-30: "textures stream in at first and at high resolutions, both cpu/gpu stalls").
        self.assertIn('const bool beside = full || (partial && GpuLane::tilesBeside() > 1);', render)
        self.assertIn('if (useGpu) gpu_->tilesAsTheyCome(beside, !full);', render)
        self.assertIn('if (beside) allIn = gpu_->landHeld(); else gpu_->landTiles();', render)
        # With nothing else to launch, those whose tiles are in go; the rest wait, and none is run in vain while tiles are on their way.
        self.assertIn('const bool any = alone && allIn;', render)
        self.assertIn('if (alone && !refineCount) break;', render)
        held = gpu[gpu.index('bool landHeld('):gpu.index('void tilesAsTheyCome(')]
        self.assertIn('tilesReadOf_ = plan_;', held)                  # its textures kept while they are read
        self.assertIn('if (!tilesBeside() || fine_.awayFailed ||', held)    # a tile that cannot be read: read again, and its reason said
        self.assertIn('if (rest.size() > readPart_)', held)           # a part at a time, so that they come bit by bit
        commit = gpu[gpu.index('    void commitTiles() {'):gpu.index('    void sendTiles() {')]
        self.assertIn('collectRead();', commit)                       # any frame's launch lets go of the scene it was read for
        self.assertRegex(gpu, r'tilesRead_\.wait\(\);[^\n]*\n\s*collectRead\(\);\n\s*plan_\.reset\(\);')
        self.assertIn('fine_.pending.insert(fine_.pending.begin(), fine_.away.begin(), fine_.away.end());', commit)   # the end has them all

    def test_none_of_it_is_in_the_card_programs(self):
        # Neither the passes nor the pictures' thread may have everyone compile XPU2's shaders again (17 minutes).
        headers = text(XPU2 / 'build_async.py').split('HEADERS')[1].split('\n\n')[0]
        for name in ('async_render.h', 'async_cpu.h', 'phase_two.h', 'rhea_realtime.h'):
            self.assertNotIn(name, headers)

    def test_one_pass_is_the_old_way(self):
        render = text(XPU2 / 'async_render.h')
        self.assertIn('U32 regionalRounds = 1;', render)
        self.assertIn('bool picturesAside = false;', render)
        self.assertRegex(re.sub(r'\s+', ' ', render), r'regionalPasses > regionalCount \? PassSlots - 1 : 1u')


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A picture that XPU2 was not done with as something in it was pulled (rhea/DESIGN.md 73). Once the mouse is up it has the places to do that changed, and then
goes on with the rest from the samples it has: a picture takes ten seconds at rest and a hand is seldom so patient, so that nearly every pull had all of the
view refined from nothing, from the middle out, which the user had asked to see no more (2026-12-31)."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'


def source(name):
    return (ROOT / name).read_text(encoding='utf-8')


def member(text, opens):
    """A member function of a class, from the line it opens with to the brace that closes it."""
    begins = text.index(opens)
    return text[begins:text.index('\n    }\n', begins) + 7]


CHECK = r'''
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <vector>
namespace async { struct RenderResult { std::vector<float> rgba; std::vector<std::uint32_t> counts; }; }
template <class F> void parallel(unsigned, size_t n, F f) { for (size_t k = 0; k < n; ++k) f(k); }
struct Realtime {
    unsigned W = 6, H = 1;
    struct { unsigned threads = 1; } op;
    struct { bool valid = true; async::RenderResult screen; } warped;
    std::vector<float> partsAlpha;
    double completeWarp(const async::RenderResult& x, const std::vector<float>& alpha, async::RenderResult& out) const {
        out = x;
        for (size_t i = 0; i < alpha.size(); ++i)
            for (int c = 0; c < 4; ++c) out.rgba[i * 4 + c] = warped.screen.rgba[i * 4 + c] + (x.counts[i] ? alpha[i] : 0) * (x.rgba[i * 4 + c] - warped.screen.rgba[i * 4 + c]);
        return 1;
    }
@PARTS@
};
int main() {
    Realtime r;
    async::RenderResult x, out;
    // What is on the screen is 0, XPU2's film 1. By pixel: no sample; 3 and no new one; 3 and 4 new; 3 and 12 new; 4, all new; 1 and no new one.
    r.warped.screen.rgba.assign(24, 0.0f), r.warped.screen.counts = {1, 3, 3, 3, 9, 1};
    x.rgba.assign(24, 1.0f), x.counts = {0, 3, 7, 15, 4, 1};
    const std::vector<std::uint32_t> from = {0, 3, 3, 3, 0, 1};
    for (const bool all : {false, true})
        for (const double whole : {0.0, 1.0}) {
            r.partsOver(x, from, 4, whole, out, all);
            for (int i = 0; i < 6; ++i) std::printf("%.3f ", out.rgba[i * 4]);
            std::printf("\n");
        }
    // No film gone on from: the picture's own samples hold against the new ones (72).
    r.partsOver(x, {}, 4, 1, out);
    std::printf("%.3f %.3f\n", out.rgba[16], out.rgba[8]);
}
'''


class Unfinished(unittest.TestCase):
    @unittest.skipUnless(COMPILER.is_file() and os.name == 'nt', 'no compiler')
    def test_the_picture_goes_over_to_the_film(self):
        parts = member(source('rhea/rhea_realtime.h'), '    double partsOver(')
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / 'check.cc').write_text(CHECK.replace('@PARTS@', parts), encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ['PATH'])
            done = subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-static', str(folder / 'check.cc'), '-o', str(folder / 'check.exe')], env=env, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr[-2000:])
            said = [[float(v) for v in line.split()] for line in subprocess.run([str(folder / 'check.exe')], env=env, capture_output=True, text=True).stdout.splitlines()]
        under_way, at_its_end, all_under_way, all_at_its_end, without = said
        # As it goes on: nothing where there is nothing new, and so much of it where there is.
        self.assertEqual(under_way, [0, 0, .5, .75, .5, 0])
        self.assertEqual(all_under_way, under_way)
        # At the end of what had changed: that is XPU2's alone, and what took no sample stays as it was seen.
        self.assertEqual(at_its_end, [0, 0, 1, 1, 1, 0])
        # At the end of the rest: wherever XPU2 has a sample the picture is its film's, with nothing of Rhea's left in it.
        self.assertEqual(all_at_its_end, [0, 1, 1, 1, 1, 1])
        self.assertEqual(without, [round(4 / 13, 3), 1])

    def test_the_film_goes_on(self):
        session = source('xpu2/interactive/xpu2_session.cc')
        # Left as the pull stops the frame, before its renderer goes; let go of at any edit but the pull's steps.
        left = session.index('if (auto left = renderer->leaves(); left.film) filmLeft.left = std::move(left), filmLeft.plan = planBefore;')
        self.assertLess(left, session.index('renderer.reset();', left))
        self.assertIn('if (fresh && !rheaMoves) stillOver(), unfinished.known = unfinished.rest = false, filmGone();', session)
        # (Beside the session's own thread, whose next picture would wait for it.)
        self.assertIn('std::thread([film = std::move(filmLeft.left.film)]() mutable { film.reset(); }).detach();', session)
        self.assertEqual(session.count('filmLeft = {};'), 1)
        # Taken on once it is at rest, without the tiles that changed; nothing of it left, the whole picture is to do.
        self.assertIn('lane->filmIs(filmLeft.plan) && renderer->takes(std::move(filmLeft.left), unfinished.tiles);', session)
        self.assertIn('if (unfinished.rest && !filmGoesOn) unfinished.known = unfinished.rest = false;', session)
        self.assertIn('askParts(o), o.goesOn = filmGoesOn', session)
        # First what had changed, then the rest, from the samples it has, as many as the picture is asked for in all.
        call = session[session.index('result = framesOf();'):]
        self.assertLess(call.index('unfinished.tiles.assign(unfinished.tiles.size(), 0);'), call.index('result = framesOf();', 10))
        self.assertIn('o.withThoseBefore = true;', session)
        # The store learns of it once the picture is whole, and gives way to whatever is asked for meanwhile (a camera's pull waited 1.7 s for it).
        self.assertLess(session.index('if (!parts) learnFrame();'), session.index('                        learnFrame();\n'))
        self.assertIn('scene.cpuScene.get(), 0, 0, rheaStops, parts);', session)
        render = source('xpu2/interactive/async_render.h')
        self.assertIn('state.budget = std::max(1.0, o.samplesMost - samplesBefore)', render)
        # Every pixel then comes to as many as it has in a frame begun anew: judged tile by tile, some had four times those beside them, and were seen as squares.
        self.assertIn('state.goesOn = !o.withThoseBefore', render)
        self.assertIn('if (goesOn && o.withThoseBefore) state.fillUp();', render)

    def test_a_drag_that_stops_the_first_picture(self):
        """What the next picture is made of is what was seen, not the film, which is black where no sample has come yet."""
        session = source('xpu2/interactive/xpu2_session.cc')
        self.assertIn('if ((passMode || inPasses) && cut) rheaView.keepLast(*scene.plan);', session)
        published = session.index('if (cut && inPasses && twoPicture.rgba.size() == pixels * 4) rheaView.published(std::move(twoPicture), two.complete(fadeNow()));')
        self.assertLess(published, session.index('if ((passMode || inPasses) && cut)'))
        complete = member(source('rhea/rhea_realtime.h'), '    double completeWarp(')
        self.assertIn('} else if (a < 0.5 && objectDrawn && stride && warped.depth[i] > 0) {', complete)
        # Moved before the store knows anything: the environment as the direction it was seen in, and no edge left black.
        moved = member(source('rhea/rhea_realtime.h'), '    bool warpInto(')
        self.assertIn('last.view.pointAt(x + 0.5, y + 0.5, sky ? far : double(d), p)', moved)
        self.assertIn('if (gaps) async::Renderer::fillGaps(warped.color, covered, w, h);', moved)

    def test_rheas_first_picture_stands_till_xpu2_has_a_whole_one(self):
        session = source('xpu2/interactive/xpu2_session.cc')
        self.assertIn('rheaView.drawnPicture(size_t(width) * height, blendFrom)', session)
        first = session[session.index('first.preview = [&reached, &heldPicture, &hideBelow, &blendUntil, &blendFrom, wholeFrom, shown]'):]
        self.assertLess(first.index('if (fraction < wholeFrom) return;'), first.index('shown(rgb, w, h, fraction);'))

    def test_a_tile_begun_anew_is_as_before_a_first_sample(self):
        lane = member(source('xpu2/interactive/async_gpu.h'), '    bool filmGoesOn(')
        for part in ('scene_.heat || cryptoEvents_ || deep_', 'empty(scene_.sums, 8, 0), empty(scene_.odd, 8, 0), empty(scene_.counts, 1, 0);',
                     'empty(scene_.aovs, aovChannels_, 0), empty(scene_.aovClosest, 2 * size_t(aovClosestChannels_), ~0u);', 'aov::FilterMin', 'aov::FilterMax', 'filmOf_ = plan_;'):
            self.assertIn(part, lane)
        films = member(source('xpu2/interactive/async_gpu.h'), '    void makeFilms(')
        self.assertIn('filmOf_.reset();', films)
        film = member(source('xpu2/interactive/async_cpu.h'), '    bool goesOnAs(')
        for part in ('sums_[pixel * 4 + c] = odd_[pixel * 4 + c] = 0.0;', 'counts_[pixel] = 0;', 'initAovPixel('):
            self.assertIn(part, film)


if __name__ == '__main__':
    unittest.main()

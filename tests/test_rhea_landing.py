# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Rhea's light taken from the graphics card while it is still at work (rhea/DESIGN.md 69): the details of a drag's step laid into the picture as
their answers come, not after the last of them. The waiting and fetching of many threads at once (xpu2/interactive/landing.h) is tried here with a card
made up: slow, stopping halfway, or failing at any call."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
CHECK = r'''
#include <cstdio>
#include <memory>
#include <random>
#include <stdexcept>
#include "landing.h"

// A card: a thread of its own makes the answers and counts them; what is sent for is there after a few looks.
struct Card {
    std::vector<int> made, host;
    std::unique_ptr<std::atomic<unsigned>[]> counts;
    std::vector<unsigned> hostCounts;
    std::atomic<bool> done{false};
    std::atomic<int> inside{0}, crowded{0};
    int under = 0, looks = 0, calls = 0, failAt = -1;  // under way: 1 the counts, 2 answers
    size_t first = 0, end = 0;
    std::atomic<size_t> fetched{0}, early{0};
    std::mt19937 dice{7};

    explicit Card(size_t blocks) : counts(new std::atomic<unsigned>[blocks]), hostCounts(blocks) {
        for (size_t k = 0; k < blocks; ++k) counts[k] = 0;
    }
    struct Alone {
        Card& c;
        explicit Alone(Card& card) : c(card) {
            if (c.inside.fetch_add(1)) c.crowded = 1;
            if (c.failAt >= 0 && c.calls++ >= c.failAt) {
                c.inside.fetch_sub(1);
                throw std::runtime_error("the card failed");
            }
        }
        ~Alone() { c.inside.fetch_sub(1); }
    };
    bool came() {
        const Alone alone(*this);
        if (looks-- > 0) return false;
        if (under == 1) for (size_t k = 0; k < hostCounts.size(); ++k) hostCounts[k] = counts[k].load(std::memory_order_acquire);
        else {
            // (Asked before it is told: the maker, waiting for that, may be done with all the rest by the next line.)
            if (!done) early += end - first;
            std::copy(made.begin() + first, made.begin() + end, host.begin() + first), fetched += end - first;
        }
        return true;
    }
    void send(int what) { under = what, looks = int(dice() % 4); }
    void sendCounts() { const Alone alone(*this); send(1); }
    const unsigned* counted() { return hostCounts.data(); }
    void answers(size_t from, size_t to) { const Alone alone(*this); first = from, end = to, send(2); }
    bool over() { const Alone alone(*this); return done; }
};
struct Asked {  // (as Landing asks for it)
    Card& c;
    bool came() { return c.came(); }
    void counts() { c.sendCounts(); }
    const unsigned* counted() { return c.counted(); }
    void answers(size_t from, size_t to) { c.answers(from, to); }
    bool over() { return c.over(); }
};

// One launch: count answers, short of which are never made (threads the card gave up); twelve threads take them, a part after another.
void launch(Card& card, std::vector<unsigned>& were, size_t count, int number, size_t missing, int failAt, const char* name) {
    constexpr unsigned Shift = 6;
    const auto value = [&](size_t k) { return int(k * 3 + size_t(number) * 100003); };
    card.made.assign(count, -1), card.host.assign(count, -1), card.done = false, card.failAt = failAt, card.calls = 0, card.fetched = card.early = 0;
    std::thread maker([&] {
        std::mt19937 dice{unsigned(number)};
        // (After a failure it is slow to begin, as on a busy machine: what is counted then is the last launch's.)
        if (number >= 20) std::this_thread::sleep_for(std::chrono::milliseconds(3));
        for (size_t k = 0; k < count - missing; ++k) {
            // (Halfway it goes on once some have been taken: they are to come while it is at work.)
            for (int turns = 0; k == count / 2 && count > 4000 && failAt < 0 && !card.fetched && turns < 20000; ++turns) std::this_thread::sleep_for(std::chrono::microseconds(500));
            card.made[k] = value(k);
            card.counts[k >> Shift].fetch_add(1, std::memory_order_release);
            if (dice() % 97 == 0) std::this_thread::sleep_for(std::chrono::microseconds(50));
        }
        card.done = true;
    });
    Asked asked{card};
    xpu2::interactive::async::Landing<Asked> landing(asked, count, Shift, were);
    std::atomic<size_t> next{0}, right{0}, wrong{0}, left{0};
    constexpr size_t Some = 25;
    std::vector<std::thread> takers;
    for (int t = 0; t < 12; ++t)
        takers.emplace_back([&] {
            for (size_t part; (part = next++) < (count + Some - 1) / Some;) {
                const size_t upTo = std::min(count, (part + 1) * Some);
                if (landing.wait(upTo) < upTo) { left += upTo - part * Some; continue; }
                for (size_t k = part * Some; k < upTo; ++k) (card.host[k] == value(k) ? right : wrong)++;
            }
        });
    for (auto& t : takers) t.join();
    std::string why = "no";
    try { landing.finish(); } catch (const std::exception& e) { why = e.what(); }
    maker.join();
    std::printf("%s: %zu right, %zu not made, %zu given up, failed: %s, %s, %s\n", name, right.load(), wrong.load(), left.load(), why.c_str(),
                card.crowded ? "TWO AT ONCE" : "one at a time", failAt >= 0 || card.fetched.load() == count ? "each fetched once" : "FETCHED ANOTHER NUMBER");
    if (failAt < 0 && count > 4000) std::printf("  %s\n", card.early ? "some of them before the card was done" : "NONE OF THEM BEFORE THE CARD WAS DONE");
}
int main() {
    Card card(200);
    std::vector<unsigned> were(200, 0u);
    launch(card, were, 10000, 1, 0, -1, "all");
    launch(card, were, 5000, 2, 0, -1, "fewer, the counts going on");
    launch(card, were, 12800, 3, 0, -1, "whole blocks");
    launch(card, were, 1, 4, 0, -1, "one");
    launch(card, were, 9999, 5, 40, -1, "a thread given up");
    launch(card, were, 10000, 6, 0, -1, "after it");
    size_t kept = 0;
    for (int at : {0, 1, 2, 3, 4, 5, 6, 8}) {
        std::printf("at call %d ", at);
        launch(card, were, 6000, 7 + int(kept++), 0, at, "a failure");
        // (The counts begin anew, as async_gpu.h has them do. Gone on from, a maker slow to begin had all of the last launch's taken for its own.)
        std::printf("%s", were.empty() ? "" : "THE COUNTS GO ON ");
        were.assign(200, 0u);
        for (size_t k = 0; k < 200; ++k) card.counts[k] = 0;
        std::printf("and then ");
        launch(card, were, 6000, 20 + int(kept), 0, -1, "all again");
    }
}
'''


def source(path):
    return (ROOT / path).read_text(encoding='utf-8')


class Fetched(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt' and COMPILER.is_file(), 'needs the compiler in toolchain/')
    def test_every_answer_is_there_when_it_is_said_to_be(self):
        with tempfile.TemporaryDirectory() as folder:
            made, program = Path(folder) / 'check.cc', Path(folder) / 'check.exe'
            made.write_text(CHECK, encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
            built = subprocess.run([str(COMPILER), '-std=c++20', '-O2', '-Wall', '-Wextra', '-Werror', '-I', str(ROOT / 'xpu2/interactive'), str(made), '-o', str(program)],
                                   capture_output=True, text=True, env=env)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = subprocess.run([str(program)], capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr[-1000:])
        said = ran.stdout.splitlines()
        fine = 'given up, failed: no, one at a time, each fetched once'
        early = '  some of them before the card was done'
        self.assertEqual(said[:11], ['all: 10000 right, 0 not made, 0 ' + fine, early,
                                     'fewer, the counts going on: 5000 right, 0 not made, 0 ' + fine, early,
                                     'whole blocks: 12800 right, 0 not made, 0 ' + fine, early,
                                     'one: 1 right, 0 not made, 0 ' + fine,
                                     # What was never made is there as it was, and nobody waits for it for ever.
                                     'a thread given up: 9959 right, 40 not made, 0 ' + fine, early,
                                     'after it: 10000 right, 0 not made, 0 ' + fine, early])
        for line in said[11:]:
            if line.startswith('at call'):
                self.assertRegex(line, r'a failure: \d+ right, 0 not made, \d+ given up, failed: the card failed, one at a time')
                right, left = int(line.split('failure: ')[1].split(' ')[0]), int(line.split('not made, ')[1].split(' ')[0])
                self.assertEqual(right + left, 6000, line)
            elif line.startswith('and then'):
                self.assertEqual(line, 'and then all again: 6000 right, 0 not made, 0 ' + fine)
        self.assertEqual(sum(line.startswith('and then') for line in said), 8)


class Taken(unittest.TestCase):
    """The step itself: what the card and the processor do beside one another."""

    def test_the_card_gives_them_in_the_order_they_are_done(self):
        card = source('xpu2/interactive/async_rhea.cu')
        say = card[card.index('const auto say'):card.index('// A ray a pass')]
        # Each with the point it is of beside it, and counted once both are written.
        places = [say.index(one) for one in ('atomicAdd(L.said, 1u)', 'L.out[to] = o;', 'L.which[to] = k;', '__threadfence();', 'atomicAdd(L.blocks + (to >> L.blockShift), 1u);')]
        self.assertEqual(places, sorted(places))
        self.assertEqual(card.count('say(at, p.o);'), 2)  # a point's light, and a place no ray leaves from

    def test_no_copy_waits_behind_the_launch(self):
        """Windows' driver has one queue for copies: one that waits there for the launch holds up every other."""
        lane = source('xpu2/interactive/async_gpu.h')
        launch = lane[lane.index('const void* rheaLaunch('):lane.index('bool rheaMaterials(')]
        self.assertIn('if (landing) over();\n        else {\n            if (!place) copyOut(r.litHost, r.lit, litBytes);\n            counted();\n        }', launch)
        waits = launch[launch.index('if (landing) {\n            // The answers given'):]
        self.assertLess(waits.index('answers.finish();'), waits.index('counted();'))
        # The counts go on from launch to launch: set to nought in the launch's stream, they would have to be waited for there.
        self.assertIn('r.blocksWere.assign(', launch)
        self.assertNotIn('cuStreamWaitEvent_p(r.landing', lane)

    def test_a_pixel_is_painted_as_soon_as_its_colour_stands(self):
        warp, session = source('rhea/object_warp.h'), source('xpu2/interactive/xpu2_session.cc')
        self.assertEqual(warp.count('if (paint) paint('), 4)  # the smooth cells, the sky's, the details, and an outline once it is smoothed
        cover = warp[warp.index('void coverEdges('):]
        self.assertLess(cover.index('own[ch] = coverColour_['), cover.index('if (paint) paint(own'))
        # Those of a picture smoothed whole afterwards are not taken for painted.
        self.assertIn('painted = paint && (op.edgeRays > 0 || !op.antialias);', warp)
        self.assertIn('colours && rheaView.objectWarp.painted ? rheaPainted.data() : nullptr', session)

    def test_what_a_stopped_picture_saw_is_learned_when_the_hand_rests(self):
        """The second drag of a view still being refined had 0.6 s between its first picture and the next one."""
        session = source('xpu2/interactive/xpu2_session.cc')
        point = session[session.index('const bool rheaHeldStep = '):]
        self.assertIn('if (rheaHarvestPlan && !(rheaHeldStep && rheaHarvestLater && !rheaHarvestBurst)) {', point)
        # What a drag's own burst saw is of what the drag has just come to see: at the next step, all of it.
        self.assertIn('const auto left = [&] { return !rheaHarvestBurst && rheaStops && rheaStops(); };', session)
        self.assertEqual(session.count('rheaHarvestBurst = true;'), 1)
        held = session[session.index("a drag's step: %.1f ms after its picture"):]
        self.assertIn('if ((rheaHarvestPlan || rheaOld.plan) && since > rheaHarvestRest) {', held[:held.index('goto frameEnd;')])
        # Nothing begins the card's film anew under it.
        begins = session.index('async::RenderResult x = renderer->render(o);')
        self.assertIn('rheaHarvestPlan.reset();', session[begins - 900:begins])
        learns = session[session.index('auto rheaLearnDrag = [&]() {'):]
        self.assertLess(learns.index('rheaHarvestPlan.reset();'), learns.index('x = r->render(o);'))
        taken = session[session.index('auto rheaTakeFilm = [&]() -> Film {'):session.index('auto rheaLearnOld')]
        self.assertGreaterEqual(taken.count('left()'), 3)

    def test_at_the_release_it_is_learned_beside_the_refining(self):
        """Learned from first, 1.8 million pixels held XPU2's pictures back by 0.7 s."""
        session = source('xpu2/interactive/xpu2_session.cc')
        frames = session[session.index('std::future<void> older;'):]
        # On threads of its own, begun with the frame and waited for as it ends or is stopped; the frame's own samples come after.
        older = frames[frames.index('older = std::async('):]
        self.assertLess(older.index('const rhea::BesideWork own;'), older.index('std::lock_guard<std::mutex> lock(storeLock);'))
        self.assertLess(older.index('rheaLearnOld()'), older.index('renderer->render(o)'))
        self.assertLess(older.index('renderer->render(o)'), older.index('if (older.valid()) older.wait();'))
        self.assertIn('fadeNow() - learnedAt < 0.5 || olderAtWork()) return;', frames)
        self.assertIn('(backgroundWork ? 1u : 0u) | (besideWork ? 2u : 0u)', source('rhea/virtual_surface.h'))
        # Another frame's learning keeps its place: the samples counted, their mean light, and what each pixel shows.
        self.assertIn('const auto trade = [&] { learned.swap(had.samples), lightHad.swap(had.light), lightMatter.swap(matter); };', source('rhea/rhea_realtime.h'))

    def test_a_film_of_another_scene_teaches_nothing(self):
        session = source('xpu2/interactive/xpu2_session.cc')
        # Two scenes may have the same outputs: files named anew are taken for the same where the camera alone has moved.
        self.assertIn('return hp->aovs == scene.plan->aovs || (scene.cameraFrom && hp->aovs && scene.plan->aovs && Scene::sameButFiles(*hp->aovs, *scene.plan->aovs, true));', session)
        point = session[:session.index('const bool rheaHeldStep = ') + 400]
        self.assertIn('if (!scene.cameraFrom) rheaOld.done();', session[session.index('const bool rheaHeldStep = '):][:500])
        self.assertIn('scene.objectEdit || scene.lampsEdit) && !envOn("XPU2_SESSION_RHEA_HARVEST_MOVED", false)) rheaHarvestPlan.reset();', point)


if __name__ == '__main__':
    unittest.main()

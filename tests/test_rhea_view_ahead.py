# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The view that a pull's pictures are held against, drawn as the mouse goes down (xpu2/interactive/xpu2_session.cc stillAhead; rhea/DESIGN.md 75): at rest, and in
the middle of a frame, which stops for it and goes on from the samples it has where nothing is pulled. What the pictures are is tried with the renderer itself;
here is the order that they hang on."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SESSION = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')


def between(begin, end):
    at = SESSION.index(begin)
    return SESSION[at:SESSION.index(end, at)]


class ViewAhead(unittest.TestCase):
    def ordered(self, text, *lines):
        at = -1
        for line in lines:
            self.assertEqual(text.count(line), 1, line)
            self.assertGreater(text.index(line), at, line)
            at = text.index(line)

    def test_the_kit_says_where_something_may_be_pulled(self):
        self.assertIn('pullEvent = toldBy("_pull"), cutEvent = toldBy("_cut");', SESSION)
        channel = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/session_channel.py').read_text(encoding='utf-8')
        self.assertIn("for of in ('_pull','_cut')", channel)
        # Told before the press itself, which the session wakes by.
        press = channel[channel.index(' def press(self,pull=None):'):channel.index(' def close(self):')]
        self.ordered(press, '(self.api.SetEvent if on else self.api.ResetEvent)(event)', 'if self.pressed:self.api.SetEvent(self.pressed)')

    def test_drawn_ahead_nothing_is_on_yet(self):
        begins = between('const auto stillBegins = [&](bool lamps, bool ahead = false) -> bool {', '    const auto stillAhead = [&] {')
        self.ordered(begins, 'if (!screen || !stillMay()) return false;', 'drainGpu();', 'drawnUnseen(p)', 'if (ahead) still.ahead = scene.plan;', 'else stillIs(lamps);')
        self.assertNotIn('still.on = true', begins)
        # Once for a scene and a picture, and never in the middle of a pull.
        ahead = between('    const auto stillAhead = [&] {', '    const auto cutsAhead = [&] {')
        for line in ('still.on', 'part.on', 'scene.changed', 'still.ahead == scene.plan'):
            self.assertIn(line, ahead)

    def test_the_first_step_takes_it_and_anything_else_lets_it_go(self):
        frame = between('                if (!rheaDragStep) still.refused = false;', '                scene.prepare();')
        self.ordered(frame, 'if (still.ahead == scene.plan) {', 'stillIs(scene.toldLights);', '} else still.refused = !stillBegins(scene.toldLights);', 'stillAheadGone();')
        gone = between('    const auto stillAheadGone = [&] {', '    const auto pullHeard = [&]() -> bool {')
        self.ordered(gone, 'if (!std::exchange(still.ahead, nullptr)) return;', 'stillLets();', 'rheaView.dropWarp(), rheaUnfinished = false;')

    def test_a_frame_stops_for_it_and_goes_on_from_what_it_has(self):
        self.assertIn('watch.stop = [&] { return pullHeard() || waiting(); };', SESSION)
        heard = between('    const auto pullHeard = [&]() -> bool {', '    pullStopsIt =')
        # (Asked from other threads as well: what reads the session's own state is for its own thread.)
        self.assertIn('if (std::this_thread::get_id() != sessionThread || (!still.on && stillMay())) pullAsked = comes;', heard)
        awaited = between('    const auto pullAwaited = [&]() -> bool {', '    // It goes on: what is pulled is where it is now')
        self.ordered(awaited, 'cutsAhead();', 'else stillAhead();', 'command.held()', 'if (waiting()) return true;', 'stillAheadGone();', 'letGoAnswers();', 'pullAsked = NothingPulled;', 'return false;')
        frames = between('                    const auto framesOf = [&] {', '                    result = framesOf();')
        self.ordered(frames, 'pullStops = pullMayStop();', 'while (pullAsked && r.cancelled && !r.failed && !waiting()) {', 'renderer->leaves()', 'drainGpu();', 'if (pullAwaited()) break;',
                     'rheaUnfinished = false;', 'std::exchange(restAlone, true)', 'restAlone = second;', 'pullStops = false;')
        # Every frame of Rhea's goes by it: no other may be stopped so, which would not go on.
        self.assertEqual(SESSION.count('rheaFrames(options)'), 2)
        self.assertEqual(frames.count('rheaFrames(options)'), 2)
        # Of the samples it has, none is given up.
        again = between('                    } else if (restAlone && filmLeft.left.film) {', '                    // The pictures of XPU2\'s frame: the warp folded in')
        self.assertIn('std::vector<std::uint64_t>(unfinished.tiles.size(), 0)', again)
        self.assertIn('if (!filmGoesOn) unfinished.known = unfinished.rest = false;', again)

    def test_at_rest_once_the_mouse_is_told_of(self):
        rest = between('    nextCommand:', '        cpu::atRest(false);')
        self.assertLess(rest.index('command.waitOrPress(20) == 2'), rest.index('                readyFor();\n                while (!waiting()'))
        # Asked at each round of keeping the card awake too: that may be for the press before (2027-01-01: one in four first steps had nothing ready).
        self.assertIn('if (command.waitOrPress(1) == 2) told = Clock::now();\n                    readyFor();', rest)

    def test_the_files_of_a_picture_do_not_keep_a_pull_waiting(self):
        """0.6 s at 1280 x 720 and 1.2 at 1920 x 1080: a step that came while they were written waited for them."""
        files = between('                            std::atomic<bool> givenUp{false};', '                            for (const auto& w : warnings)')
        self.ordered(files, 'if (!standalone().on && scene.plan->realtime)', 'pullStops = !result.drained && pullMayStop()', '(pullHeard() || waiting()) && (givenUp = true)', 'givenUp = false;', 'aov::writeOutputs(',
                     'if (!givenUp || waiting() || pullAwaited()) break;', 'pullStops = false, filesLeft = givenUp;')
        # The kit is not told that the picture is done: it reads them then. But of the picture nothing is left to be done.
        self.assertIn('&& waiting()) && !filesLeft;', SESSION)
        self.assertIn('if ((complete || filesLeft) && scene.plan->realtime && !part.on) unfinished.known = true', SESSION)

    def test_a_cutters_first_step_finds_the_light_of_the_view(self):
        ahead = between('    const auto cutsAhead = [&] {', '    const auto stillAheadGone = [&] {')
        self.ordered(ahead, 'ow.answersKept()', 'drainGpu();', 'ow.keepsAnswers = 1;', 'drawnUnseen(*scene.plan)', 'if (!drawn) ow.letGoAnswers();')
        # Its step takes what the last picture kept, where the view has not moved.
        realtime = (ROOT / 'rhea/rhea_realtime.h').read_text(encoding='utf-8')
        self.assertIn('objectWarp.keepsAnswers = !op.light ? 0 : objectWarp.answersKept() && !movedSince(b) ? 2 : step ? 1 : 0;', realtime)


if __name__ == '__main__':
    unittest.main()

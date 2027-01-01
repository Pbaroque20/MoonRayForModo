# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The view that a pull's pictures are held against, drawn as the mouse goes down (xpu2/interactive/xpu2_session.cc stillAhead; rhea/DESIGN.md 75): at rest, and in
the middle of a frame, which stops for it and goes on from the samples it has where nothing is pulled. What the pictures are is tried with the renderer itself;
here is the order that they hang on."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SESSION = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
REALTIME = (ROOT / 'rhea/rhea_realtime.h').read_text(encoding='utf-8')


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
        begins = between('const auto stillBegins = [&](bool lamps, bool ahead = false, bool gives = false) -> bool {', '    const auto stillThere = [&] {')
        self.ordered(begins, 'if ((!ahead && !rheaView.onScreen(p)) || !stillMay()) return false;', 'drainGpu();', 'drawnUnseen(p, gives)', 'still.standing = ow.standing, still.under = ow.under,',
                     'ow.standing = {}, ow.under = {};', 'if (ahead) still.ahead = scene.plan;', 'else if (!stillUnder()) return stillLets(), false;', 'else stillIs(lamps);')
        self.assertNotIn('still.on = true', begins)
        # Once for a scene, and never in the middle of a pull.
        ahead = between('    const auto stillAhead = [&](bool quiet = false) {', '    const auto cutsAhead = [&](bool quiet = false) {')
        for line in ('still.on', 'part.on', 'scene.changed', 'if (!stillThere()) stillBegins(false, true, quiet);'):
            self.assertIn(line, ahead)
        self.assertIn('const auto stillThere = [&] { return still.ahead && still.ahead == scene.plan && still.light == rheaCardLight; };', SESSION)

    def test_it_holds_for_the_light_that_it_was_drawn_with(self):
        """A step drawn with another differs from it in the light too, and that was laid on the picture with what had moved: a third more of it to refine."""
        sends = between('    auto rheaSendStore = [&]', '    // Whether the card has half of what the store has learned')
        self.assertIn('if (sent) ++rheaCardLight;', sends)
        self.assertEqual(SESSION.count('gpu->rheaStoreSync('), 1)       # (nobody else sends any of it)
        self.assertIn('still.screen = 0, still.light = rheaCardLight;', between('const auto stillBegins = [&]', '    const auto stillThere = [&]'))
        # In the steps themselves nothing of it is sent.
        self.assertIn('rheaCardSent = still.on ||', SESSION)

    def test_drawn_for_the_card_alone_it_leaves_the_picture_there_is(self):
        """A frame may be going on from it, and its fades begin at what is on the screen."""
        view = REALTIME[REALTIME.index('    bool viewForCard(const cpu::Plan& b) {'):]
        view = view[:view.index('\n    }\n')]
        for own in ('warpPicture', 'warped.', 'keptScreen', 'lastKind', 'objectDrawn', 'see(b)', 'dropWarp'):
            self.assertNotIn(own, view)
        self.ordered(view, 'home();', 'ow.cardAlone = true;', 'ow.draw(nv,', 'ow.cardAlone = false;', 'told() = was;')
        warp = (ROOT / 'rhea/object_warp.h').read_text(encoding='utf-8')
        # By the card or not at all, before any of the picture's own memory is laid out for it.
        at = warp.index('cardStep(nv, scene, store, w, h, threads, angle, lookForLamps)) {')
        self.assertLess(at, warp.index('if (cardAlone) return false;', at))
        self.assertLess(warp.index('if (cardAlone) return false;', at), warp.index('color.resize(n * 3), outW.resize(n)', at))
        self.assertIn('const bool drawn = rheaView.viewForCard(p);', between('    const auto drawnUnseen = ', '    // Whether the picture may stand through'))

    def test_before_anyone_presses_anything(self):
        """Once what was pulled is let go, and once all is done: a hand that moves at once finds it too, and one of a scene whose view takes half a second (a
        Lamborghini at 3840 x 2160, 2027-01-01: 1.1 to 1.3 s to a pull's first picture)."""
        rest = between('                        stillOver();\n                        if (!waiting()) stillAhead(true);', '                    // The pictures of XPU2\'s frame: the warp folded in')
        self.assertIn('} else if (restAlone && filmLeft.left.film) {', rest)
        self.ordered(between('        event(complete ? "DONE" : "CANCELED", id);', '        for (int tick = 0; !waiting(); ++tick) {'), 'rheaCache.saveLive(', 'if (complete && !waiting()) readyAtRest();', '    nextCommand:')
        # While the card is still awake: before the picture's files are written.
        last = SESSION[SESSION.index('if (!standalone().on && scene.plan->realtime && !result.drained && !waiting()) readyAtRest();'):]
        self.assertLess(last.index('readyAtRest();'), last.index('aov::writeOutputs('))
        self.assertIn('const auto readyAtRest = [&] { still.cuts ? cutsAhead(true) : stillAhead(true); };', SESSION)
        # Nobody waits for it: it gives way to whatever is asked for, between two launches that are short.
        unseen = between('    const auto drawnUnseen = ', '    // Whether the picture may stand through')
        self.assertIn('ow.inPieces = ViewPiece, ow.leavesOff = gives ? std::function<bool()>(waiting) : std::function<bool()>();', unseen)
        card = (ROOT / 'xpu2/interactive/step_card.h').read_text(encoding='utf-8')
        pieces = card[card.index('            for (size_t at = 0, piece = g.piece ? g.piece : fresh; at < fresh; at += piece) {'):card.index('        made.details = count')]
        self.ordered(pieces, 'if (at && g.leaves && g.leaves()) {', 'made.left = true, trailsIs = 0;', 'std::min(piece, fresh - at)')

    def test_the_picture_on_the_screen_goes_under_it_when_it_is_wanted(self):
        """XPU2 refines that one meanwhile."""
        under = between('    const auto stillUnder = [&]() -> bool {', '    // It begins: the scene is still as it was')
        self.ordered(under, 'rheaView.onScreen(p);', 'if (still.screen == rheaView.screens) return true;', 'putUnder(screen->rgba.data(), still.under.number, p.width, p.height)', 'still.screen = rheaView.screens;')
        for keeps in ('    void keepScreen(const cpu::Plan& b, const async::RenderResult& r) {', '    bool laidOnScreen(const cpu::Plan& b, const std::vector<std::uint8_t>& others) {', '    void dropScreen() {'):
            body = REALTIME[REALTIME.index(keeps):]
            self.assertIn('++screens', body[:body.index('    }\n    //')] if '{ keptScreen.valid' not in body[:80] else body[:120])
        card = (ROOT / 'xpu2/interactive/step_card.h').read_text(encoding='utf-8')
        # A step is laid on nothing but the picture that belongs to its view.
        self.assertIn('if (wasIs != g.under.number || underIs != wasIs ||', card)
        # Other pictures drawn meanwhile leave the ways that its light came along.
        ways = card[card.index('    int trailsFor('):]
        self.assertLess(ways.index('if (!g.under.number && !g.keeps) return 0;'), ways.index('return trailsIs = 0;'))

    def test_the_first_step_takes_it_and_anything_else_lets_it_go(self):
        frame = between('                if (!rheaDragStep) still.refused = false;', '                scene.prepare();')
        self.ordered(frame, 'if (stillThere() && stillMay() && stillUnder()) {', 'stillIs(scene.toldLights);', '} else still.refused = !stillBegins(scene.toldLights) && rheaDragStep;', 'stillAheadGone();')
        gone = between('    const auto stillAheadGone = [&] {', '    const auto pullHeard = [&]() -> bool {')
        self.assertIn('if (std::exchange(still.ahead, nullptr)) stillLets();', gone)
        self.assertNotIn('dropWarp', gone)      # (the next frame may go on from what there is)

    def test_what_one_command_moves_is_a_pull_of_one_step(self):
        """Undo, or a value typed in: every light the store had learned was let go of for it, 51 s of Sponza's (2027-01-01)."""
        frame = between('                if (!rheaDragStep) still.refused = false;', '                scene.prepare();')
        self.assertIn('const bool movedAtOnce = !rheaDragStep && rheaStaysAtOnce && scene.toldThings && !scene.toldLights;', frame)
        self.assertIn('fresh && (rheaDragStep || movedAtOnce) && !still.on && !still.refused && scene.plan && scene.plan->realtime && scene.placementOnly &&', frame)
        # Where it cannot be, a drag is drawn whole to its end; the next command is asked again.
        self.assertEqual(SESSION.count('still.refused = rheaDragStep,'), 1)
        self.assertNotIn('still.refused = true', SESSION)

    def test_a_frame_stops_for_it_and_goes_on_from_what_it_has(self):
        self.assertIn('watch.stop = [&] { return pullHeard() || waiting(); };', SESSION)
        heard = between('    const auto pullHeard = [&]() -> bool {', '    pullStopsIt =')
        # (Asked from other threads as well: what reads the session's own state is for its own thread.)
        self.assertIn('if (std::this_thread::get_id() != sessionThread || (!still.on && stillMay())) pullAsked = comes;', heard)
        awaited = between('    const auto pullAwaited = [&]() -> bool {', '    // It goes on: what is pulled is where it is now')
        self.ordered(awaited, 'cutsAhead();', 'else stillAhead();', 'command.held()', 'if (waiting()) return true;', 'letGoAnswers();', 'pullAsked = NothingPulled;', 'return false;')
        self.assertNotIn('stillAheadGone', awaited)     # (the next press finds it)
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

    def test_before_a_frame_whose_light_is_known(self):
        """Most pulls come in a frame that has not ended: a Lamborghini's at 3840 x 2160 goes on for 30 s, and the first picture of a pull in it came after 1.1 s."""
        begins = between('                    } else if (restAlone && filmLeft.left.film) {', "                    // The pictures of XPU2's frame: the warp folded in")
        self.assertIn('} else if (!restAlone && viewKnown() && !waiting()) stillAhead(true);', begins)
        # It has to be good to the frame's end: the light is not taught twice as much by then.
        self.assertIn('const auto viewKnown = [&] { return frameTeaches > 0 && rheaCardTaught >= frameTeaches; };', SESSION)
        frames = between('                    const auto framesOf = [&] {', '                    result = framesOf();')
        self.ordered(frames, 'const double taughtBefore = rheaView.taught;', 'const bool wholeView = !unfinished.known && !part.on;', 'frameTeaches = rheaView.taught - taughtBefore;')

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
        ahead = between('    const auto cutsAhead = [&](bool quiet = false) {', '    const auto stillAheadGone = [&] {')
        self.ordered(ahead, 'ow.answersKept()', 'drainGpu();', 'ow.keepsAnswers = 1;', 'drawnUnseen(*scene.plan, quiet)', 'if (!drawn) ow.letGoAnswers();')
        # Its step takes what the last picture kept, where the view has not moved.
        self.assertIn('objectWarp.keepsAnswers = !op.light ? 0 : objectWarp.answersKept() && !movedSince(b) ? 2 : step ? 1 : 0;', REALTIME)


if __name__ == '__main__':
    unittest.main()

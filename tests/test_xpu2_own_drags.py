# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The drags XPU2 draws itself, not Rhea: what their pictures show (xpu2_session.cc, async_render.h), and how the check that
replays one judges a picture (tools/check_drag_pictures.py)."""
import array
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import check_drag_pictures as check  # noqa: E402

XPU2 = ROOT / 'xpu2/interactive'
WIDE, HIGH = 96, 64


def flat(path):
    return re.sub(r'\s+', ' ', path.read_text(encoding='utf-8'))


def view(x, y):
    """A made picture with something to tell its parts apart by, a bright block on a ground that grows darker upwards, and grain
    throughout: tiles all of one value are taken for filled in."""
    return (0.9 if 40 <= x < 72 and 16 <= y < 40 else 0.5 * (1 - y / HIGH)) + 0.01 * ((x * 7 + y * 13) % 5)


class Judged(unittest.TestCase):
    """What the check makes of a picture."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def picture(self, value):
        path = self.folder / ('%d.pfm' % len(list(self.folder.iterdir())))
        values = array.array('f', (v for y in range(HIGH) for x in range(WIDE) for v in (value(x, y),) * 3))
        path.write_bytes(b'PF\n%d %d\n-1.0\n' % (WIDE, HIGH) + values.tobytes())
        return path

    def apart(self, value):
        return check.apart(check.blocks(self.picture(value), 12, 8), check.blocks(self.picture(view), 12, 8))

    def test_the_whole_view_is_told_from_a_few_tiles_stretched(self):
        self.assertEqual(check.sampled(self.picture(view)), 1.0)
        # One tile in sixteen, each stretched over 32 x 32 pixels, as a step's first picture was.
        self.assertLess(check.sampled(self.picture(lambda x, y: view(x // 32 * 32, y // 32 * 32))), 0.1)
        self.assertEqual(check.sampled(self.picture(lambda x, y: 0.0)), 0.0)

    def test_a_coarse_picture_is_like_the_last_one(self):
        self.assertLess(self.apart(lambda x, y: view(x // 4 * 4, y // 4 * 4)), 0.1)
        self.assertLess(self.apart(view), 1e-6)

    def test_another_part_of_the_view_and_a_black_picture_are_not(self):
        # Enlarged once too often: the lower left quarter over the whole.
        self.assertGreater(self.apart(lambda x, y: view(x // 2, y // 2)), 0.2)
        # And as it came out: two halves of the picture row by row in turn.
        self.assertGreater(self.apart(lambda x, y: view(x // 2 + (WIDE // 2 if y % 2 else 0), y // 4)), 0.2)
        self.assertGreater(self.apart(lambda x, y: 0.0), 0.9)


class Session(unittest.TestCase):
    """xpu2_session.cc and async_render.h."""

    @classmethod
    def setUpClass(cls):
        cls.session, cls.render = flat(XPU2 / 'xpu2_session.cc'), flat(XPU2 / 'async_render.h')

    def test_every_realtime_frame_of_its_own_begins_coarse(self):
        """At rest and after an edit too, unless XPU2_SESSION_STEP_COARSE says otherwise (the user, 2026-12-27)."""
        self.assertIn('std::getenv("XPU2_SESSION_STEP_COARSE"); return v ? std::atoi(v) : 2; }();', self.session)

    def test_a_step_begins_coarse_and_so_does_its_release(self):
        self.assertIn('options.coarseFirst = coarseStart = own && (coarseSteps > 1 || (coarseSteps && (ownStep || stepOfOwn)));', self.session)
        self.assertLess(self.session.index('options.coarseFirst = coarseStart'), self.session.index('stepOfOwn = ownStep;'))
        self.assertIn('o.coarseFirst && !share && !chainFrame && !goesOn && o.regionalBatch.empty() ? 3 : 0', self.render)
        # Its first picture is the first pass, whole.
        self.assertIn('o.coarseFirst && state.levels > 1 && !state.retired && !checkpointDue && !draining && at() < (plan_->realtime ? 0.5 : 2.0)) return;', self.render)

    def test_a_picture_with_no_sample_is_not_shown(self):
        self.assertIn('const bool empty = !seen && !passPicture;', self.render)
        self.assertIn('if (shown && !seen && !passPicture) {', self.render)

    def test_a_denoised_picture_is_enlarged_once(self):
        # It hung on a message said once a session: every picture after the first was enlarged a second time, 2026-10-29 to 12-27.
        run = self.session[self.session.index('auto& engine = p.halfWidth ? quarter_'):self.session.index('static void enlarge(')]
        self.assertEqual(run.count('enlarge(out, p, twice);'), 1)
        said = run[run.index('!said_'):]
        self.assertNotIn('enlarge(', said)
        self.assertNotIn('upscale(', run)

    def test_a_step_with_a_denoised_picture_does_not_wait_for_an_idle_denoiser(self):
        self.assertIn('denoisedOut != before || denoiser->idle()', self.session)
        # Counted by the denoiser's thread: it has to outlive it.
        self.assertLess(self.session.index('std::atomic<unsigned> denoisedOut{0};'), self.session.index('std::unique_ptr<RealtimeDenoiser> denoiser;'))

    def test_the_view_s_name_is_the_picture_s_own_copy(self):
        # Asked for by the thread that feeds the card while a picture is made beside it.
        shown = self.session[self.session.index('watch.previewResult = [&](const async::RenderResult& sofar'):]
        shown = shown[:shown.index('watch.preview = [&]')]
        self.assertEqual(shown.count('currentView'), 1)
        self.assertIn('std::lock_guard<std::mutex> lock(viewMutex); view = currentView', shown)
        asked = self.session[self.session.index('watch.previewAov = [&] {'):self.session.index('watch.previewResult = [&](const async::RenderResult& sofar')]
        self.assertLess(asked.index('lock(viewMutex)'), asked.index('currentView = '))


if __name__ == '__main__':
    unittest.main()

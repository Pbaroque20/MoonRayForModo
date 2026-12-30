# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Rhea's hand-over to XPU2's frame (a tester's P-51 under Radiance projection, 2026-12-15: "Rhea seems to hang where the
radiance cache doesn't solve or switch to phase two", "the learning percentage accumulates but there's no visible
change"): the frame's end is XPU2's own picture whatever its fade came to, said in the Render Log when it had to be; and
the status counts what the store knows, not the first look (a cold start said "100% of the view known")."""
import re
import unittest
from pathlib import Path

SESSION = Path(__file__).resolve().parents[1] / 'xpu2/interactive/xpu2_session.cc'


class Handover(unittest.TestCase):
    def setUp(self):
        self.text = SESSION.read_text(encoding='utf-8')

    def test_known_is_the_stores_own(self):
        self.assertNotIn('rheaKnown = 1.0 - ow.unknown;', self.text)
        self.assertNotIn('rheaKnown = 1.0 - rheaView.objectWarp.unknown;', self.text)
        self.assertEqual(len(re.findall(r'rheaKnown = std::max\(0\.0, 1\.0 - (?:ow|rheaView\.objectWarp)\.unknown - (?:ow|rheaView\.objectWarp)\.firstLooks\)', self.text)), 2)

    def test_cold_until_a_whole_frame_has_taught_the_store(self):
        # "Warming light cache" (the user, 2026-12-25; native.RHEA_COLD) for as long as the session says so.
        self.assertIn('"@@MODO_XPU2 RHEA %d %d %d"', self.text)
        # (Not while the light learned before a lamp was changed still stands: phase one draws from that.)
        self.assertRegex(self.text, r'learning \? 1 : 0,\s+rheaCold && !rheaView\.stood \? 1 : 0\);')
        # Cold as it starts, as the store is put by (an edit, another look) and as the kit has it flushed.
        self.assertEqual(self.text.count('bool rheaCold = true;'), 1)
        put_by = self.text[self.text.index('auto rheaPutBy = [&](bool stands = false) {'):]
        self.assertIn('rheaCold = true;', put_by[:put_by.index('};')])
        self.assertEqual(self.text.count('rheaCache.park('), 1)  # there alone
        self.assertIn('rheaCold = true, rheaTaught.clear(), rheaView.standsNot();', self.text)
        # Warm once XPU2's frame at rest came to its own end, and as one is taken back that was taught whole.
        self.assertEqual(self.text.count('rheaCold = false;'), 1)
        self.assertIn('if (!x.cancelled && !x.failed) {', self.text[:self.text.index('rheaCold = false;')][-500:])
        self.assertIn('rheaCold = from != "disk" && !rheaTaught.count(key);', self.text)

    def test_the_frames_end_is_xpu2s_own(self):
        end = self.text.index('coverage = rheaView.completeWarp(x, fade.alpha, shown);\n                        // The frame\'s end is XPU2\'s own picture')
        block = self.text[end:end + 2200]
        self.assertIn('if (coverage < 0.5 && !(watch.stop && watch.stop())) {', block)
        self.assertIn("the frame's end shown as XPU2's own picture", block)
        self.assertIn('showEnd(own);', block)
        self.assertIn('shown = x, coverage = 1.0;', block)
        # Said with what was found: the pixels sampled, the counts, the passes retired.
        self.assertRegex(block, r'renderer->retiredPasses\(\),\s+fade\.regions\)')


if __name__ == '__main__':
    unittest.main()

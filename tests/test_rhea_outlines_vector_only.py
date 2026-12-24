# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Rhea's outlines come with the Vector gradient style alone: none on Radiance projection (the user, 2026-12-05:
"outlines were not supposed to be on radiance projection style, only on vector gradient"). The kit tells XPU2's
session "on vector" or "off vanilla" in draft.txt; "off" leaves Rhea Draft, which draws them, off."""
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))

from moonray_modo import native  # noqa: E402


class OutlinesVectorOnly(unittest.TestCase):
    def test_follow_the_style(self):
        with mock.patch.object(native, 'xpu2_rhea_style', return_value='vector'):
            self.assertTrue(native.xpu2_rhea_outlines())
        with mock.patch.object(native, 'xpu2_rhea_style', return_value='vanilla'):
            self.assertFalse(native.xpu2_rhea_outlines())
        # Hybrid is told "on" for Rhea Draft's lit fills; Rhea draws no lines in it (object_warp.h, Options::hybrid).
        # Live materials as well, the hybrid look in its place where the card cannot shade it.
        for style in ('hybrid', 'live'):
            with mock.patch.object(native, 'xpu2_rhea_style', return_value=style):
                self.assertTrue(native.xpu2_rhea_outlines())

    def test_the_session_reads_off_as_no_draft(self):
        session = ROOT / 'xpu2/interactive/xpu2_session.cc'
        if not session.is_file():
            self.skipTest('XPU2 sources not here')
        self.assertIn('rheaDraftOn = rheaDraftEnv || word == "on";', session.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()

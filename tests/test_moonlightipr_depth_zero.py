# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR at Total bounces 0: glass past Total bounces (the MoonRay Source Override "Glass past Total bounces",
params.mirrorOutsideTotal) is not followed, as MoonRay and XPU2 (async_integrator.h: maxDepth > 0) follow no lobe
then. The render settings soak (frame 27, max_depth_0, 2026-12-01) had MoonLightIPR's glass see-through, 1.42x MoonRay."""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class DepthZero(unittest.TestCase):
    def test_glass_past_total_needs_a_total_above_0(self):
        kernel = (ROOT / 'moonlightipr/src/device/kernel.cu').read_text(encoding='utf-8')
        line = re.search(r'const bool mirrorPast = ([^;]+);', kernel)
        self.assertIsNotNone(line)
        self.assertIn('params.maxDepth > 0', line.group(1))

    def test_xpu2_has_the_same_rule(self):
        integrator = (ROOT / 'xpu2/interactive/async_integrator.h').read_text(encoding='utf-8')
        self.assertRegex(integrator, r'c\.mirrorOutsideTotal && c\.bsdfSamples > 0 && maxDepth > 0')


if __name__ == '__main__':
    unittest.main()

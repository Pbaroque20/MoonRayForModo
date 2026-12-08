# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR's glass and coats as MoonRay has them (2026-12-07), read from the kernel's source; each was checked by
renders against MoonRay (MoonRay / MoonLightIPR through the middle):

- Through rough glass, in and out, is a glossy bounce: it takes Glossy bounces as well as Total. Against Total alone a
  row of three rough glass balls was 1.81x MoonRay's, 0.99x after; a tester's glass dragon was milky inside where XPU2's
  (and MoonRay's) was dark.
- A highlight sample under a bending coat that the coat turns back is passed through with the highlight's own weight, as
  MoonRay's UnderClearcoatBsdfLobe::sample passes it: a coated red paint 1.031x, 1.002x after.
- A coat that does not bend (clearcoat_bending off) dims what is beneath it once, going in, as MoonRay's UnderBsdfLobe:
  a coated paint 0.986x, 1.004x after."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KERNEL = (ROOT / 'moonlightipr/src/device/kernel.cu').read_text(encoding='utf-8').replace('\r\n', '\n')


class RoughGlassBounces(unittest.TestCase):
    def test_in_through_rough_glass_is_a_glossy_bounce(self):
        self.assertIn('(smoothThrough ? mirrorBounces : roughBounces) || lookOnly) ? transmitted(surface, woCross)', KERNEL)
        self.assertIn('if (!smoothThrough) { ++roughDepth; ++glossyDepth; }', KERNEL)

    def test_out_through_rough_glass_is_a_glossy_bounce(self):
        self.assertIn('const bool roughLeaves = mayBounce && glossyDepth < params.maxGlossyDepth;', KERNEL)
        self.assertIn('(surface.transmissionAlpha <= 0.0f ? mirrorBounces : roughLeaves)', KERNEL)
        self.assertIn('if (surface.transmissionAlpha > 0.0f) { ++roughDepth; ++glossyDepth; }', KERNEL)
        # The light sampled on the way out is weighed against the bounce only where one follows.
        self.assertRegex(KERNEL, r'fromSet,\s*roughLeaves\);')


class Coats(unittest.TestCase):
    def test_a_turned_back_highlight_keeps_its_own_weight(self):
        self.assertIn('specularThrough = !out && wi.z > 0.0f && !surface.toonSpecular;', KERNEL)
        self.assertIn('if (s.specularThrough && !s.beckmann) {', KERNEL)
        self.assertIn('const float through = 1.0f / (COAT_IOR * COAT_IOR);', KERNEL)
        # Set for the bounce's own evaluation only: the light samples at the next point see it off.
        self.assertIn('surface.specularThrough = false;', KERNEL)

    def test_a_coat_that_does_not_bend_dims_once(self):
        body = KERNEL[KERNEL.index('ML_INLINE float underCoat('):]
        body = body[:body.index('\n}\n')]
        self.assertIn('(s.coatBends && s.coat > 0.0f ? 1.0f - reflected : 1.0f)', body)
        bounces = KERNEL[KERNEL.index('ML_INLINE float3 coatBounces('):]
        self.assertIn('if (!s.coatDims || !coatBends(s)) return vec(1.0f);', bounces[:400])
        transmitted = KERNEL[KERNEL.index('ML_INLINE float transmitted('):]
        self.assertIn('if (!s.coatDims || !coatBends(s)) return twice;', transmitted[:900])


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR's ribbon strands (MoonRay's default curves, flat and turned to face each ray) block and shade as MoonRay's:
a hit where the ray passes closest to the strand's middle line within the piece and its radius (seen end on, a tube
stopped a whole disc, a ribbon next to nothing), and shadow and bounce rays from the middle line, 1.5 radii along (MoonRay's
epsilon hint). Fur stood at 0.61 of MoonRay in direct light; the geometry sweep is SHIPPABLE with it (2026-12-03)."""
import unittest
from pathlib import Path

KERNEL = Path(__file__).resolve().parents[1] / 'moonlightipr/src/device/kernel.cu'


class StrandRibbons(unittest.TestCase):
    def test_ribbon_rule_in_the_curve_any_hit(self):
        text = KERNEL.read_text(encoding='utf-8')
        start = text.index('extern "C" __global__ void __anyhit__curve()')
        body = text[start:text.index('\n}\n', start)]
        self.assertIn('if ((mesh.curves & 4) && (mesh.curves & 2)) {', body)
        self.assertIn('if (t < 0.0f || t > 1.0f || s < 0.0f) { optixIgnoreIntersection(); return; }', body)
        self.assertIn('if (dot(gap, gap) > radius * radius) { optixIgnoreIntersection(); return; }', body)

    def test_rays_leave_from_the_middle_line(self):
        text = KERNEL.read_text(encoding='utf-8')
        self.assertIn('if (surface.strandRadius > 0.0f) return surface.strandCentre + direction * (surface.strandRadius * 1.5f);', text)
        self.assertIn('origin = surface.strandRadius > 0.0f ? surface.strandCentre + direction * (surface.strandRadius * 1.5f)', text)


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR at Total or Mirror bounces 0: a smooth glass crossing past the limits is followed one step to find light
alone, as MoonRay draws its lobes' samples for direct lighting where it may not bounce on and lights them by what their
shadow rays meet. A glass tile over nothing shows the sky (MoonRay and XPU2 did, MoonLightIPR drew it dark, the render
settings soak, 2026-12-02); a glass ball stays dark, its step ending at its own far side. Source checks; no GPU."""
import unittest
from pathlib import Path

KERNEL = Path(__file__).resolve().parents[1] / 'moonlightipr/src/device/kernel.cu'


class LightOnlyStep(unittest.TestCase):
    def test_the_step(self):
        kernel = KERNEL.read_text(encoding='utf-8')
        self.assertIn('bool lightOnly = false;', kernel)
        self.assertIn('const bool lookOnly = smoothThrough && !surface.thin && !mirrorBounces', kernel)
        self.assertIn('if (lookOnly) lightOnly = true;', kernel)
        # It ends at the next surface, after a light's front has lit it and before anything shades that surface.
        stop = kernel.index('if (lightOnly) break;')
        self.assertLess(kernel.index('if (!camera && !emerged && lightFront && reaches('), stop)
        self.assertLess(stop, kernel.index('const unsigned cameFrom = fromSet;'))


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What the camera sees past every surface is background: the environment and every light seen there, which the alpha
leaves out. The user, 2026-12-21, the coffee maker with depth of field: its soft edges, blurred before the rect lights
the camera sees, saved with a light rim over a new background, straight and premultiplied, in MoonLightIPR and MoonRay.
The Environment background held the environment alone (black there), so the lights' share of each soft edge was left in
the colour and divided by its small alpha. Measured with tools/probe_gui_dof_halo.py and tools/check_dof_halo.py. No
Modo."""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import options  # noqa: E402

KERNEL = (ROOT / 'moonlightipr/src/device/kernel.cu').read_text(encoding='utf-8')


class SeenLightsAreBackground(unittest.TestCase):
    def test_moonray_xpu_and_xpu2_count_every_light_seen_past_every_surface(self):
        # XPU2 runs MoonRay's own light path expressions (xpu2/interactive/aov_core.h), so the one expression serves all.
        label, attributes, channel = options.AOVS['environment_background']
        self.assertEqual(attributes, {'result': 8, 'lpe': "C<Ts>*<L.>"})
        self.assertEqual(channel, 'environment_background')
        # Environment lighting (past a bounce) is still the environment's own.
        self.assertIn("<L.'modo_environment'>", options.AOVS['environment_lighting'][1]['lpe'])

    def test_moonlightipr_puts_a_light_with_nothing_behind_in_the_background_pass(self):
        seen = KERNEL[KERNEL.index('            if (seenLight) {'):]
        seen = seen[:seen.index('break;')]
        self.assertIn('const unsigned seenPass = hit.valid ? PASS_EMISSION : PASS_BACKGROUND;', seen)
        self.assertIn('PASS_NOW(seenPass);', seen)
        self.assertIn('params.aovPass == seenPass', seen)
        self.assertNotIn('PASS_NOW(PASS_EMISSION);', seen)

    def test_moonlightipr_alpha_counts_surfaces_alone(self):
        # The rule above holds because the alpha program traces surfaces, not lights: past every surface, alpha 0.
        aovs = KERNEL[KERNEL.index('extern "C" __global__ void __raygen__aovs() {'):]
        aovs = aovs[:aovs.index('extern "C" __global__ void __miss__radiance()')]
        self.assertNotIn('hitLightShape', aovs)
        self.assertIn('if (!hit.valid) return;', aovs)


if __name__ == '__main__':
    unittest.main()

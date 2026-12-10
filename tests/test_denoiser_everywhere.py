# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A denoiser chosen in Render Settings is used in every engine's preview: the Denoise Preview switch is gone (the user,
2026-12-09: "remove the check 'denoise preview' once a user select a denoise method. upon selection it is expected to be
used in all engines")."""
import pathlib
import sys
import types
import unittest

for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import denoising, scene_settings  # noqa: E402


class DenoiserEverywhere(unittest.TestCase):
    def test_the_switch_is_gone_from_the_form(self):
        self.assertNotIn('denoise_preview', [entry['key'] for entry in scene_settings.FIELDS])
        form = (ROOT / 'kit/MoonRayForModo/render_settings.cfg').read_text(encoding='utf-8')
        self.assertNotIn('Denoise Preview', form)
        self.assertNotIn('denoise_preview', (ROOT / 'kit/MoonRayForModo/lxserv/moonray_render_settings.py').read_text(encoding='utf-8'))

    def test_a_chosen_denoiser_denoises_the_preview(self):
        # A scene saved with Denoise Preview off denoises its preview now.
        snapshot = {'denoising': {'engine': 'optix', 'preview': False}, 'preview_buffer': 'beauty'}
        self.assertTrue(denoising.settings(snapshot['denoising'])['preview'])
        self.assertTrue(denoising.enabled(snapshot))
        # Off is still off everywhere.
        self.assertFalse(denoising.enabled({'denoising': {'engine': 'off'}, 'preview_buffer': 'beauty'}))

    def test_every_engine_follows_the_choice(self):
        panel = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        # MoonRay and XPU2: the scene's denoiser.
        self.assertIn("        # A denoiser chosen is used in every engine's preview (Denoise Preview removed, 2026-12-09).\n"
                      "        return denoising['engine']", panel)
        # MoonLightIPR: its denoised picture shown unless the beauty is chosen by hand.
        self.assertIn("wanted='denoised_beauty' if denoises and self._buffer_picked in (None,'denoised_beauty') else 'beauty'", panel)


if __name__ == '__main__':
    unittest.main()

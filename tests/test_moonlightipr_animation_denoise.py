# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Render Animation (and a playblast) with MoonLightIPR and a Denoiser chosen, the preview itself on MoonLightIPR (a
0.6.3.4.1 report, 2026-12-19: "Animation stopped (MoonLightIPR) frame 1: MoonLightIPR sent no denoised picture"). The
animation shows the beauty while a frame renders, then the denoised picture (playblast._settled); the preview's buffer
list put the denoised one back at each frame (_limit_buffers: with a denoiser, MoonLightIPR shows it unless the beauty
is chosen by hand), so the beauty kept was the denoised picture already and asking for it again changed nothing. While a
playblast runs the list is left as the animation set it. In a test Modo: tools/probe_gui_moonlightipr_animation_denoise.py
(both frames and both denoised frames written, the preview on MoonLightIPR and on MoonRay)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py'


def method(text, name):
    start = text.index('    def %s(' % name)
    end = re.search(r'\n    def ', text[start + 10:])
    return text[start:start + 10 + end.start()] if end else text[start:]


class ListLeftToTheAnimation(unittest.TestCase):
    def test_limit_buffers_leaves_a_playblasts_choice(self):
        body = method(PANEL.read_text(encoding='utf-8'), '_limit_buffers')
        guard = body.index("if self._playblasting() is not None and shown in ('beauty','denoised_beauty'):return")
        # Before the denoised picture is put back in the beauty's place.
        self.assertLess(guard, body.index("wanted='denoised_beauty' if denoises"))

    def test_render_animation_on_moonlightipr_is_a_playblast(self):
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/playblast.py').read_text(encoding='utf-8')
        self.assertIn('class MoonLightIPRAnimation(Playblast):', source)
        self.assertIn("return self.sequence if isinstance(self.sequence,Playblast) and self.sequence.running else None",
                      PANEL.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()

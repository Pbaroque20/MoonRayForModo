# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""How large each frame of an animation is that MoonLightIPR renders. Render Animation's have their camera's own size, as
MoonRay's have: with a resolution of its own wider than the Render item's, a camera gave smaller ones (2026-12-27, found by
tools/probe_gui_sequence_sizes.py with cameras of three shapes in one Camera Sequence). A playblast's have the width asked
for, at most."""
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tests'))
from test_playblast_rt import Panel, load  # noqa: E402
from test_preview_fit import Window, panel as preview, preferences  # noqa: E402


class Frames(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playblast = load()

    def size(self, blast, width, height, chosen):
        """The size a frame through a camera of this resolution is rendered at, with this share chosen for the preview."""
        made = preview(chosen, Window(700, 500), following=False)
        made._playblasting = lambda: blast
        with mock.patch.dict(sys.modules, {'moonray_modo.preferences': preferences}):
            return made._dimensions({'width': width, 'height': height})

    def test_render_animation_has_each_cameras_own_size(self):
        blast = self.playblast.MoonLightIPRAnimation(Panel(False), ROOT / 'test-results/no-such-folder', 1, 3, 24.0)
        for chosen in (preferences.FIT, 1, 4):
            for size in ((240, 100), (160, 90), (1920, 1280), (5120, 2880)):
                self.assertEqual(self.size(blast, *size, chosen), size, chosen)

    def test_a_playblast_has_its_own_width_at_most(self):
        blast = self.playblast.Playblast(Panel(False), ROOT / 'test-results', 1, 3, 24.0, width=200)
        for chosen in (preferences.FIT, 1, 4):
            self.assertEqual(self.size(blast, 160, 160, chosen), (160, 160))
            self.assertEqual(self.size(blast, 240, 100, chosen), (200, 83))

    def test_the_window_gives_render_animation_no_width(self):
        text = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel_tools.py').read_text(encoding='utf-8')
        call = text[text.index('candidate = MoonLightIPRAnimation(self'):text.index('# MoonRay (XPU) or MoonRay (XPU2), chosen in the window.')]
        self.assertNotIn('width', call)


if __name__ == '__main__':
    unittest.main()

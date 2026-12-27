# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Realtime preview resolution: Fit to window (panel._fit_width, _preview_share, _fit_resized). A user, 2026-12-13: "Is it
possible to 'read' the size of the MoonRay preview monitor and adjust the preview resolution according to that? I have
scenes where I have a render resolution of 5K and always have to tinker with the preview sizes." """
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tests'))
from test_preview_fraction import preferences  # noqa: E402

source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
start = source.index('    def _fit_width(self, scene_w, scene_h):')
end = source.index('    def _reading(self):')


class Window:
    def __init__(self, width, height, ratio=1.0):
        self.size = (width, height, ratio)

    def width(self):
        return self.size[0]

    def height(self):
        return self.size[1]

    def devicePixelRatioF(self):
        return self.size[2]


def panel(chosen, window, following=True):
    namespace = {'__package__': 'moonray_modo', '__name__': 'moonray_modo.panel'}
    exec('class Panel:\n    pass\n' + source[start:end], namespace)
    made = namespace['Panel']()
    made.preferences = types.SimpleNamespace(get=lambda key: {'preview_fraction': chosen, 'moonlightipr/camera_resolution': False}.get(key))
    made.preview = window
    made.disposed, made._following = False, following
    made.changed = []
    made._preview_changed = lambda index: made.changed.append(index)
    # As realtime previews it (RT on with a renderer that follows), MoonRay XPU2 the engine.
    made._engine, made._live, made._low, made._rt_capable, made._playblasting = (lambda: 'moonray'), (lambda: True), (lambda: False), (lambda: True), (lambda: None)
    made.ipr_mode = types.SimpleNamespace(isChecked=lambda: True)
    return made


class Fit(unittest.TestCase):
    def setUp(self):
        sys.modules.setdefault('moonray_modo.preferences', preferences)

    def test_a_5k_render_is_previewed_at_the_windows_size(self):
        shown = panel(preferences.FIT, Window(1600, 900))
        self.assertEqual(shown._dimensions({'width': 5120, 'height': 2880}), (1600, 900))
        self.assertAlmostEqual(shown._preview_share({'width': 5120, 'height': 2880}), 3.2)

    def test_the_screens_own_pixels_and_the_windows_shape(self):
        # A screen at 150 %: 1000 x 700 points are 1500 x 1050 pixels; the picture as wide as the window holds it.
        self.assertEqual(panel(preferences.FIT, Window(1000, 700, 1.5))._fit_width(5120, 2880), 1500)
        # A short, wide window: as wide as its height allows for a 16:9 picture.
        self.assertEqual(panel(preferences.FIT, Window(800, 300))._fit_width(5120, 2880), 533)

    def test_never_larger_than_the_render(self):
        self.assertEqual(panel(preferences.FIT, Window(4000, 4000))._dimensions({'width': 1280, 'height': 720}), (1280, 720))

    def test_a_window_not_shown_takes_a_third(self):
        self.assertEqual(panel(preferences.FIT, Window(0, 0))._preview_share({'width': 5120, 'height': 2880}), 3)

    def test_a_share_chosen_is_as_before(self):
        self.assertEqual(panel(2, Window(1600, 900))._dimensions({'width': 5120, 'height': 2880}), (2560, 1440))

    def test_a_resize_makes_it_again_once_it_is_another_size(self):
        window = Window(1600, 900)
        shown = panel(preferences.FIT, window)
        shown._dimensions({'width': 5120, 'height': 2880})
        window.size = (1610, 906, 1.0)
        shown._fit_resized()
        self.assertEqual(shown.changed, [])  # within 2 %: the picture stands
        window.size = (1200, 675, 1.0)
        shown._fit_resized()
        self.assertEqual(shown.changed, [0])
        # Not following (realtime off), or a share chosen: nothing.
        idle = panel(preferences.FIT, window, following=False)
        idle._dimensions({'width': 5120, 'height': 2880})
        window.size = (800, 450, 1.0)
        idle._fit_resized()
        self.assertEqual(idle.changed, [])

    def test_the_window_counts_for_a_picture_made_to_fit_it_and_for_no_other(self):
        # A render by MoonRay or XPU2 is made at the camera's own size: a window since made two pixels lower had it begun anew
        # where Continue was asked for.
        for realtime in (True, False):
            window = Window(1600, 900)
            shown = panel(preferences.FIT, window)
            shown._live, shown.ipr_mode = (lambda: False), types.SimpleNamespace(isChecked=lambda: realtime)
            self.assertEqual(shown._shared(), realtime)
            self.assertEqual(shown._dimensions({'width': 5120, 'height': 2880}), (1600, 900) if realtime else (5120, 2880))
        shown._low = lambda: True
        self.assertTrue(shown._shared(), 'MoonRay LS')
        self.assertIn("round(float(self._preview_share(scene)), 4) if self._shared() else 1.0", source)

    def test_wired_to_the_window(self):
        self.assertIn("self.fit_timer.timeout.connect(self._out_of_commands(self._fit_resized))", source)
        self.assertIn("event.type()==QtCore.QEvent.Resize and hasattr(self,'fit_timer'):self.fit_timer.start()", source)
        self.assertIn("share=self._preview_share(scene))", source)
        self.assertNotIn("get('preview_fraction'))", source)


if __name__ == '__main__':
    unittest.main()

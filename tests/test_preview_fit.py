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


def panel(chosen, window, following=True, own=(1700, 1100), strip=(0, 0)):
    """The panel with this preview in it: own, the panel's own size; strip, what the History and its list take of it."""
    namespace = {'__package__': 'moonray_modo', '__name__': 'moonray_modo.panel'}
    exec('class Panel:\n    pass\n' + source[start:end], namespace)
    made = namespace['Panel']()
    made.own = own
    made.width, made.height = (lambda: made.own[0]), (lambda: made.own[1])
    made.takes = types.SimpleNamespace(room=lambda: strip)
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
        # In place only while a test runs: left there, it was what another test's window got for its preferences when that
        # ran later in the same process (test_rhizome_export's four errors of 2026-12-27).
        if 'moonray_modo.preferences' not in sys.modules:
            sys.modules['moonray_modo.preferences'] = preferences
            self.addCleanup(sys.modules.pop, 'moonray_modo.preferences', None)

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
        window.size, shown.own = (1610, 906, 1.0), (1710, 1106)
        shown._fit_resized()
        self.assertEqual(shown.changed, [])  # within 2 %: the picture stands
        window.size, shown.own = (1200, 675, 1.0), (1300, 875)
        shown._fit_resized()
        self.assertEqual(shown.changed, [0])
        # Not following (realtime off), or a share chosen: nothing.
        idle = panel(preferences.FIT, window, following=False)
        idle._dimensions({'width': 5120, 'height': 2880})
        window.size = (800, 450, 1.0)
        idle._fit_resized()
        self.assertEqual(idle.changed, [])

    def test_what_comes_up_in_the_window_leaves_realtimes_picture_until_something_is_moved(self):
        # The user, 2026-12-27: "fit to window shouldn't be disturbed in RT when the history panel or status indicator comes up
        # but only until there is a new camera or transform input from the user".
        window, scene = Window(1600, 900), {'width': 5120, 'height': 2880}
        shown = panel(preferences.FIT, window)
        shown._dimensions(scene)
        window.size = (1600, 760, 1.0)  # the History opened: the window itself as it was
        shown._fit_resized()
        self.assertEqual(shown.changed, [])
        shown._fit_moved(False, False)  # a material edited
        self.assertEqual(shown._dimensions(scene), (1600, 900))
        self.assertAlmostEqual(shown._preview_share(scene), 3.2)
        shown._fit_moved(False, True)  # the camera or an item moved: the size there now is
        self.assertEqual(shown._dimensions(scene), (1351, 760))
        shown._fit_again = False
        self.assertAlmostEqual(shown._preview_share(scene), 5120 / 1351)
        window.size = (1600, 900, 1.0)  # the History closed: that stands in its turn
        shown._fit_resized()
        self.assertEqual((shown.changed, shown._dimensions(scene)), ([], (1351, 760)))
        window.size, shown.own = (1500, 844, 1.0), (1600, 1044)  # the window itself made another size
        shown._fit_resized()
        self.assertEqual((shown.changed, shown._dimensions(scene)), ([0], (1500, 844)))

    def test_a_drag_keeps_the_size_of_its_first_step(self):
        window, scene = Window(1600, 900), {'width': 5120, 'height': 2880}
        shown = panel(preferences.FIT, window)
        shown._dimensions(scene)

        def tick(held, moving, sent=True):
            # As _live_tick looks at an edit and sends it.
            shown._fit_moved(held, moving)
            size = shown._dimensions(scene) if sent else None
            if held and shown._fit_again is None:
                shown._fit_dragged = True
            shown._fit_again = False
            return size
        window.size = (1600, 760, 1.0)
        tick(True, True, sent=False)  # a step held back: the next one takes the size
        self.assertEqual(tick(True, True), (1351, 760))
        window.size = (1600, 700, 1.0)  # a line of the status comes up while the mouse is held
        self.assertEqual(tick(True, True), (1351, 760))
        self.assertEqual(tick(False, True), (1351, 760))  # let go
        self.assertEqual(tick(True, True), (1244, 700))  # the next drag

    def test_a_renders_pictures_are_of_one_size_with_the_history_open_or_not(self):
        scene, sizes = {'width': 5120, 'height': 2880}, []
        for window, strip in (((1600, 900), (0, 0)), ((1600, 760), (0, 140)), ((1250, 760), (350, 140))):
            shown = panel(preferences.FIT, Window(*window), following=False, strip=strip)
            sizes.append(shown._dimensions(scene))
        self.assertEqual(sizes, [(1600, 900)] * 3)

    def test_fit_to_window_chosen_where_a_share_was(self):
        window, scene = Window(1600, 900), {'width': 5120, 'height': 2880}
        shown = panel(4, window)
        self.assertEqual(shown._dimensions(scene), (1280, 720))
        shown.preferences = panel(preferences.FIT, window).preferences
        self.assertEqual(shown._dimensions(scene), (1600, 900))

    def test_what_moves_something_is_told_from_other_edits(self):
        from moonray_modo.incremental import moved_or_camera
        kinds = dict(a='translation', b='rotation', c='camera', d='advancedMaterial', e='mesh', f='moonray.VintageCamera', g='moonray.RectLight', h='sunLight')

        class Scene:
            def item(self, identity):
                if identity not in kinds:
                    raise LookupError(identity)
                return types.SimpleNamespace(type=kinds[identity])
        from moonray_modo import entities
        kinds.update(f=entities.TYPE_PREFIX + 'VintageCamera', g=entities.TYPE_PREFIX + 'RectLight')
        found = [identity for identity in list(kinds) + ['gone'] if moved_or_camera(Scene(), {identity})]
        self.assertEqual(found, ['a', 'b', 'c', 'f'])
        self.assertTrue(moved_or_camera(Scene(), {'d', 'b', 'gone'}))

    def test_realtime_looks_at_it_before_the_edit_is_sent(self):
        tick = source[source.index('    def _live_tick(self):'):]
        self.assertLess(tick.index('self._fit_moved(held,moved_or_camera(modo.Scene(),items))'), tick.index('digest=self._digest(scene'))
        self.assertIn('self._following=bool(following);self._fit_kept=None', source)
        self.assertIn('self._sync_cameras();self._fit_kept=None', source)

    def test_another_size_is_an_edit_and_no_new_scene(self):
        # Every session makes its next picture at the size the scene then has: the whole scene was loaded again for it.
        from moonray_modo import rdla, scene_delta
        text = ('local camera = PerspectiveCamera("/modo/camera") {\n  ["node_xform"] = Mat4(1),\n}\nSceneVariables {\n  ["camera"] = camera,\n'
                '  ["image_width"] = 1600,\n  ["image_height"] = 900,\n  ["pixel_samples"] = 2,\n}\n')
        smaller = text.replace('1600', '1351').replace('900', '760')
        self.assertEqual(scene_delta.difference(text, smaller).strip(), rdla.size_delta(1351, 760).strip())
        self.assertIn(rdla.size_delta(1600, 900)[len('SceneVariables {'):-2], text)
        # A region is another matter, as before.
        regions = [text.replace('  ["pixel_samples"]', '  ["sub_viewport"] = {0, 0, %d, 8},\n  ["pixel_samples"]' % n) for n in (8, 16)]
        self.assertIsNone(scene_delta.difference(*regions))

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

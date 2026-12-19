# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Render Animation has no motion blur switch of its own (the user, 2026-12-16: "that feature is now dependent on active
camera"): each frame is blurred as Render blurs it, by Motion Blur in Render Settings or on the camera rendered through
at that frame (animation.scene_motion, decided in capture_frame once the frame's time is set), and the sequence records
what the scene asked at its start for Render missing frames to compare."""
import pathlib
import unittest

KIT = pathlib.Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python/moonray_modo'


def read(name):
    return (KIT / name).read_text(encoding='utf-8')


class MotionFollowsScene(unittest.TestCase):
    def test_the_window_has_no_switch(self):
        dialog = read('output_dialog.py')
        self.assertNotIn('Include motion blur', dialog)
        self.assertNotIn("'motion':", dialog)

    def test_both_engines_are_told_to_follow_the_scene(self):
        tools = read('panel_tools.py')
        self.assertNotIn('dialog.motion', tools)
        self.assertIn('motion=None,', tools)          # MoonLightIPR's animation
        self.assertIn('dialog.fps.value(), None,', tools)  # MoonRay's and XPU2's Sequence

    def test_each_frame_decides_at_its_own_time(self):
        source = read('animation.py')
        capture = source[source.index('def capture_frame'):]
        # The frame's time first, then what the scene asks there (a Camera Sequence's camera for that frame).
        self.assertLess(capture.index('selection.SetTime(float(time))'), capture.index('motion = scene_motion()'))
        scene = source[source.index('def scene_motion'):source.index('def capture_frame')]
        self.assertNotIn("get('final_motion')", scene)  # Render Settings' Motion Blur, removed 2026-12-18
        self.assertIn('camera_motion_blur', scene)

    def test_the_sequence_records_what_it_started_with(self):
        source = read('animation.py')
        self.assertIn('self.motion_started=scene_motion() if motion is None else bool(motion)', source)
        self.assertIn("'motion_blur':self.motion if self.motion is not None else getattr(self,'motion_started',None)", source)
        self.assertIn('self.motion = None if motion is None else bool(motion)', read('playblast.py'))


class MotionBlurInRT(unittest.TestCase):
    """Options > Motion Blur in RT: realtime's own switch (the user, 2026-12-16: "a user can have it OFF while RT is
    on"), on by default; renders and animations blur as the scene asks whatever it says."""
    def test_a_switch_of_its_own_on_by_default(self):
        self.assertIn("'rt_motion_blur': (True, bool)", read('preferences.py'))
        panel = read('panel.py')
        self.assertIn("self.rt_motion=checkable(menu,'Motion Blur in RT')", panel)
        self.assertIn("self.preferences.set('rt_motion_blur',bool(on))", panel)

    def test_realtime_alone_takes_it(self):
        panel = read('panel.py')
        # XPU2's realtime and MoonLightIPR's, while RT is on.
        self.assertIn('not self.ipr_mode.isChecked() or not self._rt_blur() or not self._motion_wanted():return False', panel)
        self.assertIn('if self.ipr_mode.isChecked() and not self._rt_blur():return False', panel)
        # A render's own reading asks the scene alone.
        wanted = panel[panel.index('def _motion_wanted'):panel.index('def _preview_blurred')]
        self.assertNotIn('_rt_blur', wanted)


if __name__ == '__main__':
    unittest.main()

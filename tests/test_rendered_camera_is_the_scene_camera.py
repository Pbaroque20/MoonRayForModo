# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The snapshot's camera is the one rendered through (host.rendered_camera): a keyed camera, else the MoonRay camera
rendered through (camera_choice.current), else Modo's render camera. With a MoonRay camera rendering through and another
camera as Modo's render camera (the user's Ring scene, 2026-12-03), MoonLightIPR showed the render camera's view and
focus, and the preview's Focus measured and set the render camera. Source check (GUI: tools/probe_gui_second_camera.py)."""
import unittest
from pathlib import Path

HOST = Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python/moonray_modo/host.py'


class RenderedCameraIsTheSceneCamera(unittest.TestCase):
    def test_snapshot_takes_the_camera_rendered_through(self):
        text = HOST.read_text(encoding='utf-8').replace('\r\n', '\n')
        self.assertIn('    if keyed is not None:\n        # The keyed camera', text)
        self.assertIn('            chosen = current(scene)\n            if chosen:\n                camera = scene.item(chosen)', text)


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A dw camera tab's "render through this camera" is kept to one camera (moonray.camera.through, 2026-12-07), as the
preview window's camera popup keeps it: set on the channel itself, a second camera turned on left two on, the scene could
not be read, and MoonLightIPR's realtime preview went round and round on the first camera. Checked in Modo by
tools/probe_cl_camera_through.py (first on, second on: the first goes off; second off: the Modo camera)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo'


class CameraThrough(unittest.TestCase):
    def test_every_camera_tab_uses_the_command(self):
        cfg = (KIT / 'entities.cfg').read_text(encoding='utf-8')
        self.assertNotIn('$mr_modo_render_camera ?', cfg)
        self.assertEqual(cfg.count('val="cmd moonray.camera.through ?"'), 8)   # the seven viewed cameras (dwVintageCamera among them) and the bake camera

    def test_the_command_chooses_through_camera_choice(self):
        source = (KIT / 'lxserv/moonray_camera.py').read_text(encoding='utf-8')
        body = source[source.index('class Through('):source.index("lx.bless(Through,'moonray.camera.through')")]
        self.assertIn('camera_choice.choose(chosen[0].id)', body)
        self.assertIn("camera_choice.choose('')", body)
        self.assertIn('lx.symbol.sTYPE_BOOLEAN', body)
        generator = (ROOT / 'tools/generate_entity_forms.py').read_text(encoding='utf-8')
        self.assertRegex(generator, r"key == 'modo_render_camera' and catalog\[name\]\['category'\] == 'camera'")


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR's detail pass (the meshes cut finer once the scene is left alone, panel._refine_detail) sends a scene
once: on the AC Cobra it sent the same scene five times a second apart after RT came on, while what was known of the cut
was still the coarse one's, each time starting the picture over (2026-12-15; the user: "it should read it once")."""
import ast
import unittest
from pathlib import Path

PANEL = Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python/moonray_modo/panel.py'


def body(name):
    text = PANEL.read_text(encoding='utf-8')
    node = next(n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.FunctionDef) and n.name == name)
    return ast.get_source_segment(text, node)


class DetailPassOnce(unittest.TestCase):
    def test_a_scene_sent_once(self):
        source = body('_refine_detail')
        self.assertIn("if scene is getattr(self,'_detail_sent',None):return", source)
        self.assertIn('self._detail_sent=scene', source)
        # Marked after the checks that wait (a drag, a scene still being made ready), before it is sent.
        self.assertLess(source.index('if not (moved or refinable):return'), source.index("if scene is getattr(self,'_detail_sent',None):return"))
        self.assertLess(source.index('self._detail_sent=scene'), source.index('self._submit(scene)'))

    def test_an_edit_brings_a_scene_of_its_own(self):
        self.assertIn('self._ipr_refine_scene=scene if not output else None', body('_submit'))


if __name__ == '__main__':
    unittest.main()

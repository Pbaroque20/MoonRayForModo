# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Render Animation's Keep the environment background (the user, 2026-12-06: "have an option in render animation to keep
environmental background, otherwise it will be black with alpha"). Off, frames are premultiplied as since 0.5.6 (the
Source Override "Premultiplied OpenEXR alpha": black and transparent where the environment is, the sky its own layer).
On, each frame is saved as it renders: the EXR's colour as MoonRay wrote it, its alpha 1 (image_formats.opaque), the
picture beside it without alpha; MoonLightIPR's frames written without alpha."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python'
sys.path.insert(0, str(KIT))
from moonray_modo import image_formats, sequence_plan  # noqa: E402


def source(name):
    return (KIT / 'moonray_modo' / name).read_text(encoding='utf-8')


class KeepEnvironment(unittest.TestCase):
    def test_opaque_fills_the_beauty_alpha_and_keeps_the_rest(self):
        parts = [[('R', 'half'), ('G', 'half'), ('B', 'half'), ('A', 'half'), ('environment_background.R', 'half'),
                  ('environment_background.G', 'half'), ('environment_background.B', 'half')], [('Z', 'float')]]
        args = image_formats.opaque(parts, 'in.exr', 'out.exr')
        self.assertIn('R,G,B,A=1.0,environment_background.R,environment_background.G,environment_background.B', args)
        self.assertIn('--siappend', args)          # the second part kept
        self.assertIn('A=half', args)              # its data types as they were
        self.assertEqual(args[-2:], ['-o', 'out.exr'])
        self.assertNotIn('--sub', args)            # the sky not taken out
        self.assertIsNone(image_formats.opaque([[('R', 'half'), ('G', 'half'), ('B', 'half')]], 'in.exr', 'out.exr'))

    def test_the_window_offers_it_and_remembers_it(self):
        dialog = source('output_dialog.py')
        self.assertIn("QCheckBox('Keep environment background in the beauty')", dialog)
        self.assertIn("'environment':self.environment.isChecked()", dialog)
        values = sequence_plan.window_values({'environment': True, 'folder': 'C:/out'}, {'first': 1, 'last': 2})
        self.assertTrue(values['environment'])
        self.assertNotIn('environment', sequence_plan.window_values({}, {'first': 1}))

    def test_each_engine_follows_it(self):
        tools = source('panel_tools.py')
        self.assertEqual(tools.count('keep_environment=dialog.environment.isChecked()'), 2)
        self.assertIn("snapshot['_keep_environment']=True", source('animation.py'))
        render = source('render.py')
        keep = render.index("if self.active['snapshot'].get('_keep_environment'):")
        self.assertLess(keep, render.index('take_out_environment(runtime,destination,premultiplied=chosen)'))   # in place of the premultiplied file
        self.assertIn("and not self.active['snapshot'].get('_keep_environment'),background=destination)", render)
        self.assertIn("and not getattr(self, 'keep_environment', False)", source('playblast.py'))


if __name__ == '__main__':
    unittest.main()

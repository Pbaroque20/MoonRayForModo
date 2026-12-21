# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The OpenEXR alpha chosen where a render is saved (the user, 2026-12-17: "for after effects or Nuke, we should have an
option for the user to choose when one exports"): Render Animation and Export AOVs each have an OpenEXR alpha drop-down,
Straight (Photoshop, Octane) or Premultiplied (After Effects, Nuke), which opens on what was last chosen or else on
Straight, and which every engine's saved frames follow. The Source Override "Premultiplied OpenEXR alpha" that decided it
before was removed (the user, 2026-12-20: "now the user can choose how to export via what kind of alpha")."""
import sys
import unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import image_formats, native, sequence_plan


def source(name):
    return (KIT / name).read_text(encoding='utf-8')


class TheChoiceDecides(unittest.TestCase):
    def _taken_out(self, chosen):
        with mock.patch('moonray_modo.composite_output.channel_layout', return_value=[]) as layout, \
                mock.patch.object(image_formats, 'without_environment', return_value=None):
            image_formats.take_out_environment('runtime', 'render.exr', premultiplied=chosen)
        return layout.called

    def test_premultiplied_chosen(self):
        self.assertTrue(self._taken_out(True))

    def test_straight_chosen(self):
        self.assertFalse(self._taken_out(False))

    def test_nothing_chosen_is_straight(self):
        self.assertFalse(self._taken_out(None))
        # And no override is left to say otherwise.
        self.assertFalse(hasattr(native, 'premultiplied_exr'))
        self.assertNotIn('premultipliedExr', (ROOT / 'kit/MoonRayForModo/preferences.cfg').read_text(encoding='utf-8'))
        self.assertNotIn("'premultiplied_exr'", source('preferences.py'))


class TheWindows(unittest.TestCase):
    def test_render_animation_remembers_it(self):
        held = {'premultiplied': True, 'environment': False}
        self.assertTrue(sequence_plan.window_values(held, {'first': 1})['premultiplied'])
        self.assertNotIn('premultiplied', sequence_plan.window_values({}, {'first': 1}))
        dialog = source('output_dialog.py')
        self.assertIn("self.alpha=alpha_choice(values.get('premultiplied'))", dialog)
        self.assertIn("'premultiplied':self.premultiplied()", dialog)
        # Keep environment background saves the beauty opaque: there is no alpha to choose then.
        self.assertIn('self.environment.toggled.connect(lambda on:self.alpha.setEnabled(not on))', dialog)
        self.assertIn("'Straight: Photoshop, Octane'", dialog)
        self.assertIn("'Premultiplied: After Effects, Nuke'", dialog)

    def test_export_aovs_offers_and_remembers_it(self):
        dialog = source('export_dialog.py')
        self.assertIn("form.addRow('OpenEXR alpha', self.alpha)", dialog)
        tools = source('panel_tools.py')
        self.assertIn("self._export_premultiplied = dialog.premultiplied()", tools)
        self.assertIn("'output/aov_premultiplied'", tools)


class EveryEngineFollowsIt(unittest.TestCase):
    def test_moonray_and_xpu2_frames(self):
        self.assertEqual(source('panel_tools.py').count('premultiplied=dialog.premultiplied()'), 2)
        self.assertIn("snapshot['_premultiplied']=self.premultiplied", source('animation.py'))
        render = source('render.py')
        self.assertIn("chosen=self.active['snapshot'].get('_premultiplied')", render)
        self.assertEqual(render.count('premultiplied=chosen'), 2)

    def test_moonlightipr_frames(self):
        self.assertIn("premultiplied = behind and bool(chosen)", source('playblast.py'))

    def test_exports_of_a_frame(self):
        tools = source('panel_tools.py')
        self.assertIn("chosen = getattr(self, '_export_premultiplied', None)", tools)
        self.assertIn("chosen = (frame.get('snapshot') or {}).get('_premultiplied')", tools)


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The MoonRay Object tab has no Curves section: a mesh's curves render as Modo's own Curves settings have them, and what
hair takes from those settings, its strands, is in the Hair section (the user, 2026-12-22: "let's remove the curve section
in moonray object tab, it's redundant since we can just use modo's curves panel", "if they do then they should be part
of the hair section"). tools/moonray_menu.curve_controls, which tools/install_moonlightipr.py runs on an installed
layout.cfg, brings an older form to that."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
import moonray_menu  # noqa: E402

ROW = '      <list type="Control" val="cmd moonray.object.%s ?"><atom type="Label">%s</atom><atom type="Tooltip">old</atom></list>'
OLDER = '\r\n'.join([
    '    <hash type="Sheet" key="MoonRayMeshProperties:sheet">',
    ROW % ('adaptive_error', 'Subdivision Screen Error (pixels)'),
    '      <list type="Control" val="div "><atom type="Label">Curves</atom><atom type="ShowLabel">1</atom><atom type="Alignment">full</atom>'
    '<atom type="StartCollapsed">1</atom><atom type="Hash">MoonRayObject_curves:control</atom></list>',
    ROW % ('curves', 'Render Curves as Tubes'), ROW % ('curve_root_width', 'Curve Width at Root (mm)'),
    ROW % ('curve_tip_width', 'Curve Width at Tip (mm)'), ROW % ('curve_envelope', 'Curve Envelope'),
    ROW % ('curve_samples', 'Samples per Curve Bend'), ROW % ('curve_uv', 'Curve UVs along Length'),
    ROW % ('curve_basis', 'Line Points Are'), ROW % ('curve_round', 'Round Curves'),
    '      <list type="Control" val="div "><atom type="Label">Hair</atom><atom type="Hash">MoonRayObject_hair:control</atom></list>',
    ROW % ('hair', 'Grow Hair from Curves'), ROW % ('hair_scalp', 'Hair Scalp'), ROW % ('hair_mode', 'Hair Grows'),
    ROW % ('hair_count', 'Strands per Guide'), ROW % ('hair_width', 'Cluster Width at Root (mm)'),
    ROW % ('hair_clump', 'Cluster Closes toward Tip'), ROW % ('hair_length', 'Length Variation'), ROW % ('hair_seed', 'Hair Seed'),
    ROW % ('hair_guides', 'Render Guides Too'),
    '    </hash>', ''])


def keys(text):
    return [line.split('moonray.object.')[1].split(' ')[0] for line in text.splitlines() if 'cmd moonray.object.' in line]


class OlderForms(unittest.TestCase):
    def test_the_curves_section_goes_and_the_strands_join_the_hair(self):
        made = moonray_menu.curve_controls(OLDER)
        self.assertNotIn('MoonRayObject_curves', made)
        self.assertEqual(keys(made), ['adaptive_error', 'hair', 'hair_scalp', 'hair_mode', 'hair_count', 'curve_root_width',
                                      'curve_tip_width', 'curve_envelope', 'curve_round', 'curve_uv', 'hair_width', 'hair_clump',
                                      'hair_length', 'hair_seed', 'hair_guides'])
        self.assertIn('<atom type="Label">Strand Width at Root (mm)</atom>', made)
        self.assertNotIn('<atom type="Tooltip">old</atom></list>\r\n      <list type="Control" val="cmd moonray.object.curve_root_width', made)
        # Line endings kept, and nothing more to do a second time.
        self.assertNotIn('\n', made.replace('\r\n', ''))
        self.assertEqual(moonray_menu.curve_controls(made), made)

    def test_the_kit_form_is_as_the_tool_makes_it(self):
        text = (ROOT / 'kit/MoonRayForModo/layout.cfg').read_bytes().decode('utf-8')
        self.assertEqual(moonray_menu.curve_controls(text), text)

    def test_a_form_without_hair_gets_the_hair_section_rows(self):
        made = moonray_menu.curve_controls('\n'.join([ROW % ('adaptive_error', 'x'), ROW % ('curves', 'y'), '']))
        self.assertEqual(keys(made)[:6], ['adaptive_error', 'hair', 'hair_scalp', 'hair_mode', 'hair_count', 'curve_root_width'])


class Settings(unittest.TestCase):
    def test_object_settings_have_no_curves_of_their_own(self):
        from moonray_modo import options
        for gone in ('curves', 'curve_samples', 'curve_basis'):
            self.assertNotIn(gone, options.OBJECT)
        # An older scene's values are read, those passed over.
        values = options.object_values({'override': True, 'curves': False, 'curve_basis': 7, 'curve_samples': 0, 'curve_root_width': 3.0})
        self.assertEqual(values['curve_root_width'], 3.0)
        self.assertNotIn('curves', values)

    def test_no_command_for_them(self):
        text = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_commands.py').read_text(encoding='utf-8')
        for gone in ('curves', 'curve_samples', 'curve_basis'):
            self.assertNotIn("'%s'" % gone, text.split('for _key in (')[1].split('):')[0])
        self.assertNotIn('moonray.object.curve_basis', text)


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The MoonRay Source Overrides are on when their variable is not set, so moonray.exe started by hand (a headless render,
a farm) renders as Modo does; the kit sets every one to 1 or 0, so in Modo the preferences still decide."""
import importlib.util
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

import native_patches
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import native

spec = importlib.util.spec_from_file_location('port_switches_default_on', ROOT / 'tools/port_switches_default_on.py')
defaults = importlib.util.module_from_spec(spec)
spec.loader.exec_module(defaults)


class SwitchesOnByDefault(unittest.TestCase):
    def test_the_patches_read_every_switch_as_on_unless_0(self):
        # The base patches and those split from them; a read is counted where a patch adds it, not where a later
        # patch's context shows it again.
        for path in native_patches.paths():
            text = path.read_text(encoding='utf-8')
            self.assertIsNone(defaults.OLD_READ.search(text), path.name)
            self.assertIsNone(re.search(defaults.VARIABLE + '=1', text), path.name)
        added = native_patches.added()
        self.assertEqual(len(defaults.NEW_READ.findall(added)), sum(defaults.READS.values()))
        named = set(re.findall(r'getenv\("MOONRAY_MODO_(\w+)"\)', added))
        # Not Source Overrides the kit sets from a preference: the session's name, the CL1 pool's multiple, and Double
        # Sided (tools/port_sidedness.py), which follows Render Settings and the materials through each mesh's
        # side_type, its switch only for MoonRay started by hand.
        self.assertEqual(named - {'SESSION', 'CL1_POOL_SCALE', 'SIDEDNESS'}, set(defaults.SWITCHES))

    def test_the_port_tools_write_the_new_reading(self):
        for path in (ROOT / 'tools').glob('port_*.py'):
            text = path.read_text(encoding='utf-8')
            if path.name == 'port_camera_light_lpe.py':
                # Its first form's reading, which it takes out of a tree, is the one left.
                self.assertEqual(len(defaults.OLD_READ.findall(text)), 1)
            else:
                self.assertIsNone(defaults.OLD_READ.search(text), path.name)
        self.assertIn("return !value || value[0] != '0';", (ROOT / 'tools/port_source_switches.py').read_text(encoding='utf-8'))

    def test_the_kit_sets_every_switch(self):
        for on in (True, False):
            with mock.patch.dict(os.environ, {}), mock.patch.object(native, '_switch', lambda key, variable, default=True: on):
                env = native.environment(ROOT)
            for name in defaults.SWITCHES:
                self.assertEqual(env['MOONRAY_MODO_' + name], '1' if on else '0', name)


class OverrideSections(unittest.TestCase):
    def test_the_source_overrides_are_in_two_sections(self):
        # The user, 2026-12-11: "organize the source overrides in their own sections. some of them are additions to
        # moonray, others are core changes to behavior".
        import xml.etree.ElementTree as ET
        root = ET.parse(ROOT / 'kit/MoonRayForModo/preferences.cfg').getroot()
        sheet = next(h for h in root.iter('hash') if h.get('key') == 'MoonRaySourceOverrides:sheet')
        sections, current = {}, None
        for control in sheet.findall('list'):
            if control.get('val') == 'div ':
                current = sections.setdefault(control.find("atom[@type='Label']").text, [])
            else:
                self.assertIsNotNone(current, control.get('val'))
                current.append(control.get('val').split()[1].split('.')[-1])
        self.assertEqual(list(sections), ['Additions to MoonRay', "Changes to MoonRay's behaviour"])
        # 50 until XPU2's OpenQMC sampling went (0.6.4); 51 with Rotation motion keys and the turn's axis (0.6.4); 52 with
        # Linux XPU preview updates (0.6.4, with the XPU scheduling preference); 51 again without Premultiplied OpenEXR
        # alpha, which Render Animation and Export AOVs choose for each save (0.6.4); 52 with Display filters wait for the
        # light; 53 with Lights seen through a lens stay in place.
        self.assertEqual(len(sections['Additions to MoonRay']) + len(sections["Changes to MoonRay's behaviour"]), 53)
        for key in ('roundEdges', 'booleans', 'rainbow', 'tiltShift', 'backplate', 'dielectrics', 'rotationKeys', 'linuxXpuPreviews'):
            self.assertIn(key, sections['Additions to MoonRay'])
        for key in ('openMeshRefraction', 'mirroredMeshes', 'srgbCurve', 'ngonEars', 'rotationAxis', 'settledFilters', 'lensLights'):
            self.assertIn(key, sections["Changes to MoonRay's behaviour"])


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""8-bit textures by the sRGB curve (the Source Override srgb_curve, tools/port_srgb_curve.py): MoonRay's Image Map and
UDIM textures, and XPU2's, turn a filtered 8-bit channel linear by the sRGB curve, as Modo and MoonLightIPR do, unless
MOONRAY_MODO_SRGB_CURVE=0 (MoonRay's power of 2.2). The processing soak's checker beneath an EasyGrad read 200/255 as
0.586 and 60/255 as 0.041 in MoonRay and XPU2 where Modo read 0.577 and 0.045 (2026-12-02). No MoonRay build."""
import importlib.util
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))


def port():
    spec = importlib.util.spec_from_file_location('port_srgb_curve', ROOT / 'tools/port_srgb_curve.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def curve(c):
    """modoEightBitLinear with the switch on, in Python."""
    if not c > 0:
        return 0.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


class SrgbCurve(unittest.TestCase):
    def test_the_curve_reads_the_checker_as_modo_did(self):
        self.assertAlmostEqual(curve(200 / 255), 0.577, delta=0.001)
        self.assertAlmostEqual(curve(60 / 255), 0.0452, places=4)
        # MoonRay's power, which the switch replaces: the soak's numbers.
        self.assertAlmostEqual((200 / 255) ** 2.2, 0.586, places=3)
        self.assertAlmostEqual((60 / 255) ** 2.2, 0.0415, places=4)

    def test_moonray_port_reads_the_switch_on_unless_0(self):
        text = port().HEADER_TEXT
        self.assertIn('std::getenv("MOONRAY_MODO_SRGB_CURVE")', text)
        self.assertIn("return !value || value[0] != '0';", text)
        self.assertIn('value <= 0.04045f ? value * (1.0f / 12.92f) : powf((value + 0.055f) * (1.0f / 1.055f), 2.4f)', text)
        self.assertIn('return powf(value, 2.2f);', text)

    def test_every_moonray_place_is_ported(self):
        module = port()
        # The two places in each of BasicTexture.cc and UdimTexture.cc, and their include.
        self.assertEqual(len(module.BASIC_EDITS), 3)
        self.assertEqual(len(module.UDIM_EDITS), 3)
        for old, new in module.BASIC_EDITS[1:] + module.UDIM_EDITS[1:]:
            self.assertIn('2.2f', old)
            self.assertIn('modoEightBitLinear', new)
        for name in ('BasicTexture.cc', 'UdimTexture.cc'):
            source = module.SHADING / name
            if source.is_file():   # the MoonRay source is not in every checkout
                self.assertIn('modoEightBitLinear', source.read_text(encoding='utf-8'), name)
                self.assertNotIn('powf(tmp[0], 2.2f)', source.read_text(encoding='utf-8'), name)

    def test_xpu2_matches_step_for_step(self):
        core = (ROOT / 'xpu2/interactive/texture_core.h').read_text(encoding='utf-8')
        self.assertIn('if(mode==2)return c<=0.04045f?c*(1.f/12.92f):powf((c+0.055f)*(1.f/1.055f),2.4f);return powf(c,2.2f);',
                      core)
        self.assertIn("const char* v=std::getenv(\"MOONRAY_MODO_SRGB_CURVE\");return !v||v[0]!='0'?2u:1u;", core)
        self.assertNotIn('powf(fmaxf(result.x,0),2.2f)', core)
        self.assertEqual(core.count('eightBitLinear(result.x,b.gamma)'), 2)
        admission = (ROOT / 'xpu2/interactive/map_admission.h').read_text(encoding='utf-8')
        # Every place an 8-bit texture is told to be linearised gives the switch's mode, none a bare 1.
        self.assertEqual(admission.count('tex::eightBitGamma()'), 5)
        self.assertIsNone(re.search(r'eightBit\) \? 1 : 0', admission))
        host = (ROOT / 'xpu2/interactive/host_texture.h').read_text(encoding='utf-8')
        self.assertNotIn('2.2f', host)
        scene = (ROOT / 'xpu2/interactive/cpu_scene.h').read_text(encoding='utf-8')
        self.assertIn('"MOONRAY_MODO_SRGB_CURVE"})k.add(', scene)

    def test_kit_switch(self):
        kit = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
        self.assertIn("    'srgb_curve': (True, bool),", (kit / 'preferences.py').read_text(encoding='utf-8'))
        source = (kit / 'native.py').read_text(encoding='utf-8')
        self.assertIn("env['MOONRAY_MODO_SRGB_CURVE'] = '1' if srgb_curve() else '0'", source)
        self.assertIn("return _switch('srgb_curve', 'MOONRAY_MODO_SRGB_CURVE')", source)
        page = (ROOT / 'kit/MoonRayForModo/preferences.cfg').read_text(encoding='utf-8')
        self.assertIn('cmd moonray.pref.srgbCurve ?', page)
        self.assertIn("lx.bless(switch('srgb_curve'),'moonray.pref.srgbCurve')",
                      (ROOT / 'kit/MoonRayForModo/lxserv/moonray_preferences.py').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()

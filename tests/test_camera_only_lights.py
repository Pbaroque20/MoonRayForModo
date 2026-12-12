# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The MoonRay Source Override "Camera Background seen in MoonRay" (MOONRAY_MODO_CAMERA_ONLY_LIGHTS): MoonRay tests what
a camera ray sees of a light against the light's lobe visibility, so a light seen by the camera alone (every other
visibility off) is never seen. The kit's Camera Background (Color, Image) is such a light, and MoonRay rendered it black
where XPU2 and MoonLightIPR show it (soak render_settings, 2026-12-01). On, a camera ray's own mask bit lets it through
(tools/port_camera_only_lights.py); off, MoonRay as its source has it."""
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

for name in ('modo', 'lx', 'lxifc', 'lxu', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo'
sys.path.insert(0, str(KIT / 'python'))
from moonray_modo import background, native, rdla  # noqa: E402

PBR = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering/pbr'


def text(relative):
    return (ROOT / relative).read_text(encoding='utf-8')


class Switch(unittest.TestCase):
    def test_a_source_override_on_by_default(self):
        self.assertIn("'camera_only_lights': (True, bool)", text('kit/MoonRayForModo/python/moonray_modo/preferences.py'))
        self.assertIn("lx.bless(switch('camera_only_lights'),'moonray.pref.cameraOnlyLights')",
                      text('kit/MoonRayForModo/lxserv/moonray_preferences.py'))
        page = text('kit/MoonRayForModo/preferences.cfg')
        self.assertIn('cmd moonray.pref.cameraOnlyLights ?', page)
        self.assertIn('Camera Background seen in MoonRay', page)
        # In the Source Overrides section, beside the others.
        # In the Source Overrides' Additions to MoonRay section (their order by section since 2026-12-11).
        self.assertLess(page.index('Additions to MoonRay'), page.index('cmd moonray.pref.cameraOnlyLights ?'))
        self.assertLess(page.index('cmd moonray.pref.cameraOnlyLights ?'), page.index("Changes to MoonRay's behaviour"))

    def test_moonray_reads_it_as_it_starts(self):
        for on in (True, False):
            with mock.patch.object(native, 'camera_only_lights', return_value=on):
                self.assertEqual(native.environment(KIT)['MOONRAY_MODO_CAMERA_ONLY_LIGHTS'], '1' if on else '0')
                # A session started with it otherwise is started again.
                self.assertIn(on, native.source_switches())


class Port(unittest.TestCase):
    def setUp(self):
        if not (PBR / 'core/Scene.cc').is_file():
            self.skipTest('no MoonRay source tree here')

    def test_unset_reads_as_on(self):
        header = (PBR / 'core/ModoCameraLights.h').read_text(encoding='utf-8')
        self.assertIn('std::getenv("MOONRAY_MODO_CAMERA_ONLY_LIGHTS")', header)
        self.assertIn("return !value || value[0] != '0';", header)
        # Past every lobe bit (ALL_VISIBLE is 0x7ff): a lighting ray never carries it.
        self.assertIn('sModoCameraRayMask = 1 << 30', header)

    def test_camera_rays_alone_pass_whatever_the_lobes(self):
        scene = (PBR / 'core/Scene.cc').read_text(encoding='utf-8')
        self.assertIn('modoCameraRayMask(rdl2::ALL_VISIBLE)', scene)
        self.assertIn('!modoCameraOnlyLights() && !(rdl2::ALL_VISIBLE & light->getVisibilityMask())', scene)
        util = (PBR / 'light/LightUtil.cc').read_text(encoding='utf-8')
        self.assertIn('&& !(visibilityMask & sModoCameraRayMask)', util)


class Background(unittest.TestCase):
    def test_the_background_is_a_light_seen_by_the_camera_alone(self):
        # What the override is for: the kit's background light, camera on, every lobe off.
        scene = {'environments': [{'kind': 'constant', 'zenith': [.2, .2, .2], 'camera': True}]}
        background.apply(scene, {'mode': 'color', 'color': '#ff0000'})
        added = scene['environments'][-1]
        self.assertTrue(added['camera'])
        self.assertFalse(any(added[k] for k in ('indirect', 'reflection', 'refraction')))
        self.assertFalse(scene['environments'][0]['camera'])


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The MoonRay Source Override "Lights seen through a lens stay in place" (MOONRAY_MODO_LENS_LIGHTS): MoonRay's vector and XPU
modes look for the lights a camera ray sees in front of a surface from the middle of the camera, wherever the ray starts, so
through a real lens, depth of field, an orthographic or stereo camera an area light stood beside its place, and one in front of
a half see-through surface came out at half its brightness. On, from where the ray's path started (tools/port_lens_lights.py), as
MoonRay's scalar mode has it; off, MoonRay as its source has it. XPU2 follows it past a see-through surface, and is right through a
lens either way. tools/check_lens_lights.py renders all of these with a MoonRay built so."""
import importlib.util
import re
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
from moonray_modo import native  # noqa: E402

spec = importlib.util.spec_from_file_location('port_lens_lights', ROOT / 'tools/port_lens_lights.py')
port = importlib.util.module_from_spec(spec)
spec.loader.exec_module(port)


def text(relative):
    return (ROOT / relative).read_text(encoding='utf-8')


class Switch(unittest.TestCase):
    def test_a_source_override_on_by_default(self):
        self.assertIn("'lens_lights': (True, bool)", text('kit/MoonRayForModo/python/moonray_modo/preferences.py'))
        self.assertIn("lx.bless(switch('lens_lights'),'moonray.pref.lensLights')", text('kit/MoonRayForModo/lxserv/moonray_preferences.py'))
        page = text('kit/MoonRayForModo/preferences.cfg')
        self.assertIn('Lights seen through a lens stay in place', page)
        self.assertLess(page.index("Changes to MoonRay's behaviour"), page.index('cmd moonray.pref.lensLights ?'))

    def test_moonray_reads_it_as_it_starts(self):
        for on in (True, False):
            with mock.patch.object(native, 'lens_lights', return_value=on):
                self.assertEqual(native.environment(KIT)['MOONRAY_MODO_LENS_LIGHTS'], '1' if on else '0')
                # A session started with it otherwise is started again.
                self.assertIn(on, native.source_switches())


class Port(unittest.TestCase):
    def test_the_patch_is_what_the_tool_makes(self):
        patch = text('patches/native-windows/features/lens-lights.moonray.patch')
        added = '\n'.join(line[1:] for line in patch.splitlines() if line.startswith('+') and not line.startswith('+++'))
        self.assertIn(port.HEADER_TEXT.strip(), added)
        for name, edits in port.EDITS.items():
            self.assertIn('+++ b/lib/rendering/pbr/' + name, patch)
            for old, new in edits:
                for line in new.splitlines():
                    if line.strip() and line not in old.splitlines():
                        self.assertIn(line, added.splitlines(), name)
        # Of MoonRay's own lines only those that say where the ray starts and how far it looks are other ones.
        gone = [line[1:] for line in patch.splitlines() if line.startswith('-') and not line.startswith('---')]
        self.assertEqual([re.search(r'intersectVisibleLight|getOrigin|Ray_getEnd', line) is not None for line in gone], [True] * 5)

    def test_it_is_in_the_series_with_its_tool(self):
        import json
        series = json.loads(text('patches/native-windows/features/series.json'))['patches']
        entry = [e for e in series if e['patch'] == 'lens-lights.moonray.patch']
        self.assertEqual([(e.get('script'), e.get('switch')) for e in entry], [('tools/port_lens_lights.py', 'MOONRAY_MODO_LENS_LIGHTS')])

    def test_unset_reads_as_on(self):
        self.assertIn('std::getenv("MOONRAY_MODO_LENS_LIGHTS")', port.HEADER_TEXT)
        self.assertIn("return !value || value[0] != '0';", port.HEADER_TEXT)

    def test_the_start_is_the_way_back_from_the_hit(self):
        """The ray's point less its direction times its distance; render space's origin kept to the last bit for a pinhole."""
        made = port.EDITS['integrator/PathIntegratorBundled.ispc'][0][1]
        self.assertIn('Ray_getOrigin(ray) - Ray_getDirection(ray) * modoWay', made)
        self.assertIn('if (lengthSqr(modoStart) > 1e-10f * modoWay * modoWay) {', made)
        self.assertLess(made.index('Vec3f_ctor(0.0f, 0.0f, 0.0f)'), made.index('CPP_modoLensLights() != 0'))

    def test_the_see_through_surfaces_on_the_way_count(self):
        """Each took its share alone of a light before it: the ray that goes on looks from the path's start for the rest, as far as
        what it met, and the same where it met nothing, in both modes' handlers."""
        made = port.EDITS['integrator/PathIntegratorBundled.ispc'][0][1]
        self.assertIn('modoWay = pv.pathDistance + modoWay;', made)
        self.assertIn('Ray_getTime(ray), modoWay, false,', made)
        for name in ('handlers/RayHandlers.cc', 'handlers/XPURayHandlers.cc'):
            made = '\n'.join(new for old, new in port.EDITS[name])
            self.assertIn('if (modoLensLights() && rs->mPathVertex.pathDistance > 0.f) {', made)
            self.assertIn('modoRay.org = rs->mRay.org - rs->mRay.dir * rs->mPathVertex.pathDistance;', made)
            self.assertIn('intersectVisibleLight(modoRay,', made)
            self.assertIn('modoRay.getDirection(), modoRay.getOrigin()', made)


class Xpu2(unittest.TestCase):
    def test_xpu2_follows_it_past_a_see_through_surface(self):
        self.assertIn('(on("MOONRAY_MODO_LENS_LIGHTS")?128u:0u)', text('xpu2/interactive/cpu_scene.h'))
        self.assertIn('missed || (c.modoSwitches & 128u) ? ray.origin : cameraPosition', text('xpu2/interactive/async_integrator.h'))


if __name__ == '__main__':
    unittest.main()

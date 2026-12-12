# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The MoonRay Source Override "Wireframe through Dissolve" (MOONRAY_MODO_WIREFRAME_PRESENCE): MoonRay's vector and XPU
modes wrote a dissolved surface's Wireframe at its whole share of the pixel and what was seen through it added its own,
up to 1.6 through Dissolve 60% (soak outputs, 2026-12-01). On, the surface's Wireframe is weighted by its presence, as
scalar mode has it (tools/port_wireframe_presence.py); off, MoonRay's own way."""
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

PBR = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering/pbr'


def text(relative):
    return (ROOT / relative).read_text(encoding='utf-8')


class Switch(unittest.TestCase):
    def test_a_source_override_on_by_default(self):
        self.assertIn("'wireframe_presence': (True, bool)", text('kit/MoonRayForModo/python/moonray_modo/preferences.py'))
        self.assertIn("lx.bless(switch('wireframe_presence'),'moonray.pref.wireframePresence')",
                      text('kit/MoonRayForModo/lxserv/moonray_preferences.py'))
        page = text('kit/MoonRayForModo/preferences.cfg')
        self.assertIn('cmd moonray.pref.wireframePresence ?', page)
        self.assertIn('Wireframe through Dissolve', page)
        # In the Source Overrides' Additions to MoonRay section (their order by section since 2026-12-11).
        self.assertLess(page.index('Additions to MoonRay'), page.index('cmd moonray.pref.wireframePresence ?'))
        self.assertLess(page.index('cmd moonray.pref.wireframePresence ?'), page.index("Changes to MoonRay's behaviour"))

    def test_moonray_reads_it_as_it_starts(self):
        for on in (True, False):
            with mock.patch.object(native, 'wireframe_presence', return_value=on):
                self.assertEqual(native.environment(KIT)['MOONRAY_MODO_WIREFRAME_PRESENCE'], '1' if on else '0')
                self.assertIn(on, native.source_switches())


class Port(unittest.TestCase):
    def setUp(self):
        if not (PBR / 'handlers/ShadeBundleHandler.cc').is_file():
            self.skipTest('no MoonRay source tree here')

    def test_unset_reads_as_on(self):
        header = (PBR / 'core/ModoWireframePresence.h').read_text(encoding='utf-8')
        self.assertIn('std::getenv("MOONRAY_MODO_WIREFRAME_PRESENCE")', header)
        self.assertIn("return !value || value[0] != '0';", header)

    def test_the_vector_path_weights_the_wireframe_by_presence(self):
        handler = (PBR / 'handlers/ShadeBundleHandler.cc').read_text(encoding='utf-8')
        self.assertIn('if (modoWireframePresence()) {', handler)
        self.assertIn('aovScaleWireframe(*fs.mAovSchema, presence > 0.f ? presence : 0.f, aovs);', handler)
        self.assertLess(handler.index('aovScaleWireframe('), handler.index('aovAddToBundledQueue('))
        aov = (PBR / 'core/Aov.cc').read_text(encoding='utf-8')
        self.assertIn('entry.id() == AOV_SCHEMA_ID_WIREFRAME', aov)


if __name__ == '__main__':
    unittest.main()

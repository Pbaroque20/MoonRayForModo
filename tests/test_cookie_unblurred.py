# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The MoonRay Source Override "Cookie filters and IES lights without blur" (MOONRAY_MODO_COOKIE_UNBLURRED): MoonRay moved
each cookie lookup by a random pair times the blur radius, and drew the pair only for a filter with blur; with none (the
defaults, and every IES profile, which the kit writes as a cookie) the pair was whatever memory held and the light came
out NaN (soak lights, 2026-12-01). On, no blur is no offset (tools/port_cookie_unblurred.py); off, MoonRay's own way."""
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

FILTERS = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering/pbr/lightfilter'


def text(relative):
    return (ROOT / relative).read_text(encoding='utf-8')


class Switch(unittest.TestCase):
    def test_a_source_override_on_by_default(self):
        self.assertIn("'cookie_unblurred': (True, bool)", text('kit/MoonRayForModo/python/moonray_modo/preferences.py'))
        self.assertIn("lx.bless(switch('cookie_unblurred'),'moonray.pref.cookieUnblurred')",
                      text('kit/MoonRayForModo/lxserv/moonray_preferences.py'))
        page = text('kit/MoonRayForModo/preferences.cfg')
        self.assertIn('cmd moonray.pref.cookieUnblurred ?', page)
        self.assertIn('Cookie filters and IES lights without blur', page)
        self.assertLess(page.index('cmd moonray.pref.displacedHardEdges ?'), page.index('cmd moonray.pref.cookieUnblurred ?'))

    def test_moonray_reads_it_as_it_starts(self):
        for on in (True, False):
            with mock.patch.object(native, 'cookie_unblurred', return_value=on):
                self.assertEqual(native.environment(KIT)['MOONRAY_MODO_COOKIE_UNBLURRED'], '1' if on else '0')
                self.assertIn(on, native.source_switches())


class Port(unittest.TestCase):
    def setUp(self):
        if not (FILTERS / 'CookieLightFilter_v2.cc').is_file():
            self.skipTest('no MoonRay source tree here')

    def test_unset_reads_as_on(self):
        header = (FILTERS / 'ModoCookieUnblurred.h').read_text(encoding='utf-8')
        self.assertIn('std::getenv("MOONRAY_MODO_COOKIE_UNBLURRED")', header)
        self.assertIn("return !value || value[0] != '0';", header)

    def test_no_blur_no_offset_in_both_copies(self):
        cc = (FILTERS / 'CookieLightFilter_v2.cc').read_text(encoding='utf-8')
        self.assertIn('Vec2f offset(0.0f, 0.0f);', cc)
        self.assertIn('if (!(modoCookieUnblurred() && filterRadius == 0.f))', cc)
        self.assertIn('CPP_modoCookieUnblurred()', cc)
        ispc = (FILTERS / 'CookieLightFilter_v2.ispc').read_text(encoding='utf-8')
        self.assertIn('Vec2f offset = {0.0f, 0.0f};', ispc)
        self.assertIn('if (!(CPP_modoCookieUnblurred() != 0 && filterRadius == 0.f))', ispc)


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay > Clear Caches (Keep Shaders) and Clear All Caches (the user, 2026-12-16): every folder the kit makes in its
cache folder emptied (cache_folder.clear), the compiled GPU programs (MoonLightIPR's and XPU2's OptiX caches, XPU2's
shader marks) only by Clear All Caches; Diagnostics, backups and anything of the user's own left as they are."""
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import cache_folder  # noqa: E402

DATA = ('Scenes', 'Geometry', 'Textures', 'Rhea', 'Booleans', 'EnvLightBakes', 'xpu2-geometry')
PROGRAMS = ('OptixCache', 'xpu2-optix-cache', 'xpu2-shaders')
KEPT = ('Diagnostics', 'backups', 'mine')


class ClearCaches(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.base = pathlib.Path(held.name) / 'MoonRayForModo'
        for name in DATA + PROGRAMS + KEPT:
            (self.base / name).mkdir(parents=True)
            (self.base / name / 'a.bin').write_bytes(b'x' * 10)
        (self.base / 'xpu2-shaders.took').write_text('900', encoding='utf-8')
        patches = [mock.patch.dict(cache_folder._HELD, {'root': self.base}, clear=True),
                   mock.patch.dict(os.environ, {'LOCALAPPDATA': held.name}),
                   mock.patch.object(cache_folder, 'rhea_flush', lambda kind='memory': None)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def there(self, name):
        return (self.base / name).exists()

    def test_keep_shaders(self):
        removed, freed, left = cache_folder.clear()
        self.assertEqual((removed, left), (len(DATA), 0))
        for name in DATA:
            self.assertFalse(self.there(name), name)
        for name in PROGRAMS + KEPT + ('xpu2-shaders.took',):
            self.assertTrue(self.there(name), name)

    def test_all(self):
        removed, freed, left = cache_folder.clear(programs=True)
        self.assertEqual((removed, left), (len(DATA) + len(PROGRAMS) + 1, 0))
        for name in DATA + PROGRAMS + ('xpu2-shaders.took',):
            self.assertFalse(self.there(name), name)
        for name in KEPT:
            self.assertTrue(self.there(name), name)

    def test_in_system_preferences(self):
        # On the MoonRay page of Modo's System Preferences (the user, 2026-12-16), not in the MoonRay menu.
        prefs = (ROOT / 'kit/MoonRayForModo/preferences.cfg').read_text(encoding='utf-8')
        self.assertIn('<list type="Control" val="cmd moonray.cache.clear">', prefs)
        self.assertIn('<list type="Control" val="cmd moonray.cache.clearAll">', prefs)
        self.assertIn('val="sub MoonRayCaches:sheet"', prefs)
        self.assertNotIn('moonray.cache.clear', (ROOT / 'kit/MoonRayForModo/layout.cfg').read_text(encoding='utf-8'))
        commands = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_commands.py').read_text(encoding='utf-8')
        self.assertIn("lx.bless(cache_command(False),'moonray.cache.clear')", commands)
        self.assertIn("lx.bless(cache_command(True),'moonray.cache.clearAll')", commands)


if __name__ == '__main__':
    unittest.main()

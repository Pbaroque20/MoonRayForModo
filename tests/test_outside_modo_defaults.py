# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A scene's own frame, rate and time are read before Modo is asked. dict.get(key, default) works its default out
whatever the dict holds, so get('frame', <Modo's time>) asked Modo even for a scene that named its frame, and outside
Modo (the wiring test, 2026-12-03: every render setting and MoonRay item read as an error) it failed. The Alembic
import, which reads Modo's scene, leaves the meshes as given outside Modo."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
EAGER = re.compile(r"\.get\([^)]*(?:modo\.|lx\.service)")


class OutsideModoDefaults(unittest.TestCase):
    def test_no_default_asks_modo_before_the_scene(self):
        for path in KIT.glob('*.py'):
            for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
                self.assertIsNone(EAGER.search(line), '%s:%d %s' % (path.name, number, line.strip()))

    def test_alembic_import_leaves_meshes_outside_modo(self):
        text = (KIT / 'extra_geometry.py').read_text(encoding='utf-8')
        self.assertIn("if not hasattr(modo,'Scene'):return meshes", text)


if __name__ == '__main__':
    unittest.main()

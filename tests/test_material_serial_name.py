# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Assign MoonRay Material (M) names (the user, 2026-12-03): the group's default name is the material's kind
(DwaBaseMaterial), numbered in brackets only once that is taken (DwaBaseMaterial (2)); a name typed that is taken goes on
as Brick (2), Brick (3)... (materials.serial_name). The material item in the group is dwa_material.
Run outside Modo."""
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for _m in ('lx', 'lxu', 'lxifc', 'modo'):
    sys.modules.setdefault(_m, types.ModuleType(_m))
from moonray_modo.materials import serial_name  # noqa: E402


class SerialName(unittest.TestCase):
    def test_a_default_name_is_the_kind_numbered_once_taken(self):
        self.assertEqual(serial_name('DwaBaseMaterial', set()), 'DwaBaseMaterial')
        self.assertEqual(serial_name('DwaBaseMaterial', {'DwaBaseMaterial'}), 'DwaBaseMaterial (2)')

    def test_the_material_item_made_by_m_is_dwa_material(self):
        text = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/materials.py').read_text(encoding='utf-8')
        self.assertIn("material.name='dwa_material' if name else shader", text)

    def test_a_free_name_typed_is_kept(self):
        self.assertEqual(serial_name('Brick', {'Stone'}), 'Brick')

    def test_a_taken_name_goes_on_in_brackets(self):
        self.assertEqual(serial_name('Brick', {'Brick'}), 'Brick (2)')
        self.assertEqual(serial_name('Brick', {'Brick', 'Brick (2)'}), 'Brick (3)')

    def test_a_numbered_name_continues_its_series(self):
        self.assertEqual(serial_name('Brick (2)', {'Brick', 'Brick (2)'}), 'Brick (3)')


if __name__ == '__main__':
    unittest.main()

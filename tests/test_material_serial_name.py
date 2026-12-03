"""Assign MoonRay Material (M) names (the user, 2026-12-03): the default name is the material's kind numbered in brackets
(DwaBaseMaterial (1), (2)...), and a name typed that is taken goes on as Brick (2), Brick (3)... (materials.serial_name).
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
    def test_a_default_name_is_numbered_from_one(self):
        self.assertEqual(serial_name('DwaBaseMaterial', set(), True), 'DwaBaseMaterial (1)')
        self.assertEqual(serial_name('DwaBaseMaterial', {'DwaBaseMaterial (1)'}, True), 'DwaBaseMaterial (2)')

    def test_a_free_name_typed_is_kept(self):
        self.assertEqual(serial_name('Brick', {'Stone'}), 'Brick')

    def test_a_taken_name_goes_on_in_brackets(self):
        self.assertEqual(serial_name('Brick', {'Brick'}), 'Brick (2)')
        self.assertEqual(serial_name('Brick', {'Brick', 'Brick (2)'}), 'Brick (3)')

    def test_a_numbered_name_continues_its_series(self):
        self.assertEqual(serial_name('Brick (2)', {'Brick', 'Brick (2)'}), 'Brick (3)')


if __name__ == '__main__':
    unittest.main()

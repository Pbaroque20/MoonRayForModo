# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A VDB shape whose file is missing is left out of the scene every engine is given (entities.checked), with the "File not
found" notice where its file is read (entities.located). A report, 2026-12-07: XPU2 refused the whole scene for it and
gave it to MoonRay XPU, where MoonRay itself draws nothing for the shape and renders the rest."""
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for name in ('lx', 'lxu', 'lxifc', 'modo', 'lxu.command', 'lxu.select', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
from moonray_modo import entities  # noqa: E402


def vdb(model):
    return {'class': 'VdbGeometry', 'name': 'Smoke', 'identity': 'smoke', 'parameters': {'model': model}}


class MissingVdb(unittest.TestCase):
    def test_a_missing_file_leaves_the_shape_out(self):
        kept = entities.checked({'entities': [vdb('C:/nowhere/smoke.vdb')]})
        self.assertEqual(kept, [])

    def test_no_file_chosen_leaves_it_out(self):
        self.assertEqual(entities.checked({'entities': [vdb('')]}), [])

    def test_a_file_that_is_there_is_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'smoke.vdb'
            path.write_bytes(b'\0')
            kept = entities.checked({'entities': [vdb(str(path))]})
            self.assertEqual(len(kept), 1)

    def test_the_file_not_found_notice(self):
        warnings = []
        entities.located(vdb('C:/nowhere/smoke.vdb'), None, warnings)
        self.assertTrue(any('File not found' in line and 'Smoke' in line for line in warnings), warnings)


if __name__ == '__main__':
    unittest.main()

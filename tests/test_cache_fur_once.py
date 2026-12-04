# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Fur read with Modo's evaluated geometry is there once: the render cache can give an item's fur as straight pieces (as
wide at the tip as at the root) beside the fur the kit grows into a file for it, and with both the geometry soak's 0.35 m
fur rendered twice (round 54). host.without_cache_fur lets the cache's strands of such an item go, and keeps the rest."""
import ast
import unittest
from pathlib import Path

HOST = Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python/moonray_modo/host.py'


def function():
    tree = ast.parse(HOST.read_text(encoding='utf-8'))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'without_cache_fur')
    space = {}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(HOST), 'exec'), space)
    return space['without_cache_fur']


class CacheFurOnce(unittest.TestCase):
    def test_the_cache_copy_of_grown_fur_goes(self):
        found = [
            {'kind': 'curves', 'identity': 'mesh495|-1|mat|extra|0', 'source_item': 'mesh495'},
            {'kind': 'curves', 'identity': 'mesh495|fur|furMaterial501|curves|fur_obj', 'source_item': 'mesh495', 'fur_file': 'a.mfc'},
            {'kind': 'curves', 'identity': 'mesh426|-1|mat|extra|0', 'source_item': 'mesh426'},   # hair: no grown fur
            {'kind': 'points', 'identity': 'mesh495|-1|mat|extra|1', 'source_item': 'mesh495'},   # particles kept
        ]
        kept = function()(found)
        self.assertEqual([e['identity'] for e in kept],
                         ['mesh495|fur|furMaterial501|curves|fur_obj', 'mesh426|-1|mat|extra|0', 'mesh495|-1|mat|extra|1'])

    def test_nothing_grown_nothing_dropped(self):
        found = [{'kind': 'curves', 'identity': 'mesh1|-1|mat|extra|0', 'source_item': 'mesh1'}]
        self.assertEqual(function()(found), found)


if __name__ == '__main__':
    unittest.main()

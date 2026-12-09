# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A node made of an image that is a UDIM set, baked for MoonLightIPR tile by tile; UDIM paths written as MoonRay's Windows
port finds their tiles. The user, 2026-12-09: an albedo_luminance OpMap over a 14-tile set "messing up the texture
placement" (every tile was tile 1001's, and that missing: magenta)."""
import os
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import graph_bake, rdla

GRAPH = {'version': 1, 'root': 'm', 'overrides': [], 'nodes': {
    'img': {'type': 'image', 'parameters': {'file': 'C:/tex/albedo.<UDIM>.png'}, 'inputs': {}},
    'lum': {'type': 'OpMap', 'parameters': {'operation': 8, 'op2': [0.2126, 0.7152, 0.0722]}, 'inputs': {'op1': 'img'}},
    'm': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'albedo': 'lum'}}}}


class UdimBakes(unittest.TestCase):
    def test_an_opmap_of_an_image_is_that_image_changed(self):
        self.assertEqual(graph_bake.single_image(GRAPH, 'lum'), 'img')
        self.assertTrue(graph_bake.reads_udim(GRAPH, 'lum'))

    def test_each_tile_is_baked_over_its_own_uvs(self):
        made = graph_bake.scene(GRAPH, 'lum', 'img', None, None, (2, 1))
        mesh = made['meshes'][0]
        self.assertEqual(mesh['uvs'], [[2.0, 1.0], [3.0, 1.0], [3.0, 2.0], [2.0, 2.0]])
        self.assertTrue(all(uvs == mesh['uvs'] for uvs in mesh['uv_sets'].values()))
        # The square itself stays where the camera sees it.
        self.assertEqual(mesh['vertices'][2], [1.0, 1.0, 0.0])

    def test_tiles_are_keyed_apart_and_laid_on_as_a_set(self):
        tiles = {1001: Path('a.1001.png'), 1002: Path('a.1002.png'), 1012: Path('a.1012.png')}
        offsets = []

        def bake(graph, identity, runtime, tile, region=None, offset=None):
            offsets.append(offset)
            return Path(__file__)

        with mock.patch.object(graph_bake, 'udim_tiles', return_value=tiles), mock.patch.object(graph_bake, 'bake', bake), \
                mock.patch.object(graph_bake, 'folder', return_value=Path(self.id().replace('.', '_'))), \
                mock.patch('os.link'), mock.patch('shutil.copyfile'):
            out = graph_bake.bake_udim(GRAPH, 'lum', 'runtime', 'img')
        self.assertEqual(offsets, [(0, 0), (1, 0), (1, 1)])
        self.assertTrue(str(out).endswith('.<UDIM>.exr'))

    @unittest.skipUnless(os.name == 'nt', 'Windows paths')
    def test_a_udim_path_is_written_with_windows_separators(self):
        self.assertEqual(rdla.string('C:/a b/tile.<UDIM>.tx'), '"C:\\\\a b\\\\tile.<UDIM>.tx"')
        self.assertEqual(rdla.string('C:/a/tile.1001.tx'), '"C:/a/tile.1001.tx"')


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""USD Preview Surface's textures in MoonLightIPR (usd_texture): a UsdUVTexture read by the surface's UVs is its image,
not a 512-pixel bake, and one wired to the surface's normal with scale 2 and bias -1 is a normal map. The wiring audit,
2026-12-07: every UsdUVTexture was baked, and the normal was left out."""
import sys
import types
import unittest
from pathlib import Path

for name in ('modo', 'lx', 'lxifc', 'lxu', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import moonlightipr_materials as mm  # noqa: E402


def graph(key, texture, varname='st'):
    return {'version': 1, 'root': 'out', 'nodes': {
        'out': {'type': 'UsdPreviewSurface', 'parameters': {}, 'inputs': {key: 'tex'}},
        'tex': {'type': 'UsdUVTexture', 'parameters': dict({'file': 'C:/nowhere/map.png'}, **texture), 'inputs': {'st': 'uv'}},
        'uv': {'type': 'UsdPrimvarReader_float2', 'parameters': {'varname': varname}, 'inputs': {}}}}


def layers(g):
    notes = []
    return mm.graph_layers({'node_graph': g, 'native_parameters': {}}, notes.append), notes


class UsdTextures(unittest.TestCase):
    def test_a_colour_texture_is_its_image(self):
        made, _ = layers(graph('diffuseColor', {'wrapS': 3, 'wrapT': 1, 'sourceColorSpace': 1}))
        self.assertEqual(len(made), 1)
        self.assertEqual((made[0]['path'], made[0]['effect'], made[0]['tile_u'], made[0]['tile_v'], made[0]['srgb']),
                         ('C:/nowhere/map.png', 'diffCol', 'mirror', 'edge', True))

    def test_a_decoded_normal_is_a_normal_map(self):
        made, notes = layers(graph('normal', {'scale': [2, 2, 2, 1], 'bias': [-1, -1, -1, 0]}))
        self.assertEqual([(layer['effect'], layer['path'], layer['srgb']) for layer in made], [('normal', 'C:/nowhere/map.png', False)])
        self.assertFalse(notes)

    def test_a_normal_not_decoded_is_named(self):
        made, notes = layers(graph('normal', {}))
        self.assertEqual(made, [])
        self.assertTrue(notes)

    def test_other_coordinates_are_left_to_the_bake(self):
        self.assertIsInstance(mm.graph_image(graph('diffuseColor', {}, varname='other')['nodes']['tex'], graph('diffuseColor', {}, varname='other')), str)
        g = graph('diffuseColor', {'scale': [0.5, 0.5, 0.5, 1]})
        self.assertEqual(mm.graph_image(g['nodes']['tex'], g), 'a USD texture scaled or biased')


if __name__ == '__main__':
    unittest.main()

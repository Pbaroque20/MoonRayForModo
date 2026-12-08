# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay's UsdPrimvarReader nodes and AttributeMap (a primitive attribute) in MoonLightIPR: drawn as the mesh's vertex
map of that name, as a Modo Weight Map Texture (one number) or an RGB Vertex Map (three) is; AttributeMap's Color
multiplies it. The wiring audit, 2026-12-07: they were left out."""
import sys
import types
import unittest
from pathlib import Path

for name in ('modo', 'lx', 'lxifc', 'lxu', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import moonlightipr_materials as mm, moonlightipr_scene as scene  # noqa: E402
from moonray_modo.shader_tree_masks import RGB_SUFFIX  # noqa: E402


def wired(node, key='albedo'):
    graph = {'version': 1, 'root': 'out', 'nodes': {
        'out': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {key: 'read'}}, 'read': node}}
    return mm.graph_layers({'node_graph': graph, 'native_parameters': {}}, lambda what: None)


class Layers(unittest.TestCase):
    def test_a_float_primvar_is_a_weight_row(self):
        layers = wired({'type': 'UsdPrimvarReader_float', 'parameters': {'varname': 'dirt'}, 'inputs': {}}, 'roughness')
        self.assertEqual(len(layers), 1)
        self.assertEqual((layers[0]['effect'], layers[0]['gradient']['input'], layers[0]['gradient']['vmap']), ('rough', '@vmap', 'dirt'))

    def test_a_vector_primvar_is_three_rows_added(self):
        layers = mm.colour_map_rows(wired({'type': 'UsdPrimvarReader_float3', 'parameters': {'varname': 'paint'}, 'inputs': {}}))
        self.assertEqual([layer['gradient']['vmap'] for layer in layers], ['paint' + RGB_SUFFIX + str(i) for i in range(3)])
        self.assertEqual([layer.get('blend') for layer in layers], ['normal', 'add', 'add'])

    def test_an_attribute_map_is_tinted_by_its_colour(self):
        layers = mm.colour_map_rows(wired({'type': 'AttributeMap', 'parameters': {'primitive_attribute_name': 'Cd', 'color': [0.5, 1.0, 2.0]},
                                           'inputs': {}}))
        self.assertEqual([layer['gradient']['colors'][1] for layer in layers], [[0.5, 0, 0], [0, 1.0, 0], [0, 0, 2.0]])

    def test_an_attribute_maps_float(self):
        layer = mm.attribute_layer({'type': 'AttributeMap', 'parameters': {'primitive_attribute_name': 'wear', 'primitive_attribute_type': 0}})
        self.assertEqual(layer['gradient']['input'], '@vmap')

    def test_the_surfaces_own_values_are_not_maps(self):
        self.assertIsNone(mm.attribute_layer({'type': 'UsdPrimvarReader_float3', 'parameters': {'varname': 'P'}}))
        self.assertIsNone(mm.attribute_layer({'type': 'AttributeMap', 'parameters': {'map_type': 1}}))


class Weights(unittest.TestCase):
    def test_a_vector_maps_channel_is_read_as_a_weight(self):
        mesh = {'faces': [[0, 1, 2]], 'point_attributes': {'paint': {'kind': 'vec3', 'values': [[0.1, 0.2, 0.3], [0.4, 0.5, 0.6], [0.7, 0.8, 0.9]]}}}
        available = {}
        scene.with_weights(mesh, available, ['@vmap:paint' + RGB_SUFFIX + '1'])
        self.assertEqual([round(v[0], 5) for v in available['@vmap:paint' + RGB_SUFFIX + '1']], [0.2, 0.5, 0.8])


if __name__ == '__main__':
    unittest.main()

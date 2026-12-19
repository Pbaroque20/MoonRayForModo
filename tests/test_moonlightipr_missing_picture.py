# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A material graph's image node whose picture is not on this machine, in MoonLightIPR: the node's Default, as MoonRay
and XPU2 show it (nodes.py writes a ConstantColorMap of it), and a notice. The tyre's brake disc, 2026-12-18: its
picture on a drive this machine has not; black (the node's Default) in MoonRay and XPU2, and the metal's own white in
MoonLightIPR, which left the picture out."""
import sys
import types
import unittest
from pathlib import Path

for name in ('modo', 'lx', 'lxifc', 'lxu', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import moonlightipr_materials as mm  # noqa: E402

GONE = 'X:/nowhere/at/all/brakes_02.jpg'


def material(parameters):
    graph = {'version': 1, 'root': 'out', 'nodes': {
        'out': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'albedo': 'img'}},
        'img': {'type': 'image', 'parameters': dict({'file': GONE}, **parameters), 'inputs': {}}}}
    return {'native_shader': 'DwaBaseMaterial', 'native_parameters': {}, 'node_graph': graph}


def plain(albedo):
    """The same material with its colour set, no picture."""
    graph = {'version': 1, 'root': 'out', 'nodes': {'out': {'type': 'DwaBaseMaterial', 'parameters': {'albedo': albedo}, 'inputs': {}}}}
    return {'native_shader': 'DwaBaseMaterial', 'native_parameters': {'albedo': albedo}, 'node_graph': graph}


def packed(given):
    compiler = mm.Compiler()
    record = compiler.material(given, 'brakes')
    return record, compiler.layers, compiler.warnings()


class MissingPicture(unittest.TestCase):
    def test_the_node_default_stands_in(self):
        record, layers, warnings = packed(material({'default': [0.2, 0.3, 0.4]}))
        # Packed as the material with that colour and no picture: no layer, no texture.
        self.assertEqual((record, layers), packed(plain([0.2, 0.3, 0.4]))[:2])
        self.assertNotEqual(record, packed(material({'default': [0.9, 0.9, 0.9]}))[0])
        self.assertTrue(any("image node's Default" in w and 'brakes_02.jpg' in w for w in warnings), warnings)
        self.assertFalse(any('could not be read' in w for w in warnings), warnings)

    def test_black_where_the_node_sets_none(self):
        # The image node's own Default is black (its schema), as MoonRay writes it.
        self.assertEqual(packed(material({}))[:2], packed(plain([0.0, 0.0, 0.0]))[:2])

    def test_a_scalar_default_is_grey(self):
        self.assertEqual(packed(material({'default': 0.5}))[:2], packed(plain([0.5, 0.5, 0.5]))[:2])

    def test_a_picture_that_is_there_stays_a_picture(self):
        layer = mm.graph_image({'type': 'image', 'parameters': {'file': __file__}, 'inputs': {}})
        self.assertEqual(layer['kind'], 'imageMap')
        self.assertEqual(layer['node_default'], [0.0, 0.0, 0.0])
        self.assertFalse(mm._missing_picture(layer))
        self.assertTrue(mm._missing_picture(dict(layer, path=GONE)))
        # A Shader Tree image layer (no image node) is not swapped: it keeps its own handling.
        self.assertFalse(mm._missing_picture({'kind': 'imageMap', 'path': GONE}))


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A Normal Map node reads its image as linear data unless its Linear switch is off (the user, 2026-12-01: normal maps
left sRGB gave black outlines at grazing angles; Modo asks to make a texture linear when it is set to Normal)."""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import nodes  # noqa: E402


def graph(linear=None, through=False):
    normal = {'type': 'normalmap', 'parameters': {}, 'inputs': {'in': 'flip' if through else 'img'}}
    if linear is not None:
        normal['parameters']['linear'] = linear
    g = {'version': 1, 'root': 'surface',
         'nodes': {'img': {'type': 'image', 'parameters': {'file': 'normal.png', 'srgb': True}, 'inputs': {}},
                   'nm': normal,
                   'surface': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'input_normal': 'nm'}}}}
    if through:
        g['nodes']['flip'] = {'type': 'multiply', 'parameters': {'in2': [1, -1, 1]}, 'inputs': {'in1': 'img'}}
    return g


class NormalMapLinear(unittest.TestCase):
    def test_linear_by_default(self):
        image = nodes.effective(graph())['nodes']['img']['parameters']
        self.assertEqual((image['srgb'], image['color_space']), (False, 'raw'))

    def test_through_a_pointwise_node(self):
        image = nodes.effective(graph(through=True))['nodes']['img']['parameters']
        self.assertFalse(image['srgb'])

    def test_off_leaves_the_image_as_its_node_reads_it(self):
        image = nodes.effective(graph(linear=False))['nodes']['img']['parameters']
        self.assertTrue(image['srgb'])
        self.assertNotIn('color_space', image)

    def test_the_switch_is_offered_on(self):
        self.assertEqual(nodes.MAPS['normalmap']['linear'], ('Bool', True))

    def test_the_saved_graph_is_unchanged(self):
        g = graph()
        nodes.effective(g)
        self.assertTrue(g['nodes']['img']['parameters']['srgb'])


if __name__ == '__main__':
    unittest.main()

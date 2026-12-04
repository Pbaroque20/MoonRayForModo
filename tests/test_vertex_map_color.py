# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's Vertex Map Texture with Color on reads its map as an RGB map, the colour itself (Modo's render of the
processing suite, 2026-12-02: a weight map so read draws black). MoonRay is given the RGB attribute; MoonLightIPR three
rows, one a channel, added. No Modo."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import gradients, moonlightipr_materials, procedurals  # noqa: E402


def read(**values):
    defaults = dict(vmap='Paint', bias=.5, gain=.5, value1=0.0, value2=1.0, alpha1=1.0, alpha2=1.0, color=0)
    defaults.update(values)
    return (None, lambda layer, name, default=None: defaults.get(name, default), lambda layer, name, default=None: default)


class VertexMapColor(unittest.TestCase):
    def test_off_is_a_weight(self):
        self.assertEqual(procedurals.vertex_map(*read(), True)['input'], '@vmap')

    def test_on_reads_the_colour(self):
        data = procedurals.vertex_map(*read(color=1), True)
        self.assertEqual((data['input'], data['vmap']), ('@vmapcolor', 'Paint'))

    def test_moonray_gets_the_rgb_attribute(self):
        made = []

        def node(kind, attributes):
            made.append((kind, attributes))
            return kind + str(len(made))
        gradients.emit(procedurals.vertex_map(*read(color=1), True), {}, node, lambda value: str(value))
        self.assertEqual([kind for kind, _ in made], ['AttributeMap'])
        self.assertEqual(made[0][1]['primitive_attribute_type'], '3')
        self.assertEqual(made[0][1]['primitive_attribute_name'], '"Paint"')

    def test_moonlightipr_three_rows_added(self):
        layer = {'kind': 'gradient', 'effect': 'diffColor', 'blend': 'normal', 'opacity': 1.0,
                 'gradient': procedurals.vertex_map(*read(color=1), True)}
        rows = moonlightipr_materials.colour_map_rows([layer])
        self.assertEqual([row['gradient']['vmap'] for row in rows], ['Paint@rgb0', 'Paint@rgb1', 'Paint@rgb2'])
        self.assertEqual([row['blend'] for row in rows], ['normal', 'add', 'add'])
        self.assertEqual(rows[1]['gradient']['colors'][1], [0.0, 1.0, 0.0])
        other = {'kind': 'constant', 'effect': 'diffColor'}
        self.assertEqual(moonlightipr_materials.colour_map_rows([other]), [other])


if __name__ == '__main__':
    unittest.main()

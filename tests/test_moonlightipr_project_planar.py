# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay's ProjectPlanarMap feeding an image, in MoonLightIPR: the image laid on by the kit's planar projection about
the map's projector (its x + .5 and y + .5, as ProjectPlanarMap's o2uv), its place from its matrix or its translate,
rotate and scale; one placed by a projector item is named as not followed."""
import math
import sys
import types
import unittest
from pathlib import Path

for name in ('modo', 'lx', 'lxifc', 'lxu', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import moonlightipr_materials as mm, nodes  # noqa: E402


def graph(params):
    return {'version': 1, 'root': 'out', 'nodes': {
        'out': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'albedo': 'img'}},
        'img': {'type': 'image', 'parameters': {'file': 'C:/nowhere/checker.png'}, 'inputs': {'texcoord': 'proj'}},
        'proj': {'type': 'ProjectPlanarMap', 'parameters': params, 'inputs': {}}}}


class ProjectPlanar(unittest.TestCase):
    def test_trs_places_the_projector(self):
        matrix = nodes.project_matrix({'projection_mode': 2, 'translate': [1, 2, 3], 'rotate': [0, 0, 90], 'scale': [2, 2, 2]})
        # Scaled by 2, turned 90 degrees about Z, moved to (1, 2, 3): its X axis along world Y, twice as long.
        self.assertAlmostEqual(matrix[0], 0.0, places=6)
        self.assertAlmostEqual(matrix[1], 2.0, places=6)
        self.assertEqual(matrix[12:15], [1.0, 2.0, 3.0])

    def test_the_image_is_laid_by_the_projection(self):
        g = graph({'projection_mode': 2, 'translate': [0, 0, 0], 'rotate': [0, 0, 0], 'scale': [1, 1, 1]})
        layer = mm.graph_image(g['nodes']['img'], g)
        self.assertIsInstance(layer, dict)
        placed = nodes.project_descriptor(g['nodes']['proj'])
        self.assertEqual(layer['coordinate_key'], placed['coordinate_key'])
        self.assertEqual(placed['projection'], 'planar')
        self.assertIn(placed['coordinate_key'], [d['coordinate_key'] for d in nodes.descriptors(g)])

    def test_a_projector_item_is_named(self):
        g = graph({'projection_mode': 0})
        self.assertEqual(mm.graph_image(g['nodes']['img'], g), 'a planar projection placed by a projector item')


if __name__ == '__main__':
    unittest.main()

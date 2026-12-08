# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay's ProjectCylindricalMap and ProjectSphericalMap feeding an image (an image node's texcoord, or an ImageMap's
input_texture_coordinates), in MoonLightIPR: laid on by the kit's cylindrical or spherical projection about the node's
projector, turned so each point gets MoonRay's coordinates. The wiring audit, 2026-12-07: they were left out."""
import math
import random
import sys
import types
import unittest
from pathlib import Path

for name in ('modo', 'lx', 'lxifc', 'lxu', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import coordinates, moonlightipr_materials as mm, nodes  # noqa: E402

PLACE = {'projection_mode': 2, 'translate': [1, 2, 3], 'rotate': [10, 20, 30], 'scale': [1, 2, 1]}
IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def moonray(kind, point):
    """ProjectCylindricalMap's cylinderProjection and ProjectSphericalMap's sphereProjection, in the projector's space."""
    x, y, z = point
    theta = 0.5 * math.acos(max(-1.0, min(1.0, x / math.hypot(x, z)))) / math.pi
    u = 1.0 - theta if z >= 0 else theta
    if kind == 'ProjectCylindricalMap':
        return u, y + 0.5
    return u, math.acos(y / math.sqrt(x * x + y * y + z * z)) / math.pi


def graph(kind, params, image='image'):
    img = {'type': 'image', 'parameters': {'file': 'C:/nowhere/checker.png'}, 'inputs': {'texcoord': 'proj'}} if image == 'image' else \
        {'type': 'ImageMap', 'parameters': {'texture': 'C:/nowhere/checker.png', 'texture_coordinates': 2},
         'inputs': {'input_texture_coordinates': 'proj'}}
    return {'version': 1, 'root': 'out', 'nodes': {
        'out': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'albedo': 'img'}},
        'img': img, 'proj': {'type': kind, 'parameters': params, 'inputs': {}}}}


class Coordinates(unittest.TestCase):
    def test_each_point_gets_moonrays_coordinates(self):
        random.seed(7)
        for kind in ('ProjectCylindricalMap', 'ProjectSphericalMap'):
            placed = nodes.project_descriptor({'type': kind, 'parameters': PLACE})
            matrix = nodes.project_matrix(PLACE)
            for _ in range(100):
                local = [random.uniform(-1, 1) for _ in range(3)]
                u, v = coordinates.face(placed, [coordinates.transform(local, matrix)], [], IDENTITY)[0]
                want_u, want_v = moonray(kind, local)
                off = abs(u - want_u) % 1.0
                self.assertLess(min(off, 1.0 - off), 1e-9, (kind, local))
                self.assertAlmostEqual(v, want_v, places=9, msg=(kind, local))


class Images(unittest.TestCase):
    def test_an_image_node_is_laid_by_the_cylinder_black_above_and_below(self):
        g = graph('ProjectCylindricalMap', PLACE)
        layer = mm.graph_image(g['nodes']['img'], g)
        placed = nodes.project_descriptor(g['nodes']['proj'])
        self.assertEqual(placed['projection'], 'cylindrical')
        self.assertEqual(layer['coordinate_key'], placed['coordinate_key'])
        self.assertEqual(layer['tile_v'], 'reset')
        self.assertNotEqual(layer['tile_u'], 'reset')
        self.assertIn(placed['coordinate_key'], [d['coordinate_key'] for d in nodes.descriptors(g)])

    def test_a_cylinder_not_black_outside_keeps_the_images_edges(self):
        g = graph('ProjectCylindricalMap', dict(PLACE, black_outside_projection=False))
        self.assertEqual(mm.graph_image(g['nodes']['img'], g)['tile_v'], 'repeat')

    def test_an_imagemap_reads_a_sphere_through_its_input_coordinates(self):
        g = graph('ProjectSphericalMap', PLACE, image='ImageMap')
        layer = mm.graph_image(g['nodes']['img'], g)
        self.assertEqual(layer['coordinate_key'], nodes.project_descriptor(g['nodes']['proj'])['coordinate_key'])

    def test_an_imagemap_with_other_input_coordinates_is_named(self):
        g = graph('ProjectSphericalMap', PLACE, image='ImageMap')
        g['nodes']['proj']['type'] = 'UVTransformMap'
        self.assertEqual(mm.graph_image(g['nodes']['img'], g), 'an ImageMap whose texture coordinates are worked out by nodes')

    def test_a_projector_item_is_named(self):
        g = graph('ProjectSphericalMap', {'projection_mode': 0})
        self.assertEqual(mm.graph_image(g['nodes']['img'], g), 'a spherical projection placed by a projector item')

    def test_a_planar_black_outside_is_black_both_ways(self):
        g = graph('ProjectPlanarMap', dict(PLACE, black_outside_projection=True))
        layer = mm.graph_image(g['nodes']['img'], g)
        self.assertEqual((layer['tile_u'], layer['tile_v']), ('reset', 'reset'))


if __name__ == '__main__':
    unittest.main()

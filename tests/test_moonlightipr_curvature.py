# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay's CurvatureMap in MoonLightIPR (curvature): 2H + K at each vertex, MoonRay's area ratio - 1 for a patch pushed
one unit along its normals, made convex, concave, composite or all three as the map's settings say, and drawn as a
vertex map. The wiring audit, 2026-12-07: a CurvatureMap was left out."""
import math
import sys
import types
import unittest
from pathlib import Path

for name in ('modo', 'lx', 'lxifc', 'lxu', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import curvature, moonlightipr_materials as mm, moonlightipr_scene as scene  # noqa: E402
from moonray_modo.shader_tree_masks import RGB_SUFFIX  # noqa: E402


def sphere(radius, rings=24, segments=48, inward=False):
    """A UV sphere, its faces wound outward (or inward)."""
    vertices = [[0.0, radius, 0.0]]
    for ring in range(1, rings):
        theta = math.pi * ring / rings
        for seg in range(segments):
            phi = 2 * math.pi * seg / segments
            vertices.append([radius * math.sin(theta) * math.cos(phi), radius * math.cos(theta), radius * math.sin(theta) * math.sin(phi)])
    vertices.append([0.0, -radius, 0.0])
    last = len(vertices) - 1
    at = lambda ring, seg: 1 + (ring - 1) * segments + seg % segments  # noqa: E731
    faces = [[0, at(1, s + 1), at(1, s)] for s in range(segments)]
    for ring in range(1, rings - 1):
        faces += [[at(ring, s), at(ring, s + 1), at(ring + 1, s + 1), at(ring + 1, s)] for s in range(segments)]
    faces += [[last, at(rings - 1, s), at(rings - 1, s + 1)] for s in range(segments)]
    return vertices, [list(reversed(f)) for f in faces] if inward else faces


class Bends(unittest.TestCase):
    def test_a_sphere_bends_by_two_over_r_and_one_over_r_squared(self):
        vertices, faces = sphere(2.0)
        bent = curvature.bends(vertices, faces)
        middle = [b for v, b in zip(vertices, bent) if abs(v[1]) < 1.0]
        self.assertAlmostEqual(sum(middle) / len(middle), 2 / 2.0 + 1 / 4.0, delta=0.03)

    def test_inside_out_is_concave(self):
        vertices, faces = sphere(2.0, inward=True)
        bent = curvature.bends(vertices, faces)
        self.assertLess(sum(bent) / len(bent), -0.5)

    def test_placed_bigger_bends_less(self):
        vertices, faces = sphere(1.0)
        doubled = [2, 0, 0, 0, 0, 2, 0, 0, 0, 0, 2, 0, 0, 0, 0, 1]
        bent = curvature.bends(vertices, faces, doubled)
        self.assertAlmostEqual(sum(bent) / len(bent), 1.25, delta=0.05)

    def test_moonrays_settings(self):
        self.assertEqual(curvature.values(0.25, 2.0, 1.0, False, 0), (0.5, 0.5, 0.5))
        self.assertEqual(curvature.values(0.25, 2.0, 1.0, False, 1), (0.0, 0.0, 0.0))
        self.assertEqual(curvature.values(0.25, 2.0, 1.0, False, 3), (0.0, 0.5, 0.25))
        self.assertEqual(curvature.values(0.25, 1.0, 0.5, True, 0)[0], 0.5)


class Drawn(unittest.TestCase):
    def test_the_node_is_a_vertex_map_the_mesh_gives(self):
        layer = mm.attribute_layer({'type': 'CurvatureMap', 'parameters': {'mode': 0, 'scale': 0.5}})
        self.assertEqual(layer['gradient']['input'], '@vmap')
        vertices, faces = sphere(2.0, rings=8, segments=16)
        available = {}
        key = '@vmap:' + layer['gradient']['vmap']
        scene.with_weights({'vertices': vertices, 'faces': faces}, available, [key])
        self.assertEqual(len(available[key]), sum(len(f) for f in faces))
        self.assertTrue(all(0.0 <= v <= 1.0 for v, _ in available[key]))

    def test_all_three_as_colour_rows(self):
        layer = mm.attribute_layer({'type': 'CurvatureMap', 'parameters': {}})
        rows = mm.colour_map_rows([dict(layer, effect='diffCol')])
        vertices, faces = sphere(2.0, rings=8, segments=16)
        available = {}
        keys = ['@vmap:' + row['gradient']['vmap'] for row in rows]
        self.assertEqual(keys[1], '@vmap:' + layer['gradient']['vmap'] + RGB_SUFFIX + '1')
        scene.with_weights({'vertices': vertices, 'faces': faces}, available, keys)
        self.assertEqual(sorted(available), sorted(keys))


if __name__ == '__main__':
    unittest.main()

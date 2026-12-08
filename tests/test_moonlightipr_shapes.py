# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay's Box and Sphere geometry in MoonLightIPR: the sphere made as MoonRay makes it (its pole along z, cut to its z
range and sweep, its st as UVs), and both shapes' visibility switches and reversed normals, as a Modo mesh's. The wiring
audit, 2026-12-07: these reached MoonRay alone."""
import math
import sys
import types
import unittest
from pathlib import Path

for name in ('modo', 'lx', 'lxifc', 'lxu', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import entities, moonlightipr_scene as scene  # noqa: E402


def outward(vertices, faces):
    """Whether every face's normal points away from the middle."""
    for face in faces:
        a, b, c = (vertices[i] for i in face[:3])
        if a == b:
            a, b, c = (vertices[i] for i in face[1:4])
        n = [(b[1] - a[1]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[1] - a[1]), (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2]),
             (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])]
        middle = [sum(vertices[i][k] for i in face) / len(face) for k in range(3)]
        if sum(x * y for x, y in zip(n, middle)) <= 0:
            return False
    return True


class Sphere(unittest.TestCase):
    def test_moonrays_default_cut_on_a_bigger_sphere(self):
        # zmin -1 and zmax 1 are distances, not shares of the radius: a sphere of radius 2 is a band.
        vertices, faces, uvs = entities.clipped_sphere(2.0, -1.0, 1.0, 360.0)
        self.assertAlmostEqual(min(v[2] for v in vertices), -1.0, places=6)
        self.assertAlmostEqual(max(v[2] for v in vertices), 1.0, places=6)
        self.assertTrue(outward(vertices, faces))
        self.assertEqual(len(uvs), sum(len(f) for f in faces))

    def test_a_sweep_and_its_st(self):
        vertices, faces, uvs = entities.clipped_sphere(1.0, -1.0, 1.0, 90.0)
        self.assertTrue(all(v[0] >= -1e-9 and v[1] >= -1e-9 for v in vertices))
        self.assertEqual((min(u for u, _ in uvs), max(u for u, _ in uvs)), (0.0, 1.0))
        # st's t from the cut at zmin (0) to the one at zmax (1).
        first = faces[0]
        self.assertAlmostEqual(vertices[first[0]][2], -1.0, places=6)
        self.assertEqual(uvs[0][1], 0.0)
        self.assertTrue(outward(vertices, faces))

    def test_nothing_left(self):
        self.assertEqual(entities.clipped_sphere(1.0, 0.5, 0.5, 360.0), ([], [], []))


class Settings(unittest.TestCase):
    def test_visibility_and_reversed_normals(self):
        mesh = {'faces': [[0, 1, 2, 3]], 'uvs': [(0, 0), (1, 0), (1, 1), (0, 1)]}
        warnings = []
        entities.shape_settings({'parameters': {'visible_in_camera': False, 'visible_shadow': 'false', 'reverse_normals': True,
                                                'side_type': 1}}, mesh, 'ball', warnings)
        self.assertEqual(scene.seen_by(mesh), 2 | 4 | 8)
        self.assertEqual(mesh['faces'], [[3, 2, 1, 0]])
        self.assertEqual(mesh['uvs'], [(0, 1), (1, 1), (1, 0), (0, 0)])
        self.assertTrue(warnings)

    def test_defaults_change_nothing(self):
        mesh = {'faces': [[0, 1, 2]]}
        entities.shape_settings({'parameters': {}}, mesh, 'box', [])
        self.assertEqual(mesh, {'faces': [[0, 1, 2]]})


if __name__ == '__main__':
    unittest.main()

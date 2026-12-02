"""Evaluated geometry smoothed by its material's Smoothing Angle, as Modo renders it: Modo's render cache hands over a
surface's faces' own normals (the geometry soak's Smoothing Angle cells drew 10 and 90 degrees alike, flat); where the
normals are only those, they give way to the material's angle (geometry.prepare). Normals of any other kind are kept."""
import math
import sys
import types
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
for _m in ('lx', 'lxu', 'lxifc', 'modo'):
    sys.modules.setdefault(_m, types.ModuleType(_m))
from moonray_modo import evaluated, geometry  # noqa: E402


def band():
    vertices, faces, normals = [], [], []
    for k in range(6):
        a = 2 * math.pi * k / 6
        vertices += [(math.cos(a), 0, math.sin(a)), (math.cos(a), 1, math.sin(a))]
    for k in range(6):
        i, j = 2 * k, 2 * ((k + 1) % 6)
        face = [i, j, j + 1, i + 1]
        faces.append(face)
        a, b, c = vertices[face[0]], vertices[face[1]], vertices[face[2]]
        e1 = [b[t] - a[t] for t in range(3)]; e2 = [c[t] - a[t] for t in range(3)]
        n = (e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0])
        length = math.sqrt(sum(x * x for x in n))
        normals += [[x / length for x in n]] * 4
    return vertices, faces, normals


class EvaluatedSmoothing(unittest.TestCase):
    def test_flat_cache_normals_give_way_to_the_angle(self):
        vertices, faces, normals = band()
        self.assertTrue(evaluated.flat_normals(vertices, faces, normals))
        mesh = dict(vertices=vertices, faces=faces, normals=normals, material='m', geometry_settings={})
        evaluated.smoothed_by_material(mesh, {'modo_smoothing_angle': 90.0}, 'm')
        self.assertEqual(mesh['material_smoothing'], {'m': 90.0})
        smoothed = geometry.prepare(mesh)['normals']
        self.assertAlmostEqual(smoothed[0][0], -1.0, places=4)   # a corner between two faces 60 degrees apart, smoothed

    def test_a_small_angle_stays_flat(self):
        vertices, faces, normals = band()
        mesh = dict(vertices=vertices, faces=faces, normals=normals, material='m', geometry_settings={})
        evaluated.smoothed_by_material(mesh, {'modo_smoothing_angle': 10.0}, 'm')
        flat = geometry.prepare(mesh)['normals']
        self.assertTrue(evaluated.flat_normals(vertices, faces, flat))

    def test_normals_of_another_kind_are_kept(self):
        vertices, faces, _ = band()
        mesh = dict(vertices=vertices, faces=faces, normals=[[0, 1, 0]] * 24, material='m')
        evaluated.smoothed_by_material(mesh, {'modo_smoothing_angle': 90.0}, 'm')
        self.assertNotIn('material_smoothing', mesh)
        self.assertEqual(len(mesh['normals']), 24)


if __name__ == '__main__':
    unittest.main()

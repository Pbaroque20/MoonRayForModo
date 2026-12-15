# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A Modo Mesh Light's Prototype read, measured and cut into triangles by the geometry adapter (the user, 2026-12-14:
"wouldn't it be better to have all that native c++?"): on the Christmas Tree, its light string (306,176 polygons) took
4 s to read a polygon at a time, 5.5 s to measure and seconds to cut in Python at every whole reading, and a release of
a camera drag read it again. Native, the area and the triangles are the same as Python's."""
import math
import sys
import types
import unittest
from array import array
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
# Modo's modules stood in for where Modo is not, and kept (not patched for the import alone): host and lighting import
# rows inside their functions, which a module set taken back after the import would load anew, its Faces another class.
for _name in ('lx', 'lxu', 'lxu.utils', 'lxifc', 'modo'):
    sys.modules.setdefault(_name, types.ModuleType(_name))
from moonray_modo import host, lighting, rows  # noqa: E402

HOST = ROOT / 'kit/MoonRayForModo/python/moonray_modo/host.py'


def shape():
    """Triangles, quads and n-gons (a flat hexagon, a concave L), as lists and as the adapter hands them over."""
    vertices = [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [1.0, 1.0, 0.0], [0.0, 1.0, 0.0], [0.5, 0.5, 1.0],
                [2.0, 0.0, 0.0], [3.0, 0.0, 0.0], [3.5, 0.8, 0.0], [3.0, 1.6, 0.0], [2.0, 1.6, 0.0], [1.5, 0.8, 0.0],
                [4.0, 0.0, 0.0], [6.0, 0.0, 0.0], [6.0, 1.0, 0.0], [5.0, 1.0, 0.0], [5.0, 3.0, 0.0], [4.0, 3.0, 0.0]]
    faces = [[0, 1, 4], [0, 1, 2, 3], [5, 6, 7, 8, 9, 10], [11, 12, 13, 14, 15, 16], [1, 2, 4]]
    flat = array('f', [v for point in vertices for v in point])
    native_vertices = rows.Rows(flat, 3, 'test-points')
    native_faces = rows.Faces(array('i', [c for face in faces for c in face]), array('i', [len(f) for f in faces]), 'test-faces')
    return vertices, faces, native_vertices, native_faces


def adapter():
    native = rows._native()
    return native is not None and hasattr(native, 'MR_world_area') and hasattr(native, 'MR_triangulate')


@unittest.skipUnless(adapter(), 'needs the kit geometry adapter with MR_world_area')
class Native(unittest.TestCase):
    matrix = [2.0, 0.0, 0.0, 0.0, 0.0, 0.0, 2.0, 0.0, 0.0, -2.0, 0.0, 0.0, 10.0, 5.0, -3.0, 1.0]

    def test_area_as_python_works_it(self):
        vertices, faces, native_vertices, native_faces = shape()
        python = host.world_area({'vertices': vertices, 'faces': faces, 'matrix': self.matrix})
        native = rows.world_area(native_vertices, native_faces, self.matrix)
        self.assertIsNotNone(native)
        self.assertTrue(math.isclose(native, python, rel_tol=1e-6), (native, python))
        # world_area itself takes the adapter's way for a shape the adapter read.
        self.assertEqual(host.world_area({'vertices': native_vertices, 'faces': native_faces, 'matrix': self.matrix}), native)

    def test_lists_keep_pythons_way(self):
        vertices, faces, _, _ = shape()
        self.assertIsNone(rows.world_area(vertices, faces, self.matrix))
        self.assertIsNone(lighting._light_triangles_natively(vertices, faces))

    def test_triangles_as_python_cuts_them(self):
        vertices, faces, native_vertices, native_faces = shape()
        python = lighting.light_triangles(vertices, faces)
        native = lighting.light_triangles(native_vertices, native_faces)
        self.assertIsInstance(native, rows.Faces)
        self.assertEqual([list(t) for t in native], python)
        # As the binary scene takes them: corners and counts as runs.
        self.assertEqual(list(rows.counts(native)), [3] * len(python))
        self.assertEqual(list(rows.corners(native)), [c for t in python for c in t])

    def test_moonlightipr_triangles_as_python_makes_them(self):
        # moonlightipr_scene.emitter's triangles: each face fanned, its corners' world places, nine floats a triangle.
        vertices, faces, native_vertices, native_faces = shape()
        if not hasattr(rows._native(), 'MR_world_triangles'):
            self.skipTest('the kit adapter has no MR_world_triangles')
        m = self.matrix
        world = [[v[0] * m[0 + a] + v[1] * m[4 + a] + v[2] * m[8 + a] + m[12 + a] for a in range(3)] for v in vertices]
        expected, area = array('f'), 0.0
        for face in faces:
            for i in range(1, len(face) - 1):
                a, b, c = world[face[0]], world[face[i]], world[face[i + 1]]
                e1, e2 = [b[k] - a[k] for k in range(3)], [c[k] - a[k] for k in range(3)]
                n = (e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0])
                area += .5 * math.sqrt(sum(v * v for v in n))
                expected.extend(a + b + c)
        corners, native_area, count = rows.world_triangles(native_vertices, native_faces, m)
        self.assertEqual(count, sum(len(f) - 2 for f in faces))
        self.assertEqual(len(corners), len(expected))
        for got, want in zip(corners, expected):
            self.assertAlmostEqual(got, want, places=4)
        self.assertTrue(math.isclose(native_area, area, rel_tol=1e-6))

    def test_a_corner_out_of_range_is_left_to_python(self):
        _, _, native_vertices, _ = shape()
        bad = rows.Faces(array('i', [0, 1, 99]), array('i', [3]), 'bad')
        self.assertIsNone(rows.world_area(native_vertices, bad, self.matrix))


class ReadByTheAdapter(unittest.TestCase):
    def test_the_prototype_is_read_whole(self):
        text = HOST.read_text(encoding='utf-8')
        body = text[text.index('def mesh_light_shape'):text.index('def _mesh_light_shape_slowly')]
        self.assertIn('whole = mesh_reader.read(mesh)', body)
        self.assertIn('vertices, faces = whole.vertices, whole.faces()', body)
        self.assertIn('vertices, faces = _mesh_light_shape_slowly(mesh, count)', body)


if __name__ == '__main__':
    unittest.main()

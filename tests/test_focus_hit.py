# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The surface under a point of the preview (focus.hit): its depth, as Focus Here sets it, and the mesh and face it is
on, whose material tag Select Material Here selects."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo.focus import depth, hit

CAMERA = {'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], 'film_mm': 36.0, 'focal_mm': 36.0}
# Two quads side by side at z = -5, the left one tagged 'Red', the right 'Blue'; a third behind them, tagged 'Back'.
QUADS = {'name': 'Wall', 'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
         'vertices': [[-4, -4, -5], [0, -4, -5], [0, 4, -5], [-4, 4, -5], [4, -4, -5], [4, 4, -5]],
         'faces': [[0, 1, 2, 3], [1, 4, 5, 2]], 'face_materials': ['Red', 'Blue']}
BACK = {'name': 'Back', 'material': 'Back', 'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
        'vertices': [[-9, -9, -9], [9, -9, -9], [9, 9, -9], [-9, 9, -9]], 'faces': [[0, 1, 2, 3]]}
SCENE = {'camera': CAMERA, 'width': 100, 'height': 100, 'meshes': [BACK, QUADS]}


class Hit(unittest.TestCase):
    def test_the_nearest_face_and_its_mesh(self):
        found = hit(SCENE, .25, .5)
        self.assertAlmostEqual(found[0], 5.0)
        self.assertIs(found[1], QUADS)
        self.assertEqual(QUADS['face_materials'][found[2]], 'Red')
        self.assertEqual(QUADS['face_materials'][hit(SCENE, .75, .5)[2]], 'Blue')

    def test_what_is_behind_where_nothing_is_in_front(self):
        scene = dict(SCENE, meshes=[BACK])
        self.assertIs(hit(scene, .5, .5)[1], BACK)
        self.assertAlmostEqual(depth(scene, .5, .5), 9.0)

    def test_nothing(self):
        self.assertIsNone(hit(dict(SCENE, meshes=[]), .5, .5))
        self.assertIsNone(depth(dict(SCENE, meshes=[]), .5, .5))



class FastRays(unittest.TestCase):
    """A ray meets a heavy mesh's faces in boxed runs (focus._chunks_of), so the Focus tool can read the distance under
    the pointer as it moves (the user, 2026-12-18). On a million triangles a ray took 1.5 s; 2.4 ms after the first."""
    def test_the_same_surface_as_face_by_face(self):
        from moonray_modo import focus
        n, m = 60, 40
        vertices = [[i / n * 4 - 2, j / m * 2 - 1, 0.1 * ((i * 7 + j * 3) % 5)] for j in range(m + 1) for i in range(n + 1)]
        faces = [[j * (n + 1) + i, j * (n + 1) + i + 1, (j + 1) * (n + 1) + i + 1, (j + 1) * (n + 1) + i] for j in range(m) for i in range(n)]
        camera = {'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 5, 1], 'film_mm': 36.0, 'focal_mm': 50.0}
        scene = {'camera': camera, 'width': 800, 'height': 400, 'meshes': [{'identity': 'grid', 'vertices': vertices, 'faces': faces}]}
        for u, v in ((0.5, 0.5), (0.31, 0.62), (0.77, 0.21), (0.02, 0.98)):
            found = focus.hit(scene, u, v)
            eye, direction = focus.ray(camera, 800, 400, u, v)
            # Face by face, as before the runs: every triangle tried.
            best = None
            for index, face in enumerate(faces):
                for k in range(1, len(face) - 1):
                    t = _triangle(eye, direction, vertices[face[0]], vertices[face[k]], vertices[face[k + 1]])
                    if t is not None and (best is None or t < best[0]):
                        best = (t, index)
            if best is None:
                self.assertIsNone(found)
            else:
                self.assertAlmostEqual(found[0], best[0], places=6)    # (points are 32-bit numbers, as Modo has them)
                self.assertEqual(found[2], best[1])

    def test_the_runs_outlive_a_new_scene_made_around_the_same_mesh(self):
        # Realtime makes a new scene at each edit and each step of a camera's move, its meshes' points and faces the same:
        # their runs are kept (worked out again, every mesh's first, a click after a camera move went through every face
        # of the user's scene, 2.9 s). A scene without the mesh lets them go.
        from moonray_modo import focus
        mesh = {'identity': 'a', 'vertices': [[0, 0, 0], [1, 0, 0], [0, 1, 0]], 'faces': [[0, 1, 2]]}
        camera = {'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0.2, 0.2, 5, 1], 'film_mm': 36.0, 'focal_mm': 50.0}
        first = {'camera': camera, 'width': 100, 'height': 100, 'meshes': [mesh]}
        self.assertIsNotNone(focus.hit(first, 0.5, 0.5))
        self.assertIs(focus._HELD['scene'], first)
        runs = focus._chunks_of(mesh, mesh['vertices'], mesh['faces'])
        moved = dict(first, meshes=[dict(mesh, matrix=[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0.1, 0, 0, 1])])
        self.assertIsNotNone(focus.hit(moved, 0.5, 0.5))
        self.assertIs(focus._HELD['scene'], moved)
        self.assertIs(focus._chunks_of(mesh, mesh['vertices'], mesh['faces']), runs)
        focus.hit(dict(first, meshes=[]), 0.5, 0.5)
        self.assertEqual(focus._HELD['chunks'], {})
        self.assertEqual(focus._HELD['boxes'], {})


def _triangle(o, d, a, b, c):
    e1 = [b[k] - a[k] for k in range(3)]
    e2 = [c[k] - a[k] for k in range(3)]
    p = [d[1] * e2[2] - d[2] * e2[1], d[2] * e2[0] - d[0] * e2[2], d[0] * e2[1] - d[1] * e2[0]]
    det = sum(e1[k] * p[k] for k in range(3))
    if abs(det) < 1e-14:
        return None
    t0 = [o[k] - a[k] for k in range(3)]
    s = sum(t0[k] * p[k] for k in range(3)) / det
    if s < 0 or s > 1:
        return None
    q = [t0[1] * e1[2] - t0[2] * e1[1], t0[2] * e1[0] - t0[0] * e1[2], t0[0] * e1[1] - t0[1] * e1[0]]
    w = sum(d[k] * q[k] for k in range(3)) / det
    if w < 0 or s + w > 1:
        return None
    t = sum(e2[k] * q[k] for k in range(3)) / det
    return t if t > 1e-6 else None

if __name__ == '__main__':
    unittest.main()

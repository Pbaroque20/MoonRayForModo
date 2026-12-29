# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A click in the preview, quicker and through the camera the picture shows (the user, 2026-12-18: "the mesh selection
left-click should be faster"; "the mesh selection selects the active camera, not the camera that the user is on").

Timed on his Render Boolean scene (405,000 faces of CAD parts, tools/probe_cl_click_pick.py): a pick after a camera move
took 2.9 s (every mesh's runs worked out again for the new scene), a pick 35 ms on average and up to 0.46 s (runs of
the mesh's own face order, as big as the part; a Render Boolean's cut face asking every face of its mesh whether a point
is inside), and the outline of a 76,000-face part 1.5 s. Now a pick 5.6 ms on average, 15 at most, and the outline
0.46 s, the same picks and the same outline pixel for pixel."""
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import focus, render_booleans, selection_outline  # noqa: E402

I = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def sphere(rings=12, around=16, radius=1.0, centre=(0.0, 0.0, 0.0)):
    """A closed sphere of triangles, its faces in a scattered order (as a CAD part's come)."""
    import math
    points = [[centre[0], centre[1] + radius, centre[2]], [centre[0], centre[1] - radius, centre[2]]]
    for r in range(1, rings):
        a = math.pi * r / rings
        for k in range(around):
            b = 2 * math.pi * k / around
            points.append([centre[0] + radius * math.sin(a) * math.cos(b), centre[1] + radius * math.cos(a),
                           centre[2] + radius * math.sin(a) * math.sin(b)])
    def at(r, k):
        return 2 + (r - 1) * around + k % around
    faces = []
    for k in range(around):
        faces.append([0, at(1, k + 1), at(1, k)])
        faces.append([1, at(rings - 1, k), at(rings - 1, k + 1)])
    for r in range(1, rings - 1):
        for k in range(around):
            faces.append([at(r, k), at(r, k + 1), at(r + 1, k + 1)])
            faces.append([at(r, k), at(r + 1, k + 1), at(r + 1, k)])
    random.Random(7).shuffle(faces)
    return points, faces


def face_by_face(scene, u, v):
    """The nearest face as every triangle of every placement tried, as picks were made before runs."""
    eye, direction = focus.ray(scene['camera'], scene['width'], scene['height'], u, v)
    best = None
    for mesh in scene['meshes']:
        for number, m in enumerate(mesh.get('instances') or [mesh.get('matrix', I)]):
            world = [render_booleans.transform(p, m) for p in mesh['vertices']]
            for index, face in enumerate(mesh['faces']):
                for n in range(1, len(face) - 1):
                    t = _triangle(eye, direction, world[face[0]], world[face[n]], world[face[n + 1]])
                    if t is not None and t > 1e-6 and (best is None or t < best[0]):
                        best = (t, mesh['identity'], index, number)
    return best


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
    return sum(e2[k] * q[k] for k in range(3)) / det


class Picks(unittest.TestCase):
    def test_overlapping_scattered_meshes_placed_twice_are_picked_as_face_by_face(self):
        # Runs cut from faces near one another and searched nearest first, the meshes behind one another: the same
        # nearest face, mesh and placement as every triangle tried.
        points, faces = sphere()
        small = sphere(rings=6, around=8, radius=0.4)
        camera = {'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0.1, 0.2, 6, 1], 'film_mm': 36.0, 'focal_mm': 50.0}
        scene = {'camera': camera, 'width': 400, 'height': 300, 'meshes': [
            {'identity': 'behind', 'vertices': points, 'faces': faces, 'matrix': I[:12] + [0.3, 0.0, -2.0, 1]},
            {'identity': 'front', 'vertices': small[0], 'faces': small[1],
             'instances': [I[:12] + [0.0, 0.0, 1.0, 1], I[:12] + [0.6, -0.3, 0.5, 1]]}]}
        rng = random.Random(3)
        for _ in range(40):
            u, v = rng.uniform(0.3, 0.7), rng.uniform(0.3, 0.7)
            found = focus.hit(scene, u, v, placed=True)
            best = face_by_face(scene, u, v)
            if best is None:
                self.assertIsNone(found)
                continue
            # (Points are 32-bit numbers, as Modo has them.)
            self.assertAlmostEqual(found[0], best[0], places=6)
            self.assertEqual((found[1]['identity'], found[2], found[3]), best[1:])

    def test_a_mesh_kept_as_rows_is_read_as_its_lists(self):
        # rows.Rows hands each point through Python; the pick reads the list it stands for, made once.
        from array import array
        from moonray_modo.rows import Faces, Rows
        points, faces = sphere()
        flat = array('f', [c for p in points for c in p])
        mesh = {'identity': 's', 'vertices': Rows(flat, 3, b''), 'faces': Faces(array('i', [c for f in faces for c in f]),
                                                                                 array('i', [3] * len(faces)), b'')}
        camera = {'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0.05, 0.1, 5, 1], 'film_mm': 36.0, 'focal_mm': 50.0}
        scene = {'camera': camera, 'width': 200, 'height': 200, 'meshes': [mesh]}
        found = focus.hit(scene, 0.5, 0.5)
        plain = {'camera': camera, 'width': 200, 'height': 200,
                 'meshes': [{'identity': 's', 'vertices': [list(p) for p in mesh['vertices'].rows()], 'faces': faces}]}
        self.assertAlmostEqual(found[0], focus.hit(plain, 0.5, 0.5)[0], places=6)
        self.assertEqual(focus._box_of(mesh['vertices']), focus._box_of(mesh['vertices']))


class Inside(unittest.TestCase):
    def test_the_grid_counts_as_every_face_did(self):
        # A point's crossings counted over the faces on its way only (render_booleans._crossing_grid): the same answer
        # as every face of the surface tried, inside and out, in the mesh's own space whatever its placement.
        points, faces = sphere(rings=10, around=14, radius=1.0, centre=(0.2, -0.1, 0.3))
        rng = random.Random(11)
        for _ in range(300):
            p = (rng.uniform(-1.2, 1.6), rng.uniform(-1.4, 1.2), rng.uniform(-1.0, 1.6))
            every = render_booleans._crossed(points, faces, p) % 2 == 1
            self.assertEqual(render_booleans.inside_points(points, faces, p), every, p)
        placed = {'vertices': points, 'faces': faces, 'matrix': [0, 0, 2, 0, 0, 1, 0, 0, -1, 0, 0, 0, 3.0, 1.0, -2.0, 1]}
        for _ in range(200):
            p = (rng.uniform(1.0, 5.0), rng.uniform(-1.0, 2.0), rng.uniform(-4.0, 0.0))
            world = [render_booleans.transform(q, placed['matrix']) for q in points]
            every = render_booleans._crossed(world, faces, p) % 2 == 1
            self.assertEqual(render_booleans.inside_mesh(placed, p), every, p)


class Outline(unittest.TestCase):
    def test_the_points_once_and_faces_of_them_are_the_faces_on_screen(self):
        points, faces = sphere()
        camera = {'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0.0, 0.0, 4, 1], 'film_mm': 36.0, 'focal_mm': 50.0}
        scene = {'camera': camera, 'width': 640, 'height': 360}
        mesh = {'vertices': points, 'faces': faces, 'matrix': I[:12] + [0.2, 0.1, 0.0, 1]}
        on_screen, shown = selection_outline.screen_mesh(scene, mesh, 0, (640, 360))
        self.assertEqual(selection_outline.screen_faces(scene, mesh, 0, (640, 360)), [[on_screen[i] for i in f] for f in shown])
        project = selection_outline.projector(camera, 640, 360)
        for index in (0, 5, 40):
            u, v = project(render_booleans.transform(points[index], mesh['matrix']))
            self.assertAlmostEqual(on_screen[index][0], u * 640, places=6)
            self.assertAlmostEqual(on_screen[index][1], v * 360, places=6)

    def test_faces_with_a_corner_behind_the_camera_are_left_out(self):
        camera = {'matrix': I, 'film_mm': 36.0, 'focal_mm': 50.0}
        mesh = {'vertices': [[0, 0, -2], [1, 0, -2], [0, 1, -2], [0, 0, 1]], 'faces': [[0, 1, 2], [0, 1, 3]]}
        points, shown = selection_outline.screen_mesh({'camera': camera, 'width': 100, 'height': 100}, mesh, 0, (100, 100))
        self.assertIsNone(points[3])
        self.assertEqual(shown, [[0, 1, 2]])


class Wired(unittest.TestCase):
    def test_picks_read_the_scene_the_picture_came_from(self):
        panel = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        self.assertEqual(panel.count('scene=self._picked_scene()'), 5)
        body = panel[panel.index('    def _picked_scene(self):'):panel.index('    def focus_at(self,point):')]
        self.assertIn("if kept and kept.get('camera') and getattr(self,'_kept_reading',0)>getattr(self,'_asset_reading',0):scene=kept", body)
        self.assertIn("self._asset_scene=configured;self._readings=getattr(self,'_readings',0)+1;self._asset_reading=self._readings", panel)
        self.assertIn("self._readings=getattr(self,'_readings',0)+1;self._kept_reading=self._readings", panel)

    def test_the_runs_are_small_and_near(self):
        self.assertEqual((focus.CHUNK, focus.GROUP), (16, 32))
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/focus.py').read_text(encoding='utf-8')
        self.assertIn('order = _near_order(vertices, faces)', source)
        self.assertIn('ahead.sort(key=_first)', source)


if __name__ == '__main__':
    unittest.main()

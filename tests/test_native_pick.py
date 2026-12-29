# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A click in the preview by the geometry adapter (native-modo/pick.cpp): the surface under the pointer and the outline of its
mesh. In a scene whose ship has a hull of millions of polygons a click took long and its mesh was given no outline (the user,
2026-12-29: "the yellow outline does work, for some reason it didn't work in the enterprise scene"): Python sorted all the
faces first, and outlined no mesh of over 400,000."""
import math
import os
import random
import sys
import unittest
from array import array
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
ADAPTER = ROOT / 'build/modo-bridge/MoonRayGeometry.lx'
os.environ.setdefault('MOONRAY_MODO_GEOMETRY', str(ADAPTER))
from moonray_modo import focus, rows, selection_outline as so  # noqa: E402

I = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
CAMERA = {'matrix': I[:12] + [0.1, 0.2, 6, 1], 'film_mm': 36.0, 'focal_mm': 50.0}


def has_adapter():
    native = rows._native()
    return native is not None and hasattr(native, 'MR_pick')


def ball(around, rings, radius=1.0, sides=4, seed=None):
    """A ball of quads, or of triangles, its faces scattered where seed is given."""
    points = [[radius * math.sin(math.pi * r / rings) * math.cos(2 * math.pi * k / around), radius * math.cos(math.pi * r / rings),
               radius * math.sin(math.pi * r / rings) * math.sin(2 * math.pi * k / around)] for r in range(rings + 1) for k in range(around)]
    faces = [[r * around + k, r * around + (k + 1) % around, (r + 1) * around + (k + 1) % around, (r + 1) * around + k] for r in range(rings) for k in range(around)]
    if sides == 3:
        faces = [part for a, b, c, d in faces for part in ([a, b, c], [a, c, d])]
    if seed is not None:
        random.Random(seed).shuffle(faces)
    return points, faces


def as_rows(points, faces):
    """A mesh's lists as the adapter reads meshes: runs of numbers."""
    return (rows.Rows(array('f', [v for p in points for v in p]), 3, None),
            rows.Faces(array('i', [i for f in faces for i in f]), array('i', map(len, faces)), None))


def scene_of(*meshes, **camera):
    return {'camera': dict(CAMERA, **camera), 'width': 640, 'height': 360, 'meshes': list(meshes)}


def in_python(scene, u, v):
    with mock.patch.object(focus, '_by_adapter', lambda *a: None):
        return focus.hit(scene, u, v, placed=True)


@unittest.skipUnless(has_adapter(), 'the geometry adapter is not built')
class Picks(unittest.TestCase):
    def same(self, scene, rays=150, seed=3):
        chance, met = random.Random(seed), 0
        for _ in range(rays):
            u, v = chance.random(), chance.random()
            ours, theirs = focus.hit(scene, u, v, placed=True), in_python(scene, u, v)
            self.assertEqual(ours is None, theirs is None, (u, v))
            if ours is None:
                continue
            met += 1
            self.assertAlmostEqual(ours[0], theirs[0], delta=1e-6 * theirs[0])
            self.assertIs(ours[1], theirs[1])
            self.assertEqual(ours[3], theirs[3])
            # Two faces met at one depth are a shared edge: either may be named.
            if ours[2] != theirs[2]:
                self.assertTrue(set(ours[1]['faces'][ours[2]]) & set(theirs[1]['faces'][theirs[2]]))
        self.assertGreater(met, rays // 10)

    def test_the_surface_python_finds(self):
        quads, triangles = as_rows(*ball(48, 24)), ball(24, 12, 0.5, 3, seed=5)
        many = [[p[0], p[1] - 0.6, p[2]] for p in ball(40, 2, 1.4)[0][:40]]
        self.same(scene_of({'identity': 'behind', 'vertices': quads[0], 'faces': quads[1], 'matrix': I[:12] + [0.3, 0.0, -2.0, 1]},
                           {'identity': 'front', 'vertices': triangles[0], 'faces': triangles[1],
                            'instances': [I[:12] + [-0.8, 0.0, 1.0, 1], [0.5, 0, 0, 0, 0, -0.7, 0, 0, 0, 0, 0.6, 0, 0.9, -0.3, 0.5, 1]]},
                           {'identity': 'one face of many sides', 'vertices': many, 'faces': [list(range(40))], 'matrix': I}))

    def test_through_an_orthographic_camera(self):
        quads = as_rows(*ball(48, 24))
        self.same(scene_of({'identity': 'a', 'vertices': quads[0], 'faces': quads[1], 'matrix': I}, projection='ortho', ortho_width=3.0))

    def test_a_mesh_in_many_pieces_gives_the_nearest_of_them(self):
        # More faces than one thread is handed at a time, near and far ones in every piece.
        points, faces = as_rows(*ball(400, 200, seed=11))
        self.assertGreater(len(faces), 4 * 16384)
        self.same(scene_of({'identity': 'a', 'vertices': points, 'faces': faces, 'matrix': I}), rays=25)

    def test_what_a_cutter_takes_away_is_looked_past(self):
        points, faces = as_rows(*ball(48, 24))
        near = {'identity': 'near', 'vertices': points, 'faces': faces, 'matrix': I[:12] + [0, 0, 2.0, 1]}
        far = {'identity': 'far', 'vertices': points, 'faces': faces, 'matrix': I[:12] + [0, 0, -2.0, 1]}
        scene = scene_of(near, far, matrix=I[:12] + [0.01, 0.02, 6, 1])
        self.assertAlmostEqual(focus.hit(scene, .5, .5)[0], 3.0, delta=0.02)
        for nothing_before, depth, name in ((3.5, 5.0, 'near'), (5.5, 7.0, 'far'), (7.5, 9.0, 'far')):
            with mock.patch.object(focus, '_boolean_filter', lambda *a: lambda mesh, t: t > nothing_before):
                found = focus.hit(scene, .5, .5)
            self.assertAlmostEqual(found[0], depth, delta=0.02)
            self.assertEqual(found[1]['identity'], name)
        with mock.patch.object(focus, '_boolean_filter', lambda *a: lambda mesh, t: False):
            self.assertIsNone(focus.hit(scene, .5, .5))
        # And the next pick starts from the front again.
        self.assertAlmostEqual(focus.hit(scene, .5, .5)[0], 3.0, delta=0.02)

    def test_a_new_scene_with_the_same_meshes_moved(self):
        points, faces = as_rows(*ball(48, 24))
        for x, seen in ((0.0, True), (9.0, False), (0.1, True)):
            scene = scene_of({'identity': 'a', 'vertices': points, 'faces': faces, 'matrix': I[:12] + [x, 0, 0, 1]})
            self.assertEqual(focus.hit(scene, .5, .5) is not None, seen)

    def test_a_flat_placement_and_a_face_of_two_points_are_passed_over(self):
        points, faces = ball(12, 6)
        scene = scene_of({'identity': 'flat', 'vertices': points, 'faces': faces, 'matrix': [0.0] * 12 + [0, 0, 0, 1]},
                         {'identity': 'line', 'vertices': points, 'faces': [[0, 1]], 'matrix': I})
        self.assertIsNone(focus.hit(scene, .5, .5))

    def test_a_corner_beyond_the_points_is_said_and_reads_nothing(self):
        points, _ = ball(12, 6)
        scene = scene_of({'identity': 'broken', 'vertices': as_rows(points, [])[0],
                          'faces': rows.Faces(array('i', [0, 40, 4000000]), array('i', [3]), None), 'matrix': I})
        focus._keep_for(scene)
        eye, direction = focus.ray(scene['camera'], 640, 360, .5, .5)
        self.assertIsNone(focus._by_adapter(scene, eye, direction, None))
        self.assertIsNone(so.pixels(scene, scene['meshes'][0]))


def filled(scene, mesh, size):
    """The pixels whose middles a mesh's faces hold, one at a time in Python."""
    points, faces = so.screen_mesh(scene, mesh, 0, size)
    held = set()
    for face in faces:
        corners = [points[i] for i in face]
        ys = [y for _, y in corners]
        for row in range(max(0, int(min(ys)) - 1), min(size[1], int(max(ys)) + 2)):
            middle, crossed = row + 0.5, []
            for (ax, ay), (bx, by) in zip(corners, corners[1:] + corners[:1]):
                if (ay <= middle) != (by <= middle):
                    crossed.append(ax + (middle - ay) * (bx - ax) / (by - ay))
            crossed.sort()
            for left, right in zip(crossed[::2], crossed[1::2]):
                held.update((column, row) for column in range(max(0, int(left) - 1), min(size[0], int(right) + 2)) if left <= column + 0.5 < right)
    return held


@unittest.skipUnless(has_adapter(), 'the geometry adapter is not built')
class Outlines(unittest.TestCase):
    def check(self, scene, mesh, size=(320, 180)):
        out, shape = so.pixels(scene, mesh, 0, size), filled(scene, mesh, size)
        self.assertTrue(shape)
        drawn = {(i % size[0], i // size[0]) for i, value in enumerate(out) if value}
        self.assertEqual({value for value in out if value}, {0xff000000 | so.ORANGE[0] << 16 | so.ORANGE[1] << 8 | so.ORANGE[2]})
        reach = [(dx, dy) for dx in range(-2, 3) for dy in range(-2, 3) if dx * dx + dy * dy <= 5]
        grown = {(x + dx, y + dy) for x, y in shape for dx, dy in reach if 0 <= x + dx < size[0] and 0 <= y + dy < size[1]}
        self.assertEqual(drawn, grown - shape)

    def test_a_band_two_pixels_wide_around_the_shape(self):
        for sides in (3, 4):
            points, faces = as_rows(*ball(48, 24, sides=sides))
            mesh = {'vertices': points, 'faces': faces, 'matrix': I}
            self.check(scene_of(mesh), mesh)

    def test_a_hollow_face_keeps_its_hollow(self):
        mesh = {'vertices': [[-1, -1, 0], [1, -1, 0], [1, 1, 0], [0, -0.6, 0], [-1, 1, 0]], 'faces': [[0, 1, 2, 3, 4]], 'matrix': I}
        self.check(scene_of(mesh), mesh)

    def test_partly_outside_the_picture(self):
        points, faces = ball(48, 24)
        mesh = {'vertices': points, 'faces': faces, 'matrix': I[:12] + [2.0, 1.0, 0, 1]}
        self.check(scene_of(mesh), mesh)

    def test_a_hull_of_millions_has_one(self):
        # Over what Python would carry into the picture.
        points, faces = as_rows(*ball(1000, 500))
        self.assertGreater(len(faces), so.MOST_FACES)
        mesh = {'vertices': points, 'faces': faces, 'matrix': I}
        self.assertIsNone(so.screen_mesh(scene_of(mesh), mesh, 0, (320, 180)))
        out = so.pixels(scene_of(mesh), mesh, 0, (320, 180))
        self.assertGreater(sum(1 for value in out if value), 300)
        self.assertEqual(focus.hit(scene_of(mesh), .5, .5)[1], mesh)

    def test_a_thing_smaller_than_a_pixel_is_marked(self):
        points, faces = ball(12, 6, 0.0004)
        mesh = {'vertices': points, 'faces': faces, 'matrix': I}
        out = so.pixels(scene_of(mesh), mesh, 0, (320, 180))
        self.assertTrue(8 < sum(1 for value in out if value) < 60)

    def test_behind_the_camera_or_beside_the_picture_there_is_none(self):
        points, faces = ball(12, 6)
        for place in ([0, 0, 20, 1], [60, 0, 0, 1]):
            mesh = {'vertices': points, 'faces': faces, 'matrix': I[:12] + place}
            self.assertEqual(so.pixels(scene_of(mesh), mesh, 0, (320, 180)), ())


if __name__ == '__main__':
    unittest.main()

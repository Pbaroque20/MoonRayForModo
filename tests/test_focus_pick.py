# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Picking in the preview (focus.hit: Select Mesh Here, Select Material Here, Focus Here). A tester's scene, 2026-12-13:
"when selecting mesh here, sometimes it selects the ground plane and not the mesh" - an orthographic camera's rays were
taken through a perspective lens, and Render Booleans were not known (a cut-away surface, a cut face Modo has no item
for)."""
import math
import pathlib
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import focus, render_booleans  # noqa: E402

I = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]


def box(identity, lo, hi):
    v = [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
    f = [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]
    return {'identity': identity, 'name': identity, 'vertices': v, 'faces': f, 'matrix': I, 'material': identity}


def scene(projection='ortho', booleans=True):
    camera = {'matrix': I[:12] + [0.0, 0.0, 10.0, 1.0], 'projection': projection, 'ortho_width': 4.0,
              'focal_mm': 50.0, 'film_mm': 36.0}
    meshes = [box('cube', (-1, -1, -1), (1, 1, 1)), box('ground', (-50, -50, -4), (50, 50, -3))]
    found = {'camera': camera, 'width': 100, 'height': 100, 'meshes': meshes}
    if booleans:
        # A cube cutter taking the corner x, y, z > 0 away, and its exact cut face on z = 0 (the rest are unseen here).
        found['render_booleans'] = [{'identity': 'b', 'shape': 1, 'radius': 1.0, 'height': 1.0,
                                     'matrix': I[:12] + [1.0, 1.0, 1.0, 1.0], 'cuts': ['cube']}]
        meshes.append({'identity': render_booleans.PREFIX + 'b:cube', 'vertices': [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)],
                       'faces': [[0, 1, 2, 3]], 'matrix': I, 'material': 'cube', 'boolean_face': True,
                       'boolean_exact': True, 'boolean_owner': 'cube', 'boolean_cutter': 'b'})
    return found


def at(x, y, width=4.0):
    """(u, v) of a point in the camera's view, an orthographic camera of this width looking down -Z."""
    return x / width + 0.5, 0.5 - y / width


class Camera(unittest.TestCase):
    def test_an_orthographic_cameras_rays_are_parallel_from_its_plane(self):
        camera = scene()['camera']
        middle, direction = focus.ray(camera, 100, 100, 0.5, 0.5)
        self.assertEqual((middle, direction), ([0.0, 0.0, 10.0], [-0.0, -0.0, -1.0]))
        corner, same = focus.ray(camera, 100, 100, 0.0, 0.0)
        self.assertEqual((corner, same), ([-2.0, 2.0, 10.0], direction))

    def test_a_perspective_cameras_rays_are_as_they_were(self):
        camera = dict(scene()['camera'], projection='persp', matrix=[0.8, 0, -0.6, 0, 0, 1, 0, 0, 0.6, 0, 0.8, 0, 1, 2, 3, 1])
        for u, v in ((0.5, 0.5), (0.1, 0.9), (0.73, 0.21)):
            m = camera['matrix']
            across = camera['film_mm'] / (2.0 * camera['focal_mm'])
            x, y = (2 * u - 1) * across, (1 - 2 * v) * across * 60 / 100
            was = [x * m[a] + y * m[4 + a] - m[8 + a] for a in range(3)]
            eye, direction = focus.ray(camera, 100, 60, u, v)
            self.assertEqual(eye, m[12:15])
            for a, b in zip(direction, was):
                self.assertAlmostEqual(a, b, places=12)

    def test_an_off_centre_part_is_picked_through_an_orthographic_camera(self):
        found = focus.hit(scene(booleans=False), *at(-0.5, -0.5))
        self.assertEqual((found[1]['identity'], round(found[0], 9)), ('cube', 9.0))
        self.assertEqual(focus.hit(scene(booleans=False), *at(1.5, 1.5))[1]['identity'], 'ground')


class RenderBooleans(unittest.TestCase):
    def test_a_cut_away_surface_is_passed_and_the_cut_face_met(self):
        found = focus.hit(scene(), *at(0.5, 0.5), placed=True)
        self.assertEqual(found[1]['boolean_owner'], 'cube')
        self.assertAlmostEqual(found[0], 10.0)
        # Where nothing is cut, as before; without booleans, the cut-away top was met.
        self.assertEqual(focus.hit(scene(), *at(-0.5, -0.5))[1]['identity'], 'cube')
        self.assertAlmostEqual(focus.hit(scene(booleans=False), *at(0.5, 0.5))[0], 9.0)

    def test_inside_each_primitive(self):
        def cutter(shape, at=(0, 0, 0)):
            return {'shape': shape, 'radius': 1.0, 'height': 2.0, 'matrix': I[:12] + list(at) + [1.0]}
        self.assertTrue(render_booleans.inside_cutter(cutter(0), (0.5, 0.5, 0.5)))
        self.assertFalse(render_booleans.inside_cutter(cutter(0), (0.7, 0.7, 0.7)))
        self.assertTrue(render_booleans.inside_cutter(cutter(1), (0.9, -0.9, 0.9)))
        self.assertTrue(render_booleans.inside_cutter(cutter(2), (0.0, 0.9, 0.9)))
        self.assertFalse(render_booleans.inside_cutter(cutter(2), (0.0, 1.1, 0.0)))
        # A cone stands centred: its base at y = -1, its tip at y = 1.
        self.assertTrue(render_booleans.inside_cutter(cutter(3), (0.0, -0.9, 0.8)))
        self.assertFalse(render_booleans.inside_cutter(cutter(3), (0.0, 0.9, 0.2)))
        mesh = box('m', (-1, -1, -1), (1, 1, 1))
        self.assertTrue(render_booleans.inside_mesh(mesh, (0.3, 0.2, -0.4)))
        self.assertFalse(render_booleans.inside_mesh(mesh, (1.3, 0.2, -0.4)))

    def test_select_mesh_here_takes_a_cut_faces_mesh(self):
        panel = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        body = panel[panel.index('    def mesh_at(self,point'):panel.index('    def volume_at(self,point):')]
        self.assertIn("if mesh.get('boolean_owner') is not None:", body)
        place = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/render_booleans.py').read_text(encoding='utf-8')
        self.assertIn("'boolean_owner': mesh['identity'], 'boolean_cutter': cutter['identity']", place)



class Hover(unittest.TestCase):
    """While Focus is armed, the distance under the pointer as it moves (the user, 2026-12-18)."""
    def test_the_distance_follows_the_pointer(self):
        panel = (pathlib.Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        self.assertIn("self._focus_tracking=self.preview.hasMouseTracking();self.preview.setMouseTracking(True)", panel)
        self.assertIn("self._focus_hover_at=event.pos();self.focus_hover_timer.start()", panel)
        self.assertIn("QtWidgets.QToolTip.showText(self.preview.mapToGlobal(point+QtCore.QPoint(18,18)),text,self.preview)", panel)
        self.assertIn("return 'Nothing to focus on here' if distance is None else 'Focus distance %.3f m'%distance", panel)
        # Disarmed, the pointer is no longer followed unless it was before.
        self.assertIn("self.preview.setMouseTracking(bool(getattr(self,'_focus_tracking',False)))", panel)

if __name__ == '__main__':
    unittest.main()

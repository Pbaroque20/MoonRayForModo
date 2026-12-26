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



def through(kind, **parameters):
    """The scene seen through a MoonRay camera of this class, at the origin, a wall one metre in front of it."""
    entity = {'identity': 'camera9', 'name': 'lens', 'class': kind, 'matrix': I,
              'parameters': dict(parameters, modo_render_camera=True)}
    camera = {'identity': 'camera9', 'matrix': I, 'focal_mm': 58.6, 'film_mm': 36.0, 'dof': False}
    wall = {'identity': 'wall', 'vertices': [(-9, -9, -1), (9, -9, -1), (9, 9, -1), (-9, 9, -1)], 'faces': [[0, 1, 2, 3]],
            'matrix': I, 'material': 'wall'}
    return {'camera': camera, 'width': 360, 'height': 240, 'meshes': [wall], 'entities': [entity]}


class Sets(unittest.TestCase):
    """Which setting the Focus tool sets. The user, 2026-12-24: "when setting focus with dwvintagecamera active in preview
    window, it should set the value in its own ... not the generic property"."""
    def test_a_vintage_cameras_own_focus_from_film(self):
        self.assertEqual(focus.target(through('VintageCamera'), 1.25),
                         ('camera9', 'mr_dof_focus_distance', 'Focus from film 1.250 m.'))

    def test_what_a_vintage_lens_cannot_do_is_said(self):
        self.assertEqual(focus.target(through('VintageCamera'), .3)[2],
                         'Focus from film 0.300 m. Its lens focuses no nearer than 0.5 m.')
        self.assertIn('no nearer than 0.9144 m', focus.target(through('VintageCamera', lens_model=18), .8)[2])
        self.assertIn('Trace vintage optics is off', focus.target(through('VintageCamera', dof=False), 2)[2])

    def test_a_moonray_cameras_own_or_modos_where_it_uses_modos_lens(self):
        for kind in ('PerspectiveCamera', 'TiltShiftCamera', 'OrthographicCamera'):
            self.assertEqual(focus.target(through(kind, dof=True), 2), ('camera9', 'mr_dof_focus_distance', 'Focus distance 2.000 m.'))
            self.assertEqual(focus.target(through(kind, dof=True, modo_lens=True), 2), ('camera9', 'focusDist', 'Focus distance 2.000 m.'))
            self.assertIn('Depth of field is off', focus.target(through(kind), 2)[2])

    def test_modos_own_for_a_modo_camera(self):
        seen = dict(through('VintageCamera'), entities=[])
        self.assertEqual(focus.target(seen, 2), ('camera9', 'focusDist', 'Focus distance 2.000 m. Depth of field is off on this camera.'))
        seen['camera'] = dict(seen['camera'], identity='camera2', dof=True)
        self.assertEqual(focus.target(seen, 2), ('camera2', 'focusDist', 'Focus distance 2.000 m.'))
        # A MoonRay camera in the scene that is not the one seen through changes nothing.
        idle = through('VintageCamera')['entities'][0]
        seen['entities'] = [dict(idle, parameters={})]
        self.assertEqual(focus.target(seen, 2)[:2], ('camera2', 'focusDist'))
        # Nor does one with no focus of its own.
        seen['entities'] = [dict(idle, **{'class': 'FisheyeCamera'})]
        self.assertEqual(focus.target(seen, 2)[:2], ('camera2', 'focusDist'))

    def test_the_tool_sets_that_and_says_it(self):
        panel = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        body = panel[panel.index('    def focus_at(self,point):'):panel.index('    def material_at(self,point):')]
        import textwrap
        ran, said = [], []

        class Rect:
            left = top = staticmethod(lambda: 0)
            width, height = staticmethod(lambda: 360), staticmethod(lambda: 240)
            isEmpty = staticmethod(lambda: False)
            contains = staticmethod(lambda point: True)
        point = types.SimpleNamespace(x=lambda: 180, y=lambda: 120)
        names = {'__package__': 'moonray_modo', '__name__': 'moonray_modo.panel', 'lx': types.SimpleNamespace(eval=ran.append),
                 'QtCore': types.SimpleNamespace(QPointF=lambda p: p)}
        exec(textwrap.dedent(body), names)
        window = types.SimpleNamespace(preview=types.SimpleNamespace(image_rect=Rect), status=types.SimpleNamespace(setText=said.append),
                                       _picked_scene=lambda: focus.through_glass(through('VintageCamera')))
        names['focus_at'](window, point)
        self.assertEqual((ran, said), (['channel.value 1.000000 channel:{camera9:mr_dof_focus_distance}'], ['Focus from film 1.000 m.']))


class ThroughTheGlass(unittest.TestCase):
    """A dwVintageCamera's lens stands in front of its film and looks from there: what is near is not where a pinhole at the
    film would see it."""
    # Where the lens's own rays from 12 mm off the middle of the film meet a wall it is focused on (vintage/helios.h):
    # lens model, the wall's distance from the film and the place on it, in mm.
    TRACED = ((0, 700, 119.5), (0, 1000, 181.5), (0, 2000, 387.1), (2, 1000, 214.8), (7, 1000, 134.7), (11, 1000, 219.8),
              (12, 1000, 194.7), (15, 1000, 243.3), (17, 2000, 274.3), (18, 1000, 115.5))

    def test_as_the_traced_lens_sees(self):
        from moonray_modo import entities
        for model, wall, place in self.TRACED:
            seen = through('VintageCamera', lens_model=model, dof_focus_distance=wall / 1000)
            focal = entities.vintage_prime(model)[1]
            seen['camera']['focal_mm'] = focal
            glass = focus.through_glass(seen)
            eye, direction = focus.ray(glass['camera'], 360, 240, .5 + 12 / 36, .5)
            met = 1000 * (eye[0] + direction[0] * (wall / 1000 + eye[2]))
            self.assertLess(abs(met - place) / place, .025, (model, wall, met))
            self.assertGreater((12 * wall / focal - place) / place, .05, 'the pinhole was right already')

    def test_the_distance_is_from_the_film(self):
        for u, v in ((.5, .5), (.9, .2)):
            self.assertAlmostEqual(focus.depth(focus.through_glass(through('VintageCamera')), u, v), 1.0)
            self.assertAlmostEqual(focus.depth(through('PerspectiveCamera'), u, v), 1.0)

    def test_the_outline_goes_back_the_way_the_pick_came(self):
        from moonray_modo import selection_outline
        glass = focus.through_glass(through('VintageCamera'))
        eye, direction = focus.ray(glass['camera'], 360, 240, .8, .3)
        found = selection_outline.projector(glass['camera'], 360, 240)([e + .7 * d for e, d in zip(eye, direction)])
        self.assertAlmostEqual(found[0], .8)
        self.assertAlmostEqual(found[1], .3)

    def test_the_cameras_own_place_and_turn(self):
        seen = through('VintageCamera', dof_focus_distance=1.0)
        turned = [0, 0, -1, 0, 0, 1, 0, 0, 1, 0, 0, 0, 5, 6, 7, 1]
        seen['camera']['matrix'] = turned
        glass = focus.through_glass(seen)['camera']
        # It looks along -x here: 58.6 mm of glass, focused at a metre, stands 62.5 mm in front of the film.
        self.assertAlmostEqual(glass['matrix'][12], 5 - .06255, places=4)
        self.assertEqual(glass['matrix'][:12] + glass['matrix'][13:], turned[:12] + turned[13:])
        self.assertEqual(seen['camera']['matrix'], turned)

    def test_nearer_than_it_focuses_it_stays_at_its_nearest(self):
        near = focus.through_glass(through('VintageCamera', lens_model=8, dof_focus_distance=.1))['camera']
        self.assertEqual(near, focus.through_glass(through('VintageCamera', lens_model=8, dof_focus_distance=.575))['camera'])

    def test_other_cameras_and_an_untraced_lens_are_as_they_were(self):
        for seen in (through('PerspectiveCamera', dof=True), through('VintageCamera', dof=False), {'camera': {}}, None):
            self.assertIs(focus.through_glass(seen), seen)

    def test_a_camera_that_moves_during_the_shutter(self):
        # A draft's lines are drawn from there too (moonlightipr_scene), from the camera's two places.
        seen = through('VintageCamera', dof_focus_distance=1.0)
        self.assertNotIn('matrix_close', focus.through_glass(seen)['camera'])
        seen['camera']['matrix_close'] = I[:12] + [0.0, 0.0, 2.0, 1.0]
        glass = focus.through_glass(seen)['camera']
        self.assertAlmostEqual(glass['matrix_close'][14] - glass['matrix'][14], 2.0)
        self.assertEqual(seen['camera']['matrix_close'][14], 2.0)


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

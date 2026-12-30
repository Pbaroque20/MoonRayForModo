# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Select Light Here, and a click on a light in the picture (light_pick.py; the user, 2026-12-30: "we need to be able to select lights in
preview window, so we need a select light here function as well")."""
import math
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import focus, light_pick  # noqa: E402
from moonray_modo.selection_outline import projector  # noqa: E402
from test_drag_latency import function  # noqa: E402
from test_focus_pick import I, box  # noqa: E402

SIZE = (600.0, 400.0)


def at(x, y, z, facing=(0, 0, 1)):
    """A light's place, its own Z the way given: it shines the other way."""
    fz = light_pick._unit(list(facing))
    side = [0.0, 1.0, 0.0] if abs(fz[1]) < 0.9 else [1.0, 0.0, 0.0]
    fx = light_pick._unit([side[1] * fz[2] - side[2] * fz[1], side[2] * fz[0] - side[0] * fz[2], side[0] * fz[1] - side[1] * fz[0]])
    fy = [fz[1] * fx[2] - fz[2] * fx[1], fz[2] * fx[0] - fz[0] * fx[2], fz[0] * fx[1] - fz[1] * fx[0]]
    return fx + [0.0] + fy + [0.0] + fz + [0.0, x, y, z, 1.0]


def light(identity, kind, matrix, **more):
    return dict({'identity': identity, 'name': identity, 'kind': kind, 'matrix': matrix, 'color': [1.0, 1.0, 1.0], 'intensity': 10.0, 'radius': 0.2,
                 'width': 0.6, 'height': 0.4, 'cone': 60.0, 'angle': 0.5, 'camera_visible': True}, **more)


def scene(lights=(), entities=(), meshes=None, **more):
    """Seen from ten metres off along Z, a wall at z = 0."""
    camera = {'matrix': I[:12] + [0.0, 0.0, 10.0, 1.0], 'projection': 'persp', 'focal_mm': 50.0, 'film_mm': 36.0}
    return dict({'camera': camera, 'width': 600, 'height': 400, 'lights': list(lights), 'entities': list(entities),
                 'meshes': [box('wall', (-6, -6, -1), (6, 6, 0))] if meshes is None else meshes}, **more)


def pick(held, x, y, z=0.0, off=(0, 0), **more):
    """What is picked where a point of the world is in the picture, so many pixels beside it."""
    u, v = projector(held['camera'], held['width'], held['height'])((x, y, z))
    found = light_pick.at(held, u + off[0] / SIZE[0], v + off[1] / SIZE[1], SIZE, **more)
    return found and (found[0]['identity'], found[1])


class Where(unittest.TestCase):
    def test_each_kind_by_its_shape(self):
        for kind, within, beyond in (('SphereLight', (0.18, 0.0), (0.23, 0.0)), ('RectLight', (0.28, -0.18), (0.33, 0.0)),
                                     ('DiskLight', (0.13, 0.13), (0.17, 0.17)), ('SpotLight', (0.0, 0.18), (0.0, 0.23)),
                                     ('CylinderLight', (0.18, 0.19), (0.0, 0.25))):
            held = scene([light('lamp', kind, at(1.0, 0.5, 3.0, (0, 0, -1)))])
            with mock.patch.object(light_pick, 'REACH', 0):
                self.assertEqual(pick(held, 1.0 + within[0], 0.5 + within[1], 3.0), ('lamp', 'there'), kind)
                self.assertNotEqual((pick(held, 1.0 + beyond[0], 0.5 + beyond[1], 3.0) or (0, 0))[1], 'there', kind)
                self.assertEqual(pick(held, 1.0 + within[0], 0.5 + within[1], 3.0, seen_only=True), ('lamp', 'there'), kind)

    def test_the_nearest_of_two_and_none_behind_a_surface(self):
        held = scene([light('far', 'RectLight', at(0, 0, 2, (0, 0, -1))), light('near', 'DiskLight', at(0, 0, 4, (0, 0, -1))),
                      light('behind', 'SphereLight', at(3, 0, -4))])
        self.assertEqual(pick(held, 0, 0), ('near', 'there'))
        self.assertIsNone(pick(held, 3, 0, -4, seen_only=True))
        self.assertIsNone(pick(held, 3, 0, -4))      # (and the two others face us, not the wall)

    def test_a_placement_that_turns_and_sizes(self):
        front = at(0, 0, 3, (0, 0, -1))
        wide = [2.0 * v for v in front[:4]] + front[4:]
        self.assertEqual(pick(scene([light('lamp', 'RectLight', wide)]), 0.55, 0, 3.0, seen_only=True), ('lamp', 'there'))
        edge = scene([light('lamp', 'RectLight', at(0, 0, 3, (1, 0, 0)))])     # (edge on: its middle alone)
        self.assertEqual(pick(edge, 0, 0, 3.0, off=(3, 0), seen_only=True), ('lamp', 'near'))

    def test_a_small_one_close_by(self):
        held = scene([light('point', 'SphereLight', at(1, 1, 2), radius=0.001)])
        self.assertEqual(pick(held, 1, 1, 2, off=(9, 6), seen_only=True), ('point', 'near'))
        self.assertIsNone(pick(held, 1, 1, 2, off=(15, 0), seen_only=True))

    def test_one_the_camera_does_not_see(self):
        """By its middle from the menu alone: a wide one before the camera would else be what is picked everywhere."""
        hidden = light('hidden', 'RectLight', at(0, 0, 3, (0, 0, -1)), camera_visible=False)
        self.assertIsNone(pick(scene([hidden]), 0, 0, seen_only=True))      # (the click is the mesh's)
        self.assertEqual(pick(scene([hidden]), 0, 0), ('hidden', 'near'))
        self.assertIsNone(pick(scene([hidden]), 0.25, 0.1, 3.0))
        everywhere = scene([hidden], render_settings={'lights_visible_in_camera': 1})
        self.assertEqual(pick(everywhere, 0.25, 0.1, 3.0, seen_only=True), ('hidden', 'there'))

    def test_a_softbox_with_its_back_to_the_camera(self):
        """It is in no picture (the user's coffee maker, 2026-12-30: every click on the machine selected the softbox before it)."""
        box_light = light('softbox', 'RectLight', at(0, 0, 6), width=4.0, height=4.0)
        held = scene([box_light])
        self.assertIsNone(pick(held, 0.8, 0.5, seen_only=True))
        self.assertEqual(pick(held, 0.8, 0.5)[0], 'softbox')     # (by what it does there)
        self.assertEqual(pick(scene([dict(box_light, matrix=at(0, 0, 6, (0, 0, -1)))]), 0.8, 0.5, seen_only=True), ('softbox', 'there'))

    def test_through_an_orthographic_camera(self):
        held = scene([light('lamp', 'SphereLight', at(1, 0.5, 3))])
        held['camera'].update(projection='ortho', ortho_width=8.0)
        self.assertEqual(pick(held, 1.1, 0.5, 3, seen_only=True), ('lamp', 'there'))

    def test_moonray_items_with_their_own_sizes(self):
        lamp = {'identity': 'light9', 'name': 'Lamp', 'class': 'SphereLight', 'matrix': at(1, 0, 3),
                'parameters': {'radius': 0.3, 'intensity': 5.0, 'visible_in_camera': 1}}
        self.assertEqual(pick(scene(entities=[lamp]), 1.25, 0, 3, seen_only=True), ('light9', 'there'))
        off = dict(lamp, parameters=dict(lamp['parameters'], on=False))
        self.assertIsNone(pick(scene(entities=[off]), 1.25, 0, 3))
        # By its Visible in Camera: forced off, or left to the scene's switch.
        for asked, everywhere, there in ((0, 1, False), (2, 0, False), (2, 1, True), (1, 0, True)):
            held = scene(entities=[dict(lamp, parameters=dict(lamp['parameters'], visible_in_camera=asked))], render_settings={'lights_visible_in_camera': everywhere})
            self.assertEqual(pick(held, 1.25, 0, 3, seen_only=True), ('light9', 'there') if there else None, (asked, everywhere))
        # A flat one by the side it shines from.
        for sides, there in ((0, False), (1, True), (2, True)):
            flat = {'identity': 'light8', 'name': 'Flat', 'class': 'RectLight', 'matrix': at(1, 0, 3),
                    'parameters': {'width': 1.0, 'height': 1.0, 'visible_in_camera': 1, 'sidedness': sides}}
            self.assertEqual(pick(scene(entities=[flat]), 1.3, 0.3, 3, seen_only=True), ('light8', 'there') if there else None, sides)

    def test_what_is_behind_everything(self):
        sky = {'identity': 'sky1', 'name': 'Sky', 'kind': 'constant', 'intensity': 1.0, 'zenith': [1, 1, 1], 'nadir': [1, 1, 1]}
        sun = light('sun', 'DistantLight', at(0, 0, 0, light_pick._unit([0.1, 0.05, -1.0])))
        held = scene([sun], meshes=[box('small', (-1, -1, -1), (0, 0, 0))], environments=[sky])
        self.assertEqual(pick(held, 1.0, 0.5, 0.0, off=(3, 0)), ('sun', 'near'))
        self.assertEqual(pick(held, 1.0, -1.5, 0.0), ('sky1', 'there'))
        self.assertIsNone(pick(scene([], meshes=[]), 1, 1))

    def test_a_mesh_that_shines(self):
        glow, wall = box('mesh7', (-1, -1, 2), (1, 1, 3)), box('wall', (-6, -6, -1), (6, 6, 0))
        named = {'identity': 'light7', 'name': 'Glow', 'class': 'MeshLight', 'matrix': I, 'parameters': {'geometry': 'mesh7', 'intensity': 5.0}}
        held = scene(entities=[named], meshes=[glow, wall])
        self.assertEqual(pick(held, 0, 0, 3), ('light7', 'there'))
        self.assertIsNone(pick(held, 0, 0, 3, seen_only=True))      # (a click selects the mesh)
        self.assertEqual(pick(held, 2.0, 0.0), ('light7', 'lights'))  # it lights the wall, and stands not in its own way
        lit = scene(meshes=[glow, wall], production={'objects': {'mesh7': {'mesh_light': True, 'light_intensity': 5.0}}})
        self.assertEqual(pick(lit, 0, 0, 3), ('mesh7', 'there'))
        shape = {'vertices': glow['vertices'], 'faces': glow['faces'], 'matrix': at(3, 0, 0)}
        modo = scene([light('meshLight1', 'MeshLight', at(3, 0, 0), shape=shape, area=24.0)])
        self.assertEqual(pick(modo, 2.4, 0.4, 3, seen_only=True), ('meshLight1', 'there'))


class Lit(unittest.TestCase):
    """No light stands there: the one that lights the place most."""

    def test_the_one_nearer_or_brighter(self):
        left, right = light('left', 'SphereLight', at(-4.5, 0, 2)), light('right', 'SphereLight', at(4.5, 0, 2))
        held = scene([left, right])
        self.assertEqual((pick(held, -2, 0)[0], pick(held, 2, 0)[0]), ('left', 'right'))
        self.assertEqual(pick(scene([left, dict(right, intensity=400.0)]), -2, 0)[0], 'right')
        self.assertEqual(pick(scene([dict(left, color=[0, 0, 0]), right]), -2, 0)[0], 'right')

    def test_not_one_in_whose_shadow_it_lies(self):
        left, right = light('left', 'SphereLight', at(-4.5, 0, 2)), light('right', 'SphereLight', at(4.5, 0, 2))
        walls = [box('wall', (-6, -6, -1), (6, 6, 0)), box('screen', (-3.4, -2, 0), (-3.3, 2, 5))]
        self.assertEqual(pick(scene([left, right], meshes=walls), -2, 0)[0], 'right')
        self.assertIsNone(pick(scene([left], meshes=walls), -2, 0))

    def test_not_one_that_shines_the_other_way(self):
        away = light('away', 'RectLight', at(-2, 0, 3, (0, 0, -1)), intensity=500.0, camera_visible=False)
        lamp = light('lamp', 'SphereLight', at(4.5, 0, 2))
        self.assertEqual(pick(scene([away, lamp]), -3.6, 0)[0], 'lamp')
        spot = light('spot', 'SpotLight', at(4, 0, 4), cone=20.0, intensity=500.0)
        self.assertEqual(pick(scene([spot, lamp]), -2, 0)[0], 'lamp')

    def test_a_highlight_is_its_lights(self):
        # Seen from (0, 0, 10), the wall at (1, 0, 0) mirrors what stands along (0.1, 0, 1) from there.
        box_light = light('softbox', 'RectLight', at(1.6, 0, 6, (0, 0, 1)), width=0.5, height=0.5, intensity=20.0, camera_visible=False)
        key = light('key', 'SphereLight', at(-2, 3, 3), intensity=60.0)
        held = scene([box_light, key])
        self.assertEqual(pick(held, 1.0, 0.0), ('softbox', 'highlight'))
        self.assertEqual(pick(held, -1.0, 1.5), ('key', 'lights'))

    def test_the_environment_and_the_sun(self):
        sky = {'identity': 'sky1', 'name': 'Sky', 'kind': 'constant', 'intensity': 0.2, 'zenith': [1, 1, 1], 'nadir': [1, 1, 1]}
        sun = light('sun', 'DistantLight', at(0, 0, 0, (0.3, 0.5, 1)), intensity=3.0)
        self.assertEqual(pick(scene([sun], environments=[sky]), 2, 0), ('sun', 'lights'))
        self.assertEqual(pick(scene([dict(sun, intensity=0.01)], environments=[sky]), 2, 0), ('sky1', 'lights'))


class Outlined(unittest.TestCase):
    def test_round_its_shape(self):
        for kind in ('SphereLight', 'RectLight', 'DiskLight', 'CylinderLight'):
            held = scene([light('lamp', kind, at(1, 0.5, 3), radius=0.4, width=1.0, height=0.8)])
            one = light_pick.lights(held)[0]
            shape = light_pick.outline(held, one, SIZE)
            self.assertGreaterEqual(len(shape), 4, kind)
            # A point just inside its rim is within the outline, one just outside it is not.
            project = projector(held['camera'], 600, 400)

            def within(x, y):
                u, v = project((x, y, 3.0))
                px, py = u * SIZE[0], v * SIZE[1]
                turns = [(b[0] - a[0]) * (py - a[1]) - (b[1] - a[1]) * (px - a[0]) for a, b in zip(shape, shape[1:] + shape[:1])]
                return all(t >= 0 for t in turns) or all(t <= 0 for t in turns)
            self.assertTrue(within(1.0, 0.85), kind)
            self.assertFalse(within(1.0, 1.0), kind)

    def test_a_ring_round_a_small_one_and_none_for_the_sky(self):
        held = scene([light('point', 'SphereLight', at(1, 0.5, 3), radius=0.001), light('sun', 'DistantLight', at(0, 0, 0))])
        ring = light_pick.outline(held, light_pick.lights(held)[0], SIZE)
        across = max(p[0] for p in ring) - min(p[0] for p in ring)
        self.assertAlmostEqual(across, 18, delta=0.5)
        self.assertIsNone(light_pick.outline(held, light_pick.lights(held)[1], SIZE))
        # Seen shining there, or not: hidden from the camera, or its back to it.
        for one, there in ((light('a', 'SphereLight', at(1, 0, 3)), True), (light('b', 'SphereLight', at(1, 0, 3), camera_visible=False), False),
                           (light('c', 'RectLight', at(1, 0, 3)), False), (light('d', 'RectLight', at(1, 0, 3, (0, 0, -1))), True)):
            made = scene([one])
            self.assertEqual(light_pick.in_view(made, light_pick.lights(made)[0]), there, one['identity'])
        behind = scene([light('point', 'SphereLight', at(0, 0, 14))])
        self.assertIsNone(light_pick.outline(behind, light_pick.lights(behind)[0], SIZE))

    def test_one_that_reaches_behind_the_camera(self):
        """As far as it is before it: a softbox beside the camera was outlined as a line through the picture."""
        beside = scene([light('softbox', 'RectLight', at(0.5, 0, 10, (1, 0, 0)), width=6.0, height=6.0)])
        shape = light_pick.outline(beside, light_pick.lights(beside)[0], SIZE)
        across = [p[0] for p in shape]
        # Its far edge three metres on, half a metre to the right: from there to the picture's edge and past it.
        self.assertAlmostEqual(min(across), 300 + 0.5 / 3.0 * 50.0 / 36.0 * 600, delta=1)
        self.assertGreater(max(across), 5000)
        self.assertGreater(max(p[1] for p in shape), 400)


class InTheWindow(unittest.TestCase):
    """panel.Panel.light_at, and a click."""

    def select(self, held, x, y, z=0.0, mode='set', selected=(), **more):
        chosen, said, drawn = list(selected), [], []

        def run(command):
            words = command.replace('{', '').replace('}', '').split()
            if words == ['select.drop', 'item']:
                del chosen[:]
            elif words[2] == 'add':
                chosen.append(words[1])
            else:
                chosen.remove(words[1])

        class Scene:
            def item(self, identity):
                if identity == 'gone':
                    raise LookupError(identity)
                return SimpleNamespace(id=identity, name=identity.capitalize())
        modo = types.ModuleType('modo')
        modo.Scene = Scene
        rect = SimpleNamespace(left=lambda: 0, top=lambda: 0, width=lambda: SIZE[0], height=lambda: SIZE[1], isEmpty=lambda: False,
                               contains=lambda p: 0 <= p.x() < SIZE[0] and 0 <= p.y() < SIZE[1])
        window = SimpleNamespace(preview=SimpleNamespace(image_rect=lambda: rect), status=SimpleNamespace(setText=said.append),
                                 _picked_scene=lambda: held, _outline_light=lambda s, one: drawn.append(one['identity']) or '')
        u, v = projector(held['camera'], 600, 400)((x, y, z))
        names = {'lx': SimpleNamespace(eval=run), 'QtCore': SimpleNamespace(QPointF=lambda p: p)}
        with mock.patch.dict(sys.modules, modo=modo):
            found = function('panel.py', 'light_at', **names)(window, SimpleNamespace(x=lambda: u * SIZE[0], y=lambda: v * SIZE[1]), mode, **more)
        return found, chosen, said, drawn

    def test_selected_and_said(self):
        held = scene([light('lamp', 'SphereLight', at(1, 0, 3))])
        self.assertEqual(self.select(held, 1, 0, 3, selected=['mesh1']), (True, ['lamp'], ['Selected Lamp.'], ['lamp']))
        self.assertEqual(self.select(held, 1, 0, 3, 'add', ['mesh1'], clicked=True), (True, ['mesh1', 'lamp'], ['Selected Lamp.'], ['lamp']))
        self.assertEqual(self.select(held, 1, 0, 3, 'remove', ['lamp'], clicked=True), (True, [], ['Deselected Lamp.'], []))
        self.assertEqual(self.select(held, -2, 0)[1:3], (['lamp'], ['Selected Lamp, which lights that place most.']))

    def test_a_click_where_no_light_is_seen_says_nothing(self):
        held = scene([light('lamp', 'SphereLight', at(1, 0, 3))])
        self.assertEqual(self.select(held, -2, 0, selected=['mesh1'], clicked=True), (False, ['mesh1'], [], []))
        self.assertEqual(self.select(scene([]), 0, 0)[2], ['No light reaches that place.'])
        gone = scene([light('gone', 'SphereLight', at(1, 0, 3))])
        self.assertEqual(self.select(gone, 1, 0, 3)[::2], (False, ['The light there (gone) is not an item Modo can select.']))

    def test_an_outline_where_it_can_be_understood(self):
        """Where the light is seen, or all of its shape is in the picture: not the one edge of a softbox that reaches out of it."""
        drawn = []
        import moonray_modo.selection_outline as outlines
        for one, wanted in ((light('seen', 'SphereLight', at(1, 0, 3)), ['band']),
                            (light('cut', 'RectLight', at(2.6, 0, 3, (0, 0, -1)), width=2.0), ['band']),            # seen, half of it outside
                            (light('wide', 'RectLight', at(0, 0, 3, (0, 0, -1)), width=1.0, height=90.0), ['band']),       # its corners outside
                            (light('outside', 'SphereLight', at(40, 0, 3)), []),
                            (light('hidden', 'SphereLight', at(1, 0, 3), camera_visible=False), ['band', 'tint']),
                            (light('back', 'RectLight', at(0, 0, 6), width=9.0, height=9.0), []),
                            (light('beside', 'RectLight', at(0.5, 0, 10, (-1, 0, 0)), width=6.0, height=6.0), [])):
            held, over = scene([one]), SimpleNamespace(show_outline=lambda image, rect: drawn.append(image))
            rect = SimpleNamespace(width=lambda: SIZE[0], height=lambda: SIZE[1])
            window = SimpleNamespace(preview=SimpleNamespace(image_rect=lambda: rect), _outline=over)
            del drawn[:]
            with mock.patch.object(outlines, 'outline_image', lambda polygons, size: ['band']), \
                    mock.patch.object(outlines, 'tinted', lambda image, shape: image.append('tint')):
                self.assertEqual(function('panel.py', '_outline_light')(window, held, light_pick.lights(held)[0]), '')
            self.assertEqual(drawn[0] if drawn else [], wanted, one['identity'])

    def test_in_the_menu(self):
        panel = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        self.assertIn("menu.addAction('Select Light Here',lambda:self.light_at(point))", panel)


if __name__ == '__main__':
    unittest.main()

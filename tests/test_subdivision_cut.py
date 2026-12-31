# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What leaves a subdivision surface with the flat sides of its cage, and what the preview says of a scene brought in from
MoonRay. A tester's sphere of 24 sides, subdivided, was rendered with 24 flat sides: MoonRay cuts a subdivision surface at a
mesh_resolution of 2 or more, and at 1 joins its cage's corners by flat sides."""
import math
import pathlib
import sys
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import geometry, options, scene_settings, scene_setup, takes  # noqa: E402


def sphere(sides=24, rings=12):
    """Modo's Sphere primitive: a cage of quads, triangles at its poles."""
    points = [(0.0, -1.0, 0.0), (0.0, 1.0, 0.0)]
    points += [(math.sin(math.pi * r / rings) * math.cos(2 * math.pi * s / sides), -math.cos(math.pi * r / rings),
                math.sin(math.pi * r / rings) * math.sin(2 * math.pi * s / sides)) for r in range(1, rings) for s in range(sides)]
    at = lambda r, s: 2 + (r - 1) * sides + s % sides
    faces = [[0, at(1, s), at(1, s + 1)] for s in range(sides)] + [[1, at(rings - 1, s + 1), at(rings - 1, s)] for s in range(sides)]
    faces += [[at(r, s), at(r + 1, s), at(r + 1, s + 1), at(r, s + 1)] for r in range(1, rings - 1) for s in range(sides)]
    return points, faces


def configured(meshes, stored, materials=None):
    """A scene of these meshes made ready with these settings (scene_setup.configure): the scene."""
    scene = {'meshes': meshes, 'lights': [], 'environments': [{'name': 'Environment', 'intensity': 1.0}], 'warnings': [], 'entities': [],
             'materials': materials or {}}
    properties = types.ModuleType('moonray_modo.properties')
    source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/properties.py').read_text(encoding='utf-8')
    cut = source[source.index("LEFT_OUT = "):source.index('def scene_settings():')]
    exec(cut, properties.__dict__)
    properties.scene_settings = lambda: dict(stored)
    properties.reset_light = lambda values: ''
    package = sys.modules['moonray_modo']
    from moonray_modo import extra_geometry
    with mock.patch.dict(sys.modules, {'moonray_modo.properties': properties}), mock.patch.object(package, 'properties', properties, create=True), \
            mock.patch.object(extra_geometry, 'attach', lambda *given: None):  # (reads Modo's items)
        scene_setup.configure(scene, scene_settings.complete(stored))
    return scene


class FlatSides(unittest.TestCase):
    def test_an_estimated_density_cuts_every_subdivision_surface(self):
        """24 sides bend 15 degrees a face: a Target Face Angle of 15 or more asked for a resolution of 1."""
        points, faces = sphere()
        for level in (1, 3, 5):
            for angle in (1.0, 10.0, 14.9, 15.0, 15.1, 20.0, 45.0, 180.0):
                mesh = {'vertices': points, 'faces': faces, 'subdivision': True, 'subdivision_level': level,
                        'geometry_settings': {'override': True, 'level': level, 'angular_tessellation': True, 'tessellation_angle': angle}}
                made = geometry.prepare(mesh)['mesh_resolution']
                self.assertGreaterEqual(made, 2, (level, angle))
                self.assertLessEqual(made, 2 ** level, (level, angle))
        self.assertEqual(geometry.estimated_resolution(15.0, {'level': 3, 'tessellation_angle': 5.0}), 3)

    def test_the_limit_that_leaves_surfaces_uncut_is_said(self):
        held = dict(options.render_values({}), enable_max_geometry_resolution=True, max_geometry_resolution=1)
        ball, box = {'name': 'Ball', 'subdivision': True}, {'name': 'Box'}
        said = [w for w in configured([dict(ball), dict(box)], {'render': held})['warnings'] if 'flat sides' in w]
        self.assertEqual(len(said), 1)
        self.assertIn('Ball', said[0])
        self.assertNotIn('Box', said[0])
        self.assertIn('Limit Geometry Resolution', said[0])
        # At 2 each edge is cut, and a limit that is off holds nothing back.
        for other in (dict(held, max_geometry_resolution=2), dict(held, enable_max_geometry_resolution=False)):
            self.assertFalse([w for w in configured([dict(ball)], {'render': other})['warnings'] if 'flat sides' in w])
        self.assertFalse([w for w in configured([dict(box)], {'render': held})['warnings'] if 'flat sides' in w])
        many = configured([{'name': 'Ball %d' % i, 'subdivision': True} for i in range(7)], {'render': held})['warnings']
        self.assertTrue([w for w in many if 'Ball 0, Ball 1, Ball 2 and 4 more' in w])


class SolidForWantOfBounces(unittest.TestCase):
    """A tester's planets: clouds and air solid, with the scene's Presence at 0 (Render Settings > Bounces), where MoonRay takes
    every see-through surface as wholly there."""
    CLOUDS = {'node_graph': {'nodes': {'surface': {'type': 'DwaBaseMaterial', 'inputs': {'presence': 'mask'}}, 'mask': {'type': 'ImageMap'}}}}
    WORDS = 'See-through surfaces are solid'

    def said(self, depth, materials):
        held = dict(options.render_values({}), max_presence_depth=depth)
        return [w for w in configured([], {'render': held}, materials)['warnings'] if self.WORDS in w]

    def test_it_is_said_with_the_materials_names(self):
        said = self.said(0, {'Clouds': self.CLOUDS, 'Ground': {'roughness': 0.5}})
        self.assertEqual(len(said), 1)
        self.assertIn('Clouds', said[0])
        self.assertNotIn('Ground', said[0])
        many = self.said(0, {'Clouds %d' % i: self.CLOUDS for i in range(5)})
        self.assertIn('Clouds 0, Clouds 1, Clouds 2 and 2 more', many[0])

    def test_not_where_a_ray_may_pass_or_nothing_is_see_through(self):
        for depth in (1, 16):
            self.assertEqual(self.said(depth, {'Clouds': self.CLOUDS}), [])
        self.assertEqual(self.said(0, {'Ground': {'roughness': 0.5}}), [])


class EnvironmentLeftOutByAnImport(unittest.TestCase):
    MARK = 'modo_environment_left_out'

    def entry(self):
        return next(entry for entry in scene_settings.FIELDS if entry['key'] == 'modo_environment')

    def said(self, stored):
        scene = configured([], stored)
        return scene['environments'], [w for w in scene['warnings'] if 'import turned it off' in w]

    def test_it_is_said_while_the_import_s_choice_holds(self):
        self.assertEqual(self.said({'modo_environment': False, self.MARK: True})[0], [])
        self.assertEqual(len(self.said({'modo_environment': False, self.MARK: True})[1]), 1)
        # Turned off by the artist: nothing to tell. On again: there.
        self.assertEqual(self.said({'modo_environment': False})[1], [])
        shown, told = self.said({'modo_environment': True, self.MARK: True})
        self.assertEqual((len(shown), told), (1, []))

    def test_the_artist_s_own_choice_takes_the_mark_away(self):
        for value in (True, False):
            stored = {'modo_environment': False, self.MARK: True}
            scene_settings.put(stored, self.entry(), value)
            self.assertEqual(stored, {'modo_environment': value})

    def test_the_import_leaves_its_mark(self):
        text = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/rdl_import.py').read_text(encoding='utf-8')
        off = text.index("stored['modo_environment'] = False")
        self.assertIn('stored[properties.LEFT_OUT] = True', text[off:off + 260])


class SettingsAnImportBrings(unittest.TestCase):
    def test_what_it_changes_is_said_with_what_was(self):
        before = scene_settings.complete({})
        brought = dict(options.render_values({}), max_presence_depth=0, enable_max_geometry_resolution=1, max_geometry_resolution=1)
        after = scene_settings.complete({'render': brought})
        self.assertEqual(takes.said(before, after, ' before'), 'Bounces: Presence 0 (16 before), Limit Geometry Resolution On (Off before), '
                                                               'Geometry Resolution Limit 1 (1024 before)')
        self.assertEqual(takes.said(before, before, ' before'), '')


class LightsOfMoonRaysOwn(unittest.TestCase):
    def test_a_scene_they_light_is_not_said_to_have_none(self):
        """"No lights are visible. The scene is lit by the environment" stood over a scene of five MoonRay lights: they are read
        with the MoonRay items, not among the Modo lights the notice counted."""
        text = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/host.py').read_text(encoding='utf-8')
        read = text[text.index("    for item in scene.items('light'):\n        if not render_visible(item):"):text.index("'No lights are visible.")]
        own = read[read.index('if moonray_class(item) in NATIVE_LIGHTS and not prototyped:'):]
        self.assertIn('shining = shining or', own[:own.index('continue')])
        self.assertIn("!= 'PortalLight'", own[:own.index('continue')])
        dome = read[read.index("if item.type == 'domeLight':"):]
        self.assertIn('shining = shining or', dome[:dome.index('continue')])
        self.assertIn("if not result['lights'] and not shining and lit and list(scene.items('light')):", read)


if __name__ == '__main__':
    unittest.main()

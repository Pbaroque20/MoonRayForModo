# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""An edited material that asks something else of its meshes (a noise put on it, a projection, a picture on a plain material: their UVs; a node in
reference space: rest positions) has the meshes that wear it read again, and no others (host.asked_of). The whole scene was read for it: 1 s of
Modo's thread for a car, 10 s for the largest, on 2026-12-31. And only the meshes with a material in reference space are sent rest positions."""
import ast
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python'
sys.path.insert(0, str(KIT))
for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
from moonray_modo import rdla, reference_points  # noqa: E402

HOST = (KIT / 'moonray_modo/host.py').read_text(encoding='utf-8')
NOISE = {'layers': [{'coordinate_key': 'modo_uv_1', 'projection': 'planar', 'locator_matrix': rdla.IDENTITY}]}
GLITTER = {'native_shader': 'DwaBaseMaterial', 'native_parameters': {'show_glitter': True}}


def mesh(identity, *tags, **more):
    return dict({'identity': identity, 'name': identity, 'face_materials': list(tags)}, **more)


class Asked(unittest.TestCase):
    def setUp(self):
        wanted = ('smoothing_said', 'asked_anew', 'asked_of', 'maps_newly_wanted', 'tags_in')
        held = [node for node in ast.parse(HOST).body if isinstance(node, ast.FunctionDef) and node.name in wanted]
        self.assertEqual(len(held), len(wanted))
        self.tension, self.maps = [], set()
        self.space = {'__package__': 'moonray_modo', '__name__': 'moonray_modo.host', 'painted_wanted': lambda reading: self.maps,
                      'tension_maps': lambda materials: [tag for tag in materials if materials[tag].get('tension')]}
        exec(compile(ast.Module(body=held, type_ignores=[]), 'host.py', 'exec'), self.space)
        self.meshes = [mesh('tyre|False|', 'rubber', 'steel'), mesh('door|False|', 'paint'), mesh('door|True|', 'paint', 'steel'), mesh('floor|False|', 'untold')]

    def asked(self, now, then, **more):
        return self.space['asked_of'](now, then, {'materials': dict({'rubber': {}, 'steel': {}, 'paint': {}, '': {}}, **more)}, self.meshes)

    def test_the_meshes_that_wear_it(self):
        self.assertEqual(self.asked({'rubber': NOISE}, {'rubber': {}}), {'tyre'})
        self.assertEqual(self.asked({'steel': NOISE}, {'steel': {}}), {'tyre', 'door'})
        self.assertEqual(self.asked({'paint': GLITTER, 'steel': {}}, {'paint': {}, 'steel': {}}), {'door'})
        self.assertEqual(self.asked({'paint': {'modo_smoothing_angle': 10.0}}, {'paint': {'modo_smoothing_angle': 40.0}}), {'door'})
        self.assertEqual(self.asked({'paint': NOISE}, {'paint': NOISE}), set())

    def test_one_that_came_or_went(self):
        self.assertEqual(self.asked({'rubber': {}}, {}), {'tyre'})
        self.assertEqual(self.asked({}, {'paint': {}}), {'door'})

    def test_the_base_material_is_worn_where_a_tag_has_none(self):
        self.assertEqual(self.asked({'': NOISE}, {'': {}}), {'floor'})
        self.assertEqual(self.asked({'': NOISE}, {'': {}}, untold={}), set())

    def test_a_weight_map_is_asked_of_the_meshes_that_have_it(self):
        self.meshes += [mesh('arm|False|', 'skin', _vertex_maps=['Wear', 'Spine']), mesh('leg|False|', 'skin', _vertex_maps=['Spine']),
                        mesh('hand|False|', 'skin', _vertex_maps=['Wear'], point_attributes={'Wear': {}})]
        self.maps = {'Wear'}
        self.assertEqual(self.asked({'paint': {}}, {'paint': {}}, skin={}), {'arm'})

    def test_what_is_asked_of_every_mesh_reads_the_scene(self):
        self.assertIsNone(self.asked({'paint': {'tension': 1}}, {'paint': {}}))

    def test_the_tags_of_a_mesh_as_it_is_gathered(self):
        whole = ([[0, 1, 2], [0, 2, 3]], ['paint', 'steel'], [], [], {})
        by_polygon = [([0, 1, 2], 'rubber', [], [], {}), ([0, 2, 3], '', [], [], {})]
        self.assertEqual(self.space['tags_in']({(False, ''): whole, (True, 'uv'): by_polygon}), {'paint', 'steel', 'rubber', ''})

    def test_the_reading_goes_by_it(self):
        at = HOST.index("again = asked_of(made, gone, result, stay)")
        follows = HOST[at:at + 700]
        self.assertIn('if again is None or read_alone(scene, again, reuse_geometry):', follows)
        self.assertIn("return snapshot(evaluated_geometry=False)", follows)
        self.assertIn('dirty_meshes = set(dirty_meshes or ()) | again', follows)
        # The panel takes it as an edit of those meshes: what shapes them and which there are is noted anew, the files looked into.
        panel = (KIT / 'moonray_modo/panel.py').read_text(encoding='utf-8')
        self.assertIn('if reuse and material_edit.AGAIN:reuse=dict(', panel)


class Alone(unittest.TestCase):
    def test_not_where_curves_or_particles_hang_on_them(self):
        from moonray_modo import incremental

        class Item:
            type = 'mesh'

        class Scene:
            replicators = ()

            def item(self, identity):
                if identity == 'gone':
                    raise LookupError(identity)
                return Item()

            def items(self, kind, superType=True):
                return self.replicators
        scene = Scene()
        self.assertEqual(incremental.read_alone(scene, {'tyre'}, {}), '')
        # (Curves, fur and loose points stay as they were, but for those of the meshes read: extra_geometry.Kept.)
        for cache in ({'extra_geometry': [{}], '_extras_told': {}}, {'particle_items': ['rain']}):
            self.assertEqual(incremental.read_alone(scene, {'tyre'}, cache), '', cache)
        for identities, cache in (({'gone'}, {}), ({'tyre'}, {'extra_geometry': [{}]}), ({'tyre'}, {'particle_items': ['tyre']})):
            self.assertTrue(incremental.read_alone(scene, identities, cache), (identities, cache))
        scene.replicators = (1,)
        self.assertTrue(incremental.read_alone(scene, {'tyre'}, {}))


class RestPositions(unittest.TestCase):
    def test_the_tags_that_ask_and_who_wears_them(self):
        materials = {'': {}, 'flakes': GLITTER, 'paint': {}}
        self.assertEqual(reference_points.tags(materials), {'flakes'})
        self.assertTrue(reference_points.on(mesh('a', 'paint', 'flakes'), {'flakes'}, materials))
        self.assertFalse(reference_points.on(mesh('a', 'paint', 'untold'), {'flakes'}, materials))
        self.assertTrue(reference_points.on(mesh('a', 'untold'), {''}, materials))
        self.assertTrue(reference_points.on({'identity': 'a', 'material': 'flakes'}, {'flakes'}, materials))
        self.assertFalse(reference_points.on(mesh('a', 'paint'), set(), materials))

    def test_only_those_meshes_are_sent_them(self):
        points = [[0, 0, 0], [1, 0, 0], [0, 1, 0]]
        scene = {'camera': {'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 4, 1], 'focal_mm': 50, 'film_mm': 36},
                 'materials': {'': {'color': [.5, .5, .5]}, 'flakes': dict(GLITTER, color=[.5, .5, .5]), 'paint': {'color': [.2, .3, .5]}},
                 'meshes': [{'name': tag, 'identity': tag, 'vertices': points, 'faces': [[0, 1, 2]], 'matrix': rdla.IDENTITY, 'face_materials': [tag]}
                            for tag in ('flakes', 'paint', 'untold')]}
        text = rdla.scene_text(scene)
        self.assertEqual(text.count('["vec3f_key"] = "ref_P"'), 1)


if __name__ == '__main__':
    unittest.main()

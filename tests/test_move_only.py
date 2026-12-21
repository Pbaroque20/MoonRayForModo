# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A drag that only moves things is followed from the scene sent last, its matrices made new and nothing else read
(incremental.move_only); anything it cannot vouch for is read the usual way (None)."""
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo.incremental import move_only


def where(item):
    return [item.id, 'now']


class MoveOnly(unittest.TestCase):
    def setUp(self):
        fake = types.ModuleType('moonray_modo.host')
        fake.world_matrix = Mock(side_effect=where)
        self.patch = patch.dict(sys.modules, {'moonray_modo.host': fake})
        self.patch.start()
        self.matrix = fake.world_matrix

    def tearDown(self):
        self.patch.stop()

    def scene(self, owner='mesh', children=(), others=None, kind='translation'):
        items = {name: SimpleNamespace(id=name, type='mesh', children=Mock(return_value=[]))
                 for name in ('mesh', 'other', 'cam', 'light', 'root')}
        for name in children:
            items[name] = SimpleNamespace(id=name, type='mesh')
        items[owner].children = Mock(return_value=[items[name] for name in children])
        items['move'] = SimpleNamespace(id='move', type=kind,
                                        itemGraph=lambda _: SimpleNamespace(forward=lambda: [items[owner]]))
        items['lens'] = SimpleNamespace(id='cam', type='camera')
        return SimpleNamespace(items=Mock(side_effect=lambda kind, **kw: (others or {}).get(kind, [])),
                               item=lambda identity: items['lens'] if identity == 'cam' else items[identity])

    def snapshot(self, **extra):
        base = {'camera': {'identity': 'cam', 'matrix': ['cam', 'then'], 'focal_mm': 50},
                'meshes': [{'identity': 'mesh|0|uv', 'matrix': ['mesh', 'then']}, {'identity': 'other|0|uv', 'matrix': ['other', 'then']}],
                'lights': [{'identity': 'light', 'matrix': ['light', 'then']}], 'materials': {'': {}}, 'width': 640}
        base.update(extra)
        return base

    def test_a_mesh_moved_is_given_its_place_and_the_rest_kept(self):
        before = self.snapshot()
        after = move_only(self.scene(), before, ['move'])
        self.assertEqual([m['matrix'] for m in after['meshes']], [['mesh', 'now'], ['other', 'then']])
        self.assertIs(after['lights'], before['lights'])
        self.assertIs(after['camera'], before['camera'])
        self.assertEqual(before['meshes'][0]['matrix'], ['mesh', 'then'])

    def test_the_camera_moved_by_navigating(self):
        after = move_only(self.scene(), self.snapshot(), [], camera_moved=True)
        self.assertEqual(after['camera'], {'identity': 'cam', 'matrix': ['cam', 'now'], 'focal_mm': 50})

    def test_the_camera_moved_by_its_transform(self):
        after = move_only(self.scene(owner='cam'), self.snapshot(), ['move'])
        self.assertEqual(after['camera']['matrix'], ['cam', 'now'])

    def test_an_item_named_by_where_it_stands_is_read_the_usual_way(self):
        # A mesh named by a material (a texture locator's place), an environment (a sky's sun), a scene reference.
        for part, value in (('materials', {'tag': {'locator': 'mesh'}}), ('environments', [{'sun_identity': 'mesh'}]),
                            ('scene_references', [{'item': 'mesh'}])):
            self.assertIsNone(move_only(self.scene(), self.snapshot(**{part: value}), ['move']), part)

    def test_a_texture_locator_turned_is_read_the_usual_way(self):
        """An environment picture's rotation dragged (its Texture Locator's Rotation Y, by the Properties slider or the
        Transform tool): the scene records the rotation as numbers, so the locator is named nowhere, and each step went
        out with the old environment, the release too (a tester, 2026-12-21, XPU2 RT). Refused, it is read anew."""
        scene = self.scene(owner='other')
        scene.item('other').type = 'txtrLocator'
        self.assertIsNone(move_only(scene, self.snapshot(environments=[{'layers': [{'rotation': 144.9}]}]), ['move']))
        from moonray_modo.incremental import REFUSED
        self.assertEqual(REFUSED[0], 'a texture locator')

    def test_a_light_moved_is_given_its_place(self):
        """A light hanging from the item moved (or moved itself): its record is only its place, made new as a mesh's is.
        Up to 0.5.7.1 every light dragged was read the usual way, each step (the user, 2026-11-29)."""
        before = self.snapshot(production={'lights': {'light': {'link': 'mesh'}}}, native_light_links={'light': ['mesh']})
        after = move_only(self.scene(children=('light',)), before, ['move'])
        self.assertIsNotNone(after)
        self.assertEqual(after['lights'], [{'identity': 'light', 'matrix': ['light', 'now']}])
        self.assertEqual(before['lights'], [{'identity': 'light', 'matrix': ['light', 'then']}])   # the scene sent last kept
        self.assertEqual(after['meshes'][0]['matrix'], ['mesh', 'now'])

    def test_a_moonray_item_moved_is_given_its_place(self):
        entity = {'identity': 'light', 'class': 'RectLight', 'matrix': ['light', 'then'], 'matrix_close': ['light', 'then'], 'parameters': {}}
        filter_ = {'identity': 'filt', 'class': 'BarnDoorLightFilter', 'matrix': ['filt', 'then'], 'parameters': {'light': 'light'}}
        before = self.snapshot(lights=[], entities=[entity, filter_], asset_owners={'light': {'matrix': ['light', 'then']}})
        after = move_only(self.scene(children=('light',)), before, ['move'])
        self.assertIsNotNone(after)
        self.assertEqual(after['entities'][0]['matrix'], ['light', 'now'])
        self.assertEqual(after['entities'][0]['matrix_close'], ['light', 'now'])
        self.assertIs(after['entities'][1], filter_)
        self.assertEqual(after['asset_owners']['light']['matrix'], ['light', 'now'])
        self.assertEqual(before['entities'][0]['matrix'], ['light', 'then'])

    def test_a_light_placed_by_more_than_its_matrix_is_read_the_usual_way(self):
        # A Mesh Light (its Prototype's shape).
        mesh_light = self.snapshot(lights=[{'identity': 'light', 'kind': 'MeshLight', 'matrix': [], 'shape': {}}])
        self.assertIsNone(move_only(self.scene(children=('light',)), mesh_light, ['move']))
        # A sun placed by its Sun Position channels.
        scene = self.scene(children=('light',))
        sun = scene.item('light')
        sun.channel = Mock(return_value=SimpleNamespace(get=lambda: True))
        placed_sun = self.snapshot(lights=[{'identity': 'light', 'kind': 'DistantLight', 'matrix': []}])
        self.assertIsNone(move_only(scene, placed_sun, ['move']))
        sun.channel = Mock(return_value=SimpleNamespace(get=lambda: False))
        self.assertIsNotNone(move_only(scene, placed_sun, ['move']))

    def test_what_is_not_a_move_is_read_the_usual_way(self):
        self.assertIsNone(move_only(self.scene(kind='mesh'), self.snapshot(), ['move']))
        self.assertIsNone(move_only(self.scene(), self.snapshot(), ['cam']))

    def test_with_instances_every_mesh_is_asked_where_it_stands(self):
        # Modo may move more than the item moved carries: as a move read the usual way, every mesh is asked.
        after = move_only(self.scene(others={'meshInst': [object()]}), self.snapshot(), ['move'])
        self.assertEqual([m['matrix'] for m in after['meshes']], [['mesh', 'now'], ['other', 'now']])
        # Still read the usual way where what it carries is named by where it stands.
        self.assertIsNone(move_only(self.scene(others={'meshInst': [object()]}), self.snapshot(materials={'tag': {'locator': 'mesh'}}), ['move']))

    def test_volumes_and_dicing_cameras_are_read_the_usual_way(self):
        volume = self.snapshot(meshes=[{'identity': 'mesh|0|uv', 'matrix': [], 'volumetric': True}])
        self.assertIsNone(move_only(self.scene(), volume, ['move']))
        self.assertIsNone(move_only(self.scene(), self.snapshot(dicing_camera={'identity': 'cam'}), [], camera_moved=True))


if __name__ == '__main__':
    unittest.main()

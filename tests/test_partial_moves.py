# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A move after the scene was read is never a whole reading again (incremental.classify): any item moved (a group, a
locator, the root a car hangs from) has every mesh that stands with its item asked where it now is, instances among
them; only copies that stand with no item of their own (a replicator's), meshes given another shape and meshes textured by
a projection are read again from Modo. A car with instances had every move of a part read whole, 28 s."""
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import incremental, shapes  # noqa: E402

HERE = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 2, 0, 0, 1]
THERE = HERE[:12] + [7, 0, 0, 1]


def host(where):
    """The plugin's host module, which needs Modo: only where an item stands is asked of it."""
    fake = ModuleType('moonray_modo.host')
    fake.world_matrix = lambda item: where.get(item.id, HERE)
    return mock.patch.dict(sys.modules, {'moonray_modo.host': fake})


def item(identity, kind, owners=()):
    graphs = {'xfrmCore': list(owners)}
    return SimpleNamespace(id=identity, type=kind, children=lambda recursive=False: [],
                           itemGraph=lambda name: SimpleNamespace(forward=lambda: graphs.get(name, [])))


def scene(items, kinds=None):
    held = {i.id: i for i in items}
    return SimpleNamespace(item=lambda identity: held[identity], items=lambda kind, superType=False: (kinds or {}).get(kind, []))


def noted(driven=False, **meshes):
    """What a reading noted of the meshes others shape (shapes.note): each by its name, with the items that shape it."""
    return {'meshes': {name: shapes.Shaped(frozenset(by), frozenset(by), True, None) for name, by in meshes.items()}, 'driven': driven}


class Standing(unittest.TestCase):
    def test_meshes_and_instances_stand_with_their_items(self):
        snapshot = {'meshes': [
            {'identity': 'body|paint|0', 'source_item': 'body', 'matrix': HERE},
            {'identity': 'wheel|rubber|0', 'source_item': 'wheel', 'matrix': HERE, 'instances': [HERE, THERE],
             'instance_ids': ['wheel|0', 'wheelInst|0']}]}
        with host({'wheelInst': THERE}):
            followed, loose = incremental.standing(scene([item('body', 'mesh'), item('wheel', 'mesh'), item('wheelInst', 'meshInst')]), snapshot)
        self.assertTrue(followed)
        self.assertEqual(loose, set())

    def test_a_replicators_copies_are_loose(self):
        snapshot = {'meshes': [
            {'identity': 'body|paint|0', 'source_item': 'body', 'matrix': HERE},
            {'identity': 'rivet|steel|0', 'source_item': 'rivets', 'matrix': HERE, 'instances': [THERE, THERE],
             'instance_ids': ['rivets|0', 'rivets|1']}]}
        with host({}):
            followed, loose = incremental.standing(scene([item('body', 'mesh'), item('rivets', 'replicator')]), snapshot)
        self.assertTrue(followed)
        self.assertEqual(loose, {'rivets'})
        with host({}):
            self.assertFalse(incremental.stands_with_items(scene([item('body', 'mesh'), item('rivets', 'replicator')]), snapshot))


class Moves(unittest.TestCase):
    def setUp(self):
        self.group = item('wheels', 'groupLocator')
        self.move = item('move', 'translation', owners=[self.group])
        self.cache = {'_evaluated_data': {}, '_item_transforms': True, 'materials': {}, '_shapes': noted(),
                      'meshes': [{'identity': 'wheel|rubber|0', 'source_item': 'wheel', 'material': 'rubber'}]}

    def test_moving_a_group_follows_its_meshes(self):
        found = scene([self.group, self.move])
        self.assertEqual(incremental.classify(found, {'move'}, self.cache), 'transforms')

    def test_moving_with_a_replicator_reads_its_copies_again(self):
        self.cache['_loose_items'] = {'rivets'}
        found = scene([self.group, self.move])
        self.assertEqual(incremental.classify(found, {'move'}, self.cache), {'dirty_meshes': {'rivets'}, 'placements': True})

    def test_moving_a_joint_reads_what_it_bends_whatever_the_surfaces_setting(self):
        self.cache['_shapes'] = noted(body=['wheels', 'hip'], prop=['bone'])
        for evaluated in ({}, None):
            self.cache['_evaluated_data'] = evaluated
            found = scene([self.group, self.move, item('body', 'mesh'), item('prop', 'mesh')])
            self.assertEqual(incremental.classify(found, {'move'}, self.cache), {'dirty_meshes': {'body'}, 'placements': True})

    def test_a_drag_looks_at_the_shapes_once(self):
        found, known = scene([self.group, self.move]), {}
        with mock.patch.object(shapes, 'reshaped', return_value=set()) as asked:
            for _ in range(3):
                self.assertEqual(incremental.classify(found, {'move'}, self.cache, known), 'transforms')
            self.assertEqual(asked.call_count, 1)
            incremental.classify(found, {'move'}, self.cache)
            self.assertEqual(asked.call_count, 2)

    def test_a_light_that_carries_a_falloff(self):
        lamp = item('lamp', 'spotLight')
        found = scene([lamp, item('turn', 'rotation', owners=[lamp])])
        self.assertIs(incremental.classify(found, {'turn'}, self.cache), True)
        self.cache['_shapes'] = noted(body=['lamp'])
        self.assertEqual(incremental.classify(found, {'turn'}, self.cache), {'dirty_meshes': {'body'}, 'placements': True})

    def test_where_modo_cannot_say_what_shapes_the_meshes_the_scene_is_read(self):
        self.cache['_shapes'] = None
        self.assertIs(incremental.classify(scene([self.group, self.move]), {'move'}, self.cache), False)

    def test_an_edited_cage_reads_what_it_wraps_too(self):
        cache = {'meshes': [], 'materials': {}, '_shapes': noted(body=['cage'], prop=['bone'])}
        meshes = [SimpleNamespace(id=name, type='mesh', channel=lambda name: SimpleNamespace(get=lambda: 0)) for name in ('cage', 'body', 'prop')]
        self.assertEqual(incremental.classify(scene(meshes), {'cage'}, cache), {'dirty_meshes': {'cage', 'body'}, 'shading_kept': True})
        cache['_shapes'] = None
        self.assertIs(incremental.classify(scene(meshes), {'cage'}, cache), False)

    def test_unfollowed_meshes_keep_the_whole_reading(self):
        self.cache['_item_transforms'] = False
        self.assertFalse(incremental.classify(scene([self.group, self.move]), {'move'}, self.cache))


class Refresh(unittest.TestCase):
    def test_instances_are_asked_by_their_item_and_loose_copies_keep_their_places(self):
        snapshot = {'meshes': [
            {'identity': 'wheel|rubber|0', 'source_item': 'wheel', 'matrix': HERE, 'instances': [HERE, HERE],
             'instance_ids': ['wheel|0', 'wheelInst|0']},
            {'identity': 'rivet|steel|0', 'source_item': 'rivets', 'matrix': HERE}]}
        found = scene([item('wheel', 'mesh'), item('wheelInst', 'meshInst'), item('rivets', 'replicator')],
                      kinds={'meshInst': ['wheelInst']})
        with host({'wheel': THERE, 'wheelInst': THERE, 'rivets': THERE}):
            incremental.refresh_transforms(found, snapshot, None, loose={'rivets'})
        self.assertEqual(snapshot['meshes'][0]['instances'], [THERE, THERE])
        self.assertEqual(snapshot['meshes'][1]['matrix'], HERE)

    def test_an_unmoved_mesh_keeps_its_matrix_to_the_last_digit(self):
        # Modo's render cache and the item's world matrix differ in their last digits: a new matrix for each would have
        # the renderer take every mesh for edited.
        read = [v + 1e-9 for v in HERE]
        snapshot = {'meshes': [{'identity': 'body|paint|0', 'source_item': 'body', 'matrix': read},
                               {'identity': 'door|paint|0', 'source_item': 'door', 'matrix': HERE}]}
        found = scene([item('body', 'mesh'), item('door', 'mesh')], kinds={'chanModify': ['cm']})
        with host({'door': THERE}):
            incremental.refresh_transforms(found, snapshot, None)
        self.assertIs(snapshot['meshes'][0]['matrix'], read)
        self.assertEqual(snapshot['meshes'][1]['matrix'], THERE)

    def test_an_instance_read_as_a_mesh_of_its_own_stands_where_it_does(self):
        # A texture projected onto it from where it stands (host._snapshot). Each such instance jumped onto its mesh once that was moved.
        there, else_where = list(THERE), [2.0] + list(THERE)[1:]
        meshes = [{'identity': 'wheel|False||wheel', 'instance_item': 'wheel', 'matrix': HERE},
                  {'identity': 'wheel|False||wheelInst', 'instance_item': 'wheelInst', 'matrix': HERE}, {'identity': 'door|0|evaluated_material_2|0', 'matrix': HERE}]
        snapshot = {'meshes': [dict(mesh) for mesh in meshes]}
        found = scene([item('wheel', 'mesh'), item('wheelInst', 'meshInst'), item('door', 'mesh')], kinds={'meshInst': ['wheelInst']})
        self.assertEqual([incremental.stands_by(mesh) for mesh in meshes], ['wheel', 'wheelInst', 'door'])
        self.assertEqual(incremental.stands_by({'identity': 'a|b|c|d', 'source_item': 'body'}), 'body')
        host_py = (Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python/moonray_modo/host.py').read_text(encoding='utf-8')
        self.assertIn("instance_item=mesh['instance_ids'][index])", host_py)
        with host({'wheel': there, 'wheelInst': else_where, 'door': HERE}):
            incremental.refresh_transforms(found, snapshot, None)
            self.assertEqual([mesh['matrix'] for mesh in snapshot['meshes']], [there, else_where, HERE])
            placed, moved = incremental.out_of_place(found, {'meshes': meshes})
        self.assertEqual(([mesh['matrix'] for mesh in placed['meshes']], moved), ([there, else_where, HERE], {'wheel', 'wheelInst'}))

    def test_a_cut_face_and_a_mesh_of_no_item_keep_their_places(self):
        # The user, 2026-12-13: a Render Boolean dragged with MoonLightIPR's RT on, "render unavailable" on the release.
        # A scene with channel modifiers has every mesh placed again, and a cut face's item (it has none) was asked for.
        snapshot = {'meshes': [{'identity': 'door|paint|0', 'source_item': 'door', 'matrix': HERE},
                               {'identity': 'modo_boolean:bool:door|paint|0', 'boolean_face': True, 'matrix': HERE},
                               {'identity': 'ghost|paint|0', 'matrix': HERE}]}
        found = scene([item('door', 'mesh')], kinds={'chanModify': ['cm']})
        with host({'door': THERE}):
            incremental.refresh_transforms(found, snapshot, None)
        self.assertEqual([m['matrix'] for m in snapshot['meshes']], [THERE, HERE, HERE])

    def test_a_move_alone_leaves_render_booleans_to_a_reading(self):
        # But for a renderer that takes their cuts step by step (test_move_only, test_cut_steps).
        source = (Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python/moonray_modo/incremental.py').read_text(encoding='utf-8')
        self.assertIn("if targets&cutting and not cuts:return _refused('a Render Boolean or what it cuts')", source)


if __name__ == '__main__':
    unittest.main()

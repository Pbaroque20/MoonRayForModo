# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A drag that only moves things is followed from the scene sent last, its matrices made new and nothing else read
(incremental.move_only); anything it cannot vouch for is read the usual way (None)."""
import math
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo.incremental import REFUSED, move_only  # noqa: E402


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

    def test_what_a_drag_reaches_is_found_once_for_all_its_steps(self):
        from moonray_modo import incremental
        known, scene, before = {}, self.scene(owner='root', children=('mesh',)), self.snapshot()
        with patch.object(incremental.shapes, 'carried', wraps=incremental.shapes.carried) as carried, \
                patch.object(incremental, 'transform_targets', wraps=incremental.transform_targets) as targets:
            steps = [move_only(scene, before, ['move'], known=known) for _ in range(3)]
            self.assertEqual((carried.call_count, targets.call_count), (1, 1))
            self.assertEqual([m['matrix'] for m in steps[2]['meshes']], [['mesh', 'now'], ['other', 'then']])
            # Other transforms reach something else.
            move_only(self.scene(owner='other'), before, {'move'}, known={})
            self.assertEqual(carried.call_count, 2)
        # Nothing is kept where no drag is, and the same is found.
        self.assertEqual(move_only(scene, before, ['move'])['meshes'], steps[0]['meshes'])

    def test_what_is_kept_goes_where_something_comes_goes_or_hangs_elsewhere(self):
        panel = (Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        tick = panel[panel.index('    def _live_tick('):]
        tick = tick[:tick.index('\n    def ', 10)]
        gone = "if full or new or gone or seen or tree:self._drag_reshaped={}"
        self.assertLess(tick.index("if not held:self._live_drag_read=self._pull_waits=self.left_to_modo=False;self._drag_reshaped={}"), tick.index(gone))
        self.assertLess(tick.index(gone), tick.index('known=self._drag_reshaped)'))
        self.assertEqual(tick.count('known=self._drag_reshaped)'), 1)
        # (An item hung elsewhere is told as a change to the whole scene, unless it came or went with it.)
        changes = (Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python/moonray_modo/changes.py').read_text(encoding='utf-8')
        self.assertIn('def full(self):return bool(self._full or self.new or self.gone or self.doubts or self.hung or self.seen or self.tree)', changes)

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

    def test_a_render_boolean_and_what_it_cuts(self):
        # Their cut faces are made again (render_booleans.followed), where the renderer takes them: XPU2 RT (cut_steps).
        knife = {'identity': 'other', 'surface': None, 'cuts': ['mesh|0|uv'], 'matrix': ['other', 'then']}
        scene = self.snapshot(render_booleans=[knife], meshes=self.snapshot()['meshes'][:1])
        asked = []

        def followed(result, places, come_and_go=False, works=True):
            asked.append(({mesh['identity']: mesh['matrix'] for mesh in result['meshes']}, places))
            return works
        with patch('moonray_modo.render_booleans.followed', followed):
            for owner in ('mesh', 'other'):
                self.assertIsNone(move_only(self.scene(owner=owner), scene, ['move']))      # no renderer that takes them
            self.assertEqual(asked, [])
            # The part, named by the scene among what is cut, and the cutter: each where it now is before the cuts are made.
            self.assertIsNotNone(move_only(self.scene(owner='mesh'), scene, ['move'], cuts=True))
            self.assertIsNotNone(move_only(self.scene(owner='other'), scene, ['move'], cuts=True))
            self.assertEqual(asked, [({'mesh|0|uv': ['mesh', 'now']}, {}), ({'mesh|0|uv': ['mesh', 'then']}, {'other': ['other', 'now']})])
            # Both at once, as a group carries them.
            asked.clear()
            self.assertIsNotNone(move_only(self.scene(owner='root', children=('mesh', 'other')), scene, ['move'], cuts=True))
            self.assertEqual(asked, [({'mesh|0|uv': ['mesh', 'now']}, {'other': ['other', 'now']})])
            # Named by its place elsewhere, a part is read the usual way with cuts too; and a light moved alone cuts nothing.
            self.assertIsNone(move_only(self.scene(), dict(scene, materials={'tag': {'locator': 'mesh'}}), ['move'], cuts=True))
            asked.clear()
            self.assertIsNotNone(move_only(self.scene(owner='light'), scene, ['move'], cuts=True))
            self.assertEqual(asked, [])
        # A cut that cannot be told so: refused for the cutter and what it cuts; a part that is not cut moves as any other does.
        with patch('moonray_modo.render_booleans.followed', lambda result, places, come_and_go=False: False):
            self.assertIsNone(move_only(self.scene(owner='other'), scene, ['move'], cuts=True))
            self.assertIsNone(move_only(self.scene(owner='mesh'), scene, ['move'], cuts=True))
            whole = dict(scene, render_booleans=[dict(knife, cuts=[])])
            self.assertEqual(move_only(self.scene(owner='mesh'), whole, ['move'], cuts=True)['meshes'][0]['matrix'], ['mesh', 'now'])

    def test_volumes_and_dicing_cameras_are_read_the_usual_way(self):
        volume = self.snapshot(meshes=[{'identity': 'mesh|0|uv', 'matrix': [], 'volumetric': True}])
        self.assertIsNone(move_only(self.scene(), volume, ['move']))
        self.assertIsNone(move_only(self.scene(), self.snapshot(dicing_camera={'identity': 'cam'}), [], camera_moved=True))



def turn(degrees):
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return [c, 0.0, -s, 0.0, 0.0, 1.0, 0.0, 0.0, s, 0.0, c, 0.0, 0.0, 0.0, 0.0, 1.0]


class Skies(unittest.TestCase):
    """An environment's picture turned by its Texture Locator, followed step by step where the renderer takes it as a move (XPU2 RT; the user,
    2026-12-30: "see if you can make the environment hdri rotations also draggable instead of updating on release")."""

    def setUp(self):
        fake = types.ModuleType('moonray_modo.host')
        self.places = {'locator': turn(35), 'second': turn(0)}
        fake.world_matrix = lambda item: list(self.places[item.id])
        self.patch = patch.dict(sys.modules, {'moonray_modo.host': fake})
        self.patch.start()

    def tearDown(self):
        self.patch.stop()

    def scene(self, top='environment'):
        """An environment (or a material group) whose layers 'picture' and 'pattern' are placed by two locators, the first of them turned."""
        parent = SimpleNamespace(id='env', type=top, parent=None)
        layers = {'locator': SimpleNamespace(id='picture', type='imageMap', parent=parent), 'second': SimpleNamespace(id='pattern', type='grid', parent=parent)}
        items = {name: SimpleNamespace(id=name, type='txtrLocator', children=Mock(return_value=[]), itemGraph=lambda _, held=layer: SimpleNamespace(reverse=lambda: [held]))
                 for name, layer in layers.items()}
        items['turned'] = SimpleNamespace(id='turned', type='rotation', itemGraph=lambda _: SimpleNamespace(forward=lambda: [items['locator']]))
        return SimpleNamespace(items=Mock(return_value=[]), item=lambda identity: items[identity])

    def snapshot(self, *environments):
        return {'camera': {'identity': 'cam', 'matrix': turn(0)}, 'meshes': [{'identity': 'mesh|0', 'matrix': turn(0)}], 'environments': list(environments), 'width': 640}

    PICTURE = {'kind': 'image', 'layer_identity': 'picture', 'path': 'sky.exr', 'matrix': turn(0)}
    PLAIN = {'kind': 'color', 'layer_identity': 'plain', 'color': [1, 1, 1]}

    def test_a_picture_turned(self):
        before = self.snapshot(dict(self.PICTURE, identity='env', intensity=3.0), {'kind': 'constant', 'zenith': [1, 1, 1]})
        after = move_only(self.scene(), before, ['turned'], skies=True)
        self.assertEqual(after['environments'], [dict(before['environments'][0], matrix=turn(35)), before['environments'][1]])
        self.assertIs(after['environments'][1], before['environments'][1])
        self.assertIs(after['meshes'], before['meshes'])      # (nothing else of the scene is looked at)
        self.assertEqual(before['environments'][0]['matrix'], turn(0))
        # The other engines read it anew at the release.
        self.assertIsNone(move_only(self.scene(), before, ['turned']))
        self.assertEqual(REFUSED[0], 'a texture locator')

    def test_one_in_layers_that_turn_as_one(self):
        stack = {'kind': 'stack', 'identity': 'env', 'layers': [dict(self.PICTURE, opacity=.5), self.PLAIN]}
        after = move_only(self.scene(), self.snapshot(stack), ['turned'], skies=True)
        self.assertEqual(after['environments'][0]['layers'], [dict(stack['layers'][0], matrix=turn(35)), self.PLAIN])
        # Not where its layers are baked anew: with a sky or a gradient, which stand upright, or a layer placed apart.
        for other in ({'kind': 'grad4', 'layer_identity': 'sky'}, {'kind': 'procedural', 'layer_identity': 'pattern', 'matrix': turn(0)},
                      dict(self.PLAIN, projection={'type': 'planar'})):
            self.assertIsNone(move_only(self.scene(), self.snapshot(dict(stack, layers=[stack['layers'][0], other])), ['turned'], skies=True), other)
            self.assertEqual(REFUSED[0], 'a texture locator')

    def test_a_texture_on_a_surface_is_read_the_usual_way(self):
        self.assertIsNone(move_only(self.scene('polyRender'), self.snapshot(self.PICTURE), ['turned'], skies=True))
        # As is a picture the scene sent does not have (its environment switched off, or covered by another).
        self.assertIsNone(move_only(self.scene(), self.snapshot(dict(self.PICTURE, layer_identity='another')), ['turned'], skies=True))


if __name__ == '__main__':
    unittest.main()

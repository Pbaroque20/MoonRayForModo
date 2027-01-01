# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The surfaces of a scene without Modo's render cache (surface_list): what the adapter is told, when the list is left to
Modo, and the one order both ways are put in. That the adapter's list is Modo's own is for Modo to say
(tools/probe_cl_surface_list.py)."""
import json
import os
import pathlib
import sys
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python'
sys.path.insert(0, str(KIT))

from moonray_modo import geometry_cache, scene_meshes, surface_list


def surface(number, source, item, copy=-1, **more):
    return dict({'id': number, 'source_id': source, 'source_item': item, 'instance_index': copy, 'layers': []}, **more)


def prototype(item, material, part='', pick='', **more):
    return dict({'item': item, 'material': material, 'part': part, 'pick': pick}, **more)


def mesh(*tags, maps=()):
    return types.SimpleNamespace(maps=list(maps), surfaces={each: None for each in tags})


class Order(unittest.TestCase):
    def test_a_mesh_s_surfaces_come_by_their_tags_each_with_its_copies(self):
        data = {'surfaces': [surface(0, 0, 'mesh1'), surface(1, 0, 'copy2', 1), surface(2, 0, 'copy1', 0),
                             surface(3, 3, 'mesh1'), surface(4, 3, 'copy2', 1), surface(5, 3, 'copy1', 0), surface(6, 6, 'mesh2')],
                'prototypes': {'0': prototype('mesh1', 'wood'), '3': prototype('mesh1', 'brass'), '6': prototype('mesh2', 'ash')}}
        made = surface_list.in_order(data)
        self.assertEqual([s['id'] for s in made['surfaces']], list(range(7)))
        self.assertEqual([(s['source_item'], s['source_id'], s['instance_index']) for s in made['surfaces']],
                         [('mesh1', 0, -1), ('copy2', 0, 1), ('copy1', 0, 0), ('mesh1', 3, -1), ('copy2', 3, 1), ('copy1', 3, 0), ('mesh2', 6, -1)])
        self.assertEqual([(key, held['material']) for key, held in made['prototypes'].items()], [('0', 'brass'), ('3', 'wood'), ('6', 'ash')])

    def test_two_orders_of_one_mesh_come_out_the_same(self):
        def listed(materials):
            return {'surfaces': [surface(n, n, 'mesh1') for n in range(len(materials))],
                    'prototypes': {str(n): prototype('mesh1', *tags) for n, tags in enumerate(materials)}}
        tags = [('b', '', ''), ('a', 'P', ''), ('a', '', 'S;T'), ('a', '', ''), ('', '', ''), ('\u00fc', '', '')]
        self.assertEqual(surface_list.in_order(listed(tags)), surface_list.in_order(listed(tags[::-1])))

    def test_meshes_keep_the_order_of_the_scene_and_two_surfaces_of_the_same_tags_theirs(self):
        # A mesh and the fur on it have the same tags.
        data = {'surfaces': [surface(0, 0, 'zebra'), surface(1, 1, 'zebra'), surface(2, 2, 'ant')],
                'prototypes': {'0': prototype('zebra', 'coat', skin=True), '1': prototype('zebra', 'coat', fur=True), '2': prototype('ant', 'coat')}}
        made = surface_list.in_order(data)
        self.assertEqual([held.get('item') for held in made['prototypes'].values()], ['zebra', 'zebra', 'ant'])
        self.assertTrue(made['prototypes']['0']['skin'])

    def test_a_copy_of_what_is_not_listed_keeps_a_number_of_its_own(self):
        data = {'surfaces': [surface(0, 9, 'copies', 0), surface(1, 9, 'copies', 1), surface(2, 2, 'mesh1')],
                'prototypes': {'9': prototype('hidden', 'x'), '2': prototype('mesh1', 'y')}}
        made = surface_list.in_order(data)
        self.assertEqual([s['id'] for s in made['surfaces']], [0, 1, 2])
        source = made['surfaces'][0]['source_id']
        self.assertNotIn(source, (0, 1, 2))
        self.assertEqual(made['prototypes'][str(source)]['item'], 'hidden')
        self.assertEqual(made['prototypes'][str(made['surfaces'][2]['source_id'])]['item'], 'mesh1')

    def test_a_scene_proxy_s_surfaces_stay_as_they_came(self):
        # The proxies' scenes are told by the surfaces' own numbers.
        data = {'surfaces': [surface(4, 4, 'proxy', shading_scene=0), surface(2, 2, 'proxy')], 'prototypes': {'4': prototype('proxy', 'b'), '2': prototype('proxy', 'a')}}
        self.assertEqual(surface_list.in_order(json.loads(json.dumps(data))), data)

    def test_nothing_listed(self):
        self.assertEqual(surface_list.in_order({'surfaces': [], 'prototypes': {}}), {'surfaces': [], 'prototypes': {}})
        self.assertEqual(surface_list.in_order({'error': 'none'})['error'], 'none')


class Asked(unittest.TestCase):
    def lines(self, *given):
        told = surface_list.asked(*given)
        return None if told is None else [line.split('\t') for line in told.decode('utf-8').split('\n')]

    def test_the_meshes_read_with_their_maps_and_tags(self):
        lines = self.lines({'mesh1': mesh(('wood', '', ''), ('brass', 'P', 'S;T'), maps=('Texture', '\u00fc'))})
        self.assertEqual([line for line in lines if line[0] in 'MS'],
                         [['M', 'mesh1', '2', 'Texture', '\u00fc'], ['S', 'wood', '', ''], ['S', 'brass', 'P', 'S;T']])

    def test_kinds_that_may_make_a_surface_are_not_told_as_harmless(self):
        kinds = next(line for line in self.lines({}) if line[0] == 'K')
        for kind in ('replicator', 'proxy', 'mesh', 'meshInst', 'triSurf', 'volume', 'furMaterial'):
            self.assertNotIn(kind, kinds)
        for kind in ('locator', 'camera', 'mask', 'txtrLocator', 'genInfluence', 'weightContainer', 'morphDeform'):
            self.assertIn(kind, kinds)

    def test_those_of_a_reading_before_are_told_as_kept(self):
        features = [{'type': 1, 'name': 'pos'}, {'type': scene_meshes.UV, 'name': 'Two'}, {'type': 7, 'name': 'Two'}]
        before = {'prototypes': {'0': prototype('mesh1', 'wood', features=features), '1': prototype('mesh1', 'brass'), '2': prototype('mesh2', 'ash')},
                  geometry_cache.DIRECT: {'mesh1': {'maps': ['One', 'Two']}, 'mesh2': {'maps': []}}}
        lines = self.lines({'mesh2': mesh(('oak', '', ''))}, before, {'mesh2'})
        self.assertEqual([line for line in lines if line[0] in 'MS'],
                         [['M', 'mesh1', '1', 'One', 'Two'], ['S', 'wood', '', '', 'Two'], ['S', 'brass', '', ''], ['M', 'mesh2', '2'], ['S', 'oak', '', '']])

    def test_none_where_a_kept_mesh_s_surfaces_were_modo_s_to_tell(self):
        before = {'prototypes': {'0': prototype('hair', 'wood')}, geometry_cache.DIRECT: {}}
        self.assertIsNone(self.lines({}, before, set()))
        self.assertIsNotNone(self.lines({}, before, {'hair'}))

    def test_none_where_a_name_holds_what_parts_the_names(self):
        self.assertIsNone(self.lines({'mesh1': mesh(('a\tb', '', ''))}))
        self.assertIsNone(self.lines({'mesh1': mesh(('a', '', ''), maps=('one\ntwo',))}))


class Given(unittest.TestCase):
    """given() with an adapter and a Modo made up."""
    def setUp(self):
        self.answer = json.dumps({'surfaces': [surface(0, 0, 'mesh1', layers=['mask1', 'texture1'])], 'prototypes': {'0': prototype('mesh1', 'wood', kept=2)},
                                  surface_list.SPLIT: ['aa']}).encode()
        self.answers, self.told = [], []

        def call(scene, time, shutter, blurred, told):
            self.told.append((time, shutter, blurred, told))
            return self.answers.pop(0) if self.answers else self.answer
        evaluated = types.ModuleType('moonray_modo.evaluated')
        evaluated._load = lambda: self.adapter
        evaluated.shutter_open = lambda time: time - 0.25
        self.adapter = types.SimpleNamespace(MR_surface_list=call)
        changes = types.ModuleType('moonray_modo.changes')
        self.hidden = False
        changes.hiding = lambda: self.hidden
        self.blur = 1
        scene = types.SimpleNamespace(renderCamera=types.SimpleNamespace(channel=lambda name: types.SimpleNamespace(get=lambda: self.blur)))
        modo, lx = types.ModuleType('modo'), types.ModuleType('lx')
        modo.Scene = lambda: scene
        lx.object = types.SimpleNamespace(Scene=lambda given: types.SimpleNamespace(__peekobj__=lambda: 77))
        import moonray_modo
        for patch in (mock.patch.dict(sys.modules, {'modo': modo, 'lx': lx, 'moonray_modo.evaluated': evaluated, 'moonray_modo.changes': changes}),
                      mock.patch.object(moonray_modo, 'evaluated', evaluated, create=True), mock.patch.object(moonray_modo, 'changes', changes, create=True),
                      mock.patch.object(geometry_cache, 'displacing', lambda scene=None: self.displacing),
                      mock.patch.object(geometry_cache, 'straight', lambda names, time, displaced: {name: self.straight[name] for name in names if name in self.straight}),
                      mock.patch.dict(os.environ)):
            patch.start()
            self.addCleanup(patch.stop)
        os.environ.pop('MOONRAY_MODO_SURFACE_LIST', None)
        self.displacing, self.straight = set(), {}
        geometry_cache.LAST.clear()
        self.addCleanup(geometry_cache.LAST.clear)
        self.read = {'mesh1': mesh(('wood', '', ''))}

    def given(self, before=None, only=(), displaced=False):
        return surface_list.given(self.read, before, only, 2.0, displaced)

    def left(self, why, **how):
        self.assertIsNone(self.given(**how))
        self.assertIn(why, geometry_cache.LAST['listed'])

    def test_the_list_is_the_adapter_s(self):
        self.assertEqual(self.given()['surfaces'][0]['source_item'], 'mesh1')
        self.assertIs(geometry_cache.LAST['listed'], True)
        self.assertEqual(self.told[0][:3], (2.0, 1.75, 1))

    def test_what_the_adapter_refuses_is_left_to_modo_with_the_reason(self):
        self.answer = b'an item that may make a surface: replicator'
        self.left('replicator')

    def test_left_to_modo_switched_off_or_by_an_adapter_without_it(self):
        with mock.patch.dict(os.environ, MOONRAY_MODO_SURFACE_LIST='0'):
            self.left('switched off')
        self.adapter = types.SimpleNamespace()
        self.left('an adapter without it')
        self.assertFalse(self.told)

    def test_left_to_modo_where_something_may_be_hidden_or_nobody_knows(self):
        for self.hidden in (True, None):
            self.left('hidden')
        self.assertFalse(self.told)

    def test_left_to_modo_where_it_displaces_a_surface(self):
        self.displacing = {'texture1'}
        self.left('displaces', displaced=True)
        self.assertIsNotNone(self.given())
        self.displacing = {'texture2'}
        self.assertIsNotNone(self.given(displaced=True))

    def test_a_reading_before_only_where_it_was_listed_so_too(self):
        before = {'prototypes': {'0': prototype('mesh2', 'ash')}, geometry_cache.DIRECT: {'mesh2': {'maps': []}}}
        self.left('a reading Modo\'s render cache listed', before=before)
        self.assertIsNotNone(self.given(before=dict(before, **{surface_list.SPLIT: ['aa', 'bb']})))
        self.assertIn(b'O\taa\nO\tbb\n', self.told[-1][3])

    def test_kept_meshes_whose_surfaces_are_others_now_are_read_again(self):
        # A mask made for a tag of theirs: the adapter names them, and is asked once more with them read.
        before = {'prototypes': {'0': prototype('mesh2', 'ash'), '1': prototype('mesh3', 'oak')}, surface_list.SPLIT: ['aa'],
                  geometry_cache.DIRECT: {'mesh2': {'maps': []}, 'mesh3': {'maps': []}}}
        self.answers = [b'{"_again": ["mesh2"]}']
        self.straight = {'mesh2': mesh(('ash', '', ''), ('elm', '', ''))}
        self.assertIsNotNone(self.given(before=before))
        self.assertEqual(sorted(self.read), ['mesh1', 'mesh2'])
        self.assertIn(b'M\tmesh2\t1', self.told[0][3])
        self.assertIn(b'M\tmesh2\t2\nS\tash\t\t\nS\telm', self.told[1][3])
        self.assertIn(b'M\tmesh3\t1', self.told[1][3])

    def test_left_to_modo_where_they_cannot_be_or_are_asked_for_again(self):
        before = {'prototypes': {'0': prototype('mesh2', 'ash')}, surface_list.SPLIT: ['aa'], geometry_cache.DIRECT: {'mesh2': {'maps': []}}}
        self.answers = [b'{"_again": ["mesh2"]}']
        self.left('to be read again: mesh2', before=before)
        self.assertEqual(sorted(self.read), ['mesh1'])
        self.answers, self.straight = [b'{"_again": ["mesh2"]}'] * 2, {'mesh2': mesh(('ash', '', ''))}
        self.left('to be read again: mesh2', before=before)
        self.assertEqual(sorted(self.read), ['mesh1'])

    def test_a_failure_is_no_failure_of_the_reading(self):
        self.answer = b'{not json'
        self.left('Error')


class Hiding(unittest.TestCase):
    """changes.hiding: which open scenes one of Modo's hide commands was run in."""
    def setUp(self):
        lxifc = types.ModuleType('lxifc')
        lxifc.SceneItemListener, lxifc.CmdSysListener = type('SceneItemListener', (), {}), type('CmdSysListener', (), {})
        watch, quit_release = types.ModuleType('moonray_modo.scene_watch'), types.ModuleType('moonray_modo.quit_release')
        self.scene, self.closed, self.heard = 1, [], []
        watch.key = lambda scene: scene
        watch.watch = self.closed.append
        quit_release.listen = lambda listener, **asked: self.heard.append(listener) or object()
        modo, lx = types.ModuleType('modo'), types.ModuleType('lx')
        modo.Scene = lambda: types.SimpleNamespace(scene=self.scene)
        lx.object = types.SimpleNamespace(Command=lambda command: types.SimpleNamespace(Name=lambda: command),
                                          storage=lambda kind, count: types.SimpleNamespace(set=lambda values: None))
        lx.symbol = types.SimpleNamespace(iSEL_ITEM=1, iSEL_POLYGON=2, iSEL_EDGE=3, iSEL_VERTEX=4)
        self.mode = 1
        lx.service = types.SimpleNamespace(Selection=lambda: types.SimpleNamespace(CurrentType=lambda kinds: self.mode))
        import moonray_modo
        kept, held = sys.modules.get('moonray_modo.changes'), vars(moonray_modo).get('changes')
        for patch in (mock.patch.dict(sys.modules, {'modo': modo, 'lx': lx, 'lxifc': lxifc, 'moonray_modo.scene_watch': watch, 'moonray_modo.quit_release': quit_release}),
                      mock.patch.object(moonray_modo, 'scene_watch', watch, create=True), mock.patch.object(moonray_modo, 'quit_release', quit_release, create=True)):
            patch.start()
            self.addCleanup(patch.stop)
        sys.modules.pop('moonray_modo.changes', None)
        import importlib
        self.changes = importlib.import_module('moonray_modo.changes')

        def back():
            sys.modules.pop('moonray_modo.changes', None)
            vars(moonray_modo).pop('changes', None)
            if kept is not None:
                sys.modules['moonray_modo.changes'] = kept
            if held is not None:
                moonray_modo.changes = held
        self.addCleanup(back)

    def run_command(self, name):
        self.heard[0].cmdsysevent_ExecutePost(name, 0, 0)

    def test_not_known_unless_listened_for_from_the_start(self):
        self.assertIsNone(self.changes.hiding())
        self.changes.watch_hiding()
        self.assertIsNone(self.changes.hiding())

    def test_in_the_scene_it_was_run_in_until_everything_is_shown(self):
        self.changes.watch_hiding(True)
        self.assertIs(self.changes.hiding(), False)
        self.run_command('hide.sel')
        self.assertIs(self.changes.hiding(), True)
        self.scene = 2
        self.assertIs(self.changes.hiding(), False)
        self.scene = 1
        self.run_command('item.unhide')
        self.assertIs(self.changes.hiding(), True)
        # Polygons shown again: the items stay hidden.
        self.mode = 2
        self.run_command('unhide')
        self.assertIs(self.changes.hiding(), True)
        self.mode = 1
        self.run_command('unhide')
        self.assertIs(self.changes.hiding(), False)

    def test_a_step_undone_may_have_been_one(self):
        self.changes.watch_hiding(True)
        self.heard[0].cmdsysevent_UserUndo()
        self.assertIs(self.changes.hiding(), False)
        for command in ('hide.unsel', 'unhide'):
            self.run_command(command)
        self.heard[0].cmdsysevent_UserUndo()
        self.assertIs(self.changes.hiding(), True)

    def test_a_scene_closed_takes_it_along(self):
        self.changes.watch_hiding(True)
        self.run_command('hide.sel')
        self.closed[0](1)
        self.assertIs(self.changes.hiding(), False)

    def test_not_known_where_the_scene_cannot_be_told(self):
        self.changes.watch_hiding(True)
        self.scene = None
        self.assertIsNone(self.changes.hiding())
        self.run_command('hide.sel')
        self.scene = 1
        self.assertIsNone(self.changes.hiding())

    def test_the_kit_listens_from_modo_s_start_on(self):
        self.assertIn('changes.watch_hiding(True)', (ROOT / 'kit/MoonRayForModo/lxserv/moonray_entities.py').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()

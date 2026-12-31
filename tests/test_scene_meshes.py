# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Meshes' surfaces read straight from the meshes (scene_meshes, the adapter's MR_scene_meshes) in place of being cut up by Modo's
render cache: which tags split them, what the render cache is told of them, how a surface it lists is filled with them, which are
left to it, and an edited mesh read with no render cache at all (geometry_cache.bypass). That the numbers are Modo's own is
checked in Modo (tools/probe_cl_straight.py)."""
import ctypes
import json
import os
import pathlib
import sys
import tempfile
import types
import unittest
from array import array
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import evaluated, geometry_cache, scene_meshes, scene_reading, unfinished  # noqa: E402
from moonray_modo.rows import Faces, Rows  # noqa: E402


def item(identity, kind='mesh', of=()):
    return types.SimpleNamespace(id=identity, type=kind, itemGraph=lambda name: types.SimpleNamespace(forward=lambda: list(of)))


class Mask:
    type = 'mask'

    def __init__(self, tag, kind='Material', parent=None, only=()):
        self.id, self.held, self.parent, self.only = 'mask %x' % id(self), {'ptag': tag, 'ptyp': kind}, parent, list(only)

    def channel(self, name):
        return types.SimpleNamespace(get=lambda: self.held[name])

    def itemGraph(self, name):
        assert name == 'shadeLoc'
        return types.SimpleNamespace(forward=lambda: self.only)


def surface(first=0.0, tags=(b'', b'', b''), triangles=1, uvs=(), box=True):
    """A surface as read, its numbers from first on."""
    made, corners = scene_meshes.Surface(), 3 * triangles
    made.tags, made.box = tags, tuple(first + n for n in range(6)) if box else None
    points = array('f', (first + n for n in range(3 * corners)))
    made.points = Rows(points, 3, 'run:3:p%g' % first)
    made.faces = Faces(array('i', range(corners)), array('i', [3]) * triangles, 'run-faces:%d' % triangles)
    made.normals = Rows(array('f', [0, 0, 1] * corners), 3, 'run:3:n%d' % triangles)
    made.uvs = {name: Rows(array('f', [n + 1.0] * (2 * corners)), 2, 'run:2:%s' % name) for n, name in enumerate(uvs)}
    return made


def mesh(*surfaces, maps=()):
    made = scene_meshes.Mesh()
    made.maps, made.surfaces = list(maps), {tuple(tag.decode('utf-8') for tag in each.tags): each for each in surfaces}
    return made


def features(*maps):
    return [{'type': 1, 'offset': 0, 'name': 'position'}] + [{'type': scene_meshes.UV, 'offset': 9 + n, 'name': name} for n, name in enumerate(maps)]


class Splitting(unittest.TestCase):
    """Which polygon tags make surfaces of their own, as Modo's render cache was seen to go by (tools/probe_cl_made_meshes.py, masks)."""
    def ask(self, *masks):
        return scene_meshes.splitting(types.SimpleNamespace(items=lambda kind: list(masks)))

    def test_every_kind_of_tag(self):
        everyone, alone = self.ask(Mask('paint'), Mask('door', 'Part'), Mask('left', 'Selection Set'), Mask('right', 'pick'))
        self.assertEqual((everyone, alone), ({b'Mpaint', b'Pdoor', b'Sleft', b'Sright'}, {}))

    def test_a_mask_of_no_tag(self):
        self.assertEqual(self.ask(Mask('(all)'), Mask(''), Mask(None)), (set(), {}))

    def test_one_for_some_meshes_splits_the_first_alone(self):
        everyone, alone = self.ask(Mask('paint', only=[item('a'), item('b')]), Mask('glass', only=[item('a')]))
        self.assertEqual((everyone, alone), (set(), {'a': {b'Mpaint', b'Mglass'}}))

    def test_one_for_a_group_counts_for_every_mesh(self):
        self.assertEqual(self.ask(Mask('paint', only=[item('g', 'groupLocator')]), Mask('glass', only=[item('g', 'group'), item('a')])),
                         ({b'Mpaint', b'Mglass'}, {}))

    def test_one_for_a_copy_splits_the_mesh_it_is_of(self):
        copy = item('copy', 'meshInst', [item('a')])
        self.assertEqual(self.ask(Mask('paint', only=[copy, item('b')]), Mask('glass', only=[item('copy of it', 'meshInst', [copy])])),
                         (set(), {'a': {b'Mpaint', b'Mglass'}}))

    def test_in_a_mask_for_other_meshes(self):
        outer = Mask('', only=[item('b')])
        self.assertEqual(self.ask(outer, Mask('paint', parent=outer, only=[item('a')])), (set(), {}))
        self.assertEqual(self.ask(outer, Mask('paint', parent=outer)), (set(), {'b': {b'Mpaint'}}))

    def test_in_a_mask_for_another_tag_of_its_kind(self):
        outer = Mask('paint')
        self.assertEqual(self.ask(outer, Mask('glass', parent=outer))[0], {b'Mpaint'})
        self.assertEqual(self.ask(outer, Mask('paint', parent=outer))[0], {b'Mpaint'})
        self.assertEqual(self.ask(outer, Mask('door', 'Part', parent=outer))[0], {b'Mpaint', b'Pdoor'})
        # A polygon can be in two sets.
        sets = Mask('left', 'Selection Set')
        self.assertEqual(self.ask(sets, Mask('right', 'Selection Set', parent=sets))[0], {b'Sleft', b'Sright'})

    def test_a_tag_as_either_code_page_spells_it(self):
        everyone, _ = self.ask(Mask('Gl\xe4nzend'))
        self.assertIn(b'M' + 'Gl\xe4nzend'.encode('utf-8'), everyone)
        with mock.patch.object(scene_meshes, '_spelled', wraps=scene_meshes._spelled):
            for line in everyone:
                self.assertEqual(geometry_cache.adapter_text(line), 'MGl\xe4nzend')

    def test_a_mask_that_cannot_be_asked(self):
        broken = Mask('paint')
        broken.channel = mock.Mock(side_effect=LookupError('gone'))
        self.assertEqual(self.ask(broken, Mask('glass'))[0], {b'Mglass'})


class Told(unittest.TestCase):
    def test_what_the_render_cache_is_told(self):
        round_one = surface(1.0, (b'paint', b'', b''))
        round_one.box += (1.5,) * 6
        lines = scene_meshes.told({'car': mesh(surface(0.0, (b'glass', b'door', b'left;right')), round_one, surface(2.0, (b'none', b'', b''), box=False))},
                                  {'wheel', '', 'axle'}, {'bumps'}).split(b'\n')
        self.assertEqual(lines[:3], [b'axle', b'wheel', b'\tbumps'])
        self.assertEqual(sorted(lines[3:]), sorted([b'car\tglass\tdoor\tleft;right\t0 1 2 3 4 5', b'car\tpaint\t\t\t1 2 3 4 5 6 1.5 1.5 1.5 1.5 1.5 1.5',
                                                    b'car\tnone\t\t\t']))

    def test_the_very_float(self):
        one = surface()
        one.box = (0.1, 1 / 3, 1e-9, -123456.789, 2 ** -40, 7.0)
        one.box = tuple(array('f', one.box))
        said = scene_meshes.told({'car': mesh(one)}).split(b'\t')[4].split(b' ')
        self.assertEqual(array('f', (float(v) for v in said)), array('f', one.box))


class Filled(unittest.TestCase):
    def test_a_listed_surface_with_its_numbers(self):
        held = mesh(surface(3.0, (b'paint', b'', b''), 2, ('Texture',)), maps=('Texture',))
        listed = {'kept': 2, 'item': 'car', 'material': 'paint', 'part': '', 'pick': '', 'features': features('Other', 'Texture')}
        made = scene_meshes.filled(listed, held)
        self.assertNotIn('kept', made)
        segment, = made['segments']
        self.assertIs(segment['vertices'], held.surfaces['paint', '', ''].points)
        # A value of each map the render cache names, in its order, nothing where the mesh has no such map.
        self.assertEqual([list(rows.data) for rows in segment['uv_sets']], [[0.0] * 12, [1.0] * 12])
        self.assertEqual((segment['face_varying'], segment['joined'], len(segment['faces'])), (True, True, 2))
        self.assertEqual(listed['kept'], 2)

    def test_what_did_not_change_is_the_very_same(self):
        # The renderer sends again only what is another object (rdlb): a point moved leaves faces and UVs as they were.
        listed = {'item': 'car', 'material': '', 'part': '', 'pick': '', 'features': features('Texture')}
        before = scene_meshes.filled(listed, mesh(surface(0.0, uvs=('Texture',)), maps=('Texture',)))
        after = scene_meshes.filled(listed, mesh(surface(5.0, uvs=('Texture',)), maps=('Texture',)), before)
        old, new = before['segments'][0], after['segments'][0]
        self.assertIs(new['faces'], old['faces'])
        self.assertIs(new['normals'], old['normals'])
        self.assertIs(new['uv_sets'][0], old['uv_sets'][0])
        self.assertIsNot(new['vertices'], old['vertices'])

    def test_a_surface_with_nothing_to_draw(self):
        listed = {'item': 'car', 'material': '', 'part': '', 'pick': '', 'features': features()}
        self.assertEqual(scene_meshes.filled(listed, mesh(surface(triangles=0)))['segments'], [])


class Bypass(unittest.TestCase):
    """An edited mesh read with no render cache."""
    def setUp(self):
        self.read, self.hidden = {}, set()
        for each in (mock.patch.object(scene_meshes, 'read', side_effect=lambda asked, time: {name: self.read[name] for name in asked if name in self.read}),
                     mock.patch.object(geometry_cache, '_rendered', side_effect=lambda name: name not in self.hidden),
                     mock.patch.object(geometry_cache, 'displacing', return_value={'bumps'})):
            each.start()
            self.addCleanup(each.stop)
        geometry_cache.LAST.clear()
        self.before = {'surfaces': [{'source_id': 1, 'layers': ['paint']}, {'source_id': 2, 'layers': []}, {'source_id': 3, 'layers': ['bumps', 'paint']}],
                       'prototypes': {'1': self.listed('car'), '2': self.listed('wheel', 'rubber'), '3': self.listed('road')},
                       geometry_cache.DIRECT: {'car': {'maps': ['Texture']}, 'wheel': {'maps': []}, 'road': {'maps': []}}}

    @staticmethod
    def listed(name, material='', maps=('Texture',)):
        return {'item': name, 'material': material, 'part': '', 'pick': '', 'features': features(*maps), 'segments': [{'whose': 'old'}]}

    def test_the_edited_mesh_alone(self):
        self.read['car'] = mesh(surface(7.0, uvs=('Texture',)), maps=('Texture',))
        made, left, others = geometry_cache.bypass({'car'}, self.before, 0.0, True)
        self.assertEqual((left, others), (set(), {}))
        self.assertIs(made['prototypes']['1']['segments'][0]['vertices'], self.read['car'].surfaces['', '', ''].points)
        self.assertIs(made['prototypes']['2'], self.before['prototypes']['2'])
        self.assertEqual(self.before['prototypes']['1']['segments'], [{'whose': 'old'}])
        self.assertIsNot(made['surfaces'][0], self.before['surfaces'][0])
        self.assertEqual(geometry_cache.LAST['read_directly'], 1)

    def test_other_surfaces_than_before_are_the_render_caches_to_tell(self):
        # Another material given to some of its polygons, or a UV map more: which of them it shows, and where, it alone knows.
        two = mesh(surface(7.0), surface(8.0, (b'glass', b'', b'')), maps=('Texture',))
        more = mesh(surface(7.0), maps=('Texture', 'Second'))
        for name, held in (('two surfaces', two), ('a UV map more', more)):
            with self.subTest(name):
                self.read = {'car': held}
                made, left, others = geometry_cache.bypass({'car'}, self.before, 0.0, True)
                self.assertEqual((made, left, others), (None, {'car'}, {'car': held}))

    def test_one_under_displacement(self):
        self.read = {'road': mesh(surface(7.0))}
        self.assertEqual(geometry_cache.bypass({'road'}, self.before, 0.0, True), (None, {'road'}, {}))
        # Where Modo does not displace, its surface is its mesh's.
        self.assertEqual(geometry_cache.bypass({'road'}, self.before, 0.0, False)[1], set())

    def test_some_can_and_some_cannot(self):
        self.read = {'wheel': mesh(surface(7.0, (b'rubber', b'', b'')))}
        made, left, others = geometry_cache.bypass({'wheel', 'car', 'smoke'}, self.before, 0.0, True)
        self.assertEqual((left, others), ({'car', 'smoke'}, {}))
        self.assertEqual(made['prototypes']['2']['segments'][0]['vertices'].digest, 'run:3:p7')

    def test_one_that_is_hidden_now(self):
        # Its mesh is there to be read, but Modo renders it no more: the listing leaves it out. Read all the same, a copy hidden in
        # realtime went on being shown (2026-12-31).
        self.read, self.hidden = {'car': mesh(surface(7.0, uvs=('Texture',)), maps=('Texture',)), 'wheel': mesh(surface(7.0, (b'rubber', b'', b'')), maps=('Texture',))}, {'car'}
        self.before[geometry_cache.DIRECT]['wheel'] = {'maps': ['Texture']}
        self.assertEqual(geometry_cache.bypass({'car'}, self.before, 0.0, True), (None, {'car'}, {}))
        made, left, others = geometry_cache.bypass({'car', 'wheel'}, self.before, 0.0, True)
        self.assertEqual((left, others), ({'car'}, {}))

    def test_a_reading_made_without(self):
        del self.before[geometry_cache.DIRECT]
        self.assertEqual(geometry_cache.bypass({'car'}, self.before, 0.0, True), (None, {'car'}, {}))


def at(x):
    return [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, x, 0, 0, 1.0]


class Placed(unittest.TestCase):
    """Where the surfaces of a reading stand after an edit, asked of their items and not of a render cache."""
    def setUp(self):
        self.items = {'car': ('mesh', at(1.0)), 'copy': ('meshInst', at(2.0))}
        self.replicators = []

        def find(identity):
            if identity not in self.items:
                raise LookupError(identity)
            return item(identity, self.items[identity][0])
        modo, host = types.ModuleType('modo'), types.ModuleType('moonray_modo.host')
        modo.Scene = lambda: types.SimpleNamespace(item=find, items=lambda kind, superType=True: self.replicators if kind == 'replicator' else [])
        host.world_matrix = lambda held, time=None: self.items[held.id][1]
        held = mock.patch.dict(sys.modules, {'modo': modo, 'moonray_modo.host': host})
        held.start()
        self.addCleanup(held.stop)
        self.data = {'surfaces': [{'source_item': 'car', 'matrix': at(1.0 + 1e-8)}, {'source_item': 'copy', 'matrix': at(9.0)}], 'prototypes': {}}

    def test_where_the_items_now_stand(self):
        first = self.data['surfaces'][0]['matrix']
        self.assertTrue(geometry_cache.placed(self.data, 0.0))
        self.assertEqual(self.data['surfaces'][1]['matrix'], at(2.0))
        # The same but for its last digits: the very one it had, or the renderer would place it again.
        self.assertIs(self.data['surfaces'][0]['matrix'], first)

    def test_not_what_the_items_cannot_tell(self):
        for name, change in (('a replicator, whose copies may stand on the edited mesh', lambda: self.replicators.append(1)),
                             ('its copies', lambda: self.items.update(copy=('replicator', at(2.0)))), ('an item gone', lambda: self.items.pop('copy'))):
            with self.subTest(name):
                self.setUp()
                change()
                self.assertFalse(geometry_cache.placed(self.data, 0.0))

    def test_a_replicator_with_no_copies_yet(self):
        # The points it needs may come with the next edit: where things stand is not known without the render cache.
        self.replicators.append(1)
        with mock.patch.dict(sys.modules, {'lx': types.ModuleType('lx')}):
            self.assertIsNone(geometry_cache.standing(self.data, 0.0))


class Adapter:
    """MR_geometry_snapshot_but (and _some), writing what it is given to write."""
    def __init__(self, text, whole=None):
        self.told, self.calls = [], []

        def write(out, rows, given):
            pathlib.Path(rows.decode('utf-8')).write_bytes(b'')
            pathlib.Path(out.decode('utf-8')).write_text(json.dumps(given), encoding='utf-8')

        def but(time, displaced, out, rows, held):
            self.told.append(held)
            write(out, rows, text)

        def some(time, displaced, out, rows, only):
            self.calls.append(only)
            write(out, rows, text)

        def merged(time, displaced, out, rows):
            self.calls.append('whole')
            write(out, rows, whole)
        self.MR_geometry_snapshot_merged, self.MR_geometry_snapshot_some, self.MR_geometry_snapshot_but = merged, some, but


class Capture(unittest.TestCase):
    """evaluated.capture given meshes already read."""
    def setUp(self):
        self.held = evaluated._bridge
        self.addCleanup(lambda: setattr(evaluated, '_bridge', self.held))
        geometry_cache.LAST.clear()
        self.rendered = mock.patch.object(geometry_cache, '_rendered', return_value=True)
        self.rendered.start()
        self.addCleanup(self.rendered.stop)

    def stub(self, name, kept, material='', maps=()):
        return {'item': name, 'material': material, 'part': '', 'pick': '', 'features': features(*maps), **({'kept': kept} if kept else {'segments': [{'whose': 'its own'}]})}

    @staticmethod
    def of(data, name):
        """The prototypes of an item, whatever their numbers (surface_list.in_order)."""
        return [held for held in data['prototypes'].values() if held['item'] == name]

    def whose(self, data, name):
        return [segment['whose'] for held in self.of(data, name) for segment in held['segments']]

    def test_read_ones_filled_and_the_others_loaded(self):
        read = {'car': mesh(surface(1.0, (b'paint', b'', b''), uvs=('Texture',)), maps=('Texture',)), 'fur': mesh(surface(2.0))}
        evaluated._bridge = Adapter({'surfaces': [{'id': 1, 'source_id': 1}, {'id': 2, 'source_id': 2}, {'id': 3, 'source_id': 3}],
                                     'prototypes': {'1': self.stub('car', 2, 'paint', ('Texture',)), '2': self.stub('fur', 0), '3': self.stub('smoke', 0)},
                                     'not_as_read': {'fur': 'two surfaces alike'}})
        with mock.patch.object(geometry_cache, 'displacing', return_value=set()):
            data = evaluated.capture(0.0, kept=False, read=read)
        self.assertIn(b'car\tpaint\t\t\t1 2 3 4 5 6', evaluated._bridge.told[0])
        self.assertIs(self.of(data, 'car')[0]['segments'][0]['vertices'], read['car'].surfaces['paint', '', ''].points)
        self.assertEqual([self.whose(data, name) for name in ('fur', 'smoke')], [['its own'], ['its own']])
        # For a later edit: the car's surfaces are its mesh's own, the furry one's are not.
        self.assertEqual(data[geometry_cache.DIRECT], {'car': {'maps': ['Texture']}})
        self.assertEqual(geometry_cache.LAST['not_as_read'], {'fur': 'two surfaces alike'})
        self.assertNotIn('not_as_read', data)

    def test_with_the_reading_before(self):
        wheel = dict(self.stub('wheel', 0), segments=[{'whose': 'as before'}])
        before = {'surfaces': [], 'prototypes': {'5': wheel, '6': self.stub('car', 0)}, geometry_cache.DIRECT: {'wheel': {'maps': []}, 'car': {'maps': []}}}
        evaluated._bridge = Adapter({'surfaces': [], 'prototypes': {'1': self.stub('wheel', 1), '2': self.stub('car', 2, 'glass')}, 'not_as_read': {}})
        read = {'car': mesh(surface(1.0, (b'glass', b'', b'')))}
        with mock.patch.object(geometry_cache, 'displacing', return_value=set()):
            data = evaluated.capture(0.0, only={'car'}, before=before, kept=False, direct=False, read=read)
        self.assertEqual(evaluated._bridge.told[0].split(b'\n')[0], b'wheel')
        self.assertIs(self.of(data, 'wheel')[0], wheel)
        self.assertEqual(self.of(data, 'car')[0]['segments'][0]['vertices'].digest, 'run:3:p1')
        self.assertEqual(data[geometry_cache.DIRECT], {'wheel': {'maps': []}, 'car': {'maps': []}})

    def test_two_surfaces_of_an_item_with_the_same_tags_are_read_again(self):
        # A mesh and the fur on it: kept by item and tags, both were given the one's geometry after an edit elsewhere.
        skin, hair = dict(self.stub('bear', 0), segments=[{'whose': 'skin'}]), dict(self.stub('bear', 0), segments=[{'whose': 'hair'}])
        before = {'surfaces': [], 'prototypes': {'1': skin, '2': hair, '3': self.stub('car', 0)}}
        evaluated._bridge = Adapter({'surfaces': [], 'prototypes': {'1': dict(skin), '2': dict(hair), '3': self.stub('car', 0)}, 'not_as_read': {}})
        data = evaluated.capture(0.0, only={'car'}, before=before, kept=False, direct=False)
        self.assertEqual(evaluated._bridge.calls, [b'bear\ncar'])
        self.assertEqual(self.whose(data, 'bear'), ['skin', 'hair'])

    def test_an_edited_mesh_with_and_without_the_render_cache(self):
        before = {'surfaces': [{'source_id': 1}], 'prototypes': {'1': self.stub('car', 0)}, geometry_cache.DIRECT: {'car': {'maps': []}}}
        evaluated._bridge = Adapter({'surfaces': [{'source_id': 7, 'moved': True}], 'prototypes': {'7': self.stub('car', 1)}, 'not_as_read': {}})
        read = {'car': mesh(surface(5.0))}
        for stands, placed, calls in ((True, True, []), (True, False, [b'<no item>']), (False, True, [b'<no item>'])):
            with self.subTest(stands=stands, placed=placed):
                evaluated._bridge.calls.clear()
                with mock.patch.object(geometry_cache, 'displacing', return_value=set()), mock.patch.object(scene_meshes, 'read', return_value=dict(read)), \
                        mock.patch.object(geometry_cache, 'placed', return_value=placed) as asked:
                    data = evaluated.capture(0.0, only={'car'}, before=before, kept=False, stands=stands)
                self.assertEqual((evaluated._bridge.calls, asked.call_count), (calls, int(stands)))
                # Its mesh's own numbers either way; where the surfaces stand from the render cache where it is made.
                held, = data['prototypes'].values()
                self.assertEqual(held['segments'][0]['vertices'].digest, 'run:3:p5')
                self.assertEqual(bool(data['surfaces'][0].get('moved')), bool(calls))

    def test_an_adapter_that_cannot(self):
        whole = {'surfaces': [], 'prototypes': {'1': self.stub('car', 0)}}
        evaluated._bridge = Adapter(None, whole)
        del evaluated._bridge.MR_geometry_snapshot_but
        data = evaluated.capture(0.0, kept=False, read={'car': mesh(surface(1.0))})
        self.assertEqual((evaluated._bridge.calls, self.whose(data, 'car')), (['whole'], ['its own']))

    def test_no_reading_fails_on_its_account(self):
        with mock.patch.object(geometry_cache, 'straight', side_effect=RuntimeError('no accessor')):
            self.assertEqual(evaluated._straight(geometry_cache, None, 0.0, True), {})
        self.assertEqual(geometry_cache.LAST['straight_error'], 'no accessor')


class Read(unittest.TestCase):
    """scene_meshes.read by a make-believe adapter."""
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.sizes = {'car': 5, 'wheel': 4, 'lamp': 3, 'nothing': 0}
        self.calls, self.freed, self.marks, self.keep = [], [], [], []
        object_of = lambda n: types.SimpleNamespace(__peekobj__=lambda: n)
        lx = types.ModuleType('lx')
        lx.object = types.SimpleNamespace(Scene=lambda scene: types.SimpleNamespace(Channels=lambda *a: object_of(7)),
                                          Item=lambda held: types.SimpleNamespace(id=held.id, __peekobj__=lambda: 100 + sorted(self.sizes).index(held.id)))
        modo = types.ModuleType('modo')

        def find(identity):
            if identity in self.layers:
                return types.SimpleNamespace(parent=self.layers[identity])
            if identity not in self.sizes:
                raise LookupError(identity)
            return item(identity)
        self.adaptive, self.layers = 0, {}
        self.tags = {'car': {'M': ['paint', 'glass'], 'P': ['door'], 'S': []}, 'wheel': {'M': ['rubber'], 'P': [], 'S': ['left']}, 'lamp': {'M': ['glass'], 'P': [], 'S': []}}
        lx.symbol = types.SimpleNamespace(i_POLYTAG_MATERIAL='M', i_POLYTAG_PART='P', i_POLYTAG_PICK='S')
        render = types.SimpleNamespace(channel=lambda name: types.SimpleNamespace(get=lambda: {'subdAdapt': self.adaptive}[name]))
        modo.Scene = lambda: types.SimpleNamespace(item=find, items=lambda kind, superType=True: [], filename='C:/scenes/car.lxo', renderItem=render)
        provided = lambda raw, channel, time: types.SimpleNamespace(PolygonCount=lambda: self.sizes[raw.id], __peekobj__=lambda: 200 + sorted(self.sizes).index(raw.id),
                                                                    PTagCount=lambda kind: len(self.tags[raw.id][kind]), PTagByIndex=lambda kind, n: self.tags[raw.id][kind][n])
        modo.meshgeometry = types.SimpleNamespace(MeshProvider=types.SimpleNamespace(meshFromMeshChannel=provided))
        environment = {name: value for name, value in os.environ.items() if name != 'MOONRAY_MODO_STRAIGHT_MESHES'}
        self.bridge = types.SimpleNamespace(MR_scene_meshes=self.adapter, MR_scene_mesh_done=lambda given, at: self.freed.append(at),
                                            MR_scene_meshes_free=lambda given: self.freed.append('all'), MR_geometry_snapshot_but=None)
        for each in (mock.patch.dict(sys.modules, {'lx': lx, 'modo': modo}), mock.patch.dict(os.environ, dict(environment, LOCALAPPDATA=folder.name), clear=True),
                     mock.patch.object(scene_reading, 'adapter_mark', return_value='1:2'), mock.patch.object(evaluated, '_load', return_value=self.bridge)):
            each.start()
            self.addCleanup(each.stop)
        # Python's functions take the types ctypes' are given.
        for name in ('MR_scene_mesh_done', 'MR_scene_meshes_free'):
            setattr(self.bridge, name, types.FunctionType(getattr(self.bridge, name).__code__, globals(), name, None, getattr(self.bridge, name).__closure__))
        self.bridge.MR_scene_meshes = lambda *given: self.adapter(*given)
        geometry_cache.LAST.clear()

    def adapter(self, meshes, items, count, channels, named, threads):
        self.calls.append(([address for address in meshes], [address for address in items], channels, [lines for lines in named], threads))
        self.marks.append(len(list(unfinished._folder().glob(unfinished.MARKS % '*'))))
        made = (scene_meshes._Mesh * count)()
        for i in range(count):
            if meshes[i] == 200 + sorted(self.sizes).index('lamp'):
                made[i].refused = b'curves, lines or loose points'
                continue
            numbers = [array('f', (float(meshes[i] + n) for n in range(9))), array('i', (0, 1, 2)), array('f', (0, 0, 1) * 3), array('f', (.25,) * 6)]
            runs = (scene_meshes._Run * 4)()
            for run, values in zip(runs, numbers):
                run.data, run.bytes = values.buffer_info()[0], 4 * len(values)
                run.mark[0], run.mark[1] = meshes[i], len(values)
            surfaces = (scene_meshes._Surface * 1)()
            surfaces[0].material, surfaces[0].part, surfaces[0].pick = b'Gl\xe4nzend', b'', b'left'
            surfaces[0].points, surfaces[0].triangles, surfaces[0].subdivided = 3, 1, int(i == 0)
            for n in range(6):
                surfaces[0].box[n], surfaces[0].inner[n] = n, n + .5
            surfaces[0].runs = runs
            names = (ctypes.c_char_p * 1)(b'Texture')
            made[i].maps, made[i].names, made[i].count, made[i].surfaces, made[i].sampled = 1, names, 1, surfaces, 2
            self.keep += [numbers, runs, surfaces, names]
        given = scene_meshes._Meshes()
        given.count, given.meshes = count, made
        self.keep += [made, given]
        return ctypes.pointer(given)

    def test_what_comes_of_it(self):
        found = scene_meshes.read(['car', 'gone', 'lamp', 'nothing', 'wheel'], 0.5)
        self.assertEqual(sorted(found), ['car', 'wheel'])
        tags = ('Gl\xe4nzend', '', 'left')
        car, wheel = found['car'].surfaces[tags], found['wheel'].surfaces[tags]
        self.assertEqual((car.tags, found['car'].maps), ((b'Gl\xe4nzend', b'', b'left'), ['Texture']))
        self.assertEqual((car.box, wheel.box), (tuple(range(6)) + tuple(n + .5 for n in range(6)), tuple(range(6))))
        self.assertEqual((list(car.points.data)[:3], list(car.faces.data), list(car.uvs['Texture'].data)), ([200.0, 201.0, 202.0], [0, 1, 2], [.25] * 6))
        self.assertEqual((len(self.calls), self.calls[0][0], self.calls[0][2]), (1, [200, 201, 203], 7))
        # The numbers are the kit's own by then: each mesh's are let go of as it is taken over, and all of it at the end.
        self.assertEqual(self.freed, [0, 2, 'all'])
        last = geometry_cache.LAST
        self.assertEqual((last['straight'], last['straight_sampled'], last['straight_refused'], last['straight_unfinished']),
                         (2, 4, {'lamp': 'curves, lines or loose points'}, ''))
        # While they were read, a file said so.
        self.assertEqual((self.marks, list(unfinished._folder().glob('*'))), ([1], []))

    def test_subdivision_surfaces_cut_by_the_view(self):
        # Adaptive Subdivision on: how fine Modo cuts them hangs on the render camera, and the adapter is told so.
        scene_meshes.read(['car', 'wheel'], 0.0)
        self.adaptive = 1
        scene_meshes.read(['car', 'wheel'], 0.0)
        self.assertEqual([call[3] for call in self.calls], [[b'', b''], [b'V', b'V']])

    def displaced(self, *masks):
        """Which of the car (paint, glass; a door) and the wheel (rubber; the set left) are read with a displacement layer in each mask."""
        self.layers = {'layer %d' % n: mask for n, mask in enumerate(masks)}
        found = scene_meshes.read(['car', 'wheel'], 0.0, sorted(self.layers))
        self.assertEqual(geometry_cache.LAST['straight_displaced'], 2 - len(found))
        return sorted(found)

    def test_what_a_layer_displaces_is_modos(self):
        self.assertEqual(self.displaced(), ['car', 'wheel'])
        # One in no mask is over every mesh; so is one in a mask that asks for no tag.
        self.assertEqual(self.displaced(None), [])
        self.assertEqual(self.displaced(Mask('(all)')), [])
        self.assertEqual(self.displaced(Mask('paint')), ['wheel'])
        self.assertEqual(self.displaced(Mask('rubber'), Mask('paint')), [])
        self.assertEqual(self.displaced(Mask('mud')), ['car', 'wheel'])
        self.assertEqual(self.displaced(Mask('door', 'Part')), ['wheel'])
        self.assertEqual(self.displaced(Mask('left', 'Selection Set')), ['car'])
        # A mask for some meshes alone, and masks in masks: a polygon has to be in each.
        self.assertEqual(self.displaced(Mask('', only=[item('wheel')])), ['car'])
        self.assertEqual(self.displaced(Mask('paint', only=[item('wheel')])), ['car', 'wheel'])
        self.assertEqual(self.displaced(Mask('door', 'Part', parent=Mask('paint'))), ['wheel'])
        self.assertEqual(self.displaced(Mask('door', 'Part', parent=Mask('rubber'))), ['car', 'wheel'])

    def test_a_layer_or_a_mesh_that_cannot_be_asked(self):
        broken = Mask('mud')
        broken.channel = mock.Mock(side_effect=RuntimeError('gone'))
        self.assertEqual(self.displaced(broken), [])
        self.assertEqual(scene_meshes.read(['car', 'wheel'], 0.0, ['no such layer']), {})
        del self.tags['car']['M']
        self.assertEqual(self.displaced(Mask('mud')), ['wheel'])

    def test_a_heavy_scene_in_parts(self):
        with mock.patch.object(scene_meshes, 'BATCH', 8):
            self.assertEqual(sorted(scene_meshes.read(['car', 'wheel', 'lamp'], 0.0)), ['car', 'wheel'])
        self.assertEqual([call[0] for call in self.calls], [[200], [203, 201]])

    def test_a_scene_modo_did_not_finish(self):
        unfinished.note('1:2', 'C:/scenes/car.lxo')
        self.assertEqual((scene_meshes.read(['car'], 0.0), self.calls), ({}, []))
        self.assertIn('did not finish reading this scene', geometry_cache.LAST['straight_unfinished'])

    def test_what_fails_half_way_is_let_go_of(self):
        with mock.patch.object(scene_meshes, '_taken', side_effect=MemoryError()):
            with self.assertRaises(MemoryError):
                scene_meshes.read(['car'], 0.0)
        self.assertEqual(self.freed, ['all'])
        self.assertEqual(unfinished.notes('1:2'), {})

    def test_an_older_adapter(self):
        del self.bridge.MR_scene_meshes
        self.assertEqual(scene_meshes.read(['car'], 0.0), {})


class Straight(unittest.TestCase):
    """geometry_cache.straight: which meshes are asked for."""
    def ask(self, identities, bent=frozenset(), displaced=False):
        meshes = [item('car'), item('hidden'), item('cloth')]
        modo = types.ModuleType('modo')
        modo.Scene = lambda: types.SimpleNamespace(items=lambda kind, superType=False: meshes)
        host = types.ModuleType('moonray_modo.host')
        host.render_visible = lambda held: held.id != 'hidden'
        with mock.patch.dict(sys.modules, {'modo': modo, 'moonray_modo.host': host}), \
                mock.patch.object(geometry_cache, '_left_to_the_cache', return_value=bent), \
                mock.patch.object(geometry_cache, 'displacing', return_value={'bumps'}), \
                mock.patch.object(scene_meshes, 'read', side_effect=lambda asked, time, layers=(): asked + sorted(layers)):
            return geometry_cache.straight(identities, 0.0, displaced)

    def test_those_shown(self):
        self.assertEqual(self.ask(None), ['car', 'cloth'])
        self.assertEqual(self.ask({'cloth', 'hidden'}), ['cloth'])

    def test_not_what_is_left_to_the_render_cache(self):
        self.assertEqual(self.ask(None, {'cloth'}), ['car'])
        # Nothing is known of what bends them: the render cache reads them all.
        self.assertEqual(self.ask(None, None), {})

    def test_what_displaces_them_is_told(self):
        self.assertEqual(self.ask({'car'}, displaced=True), ['car', 'bumps'])


if __name__ == '__main__':
    unittest.main()

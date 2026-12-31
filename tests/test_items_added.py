# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A light, a mesh or an instance made while realtime is on, or taken away, is read by itself: what Modo tells of it (changes.Changes; the
notices here are Modo 16.1's own, written down in its window), and what of the scene is read for it (incremental.grown). Each had the whole
scene read, 1.4 s of Modo's thread with a car in it (the user, 2026-12-31: "mitigate lags when a scene item is added in RT")."""
import importlib
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import incremental  # noqa: E402

# What Modo tells, in its order: the notice, then the items it names (with the graph of a link, the channel of a value).
LIGHT = '''Add scale038; Link xfrmCore scale038 areaLight001; Value scale038 type; Value rotation039 order; Add rotation039
Link xfrmCore rotation039 areaLight001; Unlink xfrmCore rotation039 areaLight001; Link xfrmCore rotation039 areaLight001; Add translation043
Link xfrmCore translation043 areaLight001; Value areaLight001 size; Link localShader shaderFolder012 areaLight001; Add lightMaterial044
Link parent lightMaterial044 areaLight001; Child areaLight001; Parent lightMaterial044; Unlink localShader shaderFolder012 areaLight001
Link localShader shaderFolder012 areaLight001; Add areaLight001; Value areaLight001 range; Value translation043 pos.X'''
COPY = '''Value rotation051 rot.X; Value scale050 scl.X; Value translation052 pos.X; Add scale050; Add rotation051; Add translation052
Link xfrmCore scale050 mesh049; Link xfrmCore rotation051 mesh049; Link xfrmCore translation052 mesh049; Value mesh049 mesh
Link parent mesh049 locator1334; Child locator1334; Parent mesh049; Value mesh049 visible; Value mesh049 size; Name mesh049; Add mesh049
Value translation052 pos.X'''
INSTANCE = '''Add translation063; Add rotation062; Add scale061; Link xfrmCore scale061 meshInst057; Link xfrmCore rotation062 meshInst057
Link xfrmCore translation063 meshInst057; Link meshInst mesh223 meshInst057; Link parent meshInst057 locator1334; Child locator1334
Parent meshInst057; Add meshInst057; Value translation063 pos.X'''
# A material on some polygons (poly.setMaterial), then a noise on it, with the locators it lies by.
MATERIAL = '''Add mask044; Value mask044 ptag; Value mask044 ptyp; Link parent mask044 polyRender010; Child polyRender010; Parent mask044
Value mask044 effect; Add advancedMaterial045; Value advancedMaterial045 effect; Link parent advancedMaterial045 mask044; Child mask044
Parent advancedMaterial045; Link parent mask044 polyRender010; Child polyRender010; Parent mask044; Value mesh031 mesh; Name advancedMaterial045
Value advancedMaterial045 diffCol.R; Value advancedMaterial045 diffAmt; Value advancedMaterial045 smAngle'''
NOISE = '''Add groupLocator076; Link xfrmCore rotation078 groupLocator076; Add rotation078; Add txtrLocator077; Link parent txtrLocator077 groupLocator076
Child groupLocator076; Parent txtrLocator077; Add noise079; Link shadeLoc noise079 txtrLocator077; Link parent noise079 mask044; Child mask044
Parent noise079; Value noise079 effect'''
LIGHT_GONE = '''Deleted; Remove areaLight044; Remove scale045; Remove lightMaterial048; Unlink localShader shaderFolder012 areaLight044
Unlink parent lightMaterial048 areaLight044; Child areaLight044; Parent lightMaterial048; Name scale045; Unlink xfrmCore scale045 areaLight044
Value areaLight044 size; Value scale045 type; Deleted'''
INSTANCE_GONE = '''Remove scale050; Deleted; Remove meshInst049; Unlink source scale050 scale224; Name scale050; Unlink xfrmCore scale050 meshInst049
Unlink meshInst mesh223 meshInst049; Unlink parent meshInst049 locator1334; Child locator1334; Parent meshInst049
Unlink source meshInst049 mesh223; Deleted'''


def kind_of(identity):
    return identity.split(':')[-1].rstrip('0123456789')


class Told(unittest.TestCase):
    def setUp(self):
        lx, lxifc = types.ModuleType('lx'), types.ModuleType('lxifc')
        lxifc.SceneItemListener = lxifc.CmdSysListener = type('Listener', (), {})
        channels = self.channels = []

        def item(identity):
            if isinstance(identity, SimpleNamespace):
                return identity      # (an item already)
            return SimpleNamespace(Ident=lambda: identity, Type=lambda: kind_of(identity), ChannelName=channels.__getitem__, Context=lambda: identity,
                                   TestType=lambda kind: kind == 'locator' and kind_of(identity) in ('mesh', 'meshInst', 'locator', 'groupLocator', 'areaLight'))
        lx.symbol = SimpleNamespace(s_ACTIONLAYER_EDIT='edit')
        lx.object = SimpleNamespace(Item=item, Scene=lambda scene: scene, StringTag=lambda held: held)
        lx.service = SimpleNamespace(Scene=lambda: SimpleNamespace(ItemTypeName=lambda kind: kind, ItemTypeLookup=lambda name: name))
        import moonray_modo
        before = moonray_modo.__dict__.get('changes')
        patched = mock.patch.dict(sys.modules, {'lx': lx, 'lxifc': lxifc})
        patched.start()
        self.addCleanup(lambda: moonray_modo.__dict__.pop('changes', None) if before is None else setattr(moonray_modo, 'changes', before))
        self.addCleanup(patched.stop)
        sys.modules.pop('moonray_modo.changes', None)
        changes = importlib.import_module('moonray_modo.changes')
        held = self.held = changes.Changes.__new__(changes.Changes)
        held.full, held.registered, held.heard, held._removed_other = False, True, None, False
        held.items, held.channel_items, held.consumed_channels, held._records = set(), set(), set(), {'a': 'record'}

    def tell(self, notices):
        held = self.held
        for notice in notices.replace('\n', ';').split(';'):
            what, *named = notice.split()
            if what == 'Value':
                self.channels.append(named[1])
                held.sil_ChannelValue(0, named[0], len(self.channels) - 1)
            else:
                {'Add': held.sil_ItemAdd, 'Remove': held.sil_ItemRemove, 'Name': held.sil_ItemName, 'Parent': held.sil_ItemParent, 'Child': held.sil_ItemChild,
                 'Link': held.sil_LinkAdd, 'Unlink': held.sil_LinkRemAfter, 'Package': held.sil_ItemPackage, 'Tag': held.sil_ItemTag, 'Deleted': held.sil_ItemPostDelete,
                 'Scene': held.sil_SceneCreate}[what](*named)

    def grown(self, notices):
        """(whether the whole scene is to be read, what is new, what is gone) after these."""
        self.tell(notices)
        told = self.held.told()
        self.assertEqual(self.held.told(), told)     # (looked at alone: a render after RT goes by it, panel._followed_reading)
        whole, items = self.held.consume(grown=True)
        self.assertEqual(told, (whole, items, self.held.consumed_new, self.held.consumed_gone, self.held.consumed_seen, set(self.held.consumed_tree)))
        self.assertLessEqual(set(self.held.consumed_new), items)
        self.assertFalse(self.held.full)
        return whole, self.held.consumed_new, self.held.consumed_gone

    def test_what_is_made(self):
        for notices, new in ((LIGHT, {'areaLight001': 'areaLight', 'lightMaterial044': 'lightMaterial'}), (COPY, {'mesh049': 'mesh'}),
                             (INSTANCE, {'meshInst057': 'meshInst'})):
            self.assertEqual(self.grown(notices), (False, new, {}))
        # A light of the kit's own (*dw...), an area light with MoonRay's settings on it.
        self.assertFalse(self.grown(LIGHT + '; Name areaLight001; Package areaLight001; Value areaLight001 mr_intensity')[0])
        self.assertEqual(self.grown(MATERIAL), (False, {'mask044': 'mask', 'advancedMaterial045': 'advancedMaterial'}, {}))
        self.assertEqual(self.grown(NOISE), (False, {'groupLocator076': 'groupLocator', 'txtrLocator077': 'txtrLocator', 'noise079': 'noise'}, {}))
        # An image, which Modo keeps in a scene of its own, made with the first one.
        self.assertEqual(self.grown('Scene; Add videoStill001; Add four:videoStill001')[0], False)
        self.assertTrue(self.grown('Scene')[0])
        self.assertTrue(self.grown('Scene; Add polyRender002; Add camera003; Add videoStill001')[0])

    def test_what_is_taken_away(self):
        self.assertEqual(self.grown(LIGHT_GONE), (False, {}, {'areaLight044': 'areaLight', 'lightMaterial048': 'lightMaterial'}))
        self.assertEqual(self.grown(INSTANCE_GONE), (False, {}, {'meshInst049': 'meshInst'}))
        # Undone at once, and an edit of what stands beside it.
        whole, new, gone = self.grown(LIGHT_GONE + '; Add scale045; Link xfrmCore scale045 areaLight044; Add areaLight044; Value imageMap001 gamma')
        self.assertEqual((whole, new, gone), (False, {'areaLight044': 'areaLight'}, {'lightMaterial048': 'lightMaterial'}))

    def test_what_is_hidden_and_shown(self):
        """Which meshes are rendered now is looked at by itself (incremental.grown): nothing else of the scene is another."""
        held = self.held
        for notices in ('Value mesh010 visible', 'Value groupLocator002 visible', 'Value mesh010 render', LIGHT + '; Value mesh010 visible'):
            self.tell(notices)
            self.assertTrue(held.full)
            whole, items = held.consume(grown=True)
            self.assertEqual((whole, held.consumed_seen, 'mesh010' in items), (False, True, False), notices)
            self.assertFalse(held.full or held.seen)
        # A layer of the Shader Tree is no such thing, and whoever does not look for it reads the whole scene.
        self.assertTrue(self.grown('Value imageMap004 visible')[0])
        self.tell('Value mesh010 visible')
        self.assertEqual((held.consume()[0], held.consumed_seen), (True, False))
        self.tell('Value mesh010 visible')
        held.put_back(*held.consume(grown=True))
        self.assertTrue(held.seen)

    def test_what_is_told_of_the_others(self):
        for notices in ('Parent mesh010', 'Name mesh010', 'Link parent mesh010 locator002; Child locator002; Parent mesh010', 'Add replicator005',
                        'Link deformers mesh010 deform001', 'Remove replicator005; Deleted', 'Value mask010 ptag', 'Link shadeLoc meshLight003 locator002',
                        'Remove scale009; Unlink xfrmCore scale009 mesh010; Name scale009; Deleted',      # its scale taken from an item that stays
                        'Package mesh010', 'Tag mesh010', 'Child locator002'):
            self.assertEqual(self.grown(notices), (True, {}, {}), notices)
            self.assertEqual(self.grown(LIGHT + ';' + notices)[0], notices != 'Child locator002', notices)
        # A Mesh Light is as any light, and the mesh it is to shine from, or shines from no longer, an edit of both.
        self.assertEqual(self.grown('Add meshLight003'), (False, {'meshLight003': 'meshLight'}, {}))
        for notice in ('Link shadeLoc meshLight003 mesh010', 'Unlink shadeLoc meshLight003 mesh010'):
            self.tell(notice)
            self.assertEqual(self.held.consume(grown=True), (False, {'meshLight003', 'mesh010'}), notice)
        # A mesh, or a group of them, with a package of its own may be a Render Boolean.
        self.assertTrue(self.grown(COPY + '; Package mesh049')[0])
        self.assertTrue(self.grown('Add locator005; Package locator005')[0])
        # A locator renders nothing; what stands is put in it, or taken out, by a notice of its own.
        self.assertEqual(self.grown('Add locator005'), (False, {'locator005': 'locator'}, {}))
        self.assertTrue(self.grown('Add locator005; Link parent mesh010 locator005; Child locator005; Parent mesh010')[0])
        self.assertTrue(self.grown('Remove locator005; Unlink parent mesh010 locator005; Child locator005; Parent mesh010; Deleted')[0])

    def test_the_shader_tree_arranged_anew(self):
        """A layer, a material or a group of them pulled elsewhere in the Shader Tree, switched on or off, given another effect: all materials are
        read again, and nothing said of the meshes. Each had the whole scene read, 9 s for the DeLorean (2026-12-31)."""
        # (As Modo tells it in its window, the texture's place and its transforms given other names.)
        pulled = ('Unlink parent noise079 mask044; Child mask044; Parent noise079; Link parent noise079 mask011; Child mask011; Parent noise079; '
                  'Name scale048; Name rotation049; Name translation050; Name txtrLocator046')
        for notices, which in ((pulled, 'noise079'), ('Child polyRender010; Parent mask044', 'mask044'), ('Value noise079 effect', 'noise079'),
                               ('Value noise079 enable', 'noise079'), ('Value advancedMaterial045 enable', 'advancedMaterial045'),
                               ('Value mask044 opacity', 'mask044'), ('Name noise079', 'noise079'), ('Value advancedMaterial045 smAngle', 'advancedMaterial045')):
            self.assertEqual(self.grown(notices), (False, {}, {}), notices)
            self.assertEqual(self.held.consumed_tree, {which}, notices)
        # What a group masks by may be an item or a group of them; and whoever does not look for it reads the whole scene.
        self.assertTrue(self.grown('Value mask044 ptag')[0])
        self.assertTrue(self.grown(pulled + '; Value mask044 ptyp')[0])
        self.tell(pulled)
        self.assertEqual((self.held.consume()[0], self.held.consumed_tree), (True, set()))
        # Put back for a drag's release: as it was.
        self.tell(pulled)
        self.held.put_back(*self.held.consume(grown=True))
        self.assertTrue(self.held.full)
        self.assertEqual((self.held.consume(grown=True)[0], self.held.consumed_tree), (False, {'noise079'}))
        # A material made is told of so as well, and is new.
        self.grown(MATERIAL)
        self.assertLessEqual(self.held.consumed_tree, set(self.held.consumed_new))

    def test_a_link_by_which_another_may_change(self):
        # What is new bends, copies or places one that stays: the notice names both.
        for link in ('deformers mesh010 mesh049', 'source replicator003 mesh049', 'constraint mesh049 mesh010'):
            self.assertTrue(self.grown(COPY + '; Link ' + link)[0], link)
            self.assertTrue(self.grown('Remove mesh049; Unlink %s; Deleted' % link)[0], link)
        self.assertFalse(self.grown(COPY + '; ' + INSTANCE + '; Link deformers mesh049 meshInst057')[0])

    def test_whoever_does_not_ask_for_them_reads_the_whole_scene(self):
        self.tell(LIGHT)
        self.assertTrue(self.held.full)
        edits = self.held.edits
        self.assertEqual(self.held.consume()[0], True)
        self.assertEqual((self.held.consumed_new, self.held.consumed_gone, self.held.full), ({}, {}, False))
        self.tell('Add mesh005')
        self.assertGreater(self.held.edits, edits)
        # Put back to be looked at later (a drag): as it was.
        whole, items = self.held.consume(grown=True)
        self.held.put_back(whole, items)
        self.assertEqual(self.grown('Value mesh005 size'), (False, {'mesh005': 'mesh'}, {}))


class Read(unittest.TestCase):
    """What is read again for it."""

    def grown(self, new, gone=None, items=(), cache=None, judged=True, **more):
        kinds = dict(new, **{identity: kind_of(identity) for identity in items})
        kinds.update({'mesh223': 'mesh', 'mesh224': 'mesh'})
        owners = {'translation001': 'mesh049', 'translation002': 'mesh010', 'translation003': 'areaLight001', 'meshInst057': more.get('of', 'mesh223')}

        def item(identity):
            if identity not in kinds or ':' in identity:
                raise LookupError(identity)
            named = lambda other: [SimpleNamespace(id=other, type=kind_of(other))] if other else []
            return SimpleNamespace(id=identity, type=kinds[identity], channel=lambda name: SimpleNamespace(get=lambda: more.get('curves', False)),
                                   children=lambda recursive=False: [SimpleNamespace(type=kind) for kind in more.get('within', ())],
                                   itemGraph=lambda graph: SimpleNamespace(forward=lambda: named(owners.get(identity)),
                                                                           reverse=lambda: named((more.get('shown_by') or {}).get(identity))))
        scene, asked = SimpleNamespace(item=item, items=lambda kind, superType=True: more.get(kind, [])), []

        def classify(scene, identities, cache, known=None):
            asked.append(set(identities))
            return judged
        layers = types.ModuleType('layers')
        layers.material_tag = layers.tag_within = lambda item, texture=False: more.get('under', 'paint')
        with mock.patch.object(incremental, 'classify', classify), mock.patch.object(incremental, 'own_geometry', lambda scene: more.get('own', True)), \
                mock.patch.object(incremental, 'touches_particles', lambda *a: False), mock.patch.object(incremental, 'deformed_meshes', lambda scene: more.get('bent', set())), \
                mock.patch.dict(sys.modules, {'moonray_modo.layers': layers}), mock.patch.object(sys.modules['moonray_modo'], 'layers', layers, create=True), \
                mock.patch.object(incremental, 'shown_items', lambda scene: more.get('now')):
            return incremental.grown(scene, set(items) | set(new), {'_evaluated_data': {}} if cache is None else cache, new, gone or {}, seen='now' in more,
                                     tree=more.get('tree', ())), asked

    def test_a_light_asks_nothing_of_the_meshes(self):
        light = {'areaLight001': 'areaLight', 'lightMaterial044': 'lightMaterial'}
        self.assertEqual(self.grown(light, items=['translation003']), (True, []))
        self.assertEqual(self.grown({}, light), (True, []))
        self.assertEqual(self.grown(light, items=['imageMap004'], judged='materials'), ('materials', [{'imageMap004'}]))
        self.assertEqual(self.grown(light, items=['deform001'], judged=False)[0], False)

    def test_a_volume_of_moonrays_asks_nothing_either(self):
        # A fog, a cloud, a rain: MoonRay's own items, read at each reading as its lights are. One added, or each value of it, read the scene whole.
        self.assertEqual(self.grown({'fog001': 'moonray.FogVolume'}), (True, []))
        # A *dwOcean, a ball: made a mesh, and its water a material, at each reading. Not one in a material that nothing rendered wore.
        for held in ({}, {'curves': 'Water', 'cache': {'materials': {'Water': {}}}}):
            self.assertEqual(self.grown({'sea001': 'moonray.OceanPlaneGeometry'}, **held), (True, []), held)
        self.assertFalse(self.grown({'sea001': 'moonray.OceanPlaneGeometry'}, curves='Water')[0])
        lights = ['sunLight', 'areaLight', 'cylinderLight', 'photometryLight', 'domeLight', 'portal', 'meshLight', 'moonray.IceCloudVolume', 'moonray.RainVolume',
                  'moonray.BarnDoorLightFilter']
        for kind in lights:
            scene = SimpleNamespace(item=lambda identity, kind=kind: SimpleNamespace(id=identity, type=kind))
            self.assertIs(incremental.classify(scene, {'a'}, {}), True, kind)
        for tag, asked in (('', True), ('Water', False), ('Sand', True)):
            sea = SimpleNamespace(id='a', type='moonray.OceanPlaneGeometry', channel=lambda name, tag=tag: SimpleNamespace(get=lambda: tag))
            self.assertIs(incremental.classify(SimpleNamespace(item=lambda identity, sea=sea: sea), {'a'}, {'materials': {'Sand': {}}}), asked, tag)

    def test_curves_and_fur_stay_but_those_of_what_changed(self):
        """A scene with curves, fur or loose points was read whole for a cube added to it (extra_geometry.Kept has the rest)."""
        mesh, had = {'mesh049': 'mesh'}, {'extra_geometry': [1], '_extras_told': {}}
        asked = ({'dirty_meshes': {'mesh049'}, 'shading_kept': True}, [])
        self.assertEqual(self.grown(mesh, cache=had), asked)
        self.assertEqual(self.grown(mesh, cache=had, curves=True), asked)                            # (one with curves of its own)
        self.assertFalse(self.grown(mesh, cache={'extra_geometry': [1]})[0])                         # a reading kept by an older kit
        self.assertFalse(self.grown(mesh, cache=dict(had, _evaluated_data={}), curves=True)[0])      # (Modo's render cache makes them)
        self.assertEqual(self.grown(mesh, cache=dict(had, _evaluated_data={})), asked)
        self.assertFalse(self.grown({}, mesh, cache=dict(had, particle_items=['mesh049']))[0])
        self.assertEqual(self.grown({}, mesh, cache=dict(had, particle_items=['mesh010']))[0], asked[0])

    def test_a_mesh_light_gone_gives_its_mesh_back(self):
        cache = {'lights': [{'identity': 'meshLight003', 'shape': {'prototype': 'mesh010'}}, {'identity': 'areaLight001'}]}
        self.assertEqual(self.grown({}, {'meshLight003': 'meshLight'}, cache=cache), ({'dirty_meshes': {'mesh010'}, 'shading_kept': True}, []))
        self.assertEqual(self.grown({}, {'meshLight003': 'meshLight', 'mesh010': 'mesh'}, cache=cache)[0], {'dirty_meshes': {'mesh010'}, 'shading_kept': True})
        self.assertEqual(self.grown({'meshLight003': 'meshLight'}, cache={}), (True, []))

    def test_a_mesh_is_read_as_an_edited_one(self):
        mesh = {'mesh049': 'mesh'}
        self.assertEqual(self.grown(mesh, items=['translation001']), ({'dirty_meshes': {'mesh049'}, 'shading_kept': True}, []))
        self.assertEqual(self.grown({'meshInst057': 'meshInst'}, {'mesh007': 'mesh'})[0], {'dirty_meshes': {'meshInst057', 'mesh007'}, 'shading_kept': True})
        # With another one moved, a material edited, a mesh edited.
        self.assertEqual(self.grown(mesh, items=['translation001', 'translation002'], judged='transforms'),
                         ({'dirty_meshes': {'mesh049'}, 'placements': True}, [{'translation002'}]))
        self.assertEqual(self.grown(mesh, items=['imageMap004'], judged='materials')[0], {'dirty_meshes': {'mesh049'}, 'layers': {'imageMap004'}})
        self.assertEqual(self.grown(mesh, items=['mesh010'], judged={'dirty_meshes': {'mesh010'}, 'shading_kept': True})[0],
                         {'dirty_meshes': {'mesh010', 'mesh049'}, 'shading_kept': True})

    def test_edits_of_several_kinds_at_once(self):
        """A part moved and its colour changed with RT off, or by one script, had the scene read whole (incremental.together)."""
        answers = {'imageMap004': 'materials', 'translation002': 'transforms', 'mesh010': {'dirty_meshes': {'mesh010', 'wrapped'}, 'shading_kept': True},
                   'areaLight009': True, 'txtrLocator003': {'dirty_meshes': set(), 'layers': None}, 'deform001': False,
                   'rotation007': {'dirty_meshes': {'copies'}, 'placements': True}}
        scene = SimpleNamespace(item=lambda identity: SimpleNamespace(id=identity, type=kind_of(identity)))

        def classify(scene, identities, cache, known=None):
            kinds = {kind_of(identity) for identity in identities}
            return answers[min(identities)] if len(kinds) == 1 else False
        with mock.patch.object(incremental, 'classify', classify):
            for items, read in ((('imageMap004', 'translation002'), {'dirty_meshes': set(), 'placements': True, 'layers': {'imageMap004'}}),
                                (('translation002', 'areaLight009'), 'transforms'), (('imageMap004', 'areaLight009'), 'materials'),
                                (('mesh010', 'translation002'), {'dirty_meshes': {'mesh010', 'wrapped'}, 'placements': True, 'shading_kept': True}),
                                (('mesh010', 'rotation007', 'imageMap004'),
                                 {'dirty_meshes': {'mesh010', 'wrapped', 'copies'}, 'placements': True, 'layers': {'imageMap004'}}),
                                (('txtrLocator003', 'imageMap004', 'translation002'), {'dirty_meshes': set(), 'placements': True, 'layers': None}),
                                (('translation002',), 'transforms'), (('deform001', 'translation002'), False), (('deform001',), False)):
                self.assertEqual(incremental.together(scene, set(items), {}), read, items)

    def test_what_still_has_the_scene_read(self):
        mesh = {'mesh049': 'mesh'}
        for more in (dict(cache={'_evaluated_data': {}, 'extra_geometry': [1]}), dict(own=False, bent=None), dict(own=False, bent={'mesh049'}), dict(curves=True),
                     dict(cache={}, replicator=[1])):
            self.assertFalse(self.grown(mesh, **more)[0], more)
        # Others are bent, by nothing that this one is linked to.
        self.assertEqual(self.grown(mesh, own=False, bent={'mesh010'})[0], {'dirty_meshes': {'mesh049'}, 'shading_kept': True})
        self.assertFalse(self.grown({'replicator005': 'replicator'})[0])
        self.assertEqual(incremental.GROWN, ['a replicator'])
        self.assertEqual(self.grown({'locator005': 'locator'}), (True, []))

    def test_what_is_hidden_is_as_gone_and_what_is_shown_as_new(self):
        was = {'_evaluated_data': {}, '_shown_items': frozenset(('mesh223', 'mesh224'))}
        self.assertEqual(self.grown({}, cache=was, now=frozenset(('mesh223',)))[0], {'dirty_meshes': {'mesh224'}, 'shading_kept': True})
        self.assertEqual(self.grown({'mesh049': 'mesh'}, cache=dict(was, _shown_items=frozenset(('mesh224',))), now=frozenset(('mesh223', 'mesh224', 'mesh049')))[0],
                         {'dirty_meshes': {'mesh223', 'mesh049'}, 'shading_kept': True})
        # A light hidden, a group of nothing: read with the lights. And where nobody looked before, the scene is read.
        self.assertEqual(self.grown({}, cache=was, now=was['_shown_items'])[0], True)
        self.assertFalse(self.grown({}, cache={'_evaluated_data': {}}, now=frozenset())[0])

    def test_a_material_is_read_with_its_mesh(self):
        shades = {'mask044': 'mask', 'advancedMaterial045': 'advancedMaterial'}
        edited = {'dirty_meshes': {'mesh010'}, 'shading_kept': True}
        # As written: the materials of the tag, and the mesh whose polygons wear it now.
        self.assertEqual(self.grown(shades, items=['mesh010'], judged=edited, cache={})[0], {'dirty_meshes': {'mesh010'}, 'layers': set(shades)})
        self.assertEqual(self.grown(shades, cache={})[0], {'dirty_meshes': set(), 'layers': set(shades)})
        self.assertEqual(self.grown(dict(shades, mesh049='mesh'), cache={})[0], {'dirty_meshes': {'mesh049'}, 'layers': set(shades)})
        # One that is gone cannot be asked what it was under: all of them are read.
        self.assertEqual(self.grown({}, shades, cache={})[0], {'dirty_meshes': set(), 'layers': None})
        # Evaluated by Modo, a surface has the list of its layers from when it was read: the surfaces under the new one are read again.
        read = {'_evaluated_data': {'surfaces': [{'source_item': 'mesh010', 'material': 'paint', 'layers': ['advancedMaterial001']},
                                                 {'source_item': 'mesh011', 'material': 'evaluated_material_3', 'source_material': 'glass', 'layers': ['noise009']}]}}
        self.assertEqual(self.grown({'noise079': 'noise'}, cache=read, under='glass')[0], {'dirty_meshes': {'mesh011'}, 'layers': {'noise079'}})
        self.assertEqual(self.grown({}, {'noise009': 'noise'}, cache=read)[0], {'dirty_meshes': {'mesh011'}, 'layers': None})
        self.assertFalse(self.grown({'noise079': 'noise'}, cache=read, under='')[0])
        # The locator of a new texture is that one's; an old one that lies elsewhere now is not told by its own name.
        lying = {'noise079': 'noise', 'txtrLocator077': 'txtrLocator', 'groupLocator076': 'groupLocator'}
        self.assertEqual(self.grown(lying, cache={}, shown_by={'txtrLocator077': 'noise079'})[0], {'dirty_meshes': set(), 'layers': {'noise079'}})
        self.assertFalse(self.grown(lying, cache={}, shown_by={'txtrLocator077': 'noise009'})[0])
        # An image given to a layer that was there.
        self.assertEqual(self.grown({'videoStill001': 'videoStill', 'four:videoStill001': 'videoStill'}, cache={}, shown_by={'videoStill001': 'imageMap004'})[0],
                         {'dirty_meshes': set(), 'layers': {'imageMap004'}})

    def test_the_shader_tree_arranged_anew(self):
        # As written: all materials, and of the meshes those that one asks for something else (host.asked_of). What was edited in it is no edit apart.
        self.assertEqual(self.grown({}, items=['noise079'], tree=['noise079'], cache={}), ({'dirty_meshes': set(), 'layers': None}, []))
        self.assertEqual(self.grown({}, items=['mesh010', 'mask044'], tree=['mask044'], judged={'dirty_meshes': {'mesh010'}, 'shading_kept': True}, cache={}),
                         ({'dirty_meshes': {'mesh010'}, 'layers': None}, [{'mesh010'}]))
        self.assertEqual(self.grown({'noise079': 'noise'}, tree=['noise079'], cache={})[0], {'dirty_meshes': set(), 'layers': {'noise079'}})   # (new)
        for held in ({'extra_geometry': [1]}, {'particle_items': ['a']}):
            self.assertFalse(self.grown({}, items=['noise079'], tree=['noise079'], cache=held)[0], held)
        # Curves and fur stay as they are, but where a Fur material is arranged, or a group with one in it.
        had = {'extra_geometry': [1], '_extras_told': {}}
        self.assertEqual(self.grown({}, items=['mask044'], tree=['mask044'], cache=had)[0], {'dirty_meshes': set(), 'layers': None})
        self.assertFalse(self.grown({}, items=['mask044'], tree=['mask044'], cache=had, within=['imageMap', 'furMaterial'])[0])
        self.assertFalse(self.grown({}, items=['furMaterial001'], tree=['furMaterial001'], cache=had)[0])
        # Evaluated by Modo: the surfaces that had it, and those under the tag it has now.
        read = {'_evaluated_data': {'surfaces': [{'source_item': 'mesh010', 'material': 'paint', 'layers': ['advancedMaterial001']},
                                                 {'source_item': 'mesh011', 'material': 'evaluated_material_3', 'source_material': 'glass', 'layers': ['noise079']},
                                                 {'source_item': 'mesh012', 'material': 'steel', 'layers': []}]}}
        self.assertEqual(self.grown({}, items=['noise079'], tree=['noise079'], cache=read, under='paint')[0], {'dirty_meshes': {'mesh010', 'mesh011'}, 'layers': None})
        self.assertFalse(self.grown({}, items=['noise079'], tree=['noise079'], cache=read, under='')[0])

    def test_how_a_texture_is_laid_on(self):
        # Its locator's projection, axis or UV map: an edit of the materials, whose meshes are asked. (Read whole, 1 to 9 s.)
        def judged(cache, *kinds):
            scene = SimpleNamespace(item=lambda identity: SimpleNamespace(id=identity, type=identity, itemGraph=lambda graph: SimpleNamespace(forward=list, reverse=list)),
                                    items=lambda kind, superType=True: [])
            return incremental.classify(scene, set(kinds), cache)
        asked = {'dirty_meshes': set(), 'layers': None}
        self.assertEqual(judged({}, 'txtrLocator'), asked)
        self.assertEqual(judged({}, 'txtrLocator', 'imageMap', 'areaLight'), asked)
        self.assertEqual(judged({'_evaluated_data': {'surfaces': []}}, 'txtrLocator'), asked)
        for cache in ({'_evaluated_data': {'_modo_displaced': True}}, {'extra_geometry': [1]}):
            self.assertIs(judged(cache, 'txtrLocator'), False, cache)

    def test_an_instance_is_listed_with_its_mesh(self):
        """A scene read as written: a mesh carries its instances, which ask nothing of its points."""
        cache = {'meshes': [{'identity': 'mesh223|True|uv', 'instance_ids': ['mesh223', 'meshInst007']}, {'identity': 'mesh224|False|uv|meshInst009'},
                            {'identity': 'mesh224|False|uv|meshInst010'}, {'identity': 'mesh010|False|uv'}]}
        new = {'meshInst057': 'meshInst'}
        self.assertEqual(self.grown(new, cache=cache)[0], {'dirty_meshes': set(), 'instances_of': {'mesh223'}, 'shading_kept': True})
        self.assertEqual(self.grown({}, {'meshInst007': 'meshInst'}, cache=cache)[0], {'dirty_meshes': set(), 'instances_of': {'mesh223'}, 'shading_kept': True})
        self.assertEqual(self.grown({'mesh049': 'mesh'}, {'meshInst007': 'meshInst'}, cache=cache)[0],
                         {'dirty_meshes': {'mesh049'}, 'instances_of': {'mesh223'}, 'shading_kept': True})
        # Each instance a mesh of its own (a texture thrown onto it from where it stands), or a mesh that was hidden: read.
        self.assertEqual(self.grown(new, cache=cache, of='mesh224')[0], {'dirty_meshes': {'mesh224'}, 'shading_kept': True})
        self.assertEqual(self.grown({}, {'meshInst009': 'meshInst'}, cache=cache)[0], {'dirty_meshes': {'mesh224'}, 'shading_kept': True})
        self.assertEqual(self.grown(new, cache=dict(cache, meshes=cache['meshes'][1:]))[0], {'dirty_meshes': {'mesh223'}, 'shading_kept': True})
        # The mesh gone with them, and an instance of no mesh.
        self.assertEqual(self.grown({}, {'meshInst007': 'meshInst', 'mesh223': 'mesh'}, cache=cache)[0], {'dirty_meshes': {'mesh223'}, 'shading_kept': True})
        self.assertEqual(self.grown(new, cache=cache, of='locator001')[0], {'dirty_meshes': set(), 'shading_kept': True})


class Followed(unittest.TestCase):
    def test_realtime_asks_for_them(self):
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        tick = source[source.index('    def _live_tick(self):'):source.index('    def stop(self):')]
        self.assertIn('full,items=self.changes.consume(grown=True)', tick)
        self.assertIn('if not (full or items or gone or seen or tree or changed or settling or released):', tick)
        self.assertIn('reuse=(grown(modo.Scene(),items,self._geometry_cache,new,gone,self._drag_reshaped if held else None,seen,tree) if new or gone or seen or tree else', tick)
        # A scene that has more in it is not told of as what it had, moved.
        self.assertEqual(tick.count('not (new or gone or seen)'), 3)


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What shapes a mesh beside itself, and which meshes a move gives another shape (shapes). Modo ties a rig's joints, falloffs,
deformers and mesh operations to their mesh by one graph; asked for by an item type that hardly any of them has, no rig was
found, and a tester's dragon posed by its joints kept its old pose in the preview, realtime started again or not, until the
mesh's Render was switched (2026-12-26). tools/probe_cl_rig_edit.py asks the same of Modo itself."""
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import shapes  # noqa: E402

PLACED = {'mesh', 'locator', 'falloff', 'bend', 'camera'}


class Items:
    """A scene's items by name and kind, and their links: leads (shapes.GRAPH) and others (an operation's source)."""

    def __init__(self, kinds, leads=(), others=()):
        self.kinds, self.leads, self.others, self.asked = kinds, leads, others, []

    def meshes(self):
        return [name for name, kind in self.kinds.items() if kind == 'mesh']

    def shaped(self, item):
        return any(end == item for _, end in self.leads)

    def leading(self, item):
        self.asked.append(item)
        found = [start for start, end in self.leads if end == item]
        if self.kinds[item] not in shapes.PLAIN:
            found += [start for start, end in self.others if end == item] + [end for start, end in self.others if start == item]
        return found

    def identity(self, item):
        return item

    def placed(self, item):
        return self.kinds[item] in PLACED

    def operation(self, item):
        return self.kinds[item] == 'operation'


RIG = Items({'body': 'mesh', 'prop': 'mesh', 'hip': 'locator', 'arm': 'locator', 'skin1': 'genInfluence', 'skin2': 'genInfluence',
             'soft': 'falloff', 'spare': 'locator'},
            [('hip', 'skin1'), ('arm', 'skin2'), ('soft', 'skin2'), ('skin1', 'body'), ('skin2', 'body')])


class What(unittest.TestCase):
    def test_a_rig_by_all_that_leads_to_its_mesh(self):
        found = shapes.shaped(None, items=RIG)
        self.assertEqual(set(found), {'body'})
        self.assertEqual(found['body'].by, {'skin1', 'skin2', 'hip', 'arm', 'soft'})
        self.assertEqual(found['body'].placed, {'hip', 'arm', 'soft'})
        self.assertTrue(found['body'].bent)
        self.assertEqual(shapes.bent(None, items=RIG), {'body'})

    def test_a_deformer_that_leads_to_the_mesh_itself(self):
        found = shapes.shaped(None, items=Items({'body': 'mesh', 'smile': 'morph'}, [('smile', 'body')]))
        self.assertEqual((found['body'].by, found['body'].placed, found['body'].bent), ({'smile'}, frozenset(), True))

    def test_those_one_type_of_deformer_has_a_part_in(self):
        both = Items({'body': 'mesh', 'face': 'mesh', 'mix': 'morphMix', 'skin': 'genInfluence', 'hip': 'locator'},
                     [('mix', 'face'), ('skin', 'body'), ('skin', 'face'), ('hip', 'skin')])
        listed = SimpleNamespace(items=lambda kind, superType: [SimpleNamespace(id='mix')] if kind == 'deform' else [])
        self.assertEqual(shapes.bent(listed, items=both, by='deform'), {'face'})
        self.assertEqual(shapes.bent(listed, items=both), {'body', 'face'})
        self.assertEqual(shapes.bent(listed, items=mock.Mock(side_effect=AssertionError('nothing to look for')), by='cloth'), set())

    def test_mesh_operations_that_take_from_nothing_else_leave_a_mesh_its_own(self):
        made = Items({'body': 'mesh', 'bevel': 'operation', 'array': 'operation'}, [('bevel', 'body'), ('array', 'body')])
        self.assertEqual(shapes.shaped(None, items=made), {})
        everyone = shapes.shaped(None, everyone=True, items=made)
        self.assertEqual((everyone['body'].by, everyone['body'].bent), ({'bevel', 'array'}, False))

    def test_an_operation_that_takes_from_a_mesh_or_goes_by_a_falloff(self):
        cut = Items({'body': 'mesh', 'cutter': 'mesh', 'hip': 'locator', 'skin': 'genInfluence', 'boolean': 'operation'},
                    [('boolean', 'body'), ('hip', 'skin'), ('skin', 'cutter')], [('cutter', 'boolean')])
        found = shapes.shaped(None, items=cut)
        self.assertEqual(found['body'].by, {'boolean', 'cutter', 'skin', 'hip'})    # and what bends the cutter
        self.assertEqual(found['body'].placed, {'cutter', 'hip'})
        self.assertFalse(found['body'].bent)
        self.assertEqual(shapes.bent(None, items=cut), {'cutter'})
        soft = Items({'body': 'mesh', 'smooth': 'operation', 'soft': 'falloff'}, [('smooth', 'body'), ('soft', 'smooth')])
        self.assertEqual(shapes.shaped(None, items=soft)['body'].placed, {'soft'})

    def test_a_ring_of_links_ends(self):
        ring = Items({'body': 'mesh', 'wrap': 'wrap', 'cage': 'mesh', 'wrap2': 'wrap'},
                     [('wrap', 'body'), ('wrap2', 'cage')], [('cage', 'wrap'), ('body', 'wrap2')])
        self.assertEqual(shapes.shaped(None, items=ring)['body'].by, {'wrap', 'cage', 'wrap2'})

    def test_where_modo_cannot_be_asked(self):
        class Silent(Items):
            def meshes(self):
                raise RuntimeError('bad result')
        self.assertIsNone(shapes.bent(None, items=Silent({})))


class Drivers(unittest.TestCase):
    def scene(self, **held):
        def items(kind, superType=False):
            if kind == 'cons':
                raise LookupError('not found')
            return held.get(kind, [])
        return SimpleNamespace(items=items)

    def test_channel_modifiers_of_either_type_ik_and_influences_on_items(self):
        self.assertFalse(shapes.driven(self.scene()))
        for kind in ('chanModify', 'itemModify', 'ikSolver', 'itemInfluence', 'solver'):
            self.assertTrue(shapes.driven(self.scene(**{kind: ['one']})), kind)


def scene(moves, below=None):
    """Transforms (their names, with what they move and their kind) of a scene; below: what hangs from each item."""
    below = below or {}

    def item(name):
        owner, kind = moves.get(name, (None, 'mesh'))
        owned = SimpleNamespace(id=owner, children=lambda recursive=False: [SimpleNamespace(id=child) for child in below.get(owner, ())])
        return SimpleNamespace(id=name, type=kind, itemGraph=lambda graph: SimpleNamespace(forward=lambda: [owned]))
    return SimpleNamespace(item=item)


class Moves(unittest.TestCase):
    def setUp(self):
        self.noted = {'meshes': shapes.shaped(None, items=RIG), 'driven': False}
        self.scene = scene({'turn': ('arm', 'rotation'), 'away': ('spare', 'translation'), 'walk': ('root', 'translation'),
                            'grow': ('root', 'scale'), 'body.pos': ('body', 'translation'), 'hips': ('hip', 'translation')},
                           {'root': ['body', 'hip', 'arm', 'soft'], 'hip': ['arm', 'soft']})

    def asked(self, *moved):
        return shapes.reshaped(self.scene, self.noted, moved)

    def test_a_joint_moved_and_an_item_of_no_rig(self):
        self.assertEqual(self.asked('turn'), {'body'})
        self.assertEqual(self.asked('hips'), {'body'})      # all its joints, without the mesh
        self.assertEqual(self.asked('body.pos'), {'body'})  # the mesh, without its joints
        self.assertEqual(self.asked('away'), set())

    def test_a_character_moved_as_a_whole_keeps_its_shape(self):
        self.assertEqual(self.asked('walk'), set())
        self.assertEqual(self.asked('walk', 'turn'), set())
        self.assertEqual(self.asked('grow'), {'body'})

    def test_where_moves_reach_further_the_shapes_are_compared(self):
        self.noted.update(driven=True, meshes={name: held._replace(mark=('as read',)) for name, held in self.noted['meshes'].items()})
        for now, found in ((('as read',), set()), (('another',), {'body'}), (None, {'body'})):
            with mock.patch.object(shapes, 'mark', return_value=now) as marked:
                self.assertEqual(self.asked('away'), found)
                self.assertEqual(marked.call_count, 1)
                self.assertEqual(self.asked('turn'), {'body'})  # known without a look
                self.assertEqual(marked.call_count, 1)
        self.noted['meshes'] = {name: held._replace(mark=None) for name, held in self.noted['meshes'].items()}
        with mock.patch.object(shapes, 'mark', side_effect=AssertionError('compared with nothing')):
            self.assertEqual(self.asked('away'), {'body'})

    def test_a_scene_nothing_shapes_costs_nothing(self):
        self.assertEqual(shapes.reshaped(None, {'meshes': {}, 'driven': True}, ['turn']), set())
        self.assertEqual(shapes.reshaped(None, None, ['turn']), set())

    def test_what_takes_from_an_edited_mesh(self):
        self.assertEqual(shapes.taking(self.noted, {'hip'}), {'body'})
        self.assertEqual(shapes.taking(self.noted, {'prop'}), set())
        self.assertEqual(shapes.taking(None, {'prop'}), set())


class Noted(unittest.TestCase):
    def note(self, driven, before=None, **more):
        self.everyone = []

        def shaped(scene, everyone=False):
            self.everyone.append(everyone)
            return {'body': shapes.Shaped(frozenset(['arm']), frozenset(['arm']), True, None)}
        with mock.patch.object(shapes, 'shaped', shaped), mock.patch.object(shapes, 'driven', return_value=driven), \
                mock.patch.object(shapes, 'mark', side_effect=lambda item: ('now', item)):
            return shapes.note(SimpleNamespace(item=lambda name: name), before, **more)

    def test_shapes_are_marked_where_moves_may_reach_further(self):
        self.assertIsNone(self.note(False)['meshes']['body'].mark)
        self.assertEqual(self.everyone, [False])
        self.assertEqual(self.note(True)['meshes']['body'].mark, ('now', 'body'))
        self.assertEqual(self.everyone, [True])
        self.assertIsNone(self.note(True, marked=False)['meshes']['body'].mark)

    def test_the_links_of_the_reading_before_hold(self):
        before = {'meshes': {'body': shapes.Shaped(frozenset(['arm']), frozenset(['arm']), True, ('then', 'body'))}, 'driven': True}
        self.assertEqual(self.note(True, before)['meshes']['body'].mark, ('now', 'body'))
        self.assertEqual(self.everyone, [])
        self.assertEqual(before['meshes']['body'].mark, ('then', 'body'))

    def test_where_modo_cannot_say(self):
        with mock.patch.object(shapes, 'driven', side_effect=RuntimeError):
            self.assertIsNone(shapes.note(None))


class InModo(unittest.TestCase):
    """What is asked of Modo's own interfaces, a stand-in for them."""

    def test_graphs_without_links_are_not_asked(self):
        links = {'deformers': 4, 'boolean.graph': 9, 'pmodel.array.graph': 10, 'deformTree': 2, 'chanLinks': 3}
        fake = ModuleType('lx')
        graphs = [SimpleNamespace(Name=lambda name=name: name, RootCount=lambda count=count: count) for name, count in links.items()]

        def graph(name):
            if name == 'chanLinks':
                raise TypeError('no interface')
            return SimpleNamespace(name=name)
        fake.object = SimpleNamespace(ItemGraph=graph, Scene=lambda held: SimpleNamespace(
            GraphCount=lambda: len(graphs), GraphByIndex=lambda index: graphs[index], GraphLookup=lambda name: name))
        fake.service = SimpleNamespace(Scene=lambda: SimpleNamespace(ItemTypeLookup=lambda name: name))
        with mock.patch.dict(sys.modules, {'lx': fake}):
            self.assertEqual([each.name for each in shapes._Items(None).others()], ['boolean.graph'])

    def test_all_that_hangs_from_an_item(self):
        def held(name, *children):
            return SimpleNamespace(Ident=lambda: name, SubCount=lambda: len(children), SubByIndex=lambda index: children[index])
        fake = ModuleType('lx')
        fake.object = SimpleNamespace(Item=lambda item: item)
        with mock.patch.dict(sys.modules, {'lx': fake}):
            self.assertEqual(shapes.below(held('root', held('hip', held('leg')), held('arm'))), {'hip', 'leg', 'arm'})


class Readings(unittest.TestCase):
    def test_each_reading_of_meshes_notes_their_shapes(self):
        panel = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        reading = panel[panel.index('    def _capture_read(self'):]
        kept = reading.index("for key in ('_item_transforms','_loose_items','_shapes'):")
        self.assertIn('if full_capture or isinstance(reuse,dict):', reading[kept:kept + 400])
        self.assertLess(kept, reading.index("self._geometry_cache['_shapes']=shapes.note(modo.Scene(),None if full_capture else noted)"))

    def test_a_drag_starts_with_nothing_found_by_the_one_before(self):
        panel = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        for tick in ('_draft_tick', '_live_tick'):
            body = panel[panel.index('    def %s(self):' % tick):]
            forgotten, judged = body.index('self._drag_reshaped={}'), body.index('self._drag_reshaped if held else None')
            self.assertLess(forgotten, judged, tick)
            self.assertIn('if not held:', body[forgotten - 90:forgotten], tick)
            self.assertNotIn('\n    def ', body[1:judged], tick)

    def test_a_rig_is_read_from_its_mesh_a_mix_of_morphs_is_not(self):
        from moonray_modo import geometry_cache, shapes as asked
        both = Items({'body': 'mesh', 'face': 'mesh', 'mix': 'morphMix', 'skin': 'genInfluence', 'hip': 'locator'},
                     [('mix', 'face'), ('skin', 'body'), ('hip', 'skin')])
        scene = SimpleNamespace(items=lambda kind, superType: [SimpleNamespace(id='mix')] if kind == 'deform' else [])
        with mock.patch.object(asked, '_Items', return_value=both):
            self.assertEqual(geometry_cache._left_to_the_cache(scene), {'face'})

    def test_the_instances_of_a_mesh_read_again_are_read_with_it(self):
        host = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/host.py').read_text(encoding='utf-8')
        self.assertIn("for instance in (scene.items('meshInst', superType=False) if reads_meshes else []):", host)


if __name__ == '__main__':
    unittest.main()

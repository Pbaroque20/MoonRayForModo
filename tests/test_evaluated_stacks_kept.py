# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A scene read as Modo evaluates it (replicators, Scene Proxies, Alembic) has a material made for each stack of the Shader Tree its
surfaces wear (evaluated.assign_materials). An edit of one layer makes those that hold it anew, under the tags they had, and takes
the others from the reading before: all 21 of a car scene were made again for each edit (0.25 s of 0.58, December 2026), and an edit
of a mesh, which took them again, lost what they had said among the notices."""
import copy
import importlib
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for name in ('modo', 'lx', 'lxifc', 'lxu', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
from moonray_modo import evaluated, host, layers, material_edit, properties  # noqa: E402


class Item:
    def __init__(self, identity, kind='advancedMaterial'):
        self.id, self.type = identity, kind


class Stacks(unittest.TestCase):
    def setUp(self):
        self.items = [Item('paint'), Item('dirt'), Item('glass'), Item('rubber'), Item('nothing', 'mask')]
        self.values = {'paint': 1.0, 'dirt': 2.0, 'glass': 3.0, 'rubber': 4.0}
        self.made = []
        self.scene = types.SimpleNamespace(renderItem=None)

        def material_values(base, warnings):
            self.made.append(base.id)
            if base.id == 'rubber':
                warnings.append('Rubber: a notice')
            return {'color': [self.values[base.id]] * 3}

        def material_stack(where, candidates, warnings, tag, only, baked_effects=()):
            return [{'item': item.id, 'value': self.values[item.id]} for item in candidates]
        for target, name, value in (
                (host, 'material_values', material_values), (host, 'channel', lambda item, name, default=None: 1 if name == 'enable' else 0),
                (host, 'displaced_by_modo', lambda: True), (layers, 'ordered_items', lambda item: self.items),
                (layers, 'collect', lambda *a, **k: None), (layers, 'material_stack', material_stack),
                (properties, 'is_material', lambda item: item.type != 'mask'), (evaluated, 'shading_scene', lambda surface, scene: scene),
                (evaluated, '_shading_key', lambda surface: None), (evaluated, '_as_in_own_scene', lambda surface, scene: surface),
                (evaluated, '_source_ids', lambda surface, scene: set()),
                (evaluated, 'native_stacks', lambda scene, surfaces: [surface['wears'] for surface in surfaces])):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        from moonray_modo import materials
        patch = mock.patch.object(materials, 'active', lambda item: True)
        patch.start()
        self.addCleanup(patch.stop)

    def surfaces(self, *stacks):
        return {'surfaces': [{'material': 'm%d' % n, 'layers': [], 'wears': list(stack), 'source_item': 'mesh%d' % n} for n, stack in enumerate(stacks)]}

    def assign(self, data, **given):
        self.made.clear()
        said = []
        return evaluated.assign_materials(data, self.scene, said, **given), said, list(self.made)

    def test_an_edit_makes_the_stacks_that_hold_it_anew_under_their_tags(self):
        car = (('paint', 'dirt'), ('glass',), ('rubber',), ('paint', 'dirt'), ('glass', 'dirt'))
        data = self.surfaces(*car)
        first, said, made = self.assign(data)
        self.assertEqual((sorted(made), said), (['dirt', 'glass', 'paint', 'rubber'], ['Rubber: a notice']))
        worn = [surface['material'] for surface in data['surfaces']]
        self.assertEqual(worn[0], worn[3])
        self.assertEqual(len(set(worn)), 4)
        # What the reading's own use changes in its materials later (attach_dependencies and the like) is not kept.
        first[worn[2]]['color'][0] = 99.0
        self.values['dirt'] = 7.0
        now = self.surfaces(*car)
        second, said, made = self.assign(now, before=data, edited={'dirt'})
        self.assertEqual(sorted(made), ['dirt', 'paint'])   # (by the topmost material of each)
        self.assertEqual([surface['material'] for surface in now['surfaces']], worn)
        self.assertEqual(said, ['Rubber: a notice'])
        whole = self.surfaces(*car)
        with mock.patch.object(evaluated, '_kept_stacks', {}):
            everything, _, _ = self.assign(whole)
        self.assertEqual(second, everything)
        self.assertEqual([entry['value'] for entry in second[worn[0]]['material_stack']], [1.0, 7.0])
        # And the next edit goes on from this one.
        self.values['glass'] = 8.0
        third, _, made = self.assign(self.surfaces(*car), before=now, edited={'glass'})
        self.assertEqual(sorted(made), ['dirt', 'glass'])
        self.assertEqual(third[worn[0]], second[worn[0]])

    def test_an_edit_of_a_light_alone_makes_none(self):
        data = self.surfaces(('paint',), ('rubber',))
        first, _, _ = self.assign(data)
        first = copy.deepcopy(first)
        again, said, made = self.assign(self.surfaces(('paint',), ('rubber',)), before=data, edited=set())
        self.assertEqual((again, said, made), (first, ['Rubber: a notice'], []))

    def test_all_are_made_where_the_edit_may_reach_further(self):
        data = self.surfaces(('paint',), ('glass',))
        self.assign(data)
        _, _, made = self.assign(self.surfaces(('paint',), ('glass',)), before=data, edited=None)
        self.assertEqual(sorted(made), ['glass', 'paint'])

    def test_a_mesh_edit_takes_them_with_what_they_said_and_numbers_a_new_one_after_them(self):
        data = self.surfaces(('paint',), ('rubber',))
        self.assign(data)
        now = self.surfaces(('paint',), ('rubber',), ('glass',))
        _, said, made = self.assign(now, before=data, shading_kept=True)
        self.assertEqual((said, made), (['Rubber: a notice'], ['glass']))
        self.assertEqual([surface['material'] for surface in now['surfaces']], ['evaluated_material_0', 'evaluated_material_1', 'evaluated_material_2'])

    def test_another_readings_stacks_are_not_taken(self):
        """A render read at another moment in between leaves its own behind: an edit goes on from the reading it is given."""
        data = self.surfaces(('paint',), ('rubber',))
        self.assign(data)
        self.values['rubber'] = 40.0
        self.assign(self.surfaces(('rubber',), ('paint',)))
        self.values['rubber'] = 4.0
        now = self.surfaces(('paint',), ('rubber',))
        materials, _, made = self.assign(now, before=data, edited={'paint'})
        self.assertEqual(made, ['paint'])
        self.assertEqual(materials[now['surfaces'][1]['material']]['color'][0], 4.0)


class Reach(unittest.TestCase):
    """material_edit.layers_edited: which items an edit may have changed in the stacks, None where all are to be made."""

    def edited(self, kinds, read_at=0.0, reaches=()):
        items = {str(n): Item(str(n), kind) for n, kind in enumerate(kinds)}

        def item(identity):
            if identity not in items:
                raise LookupError(identity)
            return items[identity]
        with mock.patch.object(material_edit, 'reaches_others', lambda item: item.id in reaches), \
                mock.patch.object(material_edit, 'of_environment', lambda item: item.type == 'envMaterial'):
            return material_edit.layers_edited(types.SimpleNamespace(item=item), set(items) | ({'gone'} if None in kinds else set()), read_at, 0.0)

    def test_which(self):
        self.assertEqual(self.edited(['advancedMaterial', 'noise', 'sunLight', 'envMaterial']), {'0', '1'})
        self.assertEqual(self.edited(['sunLight']), set())
        for case in (dict(kinds=['videoStill']), dict(kinds=['advancedMaterial'], read_at=0.5), dict(kinds=['advancedMaterial'], reaches=('0',)),
                     dict(kinds=['advancedMaterial'], read_at=None)):
            self.assertIsNone(self.edited(**case), case)
            self.assertTrue(material_edit.WHY[0], case)


class Lines(unittest.TestCase):
    """The curves and points of line meshes, read by an ordinary reading's way beside the render cache (host.evaluated_extras)."""

    def test_an_edit_of_materials_takes_them_from_the_reading(self):
        reads = []

        def collect(scene, warnings, production, tubes=None, kept=None, told=None):
            reads.append(kept and (sorted(kept.again), kept.of('wire')))
            warnings.append('Lines: a notice')
            told['wire'] = ['Lines: a notice']
            return [{'source_item': 'wire', 'points': [1, 2, 3]}, {'source_item': 'given', 'points': []}]
        data, scene = {}, None
        # Both as the reading finds them when it asks: a test before this one may have left the package with other modules
        # than this file took.
        from moonray_modo import properties as settings
        lines = importlib.import_module('moonray_modo.extra_geometry')
        with mock.patch.object(lines, 'collect', collect), mock.patch.object(settings, 'scene_settings', lambda: {}):
            for turn in range(2):
                said, told = [], {'given': ['Fur: a notice']}
                entries = host.evaluated_extras([{'source_item': 'given'}], scene, said, data, data.pop('_lines', None), told=told)
                self.assertEqual(([entry['source_item'] for entry in entries], said), (['given', 'wire'], ['Lines: a notice']))
                self.assertEqual(told, {'given': ['Fur: a notice'], 'wire': ['Lines: a notice']})
                entries[1]['changed'] = True   # (what the reading's use adds is not kept)
                self.assertNotIn('changed', data['_lines'][0][0])
            self.assertEqual(reads, [None])
            # An edit of meshes: read again, all but what is not of these.
            host.evaluated_extras([], scene, [], {}, data['_lines'], {'cube'})
            self.assertEqual(reads[1:], [(['cube'], ([{'source_item': 'wire', 'points': [1, 2, 3]}], ['Lines: a notice']))])
            # None kept, or kept by a kit that did not say whose notices they were.
            host.evaluated_extras([], scene, [], data)
            host.evaluated_extras([], scene, [], {}, ([], ['Lines: a notice']), {'cube'})
            self.assertEqual(reads[2:], [None, None])


if __name__ == '__main__':
    unittest.main()

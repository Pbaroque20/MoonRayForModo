# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""An edit of a material reads that material alone, the others as the last reading had them (material_edit), and the meshes are
read again only where a material asks something else of them (coordinates.asked). In Modo itself: tools/probe_cl_material_edit.py."""
import copy
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import coordinates, material_edit  # noqa: E402


class Item:
    """A Shader Tree item, as far as an edit is followed by it."""

    def __init__(self, identity, kind='advancedMaterial', tag='', parent=None, linked=False, instances=()):
        self.id, self.type, self.tag, self.parent, self.linked, self.instances = identity, kind, tag, parent, linked, instances


class Scene:
    def __init__(self, *items):
        self.held = {item.id: item for item in items}

    def item(self, identity):
        return self.held[identity]


def read(materials, library=None, notices=(), time=1.0, before=None, again=()):
    """A reading's materials kept (material_edit.keep), with what was said: {about: text}."""
    warnings = material_edit.Notices()
    for about, text in notices:
        material_edit.say_of(warnings, about)
        warnings.append(text)
    result = {'materials': materials}
    material_edit.keep(result, library or {}, warnings, time, before, again)
    return result


class Kept(unittest.TestCase):
    def setUp(self):
        material_edit.KEPT.clear()

    def test_the_others_come_back_as_they_were_read(self):
        """The edited one's place kept, the others whole, whatever was made of them since; what was said of them said again."""
        materials = {'paint': {'color': [1.0, 0.0, 0.0]}, 'glass': {'layers': [{'path': 'a.png', 'scale': (1, 2)}]}, 'hidden': {'x': 1}}
        library = {'item1': {'native_shader': 'DwaMetalMaterial'}}
        said = [('paint', 'said of the paint'), ('glass', 'said of the glass'), ('hidden', 'said of a hidden one'), (None, 'of no material'),
                (material_edit.by_item('item1'), 'said of the metal')]
        found = read(materials, library, said)
        kept = material_edit.KEPT[found['_materials_read']]
        materials['glass']['layers'][0]['path'] = 'mended'
        result, warnings = {'materials': {}}, material_edit.Notices()
        held = kept.begin(result, warnings, {'paint'}, worn={'', 'paint', 'glass'})
        self.assertEqual(result['materials'], {'paint': None, 'glass': {'layers': [{'path': 'a.png', 'scale': (1, 2)}]}})
        self.assertEqual(list(result['materials']), ['paint', 'glass'])
        self.assertEqual(held, library)
        self.assertEqual(list(warnings), ['said of the glass'])
        kept.say_again(warnings, material_edit.by_item('item1'))
        self.assertEqual(list(warnings)[-1], 'said of the metal')

    def test_the_same_reading_has_the_same_mark(self):
        """Known by what is in it, in whatever order it was read: a scene read again unchanged is not rendered again."""
        a = read({'x': {'v': 1.0}, 'y': {'v': 2.0}}, {'i': {}, 'j': {}}, [('x', 'one'), ('y', 'two')])
        b = read({'y': {'v': 2.0}, 'x': {'v': 1.0}}, {'j': {}, 'i': {}}, [('y', 'two'), ('x', 'one'), ('x', 'one')])
        self.assertEqual(a['_materials_read'], b['_materials_read'])
        for other in (read({'x': {'v': 1.5}, 'y': {'v': 2.0}}, {'i': {}, 'j': {}}, [('x', 'one'), ('y', 'two')]),
                      read({'x': {'v': 1.0}, 'y': {'v': 2.0}}, {'i': {}, 'j': {}}, [('x', 'one')]),
                      read({'x': {'v': 1.0}, 'y': {'v': 2.0}}, {'i': {}, 'j': {}}, [('x', 'one'), ('y', 'two')], time=2.0)):
            self.assertNotEqual(a['_materials_read'], other['_materials_read'])

    def test_an_edit_goes_on_from_the_reading_before(self):
        """The edited one as it is now, the others as they were read, not as they have been made since."""
        first = read({'x': {'v': 1.0}, 'y': {'v': 2.0}}, {'i': {'n': 1}, 'j': {'n': 2}})
        before = material_edit.KEPT[first['_materials_read']]
        made = {'x': {'v': 9.0}, 'y': {'v': 2.0, 'made': 'since'}}
        second = read(made, {'i': {'n': 5}, 'j': {'n': 2, 'made': 'since'}}, before=before, again={'x', 'i'})
        kept = material_edit.KEPT[second['_materials_read']]
        result = {'materials': {}}
        library = kept.begin(result, material_edit.Notices(), set())
        self.assertEqual(result['materials'], {'x': {'v': 9.0}, 'y': {'v': 2.0}})
        self.assertEqual(library, {'i': {'n': 5}, 'j': {'n': 2}})

    def test_few_are_kept(self):
        for value in range(12):
            read({'x': {'v': value}})
        self.assertEqual(len(material_edit.KEPT), material_edit.MOST)

    def test_one_that_cannot_be_kept_leaves_no_mark(self):
        """The next edit reads all of them."""
        self.assertNotIn('_materials_read', read({'x': {'v': object()}}))


class Notices(unittest.TestCase):
    def test_a_notice_is_said_of_each_material(self):
        """Said of one, it is still to be said of another ("if note not in warnings"): the first's may be taken back alone."""
        warnings = material_edit.Notices()
        for about in ('a', 'b', 'a'):
            material_edit.say_of(warnings, about)
            if 'moved' not in warnings:
                warnings.append('moved')
        self.assertEqual(warnings.said, [('a', 'moved'), ('b', 'moved')])
        warnings += ['x']
        warnings.extend(y for y in ('y',))
        self.assertEqual(warnings.said[2:], [('a', 'x'), ('a', 'y')])
        self.assertEqual(sorted(set(warnings)), ['moved', 'x', 'y'])


class Touched(unittest.TestCase):
    """What an edit touches: the material tags its items are under, or all of them where it may reach further."""

    def setUp(self):
        material_edit.KEPT.clear()
        self.found = read({'paint': {}, 'glass': {}})
        layers = types.ModuleType('moonray_modo.layers')
        layers.material_tag = lambda item, texture=False: item.tag
        patches = [mock.patch.dict(sys.modules, {'moonray_modo.layers': layers}), mock.patch.object(material_edit, 'reaches_others', lambda item: item.linked)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        import moonray_modo
        if 'layers' in vars(moonray_modo):
            patch = mock.patch.object(moonray_modo, 'layers', layers)
            patch.start()
            self.addCleanup(patch.stop)

    def touched(self, *items, time=1.0, cached=None):
        found = material_edit.touched(Scene(*items), {item.id for item in items}, self.found if cached is None else cached, time, {'', 'paint', 'glass'})
        return found if found is None else found[0]

    def test_a_material_and_its_layers(self):
        self.assertEqual(self.touched(Item('m', tag='paint'), Item('t', 'imageMap', 'paint')), {'paint'})
        self.assertEqual(self.touched(Item('m', tag='paint'), Item('g', 'gradient', 'glass')), {'paint', 'glass'})

    def test_one_nothing_wears(self):
        """A material of a hidden mesh, or in a group switched off (no tag): its own alone, which others may hold as an input."""
        self.assertEqual(self.touched(Item('m', tag='inside'), Item('n', tag=None)), {'inside', None})

    def test_lights_and_environments_are_read_anyway(self):
        around = Item('e', 'environment')
        self.assertEqual(self.touched(Item('l', 'pointLight'), Item('i', 'imageMap', None, parent=around), Item('c', 'camera')), set())

    def test_all_are_read(self):
        """The base material lies under every other; a clip is shown by any layer; a link or an instance reaches further."""
        for item in (Item('b', tag=''), Item('v', 'videoStill', None), Item('f', 'imageFolder', None), Item('m', tag='paint', linked=True)):
            self.assertIsNone(self.touched(item))
            self.assertTrue(material_edit.WHY[0])
        self.assertIsNone(self.touched(Item('m', tag='paint'), time=2.0))
        self.assertIsNone(self.touched(Item('m', tag='paint'), cached={'_materials_read': 'of another day'}))
        self.assertIsNone(self.touched(Item('m', tag='paint'), cached={}))
        self.assertEqual(self.touched(Item('m', tag='paint')), {'paint'})
        self.assertEqual(material_edit.WHY[0], '')


class Concerned(unittest.TestCase):
    def test_a_material_that_holds_the_one_edited(self):
        """A layered material takes in the MoonRay material edited (its reference): what it asks of the meshes is looked at too."""
        material_edit.KEPT.clear()
        found = read({'paint': {'item': 'metal'}, 'mix': {'native_parameters': {'material0': {'material': 'metal'}}}, 'glass': {'item': 'glass'}},
                     {'metal': {'item': 'metal'}, 'glass': {'item': 'glass'}})
        kept = material_edit.KEPT[found['_materials_read']]
        self.assertEqual(material_edit.concerned(kept, {'paint'}, {'metal'}), {'paint', 'mix'})
        self.assertEqual(material_edit.concerned(kept, {'glass'}, {'glass'}), {'glass'})
        self.assertEqual(material_edit.concerned(kept, {'glass'}, set()), {'glass'})
        deep = read({'paint': {'item': 'metal'}}, {'metal': {'item': 'metal'}, 'mix': {'native_parameters': {'material0': {'material': 'metal'}}}})
        self.assertIsNone(material_edit.concerned(material_edit.KEPT[deep['_materials_read']], {'paint'}, {'metal'}))


class Asked(unittest.TestCase):
    """What the materials ask of the meshes' UVs."""

    def materials(self):
        layer = {'uv_map': 'Texture', 'projection': 'uv', 'uv_matrix': [1, 0, 0, 0, 1, 0], 'rotation': 0.0, 'scale': [1.0, 1.0], 'corrections': {'gamma': 1.0},
                 'path': 'a.png', 'opacity': 1.0}
        layer['coordinate_key'] = coordinates.key(layer)
        return {'paint': {'uv_map': 'Texture', 'layers': [layer], 'textures': {'diffCol': layer}}, 'glass': {'layers': [], 'textures': {}}}

    def edited(self, **changes):
        found = copy.deepcopy(self.materials())
        layer = found['paint']['layers'][0]
        layer.update(changes)
        layer['coordinate_key'] = coordinates.key(layer)
        return found

    def test_an_image_s_own_settings_ask_for_nothing_new(self):
        """An image's gamma, its opacity, another image: the whole scene was read again for each, meshes and all."""
        now = coordinates.asked(self.materials())
        self.assertEqual(now['glass'], ('', []))
        self.assertEqual(now['paint'][0], 'Texture')
        for changes in ({'corrections': {'gamma': 2.2}}, {'opacity': .5}, {'path': 'b.png'}):
            self.assertEqual(coordinates.asked(self.edited(**changes)), now)

    def test_its_place_does(self):
        now = coordinates.asked(self.materials())
        for changes in ({'scale': [2.0, 2.0]}, {'uv_map': 'Other'}, {'rotation': .5}, {'projection': 'planar', 'locator_matrix': [1] * 16}):
            self.assertNotEqual(coordinates.asked(self.edited(**changes)), now)

    def test_each_material_for_itself(self):
        """UVs another material's meshes carry are not on this one's."""
        found = self.materials()
        found['glass']['layers'] = [dict(found['paint']['layers'][0])]
        self.assertNotEqual(coordinates.asked(found), coordinates.asked(self.materials()))


class Copied(unittest.TestCase):
    def test_it_is_deepcopys_copy(self):
        """Equal, of the same types, nothing of it the original's, and what stood at two places one there too."""
        shared = {'path': 'a.png', 'scale': (1, 2.5)}
        value = {'paint': {'color': [1.0, 0, True], 'layers': [shared, shared], 'none': None}, 'words': ('é', b'x')}
        for made in (material_edit.copied(value), copy.deepcopy(value)):
            self.assertEqual(made, value)
            self.assertEqual(repr(made), repr(value))
            self.assertIsNot(made['paint']['color'], value['paint']['color'])
            self.assertIs(made['paint']['layers'][0], made['paint']['layers'][1])
            self.assertIsNot(made['paint']['layers'][0], shared)

    def test_what_is_not_plain_data_goes_by_deepcopy(self):
        value = {'held': Path('a/b'), 'rows': [1]}
        made = material_edit.copied(value)
        self.assertEqual(made, value)
        self.assertIsNot(made['rows'], value['rows'])


class Words(unittest.TestCase):
    def test_a_word_anywhere_in_the_materials(self):
        """A key, a name, or what a graph node holds as JSON."""
        found = material_edit.words({'a': {'layers': [{'vmap': 'x'}], 'node_graph': {'nodes': {'n': {'parameters': {'gradient': '{"occlusion": 1}'}}}}}})
        self.assertTrue(material_edit.holds(found, b'vmap') and material_edit.holds(found, b'occlusion'))
        self.assertFalse(material_edit.holds(found, b'tension'))
        self.assertTrue(material_edit.holds(material_edit.words({'a': object()}), b'tension'))


if __name__ == '__main__':
    unittest.main()

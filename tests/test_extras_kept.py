# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The curves, loose points and fur of a scene through an edit of something else (extra_geometry.Kept): each item's stay as they were read, but for
those of the items edited and of what hangs on them. A scene that had any was read whole for a cube added to it (up to 2026-12-31)."""
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for name in ('modo', 'lx', 'lxifc', 'lxu', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
from moonray_modo import extra_geometry, host, options, properties  # noqa: E402


class Item:
    def __init__(self, identity, kind='mesh', shown=True, linked=(), **channels):
        self.id = self.name = identity
        self.type, self.shown, self.linked, self.channels = kind, shown, linked, channels

    def itemGraph(self, name):
        return types.SimpleNamespace(forward=lambda: [Item(other) for other in self.linked] if name == 'shadeLoc' else [])


class Scene:
    def __init__(self, *items):
        self.held = {item.id: item for item in items}

    def item(self, identity):
        return self.held[identity]              # (KeyError is a LookupError, as Modo's is)

    def items(self, kind, superType=True):
        return [item for item in self.held.values() if item.type == kind]


def curves(item, **more):
    return dict(kind='curves', identity=item + '|curves|Hair', source_item=item, material='Hair', **more)


def fur(item, layer='fur1', tag='Pelt', **more):
    return dict(kind='curves', identity='%s|fur|%s|curves|%s' % (item, layer, tag), source_item=item, material=tag, **more)


class Keeping(unittest.TestCase):
    def setUp(self):
        # (As the kit itself finds them now: a test before this one, in the same process, may have had one read anew.)
        global extra_geometry, host, options, properties
        from moonray_modo import extra_geometry, host, options, properties
        self.read = []

        def of_mesh(scene, item, warnings, settings, tubes):
            self.read.append(item.id)
            warnings.append('%s: read' % item.id)
            return [dict(curves(item.id), anew=True)] if item.id != 'cube' else []
        overrides = {'wig': {'override': True, 'hair': True, 'hair_scalp': 'head'}}
        for patch in (mock.patch.object(extra_geometry, '_of_mesh', of_mesh), mock.patch.object(host, 'render_visible', lambda item: item.shown),
                      mock.patch.object(host, 'channel', lambda item, name, default=None: item.channels.get(name, default)),
                      mock.patch.object(properties, 'read', lambda item: overrides.get(item.id, {})),
                      mock.patch.object(options, 'object_values', lambda held: dict({'override': False, 'hair': False, 'hair_scalp': ''}, **held))):
            patch.start()
            self.addCleanup(patch.stop)

    def collect(self, scene, changed, before):
        kept = extra_geometry.Kept.beside(scene, changed, before)
        said, told = [], {}
        found = extra_geometry.collect(scene, said, {}, kept=kept, told=told)
        return [(entry['source_item'], 'anew' in entry) for entry in found], said, told

    def test_only_what_changed_is_read(self):
        scene = Scene(Item('grass'), Item('cube'), Item('rope'), Item('gone out', shown=False))
        before = {'extra_geometry': [curves('rope'), curves('grass'), curves('deleted'), dict(curves('cube'), _external_asset=True)],
                  '_extras_told': {'grass': ['grass: thin'], 'deleted': ['deleted: thin']}}
        # In the order of a whole reading, the scene's; with what was said of those that stay.
        self.assertEqual(self.collect(scene, {'cube'}, before), ([('grass', False), ('rope', False)], ['grass: thin', 'cube: read'],
                                                                 {'grass': ['grass: thin'], 'cube': ['cube: read']}))
        self.assertEqual(self.read, ['cube'])
        self.read.clear()
        self.assertEqual(self.collect(scene, {'rope', 'gone out'}, before)[0], [('grass', False), ('rope', True)])
        self.assertEqual(self.read, ['rope'])
        # Each a record of its own: what comes after a reading writes in them.
        kept = extra_geometry.Kept.beside(scene, {'cube'}, before)
        kept.of('grass')[0][0]['matrix'] = 1
        self.assertNotIn('matrix', before['extra_geometry'][1])

    def test_a_reading_that_does_not_say_whose_notices_it_has(self):
        self.assertIsNone(extra_geometry.Kept.beside(Scene(), {'cube'}, {'extra_geometry': [curves('grass')]}))
        scene = Scene(Item('grass'), Item('cube'))
        self.assertEqual(self.collect(scene, {'cube'}, {'extra_geometry': [curves('grass')]})[0], [('grass', True)])

    def test_what_hangs_on_what_changed(self):
        layer = Item('fur1', 'furMaterial', guides='clump', guideSurf=0, linked=['combed'])
        scene = Scene(Item('wig'), Item('head'), Item('dog'), Item('combed'), Item('cube'), layer)
        before = {'extra_geometry': [curves('wig'), fur('dog')], '_extras_told': {}}
        again = lambda *changed: extra_geometry.Kept.beside(scene, changed, before).again - set(changed)
        self.assertEqual(again('cube'), set())
        self.assertEqual(again('head'), {'wig'})                # hair stands on its scalp
        self.assertEqual(again('combed'), {'dog'})              # a fur follows its guides
        for channels in ({'guides': 'none'}, {'guides': 'clump', 'guideSurf': 1}):
            layer.channels.update(channels)
            self.assertEqual(again('combed'), set(), channels)
        # As wide as so many pixels: by where the camera stands, whatever changed. (Tubes are among the meshes.)
        before['extra_geometry'].append(curves('cube', screen_radius=True))
        before['meshes'] = [{'identity': 'head|tube|Hair', 'screen_radius': True}, {'identity': 'dog|True|'}]
        self.assertEqual(again(), {'cube', 'head'})

    def test_furs_of_an_evaluated_scene(self):
        # A fur's material is the item's own where only one is: said by all of the scene, so asked again of those that stay.
        scene = Scene(Item('dog'), Item('cat'), Item('fur1', 'furMaterial'))
        meshes = [{'source_item': 'dog', 'material': 'stack 1'}, {'source_item': 'cat', 'material': 'stack 2'}]
        before = {'extra_geometry': [dict(fur('dog'), material='stack 0'), dict(curves('dog'), identity='dog|0|x|extra|1')], '_extras_told': {'dog': ['dog: thin']}}
        kept = extra_geometry.Kept.beside(scene, {'cat'}, before)
        asked = []
        modo = types.SimpleNamespace(meshgeometry=types.SimpleNamespace(MeshProvider=types.SimpleNamespace(meshFromMeshChannel=lambda item, name: mock.Mock())))
        lx = types.SimpleNamespace(object=types.SimpleNamespace(Polygon=lambda held: held, Point=lambda held: held))
        for item in scene.held.values():
            item._item = item
        with mock.patch.dict(sys.modules, {'modo': modo, 'lx': lx}), \
                mock.patch.object(extra_geometry, 'fur_entries', lambda scene, item, *rest: asked.append(item.id) or [fur(item.id)]):
            said, told = [], {}
            found = extra_geometry.furs(scene, said, meshes, kept=kept, told=told)
        self.assertEqual(asked, ['cat'])
        self.assertEqual([(entry['source_item'], entry['material']) for entry in found], [('dog', 'stack 1'), ('cat', 'stack 2')])
        self.assertEqual((said, told), (['dog: thin'], {'dog': ['dog: thin']}))
        # (Two of one material: each keeps the one of its polygons' tag.)
        shared = [dict(mesh, material='stack 1') for mesh in meshes] + [{'source_item': 'dog', 'material': 'stack 3'}, {'source_item': 'cat', 'material': 'stack 3'}]
        with mock.patch.dict(sys.modules, {'modo': modo, 'lx': lx}), mock.patch.object(extra_geometry, 'fur_entries', lambda scene, item, *rest: [fur(item.id)]):
            self.assertEqual([entry['material'] for entry in extra_geometry.furs(scene, [], shared, kept=kept)], ['Pelt', 'Pelt'])


if __name__ == '__main__':
    unittest.main()

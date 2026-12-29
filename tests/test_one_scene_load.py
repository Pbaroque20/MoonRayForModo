# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A scene is read once (the user, 2026-12-23: "there should only be one scene load"): one reading serves every engine where
nothing displaces, and the reading kept on disk is taken for a scene in which Modo counts changes as it opens it."""
import ast
import importlib
import pathlib
import sys
import types
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
EVENTS = ('ChannelValue', 'ItemAdd', 'ItemName', 'ItemParent', 'ItemPreChange', 'ItemRemove', 'ItemTag', 'LinkAdd', 'SceneClear',
          'SceneCreate', 'SceneDestroy', 'SceneFilename')


class _Scene:
    def __init__(self, address):
        self.address = address

    def __peekobj__(self):
        return self.address


class AsOpened(unittest.TestCase):
    """scene_watch.as_opened: told by the events Modo sends as it opened the DeLorean (tools/probe_cl_scene_changed.py)."""
    def setUp(self):
        self.count = 0
        self.scene = _Scene(1)
        lx = types.ModuleType('lx')
        lx.object = types.SimpleNamespace(Scene=lambda scene: scene, Item=lambda item: item)
        lx.eval1 = lambda query: self.count
        lxifc = types.ModuleType('lxifc')
        lxifc.SceneItemListener = type('SceneItemListener', (), {'sil_' + name: lambda self, *a: None for name in EVENTS})
        modo = types.ModuleType('modo')
        modo.Scene = lambda: types.SimpleNamespace(scene=self.scene)
        import moonray_modo
        before = moonray_modo.__dict__.get('scene_watch')
        patched = patch.dict(sys.modules, {'lx': lx, 'lxifc': lxifc, 'modo': modo, 'PySide2': None})
        patched.start()
        self.addCleanup(lambda: moonray_modo.__dict__.pop('scene_watch', None) if before is None else setattr(moonray_modo, 'scene_watch', before))
        self.addCleanup(patched.stop)
        # Loaded anew with these stand-ins: another test may have left one of its own on the package.
        sys.modules.pop('moonray_modo.scene_watch', None)
        scene_watch = importlib.import_module('moonray_modo.scene_watch')
        self.watch, self.told = scene_watch, scene_watch._Listener()

    def open(self, address=1, changes=2):
        """What Modo tells while it opens a scene, the changes it counts coming after the last of it."""
        self.told.sil_SceneFilename(None)
        self.scene = _Scene(address)
        self.told.sil_SceneCreate(self.scene)
        self.told.sil_SceneFilename(self.scene)
        self.told.sil_ItemTag('polyRender006')
        self.told.sil_SceneFilename(self.scene)
        self.count = changes

    def test_a_scene_just_opened_stands_as_opened(self):
        self.open()
        self.assertTrue(self.watch.as_opened())
        self.assertTrue(self.watch.as_opened())

    def test_every_edit_told_of_ends_it(self):
        for name in EVENTS:
            if name in ('SceneFilename', 'SceneCreate', 'SceneDestroy'):
                continue
            with self.subTest(event=name):
                self.open()
                self.assertTrue(self.watch.as_opened())
                getattr(self.told, 'sil_' + name)('item')
                self.assertFalse(self.watch.as_opened())

    def own_step(self):
        """The Render item given the kit's settings channels: Modo tells of each of them and counts two changes."""
        with self.watch.own_step():
            self.told.sil_ItemPreChange('polyRender006')
            self.told.sil_ChannelValue('edit', 'polyRender006', 3)
            self.count += 2

    def test_a_step_of_the_kits_own_is_no_edit(self):
        for asked in (False, True):
            with self.subTest(asked_before=asked):
                self.open()
                if asked:
                    self.assertTrue(self.watch.as_opened())
                self.own_step()
                self.assertTrue(self.watch.as_opened())
                self.told.sil_ChannelValue('edit', 'item', 3)
                self.assertFalse(self.watch.as_opened())

    def test_a_step_of_the_kits_own_hides_no_edit(self):
        self.open()
        self.told.sil_ChannelValue('edit', 'item', 3)
        self.own_step()
        self.assertFalse(self.watch.as_opened())
        # Counted by Modo and told to no listener, before the step.
        self.open()
        self.assertTrue(self.watch.as_opened())
        self.count += 1
        self.own_step()
        self.assertFalse(self.watch.as_opened())

    def test_a_step_that_fails_leaves_the_scene_as_opened(self):
        self.open()
        with self.assertRaises(RuntimeError):
            with self.watch.own_step():
                raise RuntimeError('refused')
        self.assertTrue(self.watch.as_opened())

    def test_an_edit_before_anyone_asked_ends_it_too(self):
        self.open()
        self.told.sil_ChannelValue('edit', 'item', 3)
        self.assertFalse(self.watch.as_opened())

    def test_a_second_tag_is_an_edit(self):
        self.open()
        self.told.sil_ItemTag('polyRender006')
        self.assertFalse(self.watch.as_opened())

    def test_a_change_counted_and_not_told_ends_it(self):
        # The time moved: counted by Modo, told to no listener.
        self.open()
        self.assertTrue(self.watch.as_opened())
        self.count += 1
        self.assertFalse(self.watch.as_opened())

    def test_undoing_does_not_bring_it_back(self):
        self.open()
        self.assertTrue(self.watch.as_opened())
        self.told.sil_ChannelValue('edit', 'item', 3)
        self.count = 3
        self.told.sil_ChannelValue('edit', 'item', 3)
        self.count = 2
        self.assertFalse(self.watch.as_opened())

    def test_another_scene_is_not_it(self):
        self.open(1)
        self.open(2)
        self.assertTrue(self.watch.as_opened())
        self.scene = _Scene(1)
        self.assertFalse(self.watch.as_opened())

    def test_a_closed_scene_leaves_nothing(self):
        self.open(1)
        self.told.sil_SceneDestroy(self.scene)
        self.assertFalse(self.watch.as_opened())

    def test_another_scene_closed_changes_nothing(self):
        # Opening a scene closes the empty one Modo started with.
        self.open(1)
        self.told.sil_SceneDestroy(_Scene(7))
        self.assertTrue(self.watch.as_opened())

    def test_opened_before_anyone_listened(self):
        self.assertFalse(self.watch.as_opened())

    def test_counted_once_the_scene_is_open(self):
        # Modo runs Qt's timers while it still reads a scene: counted then, the car's two changes came after.
        waiting, running = [], [True]
        qt = types.ModuleType('PySide2')
        qt.QtCore = types.SimpleNamespace(QCoreApplication=types.SimpleNamespace(instance=lambda: 'Modo'),
                                          QTimer=types.SimpleNamespace(singleShot=lambda delay, call: waiting.append((delay, call))))
        host = types.ModuleType('moonray_modo.host')
        host.command_running = lambda: running[0]
        with patch.dict(sys.modules, {'PySide2': qt, 'moonray_modo.host': host}):
            self.open(changes=1)
            self.assertEqual([delay for delay, _ in waiting], [0])
            waiting.pop()[1]()
            self.assertEqual([delay for delay, _ in waiting], [50])
            self.count = 2
            running[0] = False
            waiting.pop()[1]()
        self.assertEqual(waiting, [])
        self.assertTrue(self.watch.as_opened())
        # What Modo then counts and tells nobody of is a change.
        self.count = 3
        self.assertFalse(self.watch.as_opened())

    def test_watched_from_modos_start(self):
        entities = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_entities.py').read_text(encoding='utf-8')
        self.assertIn('scene_watch.start()', entities)


class OneReading(unittest.TestCase):
    """host.displaced_by_modo and host.reading_rule: which engines read the scene alike."""
    def rules(self, displaces, seas=()):
        text = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/host.py').read_text(encoding='utf-8')
        wanted = [n for n in ast.parse(text).body if isinstance(n, ast.FunctionDef) and n.name in ('displaced_by_modo', 'reading_rule')]
        self.assertEqual(len(wanted), 2)
        engine = [None]
        space = {'__package__': 'moonray_modo', 'modo': types.SimpleNamespace(Scene=lambda: 'scene'), 'modo_displaces': lambda: engine[0] != 'moonlightipr'}
        exec(compile(ast.Module(body=wanted, type_ignores=[]), 'host.py', 'exec'), space)
        import moonray_modo
        stubs = {'geometry_cache': types.SimpleNamespace(displaces=displaces), 'ocean_plane': types.SimpleNamespace(CLASS='OceanPlaneGeometry'),
                 'entities': types.SimpleNamespace(items_of=lambda scene, name: list(seas))}
        found = {}
        with patch.multiple(moonray_modo, create=True, **stubs), patch.dict(sys.modules, {'moonray_modo.' + name: stub for name, stub in stubs.items()}):
            for engine[0] in ('moonray', 'moonlightipr'):
                found[engine[0]] = (space['displaced_by_modo'](), space['reading_rule']())
        return found['moonray'], found['moonlightipr']

    def test_nothing_displaces(self):
        moonray, moonlightipr = self.rules(lambda: False)
        self.assertEqual(moonray, (False, (False, None)))
        self.assertEqual(moonray, moonlightipr)

    def test_something_does(self):
        moonray, moonlightipr = self.rules(lambda: True)
        self.assertEqual((moonray[0], moonlightipr[0]), (True, False))
        self.assertNotEqual(moonray[1], moonlightipr[1])

    def test_it_cannot_be_told(self):
        def broken():
            raise RuntimeError('no scene')
        moonray, moonlightipr = self.rules(broken)
        self.assertEqual((moonray[0], moonlightipr[0]), (True, False))

    def test_a_sea_is_made_for_its_engine(self):
        # The meshes are the same, so Modo's geometry is read once; the whole reading, with its sea, is each engine's own.
        moonray, moonlightipr = self.rules(lambda: False, seas=('sea',))
        self.assertEqual((moonray[0], moonlightipr[0]), (False, False))
        self.assertNotEqual(moonray[1], moonlightipr[1])


class Displaces(unittest.TestCase):
    """geometry_cache.displaces: whether Modo may displace any mesh of the scene."""
    def ask(self, effects=(), proxies=0, which=False):
        from moonray_modo import geometry_cache
        layers = [types.SimpleNamespace(id='layer%d' % n, channel=lambda name, effect=effect: types.SimpleNamespace(get=lambda: effect))
                  for n, effect in enumerate(effects)]
        held = {'textureLayer': layers, 'proxy': [types.SimpleNamespace(id=str(n)) for n in range(proxies)]}
        scene = types.SimpleNamespace(items=lambda kind, superType=True: held[kind])
        with patch.dict(sys.modules, {'modo': types.ModuleType('modo')}):
            return self.which(scene) if which else geometry_cache.displaces(scene)

    @staticmethod
    def which(scene):
        from moonray_modo import geometry_cache
        return geometry_cache.displacing(scene)

    def test_nothing(self):
        self.assertFalse(self.ask())
        self.assertFalse(self.ask(('diffColor', 'bump', None)))

    def test_either_displacement(self):
        self.assertTrue(self.ask(('diffColor', 'displace')))
        self.assertTrue(self.ask(('vectorDisplace',)))
        # And which layers do: the surfaces under one are not as their mesh alone says.
        self.assertEqual(self.ask(('diffColor', 'displace', None, 'vectorDisplace'), which=True), {'layer1', 'layer3'})

    def test_a_scene_proxy_may(self):
        self.assertTrue(self.ask(proxies=1))

    def test_not_one_that_is_off(self):
        # As Modo's render cache does: a layer that is off, or of no opacity, or in a mask that is off displaces nothing.
        from moonray_modo import geometry_cache

        def made(kind, parent=None, **held):
            return types.SimpleNamespace(id=kind, type=kind, parent=parent, channel=lambda name: types.SimpleNamespace(get=lambda: held[name]))

        def ask(parent=None, enable=1, opacity=1.0):
            layer = made('noise', parent, effect='displace', enable=enable, opacity=opacity)
            with patch.dict(sys.modules, {'modo': types.ModuleType('modo')}):
                return geometry_cache.displacing(types.SimpleNamespace(items=lambda kind, superType=True: [layer]))
        output = made('polyRender')
        self.assertEqual(ask(), {'noise'})
        self.assertEqual(ask(enable=0), set())
        self.assertEqual(ask(opacity=0.0), set())
        self.assertEqual(ask(opacity=0.25), {'noise'})
        self.assertEqual(ask(made('mask', output, enable=1)), {'noise'})
        self.assertEqual(ask(made('mask', output, enable=0)), set())
        self.assertEqual(ask(made('mask', made('mask', output, enable=0), enable=1)), set())
        # One that cannot be asked counts as on.
        self.assertEqual(ask(made('mask', output)), {'noise'})


if __name__ == '__main__':
    unittest.main()

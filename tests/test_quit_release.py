# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What Modo holds of the kit's is let go of as Modo quits, while Python still stands (quit_release). Modo crashed on
the way out in python39.dll (PyErr_Occurred, PyDict_Pop) under lxPython3.lx's exit code: listeners the kit had added
for good were still held, and freed after Python was finalized."""
import importlib.util
import os
import re
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
DOOR = (ROOT / 'native-modo/doorman.cpp').read_text(encoding='utf-8')


def load(name='quit_release'):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'kit/MoonRayForModo/python/moonray_modo/quit_release.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeLx:
    """lx as listen() and release() use it: Unknown makes a new COM object at every call, as Modo's Python does."""
    def __enter__(self):
        self.added, self.removed = [], []
        self.missing = False
        fake = self

        class Unknown:
            def __init__(self, held):
                self.held = held

        class Service:
            def AddListener(self, com):
                fake.added.append(com)

            def RemoveListener(self, com):
                if com not in fake.added:
                    raise LookupError('not found')
                fake.removed.append(com)

        lx = types.ModuleType('lx')
        lx.object = types.SimpleNamespace(Unknown=Unknown)
        lx.service = types.SimpleNamespace(Listener=Service)
        self.kept = sys.modules.get('lx')
        sys.modules['lx'] = lx
        return self

    def __exit__(self, *exc):
        if self.kept is None:
            sys.modules.pop('lx', None)
        else:
            sys.modules['lx'] = self.kept


class Release(unittest.TestCase):

    def test_listeners_are_taken_out_by_the_com_object_modo_was_given(self):
        quit_release = load()
        with FakeLx() as lx:
            first, second = object(), object()
            com_first = quit_release.listen(first)
            com_second = quit_release.listen(second)
            self.assertEqual(lx.added, [com_first, com_second])
            self.assertIs(com_first.held, first)
            quit_release.release()
            self.assertEqual(lx.removed, [com_second, com_first])
            self.assertTrue(quit_release.released[0])
            quit_release.release()       # twice is harmless
            self.assertEqual(lx.removed, [com_second, com_first])

    def test_tables_are_forgotten(self):
        quit_release = load()
        clients = {'form': 'event'}
        quit_release.forget(clients.clear)
        with FakeLx():
            quit_release.release()
        self.assertEqual(clients, {})

    def test_a_fault_stops_nothing_else(self):
        quit_release = load()
        clients = {'form': 'event'}

        def fails():
            raise RuntimeError('Modo is quitting')
        quit_release.forget(clients.clear)
        quit_release.forget(fails)
        with FakeLx() as lx:
            quit_release.listen(object())
            lx.added.clear()         # Modo no longer knows it: RemoveListener raises
            quit_release.release()
        self.assertEqual(clients, {})

    def test_not_hooked_without_qt_application(self):
        quit_release = load()
        try:
            from PySide2 import QtCore
        except ImportError:
            self.assertFalse(quit_release.hook())
            return
        if QtCore.QCoreApplication.instance() is not None:
            self.skipTest('a Qt application stands already')
        self.assertFalse(quit_release.hook())


class Doors(unittest.TestCase):
    """The kit's listeners behind a door of the plug-in's (native-modo/doorman.cpp), which hands on what each asked for and nothing else. Modo told all twelve
    of every channel that changed: 30 ms of each step of 400 items moved (2027-01-01)."""
    def setUp(self):
        # Modo's own classes, which do nothing at anything.
        lxifc = types.ModuleType('lxifc')
        self.release = load('moonray_modo.quit_release')
        nothing = lambda self, *args: None
        lxifc.Items = type('Items', (), dict({'sil_' + event: nothing for event in self.release.ITEMS}, __module__='lxifc'))
        lxifc.Commands = type('Commands', (), dict({'cmdsysevent_' + event: nothing for event in self.release.COMMANDS}, __module__='lxifc'))
        self.lxifc, self.made, self.gone, self.refuses = lxifc, [], [], False

        def doorman(*given):
            self.made.append(given[:3] + (list(given[3]), given[5]))
            return None if self.refuses else 1000 + len(self.made)
        self.library = types.SimpleNamespace(MR_doorman=mock.Mock(side_effect=doorman), MR_doorman_out=mock.Mock(side_effect=lambda *given: self.gone.append(given)))
        package = types.ModuleType('moonray_modo')
        package.__path__ = []
        package.mesh_reader = reader = types.ModuleType('moonray_modo.mesh_reader')
        reader.bridge = lambda: self.library
        modules = mock.patch.dict(sys.modules, {'moonray_modo': package, 'moonray_modo.mesh_reader': reader})
        modules.start()
        self.addCleanup(modules.stop)
        self.release.__package__ = 'moonray_modo'

    def modo(self):
        fake = FakeLx()
        fake.__enter__()
        self.addCleanup(fake.__exit__)
        lx, numbers = sys.modules['lx'], {'scale': 7, 'camera': 9}
        lx.object.Unknown.__peekobj__ = lambda com: ('at', com.held)
        lx.service.Scene = lambda: types.SimpleNamespace(ItemTypeLookup=lambda name: numbers[name])
        return fake

    def events(self, names, of):
        return sum(1 << of.index(name) for name in names)

    def test_each_is_told_what_it_does_something_at(self):
        release, lx, nothing = self.release, self.modo(), lambda self, *args: None
        scale = type('Scale', (self.lxifc.Items,), {'sil_ChannelValue': nothing})()
        heir = type('Heir', (type('Opened', (self.lxifc.Items,), {'sil_SceneCreate': nothing}),), {'sil_ItemAdd': nothing})()
        hides = type('Hides', (self.lxifc.Commands,), {'cmdsysevent_ExecutePre': nothing, 'cmdsysevent_UserUndo': nothing})()
        other = object()
        held = [release.listen(scale, kinds=('scale', 'camera')), release.listen(heir), release.listen(hides, names=('hide.sel', 'scene.save*')), release.listen(other)]
        self.assertEqual(lx.added, held)
        self.assertEqual(release.doors(), 3)
        self.assertEqual(self.made, [(('at', scale), 0, self.events(['ChannelValue'], release.ITEMS), [7, 9], b''),
                                     (('at', heir), 0, self.events(['SceneCreate', 'ItemAdd'], release.ITEMS), [], b''),
                                     (('at', hides), 1, self.events(['ExecutePre', 'UserUndo'], release.COMMANDS), [], b'hide.sel\nscene.save*')])
        # No longer told by Modo itself, but for one of another kind; and no door is made twice.
        self.assertEqual(lx.removed, held[:3])
        self.assertEqual((release.doors(), len(self.made)), (3, 3))
        # One that comes later stands behind its own at once.
        later = release.listen(type('Later', (self.lxifc.Items,), {'sil_ItemTag': nothing})())
        self.assertEqual((len(self.made), lx.removed[3:]), (4, [later]))
        # Modo quits: every one is taken out, the newest first.
        release.release()
        self.assertEqual((self.gone, lx.removed[4:]), ([(1004, 0), (1003, 1), (1002, 0), (1001, 0)], held[3:]))

    def test_without_a_door_they_stay_as_they_are(self):
        nothing = lambda self, *args: None
        for why in ('an older plug-in', 'no plug-in', 'switched off', 'Modo does not take it', 'quitting'):
            with self.subTest(why), mock.patch.dict(os.environ, {'MOONRAY_MODO_DOORS': '0'} if why == 'switched off' else {}):
                release, lx = load('moonray_modo.quit_release'), self.modo()
                release.__package__ = 'moonray_modo'
                com = release.listen(type('Scale', (self.lxifc.Items,), {'sil_ChannelValue': nothing})(), kinds=('scale',))
                self.refuses = why == 'Modo does not take it'
                if why == 'quitting':
                    release.released[0] = True
                with mock.patch.object(sys.modules['moonray_modo.mesh_reader'], 'bridge', lambda: {'an older plug-in': types.SimpleNamespace(), 'no plug-in': None}.get(why, self.library)):
                    self.assertEqual(release.doors(), 0)
                self.assertEqual(lx.removed, [])
                release.release()
                self.assertEqual((lx.removed, self.gone), ([com], []))

    def test_a_type_that_modo_does_not_know_has_it_told_of_all(self):
        release = self.release
        self.modo()
        release.listen(type('Plate', (self.lxifc.Items,), {'sil_ChannelValue': lambda self, *args: None})(), kinds=('moonray.Later', 'camera'))
        self.assertEqual((release.doors(), self.made[0][3]), (1, []))

    def test_both_sides_number_the_events_alike(self):
        for name, events in (('Item', self.release.ITEMS), ('Command', self.release.COMMANDS)):
            listed = re.search(r'enum %s \{([^}]*)\}' % name, DOOR).group(1)
            self.assertEqual(tuple(word.strip() for word in listed.split(',')), events)
            self.assertLess(len(events), 64)
        # Every one of them is handed on.
        for event in self.release.ITEMS:
            self.assertRegex(DOOR, r'HAND_ON\(%s\)|void sil_%s\(' % (event, event))
        for event in self.release.COMMANDS:
            self.assertRegex(DOOR, r'HAND_ON\(%s\)|void cmdsysevent_%s\(' % (event, event))
        self.assertIn("str(root/'native-modo/doorman.cpp')", (ROOT / 'tools/build_modo_bridge.py').read_text(encoding='utf-8'))

    def test_what_each_of_the_kits_waits_for(self):
        kit = ROOT / 'kit/MoonRayForModo'
        for path, line in (('lxserv/moonray_entities.py', "quit_release.listen(register.watcher,kinds=(entities.item_type('BackplateEnvironment'),'camera'))"),
                           ('lxserv/moonray_entities.py', 'quit_release.listen(register.scale_watcher,kinds=(lx.symbol.sITYPE_SCALE,))'),
                           ('lxserv/moonray_entities.py', 'quit_release.listen(register.lens_watcher,kinds=(lx.symbol.sITYPE_CAMERA,))'),
                           ('lxserv/moonray_entities.py', 'QtCore.QTimer.singleShot(0,quit_release.doors)'),
                           ('lxserv/moonray_material_properties.py', "quit_release.listen(_diffuse_watcher,kinds=('advancedMaterial',))"),
                           ('lxserv/moonray_render_settings.py', "quit_release.listen(channels.watcher,kinds=('polyRender',))"),
                           ('python/moonray_modo/changes.py', 'quit_release.listen(held,names=HIDE_COMMANDS)'),
                           ('python/moonray_modo/links.py', "quit_release.listen(held, names=('scene.save*',))"),
                           ('python/moonray_modo/opening.py', "quit_release.listen(held, names=('scene.open',))")):
            self.assertIn(line, (kit / path).read_text(encoding='utf-8'), path)


@unittest.skipIf(importlib.util.find_spec('PySide2') is None, "needs PySide2 (Modo's Python, QT_QPA_PLATFORM=offscreen)")
class Windows(unittest.TestCase):
    """At Python's exit the kit's windows are destroyed, found among the wrappers Python holds; no other window is."""

    def test_the_kits_windows_go_and_no_other(self):
        from PySide2 import QtWidgets
        import shiboken2
        from PySide2 import QtCore
        standing = QtCore.QCoreApplication.instance()
        if standing is not None and not isinstance(standing, QtWidgets.QApplication):
            self.skipTest('a Qt application without widgets stands already')
        application = standing or QtWidgets.QApplication(sys.argv[:1])
        quit_release = load()
        KitWindow = type('KitWindow', (QtWidgets.QWidget,), {'__module__': 'moonray_modo.fake'})
        kits = KitWindow()
        inside = QtWidgets.QLabel('held', kits)          # a child of the kit's window, not a window itself
        other = QtWidgets.QWidget()                       # a window of someone else's
        with FakeLx():
            quit_release.windows()
        self.assertFalse(shiboken2.isValid(kits))
        self.assertFalse(shiboken2.isValid(inside))
        self.assertTrue(shiboken2.isValid(other))
        self.assertEqual(quit_release.destroyed, ['KitWindow'])
        self.assertTrue(quit_release.released[0])
        other.deleteLater()


class Wired(unittest.TestCase):
    """Every listener the kit adds for good goes through listen(), and every notifier's table through forget()."""

    def test_no_listener_added_around_it(self):
        kit = ROOT / 'kit/MoonRayForModo'
        direct = []
        for path in list((kit / 'lxserv').glob('*.py')) + list((kit / 'python/moonray_modo').glob('*.py')):
            if path.name == 'quit_release.py':
                continue
            text = path.read_text(encoding='utf-8')
            if 'AddListener(' in text and path.name != 'changes.py':    # the panel's own, taken out as it closes
                direct.append(path.name)
        self.assertEqual(direct, [])

    def test_every_notifier_table_is_forgotten(self):
        kit = ROOT / 'kit/MoonRayForModo'
        missing = []
        for path in list((kit / 'lxserv').glob('*.py')) + list((kit / 'python/moonray_modo').glob('*.py')):
            text = path.read_text(encoding='utf-8')
            for line in text.splitlines():
                if line.startswith('class ') and '(lxifc.Notifier)' in line:
                    name = line.split()[1].split('(')[0]
                    if 'quit_release.forget(%s.clients.clear)' % name not in text:
                        missing.append('%s.%s' % (path.name, name))
        self.assertEqual(missing, [])


if __name__ == '__main__':
    unittest.main()

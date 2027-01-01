# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's redraw of a character's skin put off while a joint is pulled, where that is slow (deferred_meshops; the user, 2027-01-01: "it should be automatic,
this should be a setting in moonray system prefs to use deferred meshops"). Here with a clock, a mouse and a Modo of its own."""
import importlib.util
import sys
import types
import unittest
import xml.etree.ElementTree
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo'
MOVE = 5


def qt(application):
    """What of Qt the module asks for."""
    core = types.ModuleType('PySide2.QtCore')

    class QObject:
        def __init__(self, parent=None):
            pass

    class QTimer:
        def __init__(self, parent=None):
            self.timeout = types.SimpleNamespace(connect=lambda do: None)
            self.running = False

        def setInterval(self, ms): self.every = ms
        def start(self): self.running = True
        def stop(self): self.running = False
    thread = object()
    application.thread = lambda: thread
    core.QObject, core.QTimer, core.QEvent = QObject, QTimer, types.SimpleNamespace(MouseMove=MOVE)
    core.QCoreApplication = types.SimpleNamespace(instance=lambda: application)
    core.QThread = types.SimpleNamespace(currentThread=lambda: thread)
    package = types.ModuleType('PySide2')
    package.QtCore = core
    return {'PySide2': package, 'PySide2.QtCore': core}


class Modo:
    """One that takes so long over each step of a pull: a move of the mouse is told of as the one before it is done with, and timers get their turn only
    while no move waits."""

    def __init__(self, test, step):
        self.test, self.step, self.now, self.down, self.said = test, step, 0.0, False, []
        self.on, self.busy, self.shapes, self.wanted = False, False, frozenset([('scene', 'body')]), True
        self.filters = []
        self.application = types.SimpleNamespace(installEventFilter=self.filters.append, removeEventFilter=self.filters.remove,
                                                 aboutToQuit=types.SimpleNamespace(connect=lambda do: setattr(self, 'quits', do)))
        package = types.ModuleType('moonray_modo')
        package.__path__ = []
        interaction, host = types.ModuleType('moonray_modo.interaction'), types.ModuleType('moonray_modo.host')
        interaction.dragging, interaction.in_modo, host.command_running = lambda: self.down, lambda: True, lambda: self.busy
        package.interaction, package.host = interaction, host
        modules = dict(qt(self.application), moonray_modo=package, **{'moonray_modo.interaction': interaction, 'moonray_modo.host': host})
        spec = importlib.util.spec_from_file_location('moonray_modo.deferred_meshops', KIT / 'python/moonray_modo/deferred_meshops.py')
        self.module = importlib.util.module_from_spec(spec)
        patched = mock.patch.dict(sys.modules, modules)
        patched.start()
        test.addCleanup(patched.stop)
        spec.loader.exec_module(self.module)
        self.module.pulled, self.module.wanted, self.module.deferring = lambda: self.shapes, lambda: self.wanted, lambda: self.on
        self.module.defer, self.module.said = self.defer, self.said.append
        self.watch = self.module.Watch(clock=lambda: self.now)

    def defer(self, on):
        self.on = on
        self.said.append('on' if on else 'off')

    def pull(self, seconds, moving=True):
        """A joint pulled for so long. What Modo's steps took each, and the pull at an end."""
        self.down, end, steps = True, self.now + seconds, []
        self.look()
        while self.now < end:
            if moving:
                for each in list(self.filters):
                    each.eventFilter(None, types.SimpleNamespace(type=lambda: MOVE))
                took = .02 if self.on else self.step
                steps.append(took)
                self.now += took
                if took < .03:          # (the next move has not come yet)
                    self.now += .01
                    self.look()
            else:
                self.now += .03
                self.look()
        self.down = False
        self.look()
        return steps

    def look(self):
        self.watch.look()


class Pulls(unittest.TestCase):
    def test_a_heavy_character(self):
        modo = Modo(self, .45)
        steps = modo.pull(4.0)
        self.assertEqual(steps[:4], [.45, .45, .02, .02])           # two steps as Modo has them, then the joints alone
        self.assertEqual([s for s in modo.said if s in ('on', 'off')], ['on', 'off'])
        self.assertFalse(modo.on or modo.filters or modo.watch.ours)
        # Its next pull from the first step on, and another joint of it as well.
        modo.said.clear()
        self.assertEqual(modo.pull(2.0)[0], .02)
        self.assertEqual([s for s in modo.said if s in ('on', 'off')], ['on', 'off'])
        # Another character is timed by itself.
        modo.shapes = frozenset([('scene', 'cat')])
        self.assertEqual(modo.pull(2.0)[:3], [.45, .45, .02])

    def test_a_light_one_bends_in_the_view_as_ever(self):
        for step in (.005, .05, .14):       # (the last two with no moment for a timer between two moves)
            modo = Modo(self, step)
            modo.pull(5.0)
            self.assertEqual((modo.said, modo.filters), ([], []), step)

    def test_a_hand_at_rest_is_no_slow_step(self):
        modo = Modo(self, .45)
        modo.pull(4.0, moving=False)
        self.assertEqual((modo.said, modo.filters), ([], []))

    def test_one_slow_step_alone(self):
        modo = Modo(self, .01)
        modo.down = True
        modo.look()
        modo.now += .5                      # (the first look at something)
        modo.look()
        for _ in range(100):
            modo.now += .03
            modo.look()
        self.assertEqual((modo.said, modo.filters), ([], []))

    def test_what_is_none_of_its_business(self):
        for name, change in (('the setting is off', lambda m: setattr(m, 'wanted', False)), ('nothing of a mesh is pulled', lambda m: setattr(m, 'shapes', frozenset())),
                             ('the artist has it on', lambda m: setattr(m, 'on', True))):
            modo = Modo(self, .45)
            change(modo)
            modo.pull(3.0)
            self.assertEqual((modo.said, modo.filters), ([], []), name)
        self.assertTrue(modo.on)            # (and it stays on)

    def test_let_go_in_the_middle_of_a_command(self):
        modo = Modo(self, .45)
        modo.pull(3.0)
        modo.down = True
        modo.look()
        self.assertTrue(modo.on)
        modo.busy, modo.down = True, False
        modo.look()
        self.assertTrue(modo.on)
        modo.busy = False
        modo.look()
        self.assertFalse(modo.on)

    def test_modo_quits_in_the_middle_of_a_pull(self):
        modo = Modo(self, .45)
        modo.module.start()
        modo.module.start()
        self.assertEqual(len(modo.module._WATCH), 1)
        watch = modo.module._WATCH[0]
        watch.ours, modo.on = True, True
        modo.quits()
        self.assertFalse(modo.on or watch.timer.running or modo.module._WATCH)

    def test_a_fault_is_said_and_modo_goes_its_own_way(self):
        modo = Modo(self, .45)
        modo.module.pulled = mock.Mock(side_effect=RuntimeError('no scene'))
        modo.pull(1.0)
        self.assertEqual((modo.said, modo.filters), (['Deferred meshops: RuntimeError: no scene'], []))


class Shaped(unittest.TestCase):
    """The meshes a joint gives their shape (shaped_by)."""

    def test_by_modos_graph_and_what_hangs_from_it(self):
        links = {'arm': ['skin2'], 'hip': ['skin1'], 'skin1': ['body'], 'skin2': ['body', 'coat'], 'body': ['cut'], 'cut': ['copy'], 'lamp': []}
        hangs = {'hip': ['arm'], 'root': ['hip', 'lamp']}
        made = {}

        class Item:
            def __init__(self, name): self.name = name
            def Ident(self): return self.name
            def TestType(self, kind): return kind == 'mesh' and self.name in ('body', 'coat', 'copy')
            def SubCount(self): return len(hangs.get(self.name, ()))
            def SubByIndex(self, k): return item(hangs[self.name][k])

        def item(name): return made.setdefault(name, Item(name))
        graph = types.SimpleNamespace(FwdCount=lambda i: len(links.get(i.name, ())), FwdByIndex=lambda i, k: item(links[i.name][k]))
        shaped = Modo(self, 1.0).module.shaped_by
        for pulled, found in (('arm', {'body', 'coat', 'copy'}), ('hip', {'body', 'coat', 'copy'}), ('root', {'body', 'coat', 'copy'}), ('lamp', set()), ('coat', set())):
            self.assertEqual(shaped(graph, [item(pulled)], 'mesh'), found, pulled)


class Wired(unittest.TestCase):
    def test_the_setting(self):
        """On MoonRay's page in Modo's Preferences, on unless it is switched off."""
        self.assertIn("'deferred_meshops': (True, bool)", (KIT / 'python/moonray_modo/preferences.py').read_text(encoding='utf-8'))
        self.assertIn("lx.bless(switch('deferred_meshops'),'moonray.pref.deferredMeshops')", (KIT / 'lxserv/moonray_preferences.py').read_text(encoding='utf-8'))
        root = xml.etree.ElementTree.parse(KIT / 'preferences.cfg').getroot()
        sheets = {sheet.get('key'): [c.get('val') for c in sheet.findall('list')] for sheet in root.iter('hash') if sheet.get('type') == 'Sheet'}
        self.assertIn('sub MoonRayModoView:sheet', sheets['MoonRayPreferences:sheet'])
        self.assertEqual(sheets['MoonRayModoView:sheet'], ['cmd moonray.pref.deferredMeshops ?'])

    def test_from_modos_first_scene_on(self):
        entities = (KIT / 'lxserv/moonray_entities.py').read_text(encoding='utf-8')
        self.assertIn('deferred_meshops.start()', entities)
        self.assertIn('QtCore.QTimer.singleShot(0,slow_skins_watched)', entities[entities.index('def sil_SceneCreate(self,scene):'):][:700])


if __name__ == '__main__':
    unittest.main()

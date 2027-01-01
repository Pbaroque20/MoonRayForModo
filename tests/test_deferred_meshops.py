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
MOVE, LET_GO = 5, 3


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
    core.QObject, core.QTimer, core.QEvent = QObject, QTimer, types.SimpleNamespace(MouseMove=MOVE, MouseButtonRelease=LET_GO)
    core.QCoreApplication = types.SimpleNamespace(instance=lambda: application)
    core.QThread = types.SimpleNamespace(currentThread=lambda: thread)
    gui = types.ModuleType('PySide2.QtGui')
    # (Modo's window, which is handed what the mouse does; and one that nobody sees.)
    gui.QGuiApplication = types.SimpleNamespace(allWindows=lambda: [types.SimpleNamespace(isVisible=lambda seen=seen: seen, installEventFilter=application.installEventFilter,
                                                                                         removeEventFilter=application.removeEventFilter) for seen in (True, False)])
    package = types.ModuleType('PySide2')
    package.QtCore, package.QtGui = core, gui
    return {'PySide2': package, 'PySide2.QtCore': core, 'PySide2.QtGui': gui}


class Modo:
    """One that takes so long over each step of a pull: a move of the mouse is told of as the one before it is done with, and timers get their turn only
    while no move waits."""

    def __init__(self, test, step):
        self.test, self.step, self.now, self.down, self.said = test, step, 0.0, False, []
        self.on, self.busy, self.shapes, self.wanted, self.redrawn = False, False, frozenset([('scene', 'body')]), True, set()
        self.filters = []
        self.application = types.SimpleNamespace(installEventFilter=self.filters.append, removeEventFilter=self.filters.remove,
                                                 aboutToQuit=types.SimpleNamespace(connect=lambda do: setattr(self, 'quits', do)))
        package = types.ModuleType('moonray_modo')
        package.__path__ = []
        interaction, host = types.ModuleType('moonray_modo.interaction'), types.ModuleType('moonray_modo.host')
        interaction.dragging, interaction.in_modo, host.command_running = lambda: self.down, lambda: True, lambda: self.busy
        package.interaction, package.host = interaction, host
        modules = dict(qt(self.application), moonray_modo=package, **{'moonray_modo.interaction': interaction, 'moonray_modo.host': host})
        patched = mock.patch.dict(sys.modules, modules)
        patched.start()
        test.addCleanup(patched.stop)
        for name in ('drag_turns', 'deferred_meshops'):
            spec = importlib.util.spec_from_file_location('moonray_modo.' + name, KIT / ('python/moonray_modo/%s.py' % name))
            self.module = sys.modules['moonray_modo.' + name] = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.module)
        self.module.pulled, self.module.wanted, self.module.deferring = lambda: self.shapes, lambda: self.wanted, lambda: self.on
        self.module.defer, self.module.said = self.defer, self.said.append
        self.here = False
        self.module.in_the_picture = lambda: self.here
        self.waits = 0
        self.module.newer_waits = lambda: self.down and self.waits > 0
        self.watch = self.module.Watch(clock=lambda: self.now)

    def defer(self, on):
        self.on = on
        self.said.append('on' if on else 'off')

    def handed(self, kind):
        """Whether Modo's own widget is handed it: no filter keeps it."""
        return not any([each.eventFilter(None, types.SimpleNamespace(type=lambda: kind)) for each in list(self.filters)])

    def pull(self, seconds, moving=True, waiting=0):
        """A joint pulled for so long. What Modo's steps took each, and the pull at an end. waiting: so many moves that Modo is handed once the button is up
        already, before it hears of that."""
        self.down, end, steps, began, heard = True, self.now + seconds, [], self.now, False
        self.look()
        while self.now < end:
            if moving:
                self.handed(MOVE)
                if self.watch.redraws and not heard:
                    heard = True
                    self.redrawn.add(round(self.now - began, 2))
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
        for _ in range(waiting):
            self.handed(MOVE)
            steps.append(.02 if self.on else self.step)
            self.now += steps[-1]
            self.look()
        self.handed(LET_GO)
        return steps

    def look(self):
        self.watch.look()

    def rest(self, drawn=.45):
        """Let go: Modo draws the new skin, for so long, and has a moment after it."""
        self.now += .03 + drawn
        self.look()


class Pulls(unittest.TestCase):
    def test_a_heavy_character(self):
        modo = Modo(self, .45)
        steps = modo.pull(4.0)
        self.assertEqual(steps[:4], [.45, .45, .02, .02])           # two steps as Modo has them, then the joints alone
        self.assertEqual([s for s in modo.said if s in ('on', 'off')], ['on'])      # (still on: the new skin is not drawn yet)
        modo.rest()
        self.assertEqual([s for s in modo.said if s in ('on', 'off')], ['on', 'off'])
        self.assertFalse(modo.on or modo.filters or modo.watch.ours)
        # Its next pull from the first step on, and another joint of it as well.
        modo.said.clear()
        self.assertEqual(modo.pull(2.0)[0], .02)
        # Pulled again before Modo has drawn: it stays on. Another character is timed by itself.
        self.assertEqual(modo.pull(2.0)[0], .02)
        self.assertEqual([s for s in modo.said if s in ('on', 'off')], ['on'])
        modo.shapes = frozenset([('scene', 'cat')])
        self.assertEqual(modo.pull(2.0)[:3], [.45, .45, .02])
        modo.rest()
        self.assertEqual([s for s in modo.said if s in ('on', 'off')], ['on', 'off', 'on', 'off'])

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
        for name, change in (('nothing of a mesh is pulled', lambda m: setattr(m, 'shapes', frozenset())), ('the artist has it on', lambda m: setattr(m, 'on', True))):
            modo = Modo(self, .45)
            change(modo)
            modo.pull(3.0)
            modo.rest()
            self.assertEqual((modo.said, modo.filters, modo.redrawn), ([], [], set()), name)
        self.assertTrue(modo.on)            # (and it stays on)

    def test_with_the_setting_off_the_preview_hears_of_it(self):
        """Modo draws the skin anew at each step then, and the preview leaves it alone until the joint is let go (redraws): of a heavy character only."""
        modo = Modo(self, .45)
        modo.wanted = False
        steps = modo.pull(4.0)
        self.assertEqual((set(steps), modo.said, modo.filters), ({.45}, [], []))
        self.assertEqual(modo.redrawn, {.9})                            # (after two steps: seconds into the pull)
        self.assertFalse(modo.watch.redraws)
        modo.redrawn.clear()
        modo.pull(4.0)
        self.assertEqual(modo.redrawn, {0.0})
        for other in (Modo(self, .45), Modo(self, .05)):                # the redraw put off; a light character
            other.wanted = other.step == .45
            other.pull(4.0)
            self.assertEqual(other.redrawn, set())

    def test_a_pull_in_the_previews_picture(self):
        """Modo's own views stand still during one."""
        modo = Modo(self, .45)
        modo.here = True
        modo.pull(3.0)
        self.assertEqual((modo.said, modo.filters, modo.watch.put_off), ([], [], False))

    def test_the_old_skin_until_modo_has_drawn_the_new_one(self):
        """Asked for the bent mesh right after such a release, Modo gives out the one of before the pull: whoever wants it waits (settling)."""
        for theirs in (False, True):        # by the kit's doing; and where the artist has the preference on, for a pull in the preview's picture too
            modo = Modo(self, .45)
            modo.module._WATCH.append(modo.watch)
            modo.on = modo.here = theirs
            self.assertFalse(modo.module.settling())
            modo.pull(3.0)
            self.assertTrue(modo.module.settling())
            for _ in range(3):
                modo.now += .03
                modo.look()
            self.assertTrue(modo.module.settling())
            modo.rest()
            self.assertFalse(modo.module.settling())
            self.assertIs(modo.on, theirs)
            # Where none of its views shows the mesh, nothing is drawn: not waited for for ever.
            modo.pull(3.0)
            self.assertTrue(modo.module.settling())
            for _ in range(22):
                modo.now += .03
                modo.look()
            self.assertFalse(modo.module.settling())
        light = Modo(self, .02)
        light.module._WATCH.append(light.watch)
        light.pull(3.0)
        self.assertFalse(light.module.settling())

    def test_moves_that_modo_is_handed_after_the_release(self):
        """Twenty of them had waited: with the preference switched off at the button, each had the heavy skin drawn anew, ten seconds in all (2027-01-01)."""
        modo = Modo(self, .45)
        modo.module._WATCH.append(modo.watch)
        modo.pull(3.0)
        modo.rest()
        steps = modo.pull(2.0, waiting=20)
        self.assertEqual(set(steps), {.02})
        self.assertTrue(modo.on and modo.module.settling())
        modo.rest()
        self.assertFalse(modo.on or modo.module.settling() or modo.filters)
        # Modo hears of no release (its window gone): not waited for for ever.
        modo.pull(2.0)
        modo.watch.told = None
        modo.rest(drawn=1.0)
        self.assertTrue(modo.on)
        modo.rest(drawn=1.0)
        self.assertFalse(modo.on)

    def test_pressed_again_for_something_else(self):
        """The view turned right after a pull, which has Modo draw it: nothing waits for the skin of that pull any more."""
        for theirs in (False, True):
            modo = Modo(self, .45)
            modo.module._WATCH.append(modo.watch)
            modo.on = theirs
            modo.pull(3.0)
            self.assertTrue(modo.module.settling())
            modo.shapes = frozenset()
            modo.pull(.5)
            self.assertEqual((modo.module.settling(), modo.on, modo.filters), (False, theirs, []))

    def test_modo_is_handed_the_newest_move_alone(self):
        """Three waited in Qt at any time, 40 ms of drawing each: Modo was 150 ms behind the hand (2027-01-01)."""
        for wanted, theirs in ((True, False), (False, False), (True, True)):      # put off; each step drawn anew; the artist's own choice
            modo = Modo(self, .45)
            modo.wanted, modo.on = wanted, theirs
            modo.down = True
            modo.look()
            modo.waits = 3
            if not theirs:                                          # (not before it is known for a heavy one)
                self.assertTrue(modo.handed(MOVE))
                for _ in range(3):
                    modo.now += .45
                    modo.handed(MOVE)
            self.assertEqual([modo.handed(MOVE), modo.handed(MOVE)], [False, False])
            modo.waits = 0
            self.assertTrue(modo.handed(MOVE))
            modo.waits = 2
            modo.down = False                                       # (what waits may be the release: each is handed on)
            self.assertEqual([modo.handed(MOVE), modo.handed(LET_GO)], [True, True])
            modo.look()
            self.assertTrue(modo.handed(MOVE))
            modo.rest()
            modo.rest()
            self.assertEqual(modo.filters, [])

    def test_qts_look_at_what_waits(self):
        """Its Gui library's, of the version that it is known of; none of it, and every move is handed on."""
        modo = Modo(self, .45)
        source = (KIT / 'python/moonray_modo/deferred_meshops.py').read_text(encoding='utf-8')
        self.assertIn("call(_MOUSE))", source)
        for version in ('6.5.0', '5.15.2'):
            modo.module._WAITING.clear()
            modo.module.QtCore.qVersion = lambda: version
            self.assertIsNone(modo.module._waiting())               # (no Qt is loaded here)

    def test_let_go_in_the_middle_of_a_command(self):
        modo = Modo(self, .45)
        modo.pull(3.0)
        modo.busy = True
        modo.rest()
        self.assertTrue(modo.on)
        modo.busy = False
        modo.rest()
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

    def test_what_the_kit_changes_in_modo_is_in_one_group(self):
        """The user, 2027-01-01: "in system prefs, we need to group changes to modo's behavior, such as the 'M' hotkey, scene compression macro, and deferred
        meshop during joint transforms"."""
        root = xml.etree.ElementTree.parse(KIT / 'preferences.cfg').getroot()
        sheets = {sheet.get('key'): sheet for sheet in root.iter('hash') if sheet.get('type') == 'Sheet'}
        page = [c.get('val') for c in sheets['MoonRayPreferences:sheet'].findall('list')]
        self.assertEqual(page.count('sub MoonRayModoBehaviour:sheet'), 1)
        group = sheets['MoonRayModoBehaviour:sheet']
        self.assertEqual(group.find("atom[@type='Label']").text, "Changes to Modo's Behaviour")
        entries = [c.get('val') for c in group.findall('list')]
        self.assertEqual(entries, ['cmd moonray.pref.%s ?' % name for name in ('assignKey', 'deferredMeshops', 'sceneCache')])
        whole, commands = (KIT / 'preferences.cfg').read_text(encoding='utf-8'), (KIT / 'lxserv/moonray_preferences.py').read_text(encoding='utf-8')
        for entry in entries:
            self.assertEqual(whole.count(entry), 1, entry)                                  # (there, and nowhere else)
            self.assertIn("'%s')" % entry.split()[1], commands)
        for control in group.findall('list'):
            self.assertTrue(control.find("atom[@type='Tooltip']").text and control.find("atom[@type='Label']").text, control.get('val'))
        # The Scene cache is the Preview Preferences' own switch, and what the kit holds of it is read anew.
        self.assertIn("lx.bless(switch('scene_cache',scene_cache_changed),'moonray.pref.sceneCache')", commands)
        self.assertIn('cache_folder.forget()', commands[commands.index('def scene_cache_changed():'):][:220])
        self.assertIn("'scene_cache': (True, bool)", (KIT / 'python/moonray_modo/preferences.py').read_text(encoding='utf-8'))

    def test_from_modos_first_scene_on(self):
        entities = (KIT / 'lxserv/moonray_entities.py').read_text(encoding='utf-8')
        self.assertIn('deferred_meshops.start()', entities)
        self.assertIn('QtCore.QTimer.singleShot(0,slow_skins_watched)', entities[entities.index('def sil_SceneCreate(self,scene):'):][:700])


if __name__ == '__main__':
    unittest.main()

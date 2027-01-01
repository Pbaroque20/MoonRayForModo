# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""How soon a drag is seen in XPU2 RT (rhea/DESIGN.md 61; the user, 2026-12-30: "see if there can be any more latency improvements to
Rhea"): the mouse going down in Modo is told to the renderer, which wakes its graphics card; a followed drag is looked at twice as
often; its pictures are painted as they come; and what a step has no need of is not made again at each."""
import ast
import contextlib
import ctypes
import functools
import os
import subprocess
import sys
import tempfile
import types
import unittest
from ctypes import wintypes
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
sys.path.insert(0, str(PACKAGE.parent))
CHECK = r'''
#include <cstdio>
#include "modo_scene_memory.h"
int main() {
    const std::string name = "Local\\MoonRayForModoCommand_press_" + std::to_string(GetCurrentProcessId());
    HANDLE mapping = CreateFileMappingA(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, 65536, name.c_str());
    char* data = static_cast<char*>(MapViewOfFile(mapping, FILE_MAP_WRITE, 0, 0, 65536));
    HANDLE event = CreateEventA(nullptr, TRUE, FALSE, (name + "_ready").c_str());
    const auto send = [&] { const uint32_t size = 4; memcpy(data, &size, 4); memcpy(data + 4, "text", 4); SetEvent(event); };
    {   // An older kit's channel tells of no mouse.
        ModoSceneCommand command(name.c_str());
        std::printf("%d ", command.waitOrPress(1));
        send();
        std::printf("%d ", command.waitOrPress(1)), command.receive();
    }
    HANDLE press = CreateEventA(nullptr, FALSE, FALSE, (name + "_press").c_str());
    ModoSceneCommand command(name.c_str());
    std::printf("%d ", command.waitOrPress(1));
    SetEvent(press);
    std::printf("%d ", command.waitOrPress(1)), std::printf("%d ", command.waitOrPress(1));  // told once, heard once
    SetEvent(press), send();
    std::printf("%d ", command.waitOrPress(1)), command.receive();  // a command before the mouse
    std::printf("%d\n", command.waitOrPress(1));
}
'''


@functools.lru_cache(maxsize=None)
def functions(path):
    """A module's functions by their names, the first of each."""
    found = {}
    for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
        if isinstance(node, ast.FunctionDef):
            found.setdefault(node.name, node)
    return found


def function(name, of, **names):
    """One function of a module that needs Modo's Qt, by itself, with these names in its module."""
    node = functions(PACKAGE / name)[of]
    names.update(__name__='moonray_modo.' + name[:-3], __package__='moonray_modo')
    exec(compile(ast.Module(body=[node], type_ignores=[]), name, 'exec'), names)
    return names[of]


def source(path):
    return (ROOT / path).read_text(encoding='utf-8')


class Pressed(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt' and COMPILER.is_file(), 'needs the compiler in toolchain/')
    def test_the_session_hears_of_the_mouse(self):
        with tempfile.TemporaryDirectory() as folder:
            made, program = Path(folder) / 'press.cc', Path(folder) / 'press.exe'
            made.write_text(CHECK, encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
            built = subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-I', str(ROOT / 'native-port'), str(made), '-o', str(program)],
                                   capture_output=True, text=True, env=env)
            self.assertEqual(built.returncode, 0, built.stderr[-2000:])
            said = subprocess.run([str(program)], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(said.stdout.split(), ['0', '1', '0', '2', '0', '1', '2'], said.stdout + said.stderr)

    @unittest.skipUnless(os.name == 'nt', 'Windows events')
    def test_the_kits_channel_tells_it(self):
        from moonray_modo.session_channel import Channel
        channel = Channel()
        api = ctypes.WinDLL('kernel32', use_last_error=True)
        api.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        api.OpenEventW.restype = wintypes.HANDLE
        api.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        api.CloseHandle.argtypes = [wintypes.HANDLE]
        event = api.OpenEventW(0x00100000, False, channel.name + '_press')
        try:
            self.assertTrue(event)
            heard = lambda: api.WaitForSingleObject(event, 0) == 0
            self.assertFalse(heard())
            channel.press()
            channel.press()
            self.assertEqual((heard(), heard()), (True, False))
            # And as it goes down, whether something may be pulled by it: one that turns the view takes back what was not heard.
            pulls = api.OpenEventW(0x00100000, False, channel.name + '_pull')
            self.assertTrue(pulls)
            pulled = lambda: api.WaitForSingleObject(pulls, 0) == 0
            self.assertFalse(pulled())
            channel.press(True)
            self.assertEqual((heard(), pulled(), pulled()), (True, True, False))
            channel.press(True)
            channel.press()             # (still down)
            self.assertTrue(pulled())
            channel.press(True)
            channel.press(False)
            self.assertFalse(pulled())
            # A Render Boolean, or what one cuts, apart from anything else.
            cuts = api.OpenEventW(0x00100000, False, channel.name + '_cut')
            cut = lambda: api.WaitForSingleObject(cuts, 0) == 0
            channel.press(True)
            channel.press('cut')
            self.assertEqual((cut(), pulled(), cut()), (True, False, False))
            channel.press('cut')
            channel.press(True)
            self.assertEqual((cut(), pulled()), (False, True))
            api.CloseHandle(pulls)
            api.CloseHandle(cuts)
        finally:
            api.CloseHandle(event)
            channel.close()
        channel.press(True)  # (closed: nothing to tell)

    def follow(self, down, modo=True, following=True, step=0.016, engine='moonray', own=False, drags=True, holds=True, pulls=True):
        """The window's look at the mouse, 62 times a second, with the button held as told: when the renderer was told. own: the mouse went down
        in the preview's own window. drags, holds: whether MoonLightIPR follows drags, and has a render under way. pulls: whether something may be pulled by it."""
        told, clock = [], [100.0]
        self.firsts, self.let, self.turned, self.held, self.pulls = [], [], [], [], []
        at = lambda to: to.append(round(clock[0] - 100.0, 3))
        panel = SimpleNamespace(disposed=False, _following=following, _engine=lambda: engine, _ipr_drags=lambda: drags, _may_pull=lambda: pulls,
                                window=lambda: SimpleNamespace(isActiveWindow=lambda: own), turns=SimpleNamespace(came=lambda: None, watch=self.turned.append),
                                renderer=SimpleNamespace(pressed=lambda first=False, pull=False: (at(told), first and at(self.firsts), pull and at(self.pulls)), let_go=lambda: at(self.let),
                                                         moonlightipr_hold=lambda: (self.held.append('held'), holds)[1], moonlightipr_resume=lambda: self.held.append('on')))
        for name in ('_press_goes_on', '_press_over'):
            setattr(panel, name, (lambda act: lambda *a: act(panel, *a))(function('panel.py', name)))
        poll = function('panel.py', '_poll_press')
        from moonray_modo import interaction
        with mock.patch('time.monotonic', lambda: clock[0]), mock.patch.object(interaction, 'in_modo', lambda: modo):
            for held in down:
                with mock.patch.object(interaction, 'dragging', lambda held=held: held):
                    poll(panel)
                clock[0] += step
        return told

    def test_told_for_as_long_as_the_button_is_down(self):
        """Modo's view is drawn by the card the renderer works on, and waited for each piece of that work: two seconds into an orbit the picture
        at rest went on, and the orbit stuttered (the user, 2026-12-31)."""
        told = self.follow([False] * 5 + [True] * 300 + [False])
        self.assertEqual(told[0], 0.08)
        self.assertTrue(all(0.099 < b - a < 0.13 for a, b in zip(told, told[1:])), told)
        self.assertGreater(told[-1], 4.7)
        self.assertEqual((self.firsts, self.let), ([0.08], [4.88]))
        # Turns are given while it is down, and no longer.
        self.assertEqual((self.turned.count(True), self.turned[-1]), (1, False))

    def test_what_may_be_pulled_is_told_once_and_not_of_a_view_that_is_turned(self):
        self.follow([False] * 5 + [True] * 300 + [False])
        self.assertEqual(self.pulls, [0.08])
        self.follow([True] * 30 + [False], pulls=False)
        self.assertEqual((self.firsts, self.pulls), ([0.0], []))

    def test_what_may_be_pulled(self):
        """Each press that may pull something has the graphics card draw a view at once: not each click in Modo."""
        from moonray_modo import interaction
        tools = types.ModuleType('moonray_modo.transform_tool')
        held = SimpleNamespace(alt=False, tool='TransformMove', items=[SimpleNamespace(id='cube')])
        tools.active_tool, tools.items_selected = lambda: held.tool, lambda: held.items
        widget = SimpleNamespace(pull=None, stood=None, wanted=lambda: False)
        panel = SimpleNamespace(transform_tool=widget, window=lambda: SimpleNamespace(isActiveWindow=lambda: held.own), _cuts_followed=lambda: True,
                                _touches_booleans=lambda items: 'cutter' in items)
        skins = types.ModuleType('moonray_modo.deferred_meshops')
        skins.redraws = lambda: held.redraws
        held.redraws = False
        held.own = False
        may = function('panel.py', '_may_pull')
        with mock.patch.dict(sys.modules, {'moonray_modo.transform_tool': tools, 'moonray_modo.deferred_meshops': skins}), \
                mock.patch.object(sys.modules['moonray_modo'], 'transform_tool', tools, create=True), \
                mock.patch.object(sys.modules['moonray_modo'], 'deferred_meshops', skins, create=True), \
                mock.patch.object(interaction, 'left_and_alt', lambda: (True, held.alt)):
            self.assertIs(may(panel), True)
            held.alt = True                     # the view is turned
            self.assertIs(may(panel), False)
            held.alt, held.tool = False, None   # a click that selects
            self.assertIs(may(panel), False)
            held.tool, held.items = 'TransformRotate', []
            self.assertIs(may(panel), False)
            held.items = [SimpleNamespace(id='cutter')]
            self.assertEqual(may(panel), 'cut')
            held.items, held.redraws = [SimpleNamespace(id='joint')], True      # shown once it is let go (test_left_to_modo)
            self.assertIs(may(panel), False)
            held.redraws = False
            self.assertIs(may(panel), True)
            # With the handles shown, by what they were laid by; Modo is not asked.
            tools.active_tool = tools.items_selected = None
            widget.wanted = lambda: True
            self.assertIs(may(panel), False)
            widget.stood = ('TransformMove', ('cube',))
            self.assertIs(may(panel), True)
            widget.stood = ('TransformMove', ('cube', 'cutter'))
            self.assertEqual(may(panel), 'cut')
            panel._cuts_followed = lambda: False        # (one that is not followed live)
            self.assertIs(may(panel), True)
            # In the preview's own window: on one of them.
            held.own = True
            self.assertIs(may(panel), False)
            widget.pull = object()
            self.assertIs(may(panel), True)
            widget.stood = ('TransformRotate', ('joint',))  # (pulled here, it is followed)
            self.assertIs(may(panel), True)
            # And where it cannot be told, not.
            panel.transform_tool = None
            self.assertIs(may(panel), False)

    def test_in_the_previews_own_window_for_two_seconds(self):
        told = self.follow([False] * 5 + [True] * 300, own=True)
        self.assertLess(told[-1], 2.09)
        self.assertGreater(len(told), 15)
        # Down so long that no drag is coming: as if let go, once.
        self.assertEqual((self.firsts, len(self.let)), ([0.08], 1))
        self.assertGreater(self.let[0], 2.07)

    def test_moonlightipr_rests_too_where_it_does_not_follow(self):
        self.assertEqual(self.follow([True] * 40 + [False], engine='moonlightipr', drags=False), [])
        self.assertEqual(self.held, ['held', 'on'])
        self.follow([True] * 40 + [False], engine='moonlightipr', drags=False, holds=False)     # (nothing under way: nothing to go on with)
        self.assertEqual(self.held, ['held'])
        self.follow([True] * 40 + [False], engine='moonlightipr')       # (the look at a drag it follows stops it)
        self.assertEqual(self.held, [])

    def test_let_go_and_pressed_again_is_told_again(self):
        again = self.follow([True] * 10 + [False] * 3 + [True] * 2)
        self.assertEqual(len(again), 3)
        self.assertEqual((self.firsts, self.let), ([0.0, 0.208], [0.16]))

    def test_not_of_another_programs_mouse_nor_without_realtime(self):
        self.assertEqual((self.follow([True] * 40 + [False], modo=False), self.let), ([], []))
        self.assertNotIn(True, self.turned)
        self.assertEqual(self.follow([True] * 40, following=False), [])

    def test_nothing_more_is_begun_at_rest_until_something_is_sent(self):
        """What the graphics card has in hand cannot be taken back: the looks at the scene between the press and the first move ended the
        hold, and the piece begun then had the drag's first picture wait 0.27 s through a lens (2026-12-30)."""
        asks = []
        r = SimpleNamespace(session_serial=4, writer=None, pending=None, session=SimpleNamespace(press=lambda pull=None: asks.append('press' if pull is None else 'pull' if pull else 'turn'), hold_work=asks.append))
        for name in ('hold_work', '_press_stands', 'pressed', 'let_go'):
            setattr(r, name, types.MethodType(function('render.py', name), r))
        said = lambda: (list(asks), asks.clear())[0]
        r.let_go()                      # (nothing pressed)
        self.assertEqual(said(), [])
        r.pressed(True, pull=True)      # (held first: a session that draws ahead for a pull goes back to its work where it is not)
        r.hold_work(False)              # a look with nothing told
        r.pressed()
        self.assertEqual(said(), [True, 'pull', True, 'press'])
        r.session_serial += 1           # the drag's first step sent: XPU2 may draw its steps itself
        r.pressed()
        r.hold_work(False)
        self.assertEqual(said(), ['press', False])
        r.pressed(True)                 # a click: let go with nothing sent
        r.let_go()
        r.let_go()
        self.assertEqual(said(), [True, 'turn', False])
        r.pressed(True)                 # let go as an edit is being written: its own
        r.writer = object()
        r.let_go()
        self.assertEqual(said(), [True, 'turn'])

    def test_the_card_is_woken_at_rest_alone_and_can_be_left_asleep(self):
        session = source('xpu2/interactive/xpu2_session.cc')
        self.assertIn('else if (command.waitOrPress(20) == 2 && wakes && gpu && gpuUsable && scene.plan && scene.plan->realtime) {', session)
        self.assertIn('const bool wakes = envOn("XPU2_SESSION_WAKE", true);', session)
        # Its work is waited for: a step that comes stands behind none of it.
        stir = source('xpu2/interactive/async_gpu.h').split('    bool stir() {')[1].split('\n    }\n')[0]
        self.assertIn('while (!stirDone_->ready()) std::this_thread::yield();', stir)

    def test_both_are_kept_awake_from_step_to_step(self):
        """A drag has card and cores busy a third of the time, too little for either to keep its clock: work for them between two steps,
        a round at a time with the next command looked for before each, and not for long after the last."""
        session = source('xpu2/interactive/xpu2_session.cc')
        held = session.split('rhea::stepLaps()("after it");')[1].split('laps("waited");')[0]
        self.assertIn('for (double since = 0; !waiting() && ', held)
        self.assertIn('if (!(wakes && since < stirsFor && gpu && gpuUsable && gpu->stir())) pause(2);', held)
        self.assertIn('turnCores();', held)
        self.assertIn('std::atof(std::getenv("XPU2_SESSION_STIR")) : 1.5;', session)
        turns = session.split('    auto turnCores = [&] {')[1].split('\n    };\n')[0]
        self.assertIn('std::chrono::microseconds(stirCores)', turns)


class Looked(unittest.TestCase):
    def test_a_followed_drag_is_looked_at_twice_as_often(self):
        looks = function('panel.py', '_look_every', DRAG_LOOK_MS=30)
        now = [0]
        for engine, realtime, dragged, wanted in (('moonray', True, False, 60), ('moonray', True, True, 30), ('moonlightipr', False, False, 60), ('moonray', False, False, 150)):
            panel = SimpleNamespace(_engine=lambda: engine, _rt_capable=lambda: realtime,
                                    timer=SimpleNamespace(interval=lambda: now[0], setInterval=lambda ms: now.__setitem__(0, ms)))
            looks(panel, dragged)
            self.assertEqual(now[0], wanted)
        self.assertIn('self._look_every(held and (xdrag or ipr))', source('kit/MoonRayForModo/python/moonray_modo/panel.py'))

    def test_the_last_of_a_movement_is_sent_too(self):
        """A hand that comes to rest between two steps: what it moves goes where it is, not where it was a step before."""
        from moonray_modo.interaction import Paced
        sent, clock, later = [], [10.0], []
        paced = Paced(lambda *what: sent.append(what), 30, lambda ms, what: later.append((ms, what)), lambda: clock[0])
        for x in range(4):  # the mouse, 125 times a second
            paced(x)
            clock[0] += 0.008
        self.assertEqual((sent, [ms for ms, _ in later]), ([(0,)], [22]))
        self.assertEqual(paced.held, (3,))
        clock[0] = 10.030
        later[0][1]()
        self.assertEqual((sent, paced.held), ([(0,), (3,)], None))
        clock[0] = 10.050
        paced('while it rests')
        paced('let go', now=True)
        self.assertEqual(sent[-1], ('let go',))
        later[1][1]()  # (nothing waits any more)
        self.assertEqual(len(sent), 3)
        clock[0] = 10.060
        paced('given up'), paced.stop()
        later[2][1]()
        self.assertEqual(len(sent), 3)
        tool, panel = source('kit/MoonRayForModo/python/moonray_modo/transform_tool.py'), source('kit/MoonRayForModo/python/moonray_modo/panel.py')
        self.assertIn('self.paced(change, x, y, now=last)', tool)
        self.assertIn("nav['paced'](nav)", panel)

    def test_a_mouse_move_paints_no_handles(self):
        """A pull's handles, its words and its items all go at the drag's pace, whatever the mouse's; the turn it adds up goes by every move."""
        tool = source('kit/MoonRayForModo/python/moonray_modo/transform_tool.py')
        move, step = (tool[tool.index('    def %s(' % name):] for name in ('_to', '_step'))
        move, step = move[:move.index('    def _step(')], step[:step.index('    def _send(')]
        self.assertIn('change = self.pull.to(x, y, steps)', move)
        for costly in ('self.view.update()', 'showText', 'widget.handles', 'self._send('):
            self.assertNotIn(costly, move)
            self.assertEqual(step.count(costly), 1, costly)
        self.assertIn('self.paced = Paced(self._step, STEP_MS, QtCore.QTimer.singleShot)', tool)

    def test_a_move_told_of_is_looked_at_at_once(self):
        """Not at the timer's next turn, and no sooner than the renderer has use for it (drag_pace); once however much is told."""
        from moonray_modo import interaction
        asked, clock, ticks = [], [50.0], []
        soon, due = function('panel.py', '_look_soon'), [0.0]
        now = function('panel.py', '_look_at_once')
        panel = SimpleNamespace(disposed=False, _following=True, left_to_modo=False, _due_by=0.004, _xpu2_drags=lambda: True, _look_timer=SimpleNamespace(start=asked.append), _look_waits=None, pace=SimpleNamespace(due=lambda: due[0]), timer=SimpleNamespace(isActive=lambda: True, start=lambda: ticks.append('timer')),
                                _live_tick=lambda: ticks.append('look'), _engine=lambda: 'moonray', _ipr_drags=lambda: False,
                                renderer=SimpleNamespace(session='XPU2', moonlightipr='MoonLightIPR'))
        panel._hear = lambda: function('panel.py', '_hear')(panel)
        from moonray_modo import drag_pace
        heard = []
        with mock.patch('time.perf_counter', lambda: clock[0]), mock.patch.object(interaction, 'dragging', lambda: True), mock.patch.object(
                drag_pace, 'hear', lambda session: heard.append((session, len(ticks)))):
            soon(panel), soon(panel)
            self.assertEqual(asked, [0])
            now(panel)
            self.assertEqual((ticks, panel._look_waits), (['timer', 'look'], None))
            # (What the renderer has said meanwhile is heard before anything of the look.)
            self.assertEqual(heard, [('XPU2', 0)])
            panel._engine = lambda: 'moonlightipr'
            panel._ipr_drags, kept = lambda: True, list(ticks)
            now(panel)
            self.assertEqual(heard[1:], [('MoonLightIPR', 2)])
            panel._engine, ticks[:] = lambda: 'moonray', kept
            due[0] = 0.020
            soon(panel), soon(panel)
            self.assertEqual(asked[1:], [20])
            due[0] = 0.0                    # the renderer is done sooner than thought
            soon(panel)
            self.assertEqual(asked[2:], [0])
            asked.pop()
            # One that comes while the renderer is at a step, which it said since: no look yet, but one as it is about to be done.
            due[0], panel._drag_steps, panel._look_soon = 0.015, {}, lambda: ticks.append('soon')
            now(panel)
            due[0] = 0.003
            now(panel)
            self.assertEqual(ticks[2:], ['soon', 'timer', 'look'])
            panel._drag_steps = None
        panel._look_waits = None
        for followed, held in ((True, False), (False, True)):
            panel._xpu2_drags = lambda: followed
            with mock.patch.object(interaction, 'dragging', lambda: held):
                soon(panel)
        panel._xpu2_drags, panel.left_to_modo = lambda: True, True      # (a joint in Modo's own view: waited for)
        with mock.patch.object(interaction, 'dragging', lambda: True):
            soon(panel)
        self.assertEqual(len(asked), 2)
        panel.left_to_modo = False
        # MoonLightIPR's drags as well, where they are followed (2026-12-31).
        panel._engine = lambda: 'moonlightipr'
        for ipr, looks in ((False, 2), (True, 3)):
            panel._ipr_drags, panel._xpu2_drags = (lambda ipr=ipr: ipr), (lambda ipr=ipr: not ipr)
            with mock.patch.object(interaction, 'dragging', lambda: True):
                panel._look_waits = None
                soon(panel)
            self.assertEqual(len(asked), looks)
        self.assertIn('self.renderer.hold_work(True);self._look_soon()', source('kit/MoonRayForModo/python/moonray_modo/panel.py'))

    def test_a_look_comes_once_modo_has_had_the_move(self):
        """Right after it, where one is nearly due: Modo draws its own view next, 20 ms and more, and the renderer had waited for its step (a joint pulled in
        Modo's view, 2027-01-01). Before it, there is nothing new to see."""
        done, due, waiting = [], [0.0], []
        panel = SimpleNamespace(_drag_steps={}, left_to_modo=False, pace=SimpleNamespace(due=lambda: due[0]), _due_by=0.004, _look_soon=lambda: done.append('soon'),
                                _move_waits=False, transform_tool=SimpleNamespace(pull=None), _hear=lambda: heard.append(list(done)))
        heard = []
        panel._look_now = lambda: done.append(('now', panel._due_by))
        panel._move_done = lambda: function('panel.py', '_look_after_a_move', FIRST=.020, ALMOST=.004)(panel)
        panel._move_timer = SimpleNamespace(start=lambda ms: waiting.append((ms, panel._move_done)))
        moved, heavy = function('panel.py', '_mouse_moved'), [True]
        fake = types.ModuleType('moonray_modo.deferred_meshops')
        fake.settling = lambda: heavy[0]
        patched = mock.patch.dict(sys.modules, {'moonray_modo.deferred_meshops': fake})
        patched.start()
        self.addCleanup(patched.stop)
        for when, left, expected in ((.015, False, ('now', .020)), (.030, False, 'soon'), (0.0, True, 'soon')):
            due[0], panel.left_to_modo = when, left
            for _ in range(3):                              # (each move is handed to a window, to a widget in it and to the one that holds that)
                moved(panel)
            self.assertEqual((done, [ms for ms, _ in waiting]), ([], [0]))
            waiting.pop()[1]()
            self.assertEqual(heard, [[]])                   # (the renderer's words first: how long until it is done is reckoned by them)
            heard.clear()
            self.assertEqual((done, panel._due_by, panel._move_waits), ([expected], .004, False))
            done.clear()
        # Anything else pulled, and by the handles in the preview's picture, is looked at when its step is due: early, a step only waits at the renderer.
        for heavy[0], panel.transform_tool.pull in ((False, None), (True, 'a ring'), (False, 'a ring')):
            moved(panel)
            self.assertEqual((done, waiting), (['soon'], []))
            done.clear()
        panel._drag_steps = None                            # (no drag is followed)
        moved(panel)
        self.assertEqual((done, waiting), ([], []))

    def test_no_timer_is_made_for_a_look(self):
        """QTimer.singleShot had PySide make one and tie it up each time: 1.5 ms of each step of a joint."""
        text = source('kit/MoonRayForModo/python/moonray_modo/panel.py')
        for name, until in (('_look_soon', '_mouse_moved'), ('_mouse_moved', '_look_after_a_move'), ('_look_at_once', '_look_every')):
            self.assertNotIn('singleShot(', text[text.index('    def %s(' % name):text.index('    def %s(' % until)], name)
        self.assertIn('self._look_timer=self._shot(self._look_now)', text)
        self.assertIn('self._move_timer=self._shot(self._move_done)', text)

    def test_its_pictures_are_painted_as_they_come(self):
        for followed in (True, False):
            painted, timing = [], SimpleNamespace(now=lambda: 0.0, add=lambda *a: None)
            panel = SimpleNamespace(_image_shown=lambda path: painted.append('shown'), _dragged_now=lambda: followed, preview=SimpleNamespace(repaint=lambda: painted.append('painted')))
            package = types.ModuleType('moonray_modo')
            package.drag_timing = timing
            package.__path__ = [str(PACKAGE)]
            with mock.patch.dict(sys.modules, {'moonray_modo': package, 'moonray_modo.drag_timing': timing}):
                function('panel.py', '_image')(panel, 'a picture')
            self.assertEqual(painted, ['shown', 'painted'] if followed else ['shown'])


class ModosThread(unittest.TestCase):
    """What a drag's look and its picture need not ask of Modo's thread again."""
    def test_the_part_of_the_scene_that_is_new_is_walked_alone(self):
        from moonray_modo import incremental
        walked, names = [], incremental._names

        def counted(value, found):
            walked.append(1)
            return names(value, found)
        scene = {'camera': {'identity': 'cam'}, 'meshes': [{'identity': 'aMesh'}], 'materials': [{'identity': 'paint%d' % k, 'image': 'clip%d' % k} for k in range(300)],
                 'environment': {'sun': 'sunLight'}, 'lights': [{'identity': 'lamp', 'matrix': [1.0] * 16}, {'identity': 'other'}]}
        with mock.patch.object(incremental, '_names', counted), mock.patch.dict(incremental._NAMED, clear=True):
            self.assertEqual(incremental.named_among(scene, {'lamp', 'paint7', 'aMesh', 'nobody'}), {'lamp', 'paint7'})
            whole = len(walked)
            for step in range(5):
                scene = dict(scene, lights=[dict(scene['lights'][0], matrix=[float(step)] * 16), scene['lights'][1]])
                del walked[:]
                named = incremental.named_among(scene, {'lamp'})
                self.assertEqual((named, incremental.named_by_place(scene, named)), ({'lamp'}, set()))
                self.assertLess(len(walked), 12)
            # What stands by its place is found where it is named so, and what a part names is what it names now.
            self.assertEqual(incremental.named_by_place(scene, {'lamp', 'sunLight'}), {'sunLight'})
            self.assertEqual(incremental.named_among(dict(scene, lights=[]), {'lamp'}), set())
            self.assertEqual(incremental.named_among(scene, set()), set())
            self.assertEqual(incremental.named_elsewhere(scene) & {'lamp', 'aMesh', 'cam', 'clip9'}, {'lamp', 'clip9'})
        self.assertGreater(whole, 600)

    def test_no_setting_is_read_while_steps_go_one_from_another(self):
        panel = source('kit/MoonRayForModo/python/moonray_modo/panel.py')
        self.assertIn('chained=held and (xdrag or ipr) and self._live_settings is not None and self._steps_on()', panel)
        self.assertIn('settings=self._live_settings if chained else self._followed_settings()', panel)
        on = function('panel.py', '_steps_on')
        for steps, so in ((None, False), ({}, False), ({'looked': 9, 'sent': 1}, False), ({'sent': 2, 'went on from the step before': 1}, True)):
            self.assertIs(on(SimpleNamespace(_drag_steps=steps)), so)
        # Nor does the panel's own clock go round meanwhile, 3 ms four times a second.
        polls = panel[panel.index('    def _poll(self):'):]
        self.assertLess(polls.index('if self.disposed or self._steps_on():return'), polls.index('self._watch_room()'))

    @unittest.skipUnless(os.name == 'nt', "Windows' shared memory")
    def test_a_steps_memory_is_used_again_once_it_was_read(self):
        """A dragon's skin is a megabyte at each step, and Windows cleared every page of a new one first."""
        import mmap
        import uuid
        text = source('kit/MoonRayForModo/python/moonray_modo/persistent.py')
        names = {'mmap': mmap, 'os': os, 'uuid': uuid}
        exec(compile(text[text.index('class Room('):text.index('def _put(')], 'persistent.py', 'exec'), names)
        session = SimpleNamespace(closed=False)
        for name in ('_room', '_let_go', '_none_spare'):
            setattr(session, name, types.MethodType(function('persistent.py', name, **names), session))
        first, second = session._room(4096, True), session._room(4096, True)
        self.assertNotEqual(first.name, second.name, 'the one before it is being read yet')
        first.write(b'a' * 4096)
        session._let_go(first)
        # Another size is another memory.
        other = session._room(8192, True)
        self.assertEqual(len(other), 8192)
        again = session._room(4096, True)
        self.assertIs(again, first)
        again.write(b'b' * 4096)            # (from its beginning)
        with mmap.mmap(-1, 4096, tagname=first.name, access=mmap.ACCESS_READ) as read:
            self.assertEqual(read[:], b'b' * 4096, 'read by its name, as before')
        # No more of them than a few, and none once a scene goes whole.
        for room in [again, second, other] + [session._room(64, True) for _ in range(6)]:
            session._let_go(room)
        self.assertEqual(len(session._spare), names['SPARE'])
        held = list(session._spare)
        whole = session._room(4096, False)
        self.assertTrue(all(room.closed for room in held))
        session._let_go(whole)
        self.assertTrue(whole.closed)
        session.closed, last = True, session._room(64, True)
        session._let_go(last)
        self.assertTrue(last.closed)
        # Given back where the session says that it has made the change, by when it has let go of the memory (readBinaryMemory).
        self.assertIn('for mapping in self.mappings.pop(identity):self._let_go(mapping)', text)
        self.assertIn('self.mappings.clear();self._none_spare()', text)

    def test_what_no_drag_changes_is_asked_once_in_each(self):
        """Whether XPU2 follows it and whether its camera blurs: ten times a step, 2 ms of Modo's thread (2027-01-01)."""
        asked = []
        ask = function('panel.py', '_in_this_pull')
        panel = SimpleNamespace(renderer=SimpleNamespace(frames_shown=0), _drag_live=lambda held: None, pace=SimpleNamespace(begin=lambda: None))
        note = lambda held: function('panel.py', '_drag_note')(panel, held)
        question = lambda: ask(panel, 'follows', lambda: asked.append(len(asked)) or len(asked))
        self.assertEqual([question(), question()], [1, 2], 'at rest each time')
        for begun in (3, 4):
            note(True)
            self.assertEqual([question() for _ in range(4)], [begun] * 4)
            note(True)                  # (a look of it)
            self.assertEqual(question(), begun)
            note(False)
        self.assertEqual(question(), 5)
        text = source('kit/MoonRayForModo/python/moonray_modo/panel.py')
        self.assertIn("return self._in_this_pull('XPU2 follows it',self._xpu2_follows)", text)
        # (Another camera may be rendered through at another time.)
        self.assertIn("self._in_this_pull(('blurred',self._last_time),self._preview_blurred)", text)

    def test_the_viewports_camera_is_not_looked_at_while_something_else_is_pulled(self):
        text = source('kit/MoonRayForModo/python/moonray_modo/panel.py')
        tick = text[text.index('    def _live_tick('):]
        self.assertIn("polled=self._camera_moved() if held and (ipr or xdrag) and not full and 'of things' not in (self.__dict__.get('_known_in_pull') or ()) else set()", tick)
        # Said once a step of something was made that is no viewport navigated.
        self.assertIn("if others and not carried and all_told(self._drag_reshaped,others) and self.__dict__.get('_known_in_pull') is not None:"
                      "self._known_in_pull['of things']=True", tick)
        self.assertLess(tick.index("self.__dict__.get('_known_in_pull') or ()"), tick.index("self._known_in_pull['of things']=True"))
        # (An expression may carry a camera with it that stood at the first step.)
        from moonray_modo.incremental import all_told
        reached = lambda targets: {('reach', frozenset(['turn'])): ({'turn'}, set(), targets)}
        self.assertEqual([all_told(known, ['turn']) for known in (None, {}, reached(None), reached(set()), reached({'eye'}))], [False, False, False, True, True])

    def picture(self, followed, size=(800, 1000), whole=object(), draft=False):
        """A picture shown in the window: what was asked for beside it."""
        asked, now = [], lambda *a: SimpleNamespace(width=lambda: size[0], height=lambda: size[1], size=lambda: size, copy=lambda: 'a copy', isNull=lambda: False)

        class Image:
            size = staticmethod(lambda: (800, 1000))
            width, height = staticmethod(lambda: 800), staticmethod(lambda: 1000)

        class Told:
            def __getattr__(self, name):
                return lambda *a, **k: asked.append(name)
        panel = SimpleNamespace(_dragged_now=lambda: followed, _held=False, _draft_fine=(0, 0), _whole=whole, _part=None, last_digest='x', preview=SimpleNamespace(image=now(), set_image=lambda image: asked.append('shown')),
                                draft=SimpleNamespace(isChecked=lambda: draft), _draft_region=lambda: asked.append('settings'), renderer=SimpleNamespace(active={}, buffers=SimpleNamespace(displayed={}), backend_status=''),
                                image_info=Told(), _image_note=lambda: asked.append('note'), _view_words=lambda: '')
        function('panel.py', '_image_shown', QtGui=SimpleNamespace(QImage=Image))(panel, Image())
        return asked

    def test_a_drags_next_picture_is_shown_and_no_more(self):
        self.assertEqual(self.picture(True), ['shown'])
        for case in (dict(followed=False), dict(followed=True, size=(640, 480)), dict(followed=True, whole=None)):
            self.assertIn('settings', self.picture(**case), case)


class Picture:
    """One of the window's pictures, with its samples."""
    size = staticmethod(lambda: (1080, 1080))
    width = height = staticmethod(lambda: 1080)

    def __init__(self, count):
        self.count = count

    def copy(self):
        return Picture(self.count)


class OnceLetGo(unittest.TestCase):
    """A drag's pictures are shown and no more; those after it have their words beside them. (The user, 2026-12-30: MoonLightIPR's count
    "stays at 1/256, or 1/[whatever thats set] but continues rendering". Their drag log had two drags of 658 and 303 s just then: each
    began with the press that switched realtime off, and was over when it was switched on again. A click left it so as well.)"""
    def setUp(self):
        from moonray_modo import drag_timing
        self.timing, self.said, self.clock = drag_timing, [], [100.0]
        drag_timing.end()
        self.addCleanup(drag_timing.end)
        self.live, self.paces = [], []
        self.panel = SimpleNamespace(renderer=SimpleNamespace(frames_shown=3), _following=True, _drag_live=self.live.append,
                                     pace=SimpleNamespace(begin=lambda: self.paces.append('anew')))

    @contextlib.contextmanager
    def modo(self, held=False):
        """Modo with the mouse held or not, where what is said of a drag is kept here."""
        import moonray_modo
        from moonray_modo import interaction
        terminal = SimpleNamespace(note=lambda *said: self.said.append(said))
        with mock.patch('time.monotonic', lambda: self.clock[0]), mock.patch.object(self.timing, 'log', lambda text: None), \
                mock.patch.object(interaction, 'dragging', lambda: held), \
                mock.patch.dict(sys.modules, {'moonray_modo.terminal': terminal}), mock.patch.object(moonray_modo, 'terminal', terminal, create=True):
            yield

    def note(self, held, after=0.0):
        self.clock[0] += after
        with self.modo(held):
            function('panel.py', '_drag_note')(self.panel, held)

    def window(self):
        """The preview window with realtime on, as far as these functions go: what else they ask of it answers to anything."""
        panel = mock.MagicMock()
        panel.configure_mock(disposed=False, sequence=None, last_digest='x', _following=True, _rendering=False, _drag_steps=None, _held=False, _draft_fine=(0, 0),
                             _whole=None, _part=None)
        for asked in (panel.draft.isChecked, panel.preview_lock.isChecked, panel._output_busy, panel._draft_region):
            asked.return_value = None
        panel._view_words.return_value = ''
        panel.preferences.get.return_value = 256
        panel.preview.image = Picture(0)
        panel.preview.set_image.side_effect = lambda image: setattr(panel.preview, 'image', image)
        panel.renderer.configure_mock(active={'moonlightipr': True}, frames_shown=0, moonlightipr_serial=7, moonlightipr_gathering=256)
        panel.renderer.buffers.displayed = {}
        for name in ('_drag_note', '_dragged_now', '_follow', '_lock_changed', '_live_tick', 'stop', '_failed', '_image_shown', '_sampling_words'):
            setattr(panel, name, types.MethodType(function('panel.py', name, QtGui=SimpleNamespace(QImage=Picture)), panel))
        return panel

    def counted(self, panel, held=False):
        """What is written beside each picture of 256 samples as it refines."""
        panel.image_info.setText.reset_mock()
        for count in (1, 5, 17, 60, 256):
            panel.renderer.moonlightipr.samples_now = (7, count)
            with self.modo(held):
                panel._image_shown(Picture(count))
        return [call.args[0] for call in panel.image_info.setText.call_args_list]

    def now(self, held):
        from moonray_modo import interaction
        with mock.patch.object(interaction, 'dragging', lambda: held):
            return function('panel.py', '_dragged_now')(self.panel)

    def test_a_click_is_over_when_it_is_let_go(self):
        self.note(True)
        self.assertTrue(self.now(True))
        self.note(False, .08)
        self.assertFalse(self.timing.logging())
        self.assertFalse(self.now(True))        # the next press begins one of its own
        self.assertEqual(self.said, [])         # and nothing is said of it

    def test_a_drag_is_told_of_with_its_times(self):
        self.note(True)
        self.timing.add('draw', .004)
        self.note(True, .4)
        self.note(False, .4)
        self.assertFalse(self.timing.logging())
        self.assertEqual(len(self.said), 1)
        self.assertIn('MoonLightIPR drag of 0.8 s: looked 1; 0 frames shown during it. Timings: a picture drawn 1 times, median 4.0 ms', self.said[0][1])

    def test_only_with_the_mouse_held_and_realtime_on(self):
        self.note(True)
        self.assertFalse(self.now(False))       # let go, whatever is still thought of
        self.panel._following = False
        self.assertFalse(self.now(True))        # a Render

    def test_it_is_over_however_the_following_ends(self):
        for way, what in (('_follow', (False,)), ('stop', ()), ('_failed', ('no room',)), ('_lock_changed', (True,)), ('_live_tick', ())):
            with self.subTest(way):
                self.panel = panel = self.window()
                self.note(True)
                self.assertTrue(self.timing.logging())
                panel._output_busy.return_value = way == '_live_tick'       # (a render to files)
                with self.modo(held=True):
                    getattr(panel, way)(*what)
                self.assertFalse(self.timing.logging())
                self.assertIsNone(panel._drag_steps)

    def test_a_render_after_realtime_counts_on(self):
        counts = ['1080 x 1080 | %d / 256 ps' % count for count in (1, 5, 17, 60, 256)]
        for held in (False, True):
            self.panel = panel = self.window()
            self.note(True)                 # the press that switches realtime off, seen by a look
            with self.modo(held=True):
                panel._follow(False)
            self.assertEqual(self.counted(panel, held), counts)
            self.assertEqual(panel._whole.count, 256)       # what Region and Draft put back
        # And in realtime after a click.
        self.panel = panel = self.window()
        self.note(True)
        self.note(False, .08)
        self.assertEqual(self.counted(panel), counts)
        # While a drag is followed its pictures are shown, and no more.
        self.note(True, 1.0)
        self.assertEqual(self.counted(panel, held=True), [])
        self.assertEqual((panel.preview.image.count, panel._whole.count), (256, 256))

    def test_the_window_goes_by_that(self):
        panel = source('kit/MoonRayForModo/python/moonray_modo/panel.py')
        self.assertIn('if self._dragged_now():self.preview.repaint()', panel)
        self.assertIn('same=self._dragged_now() and path.size()==self.preview.image.size() and self._whole is not None', panel)
        self.assertEqual(panel.count('drag_timing.logging()'), 1)       # (_dragged_now)


class Kept(unittest.TestCase):
    """What a step used to make anew: the outputs its picture has none of, the last picture's depths, the memory of the one before."""
    def test_outputs_are_made_clean_once(self):
        realtime = source('rhea/rhea_realtime.h')
        self.assertIn('if (!outputsDue) layOutputs(out, w, h, stride, laidBefore == mine, wo.threads);', realtime)
        self.assertIn('const bool layAll = !laid || out.aov.size() != n * stride || out.counts.size() != n', realtime.split('    void layOutputs(')[1].split('\n    }\n')[0])
        # Whose are clean goes with them when they are swapped.
        kept = realtime.split('    void keepLast(const cpu::Plan& b) {')[1].split('\n    }\n')[0]
        self.assertIn('last.result.aov.swap(from.aov);', kept)
        self.assertIn('if (&from == &warpPicture) std::swap(objectLaid, lastLaid);\n        else lastLaid = Laid{};', kept)
        # And another picture taken for the last one is not taken for clean.
        self.assertIn('lastKind = 0, lastLaid = Laid{};', realtime.split('    void keepShown(')[1].split('\n    }\n')[0])

    def test_a_first_step_does_not_wait_for_that(self):
        """0.2 GB at 1920 x 1080, 18 ms on every thread, before the first picture of each pull and each camera drag that stopped XPU2's work."""
        realtime = source('rhea/rhea_realtime.h')
        drawn = realtime.split('    bool objectInto(')[1].split('\n    }\n')[0]
        self.assertIn('outputsDue = depthsLater && &out == &warpPicture && !(laidBefore == mine && clean(out, n, stride));', drawn)
        # Not told as clean until it is, and done before anybody reads them.
        self.assertIn('if (&out == &warpPicture && !outputsDue) objectLaid = mine;', drawn)
        depths = realtime.split('    void layDepths() {')[1].split('\n    }\n')[0]
        self.assertLess(depths.index('layAhead();'), depths.index('if (!std::exchange(depthsDue, false)) return;'))
        # While the hand is on its way to the next step, once this one is on the screen; or as XPU2's frame begins, which folds that picture in.
        session = source('xpu2/interactive/xpu2_session.cc')
        self.assertIn('rheaView.home(), rheaView.layAhead();', session)
        self.assertIn('event("STEP", id + took);\n                        }\n                        if (!waiting()) rheaView.layAhead();', session)

    def test_a_drags_pictures_are_not_kept_one_by_one(self):
        session = source('xpu2/interactive/xpu2_session.cc')
        self.assertIn('if (rheaKeepLater && !(rheaDragStep && rheaView.drawsOverLast() && !envOn("XPU2_SESSION_RHEA_KEEP_EACH", false))) {', session)
        # Kept after all where the step was not drawn over it.
        self.assertIn('if (!rheaEarlyDone || rheaStands) rheaView.keepLast(*rheaKeepLater);', session)

    def test_nor_is_what_a_drag_stops(self):
        """The picture at rest, copied twice with its outputs before the next command was read: for the frame with no move after it, and for
        an edit's, not for the first step of a drag, which draws its own (30 ms at 800 x 1000)."""
        session = source('xpu2/interactive/xpu2_session.cc')
        self.assertIn('const bool stepWaits = cut && x.cancelled && command.enabled() && command.step();', session)
        self.assertIn('if (cut && !stepWaits) rheaView.screenAsWarp();', session)
        self.assertIn('if (stepWaits) rheaView.dropScreen();\n                    else if (cut) rheaView.keepScreenPublished(*scene.plan);', session)
        # Where they are made, and where a step laid on what was there is that from then on, on every thread; and a stop is looked for as the learning reads
        # what each pixel is made of.
        realtime = source('rhea/rhea_realtime.h')
        self.assertEqual(realtime.count('copied('), 6)
        matter = realtime.split('    template <class Left> void lightMatterOf(')[1].split('\n    }\n')[0]
        self.assertIn('if (left(y)) return;', matter)
        # And as its cells are made ready to be looked up: those not come to are made with the next picture's, none forgotten.
        warp = source('rhea/object_warp.h')
        publish = warp.split('    bool publish(const std::function<bool()>* stop = nullptr) {')[1].split('\n    }\n')[0]
        self.assertIn('for (const std::uint32_t i : at->second) light.changed[i] = 1;', publish)
        self.assertIn('if (coming.empty() && !toShow) return true;', warp)
        self.assertIn('toShow = !publish(stop);', warp)
        self.assertIn('constexpr size_t Part = Table::PageSlots * 16;', publish)       # (a page's mark is one thread's own)

    def test_the_light_learned_goes_to_the_card_in_large_pieces_and_never_begins_anew(self):
        """A store grown since its last sending goes whole, 300 MB and more: stopped by a drag, what had gone was given up, and the drag's
        first step sent all of it again (0.6 s, 2026-12-30)."""
        lane = source('xpu2/interactive/async_gpu.h')
        sync = lane.split('    size_t rheaStoreSync(')[1].split('\n    }\n')[0]
        stopped = sync.split('if (copies.empty() && ((stop && *stop && (*stop)()) || (!patient && left && taken()))) {')[1].split('return sent;')[0]
        self.assertIn('if (!left) rheaStoreSlots_ = 0, rheaViewReady_ = false;', stopped)
        self.assertIn('left->emplace_back(from, going[k].second);', stopped)
        # A room is filled again only once the card has copied it, and each piece is sent off as it is ready.
        self.assertLess(sync.index('while (!room.gone->ready())'), sync.index('std::memcpy(to + from, c.host + (from - c.at), until - from);'))
        self.assertIn('static constexpr size_t StoreRoom = size_t(16) << 20;', lane)
        session = source('xpu2/interactive/xpu2_session.cc')
        self.assertIn('rheaView.store.cardAgain(rheaCardLeft);', session)
        # Between a frame's launches a room's worth at a time, nothing waited for, and only once it has learned a quarter more.
        self.assertIn('if (!waiting()) rheaStoreAhead(false);\n                            if (!rheaCardLeft.empty()) storeDue = true;', session)
        self.assertIn('rheaView.taught >= (still.ahead ? 2.0 : 1.25) * rheaCardTaught) rheaSendStore(&rheaStops, patient);', session)
        # A drag's first step goes by what the card has, where that is most of it; the rest goes behind its picture.
        self.assertIn('rheaCardSent = still.on || ((rheaFirstStep || still.begins) && rheaCardMost()) ? 0 : rheaSendStore();', session)
        self.assertLess(session.index('rheaFirstStep = rheaDragStep && !rheaWasDragging;'), session.index('if (here && !(rheaFirstStep && rheaCardMost())) rheaSendStore();'))
        self.assertIn('gpu->rheaFills = [](size_t n, const std::function<void(size_t)>& fill) { rhea::parallel(8, n, fill); };', session)
        # In the middle of a sending too, a cell not come to yet being there as it was the time before; not where one began it anew.
        most = session.split('    auto rheaCardMost = [&] {')[1].split('};')[0]
        self.assertIn('gpu->rheaStoreThere()', most)
        self.assertNotIn('rheaCardLeft', most)
        self.assertIn('bool rheaStoreThere() const { return rheaStoreDevice_ && rheaStoreSlots_ && !storePartly_; }', lane)
        self.assertLess(sync.index('if (all) storePartly_ = true;'), sync.index('leave();'))
        self.assertNotIn('storePartly_', stopped)
        self.assertIn('storePartly_ = false;\n        return sent;', sync)

    def test_a_lamps_step_starts_the_light_over_and_nothing_else(self):
        self.assertIn('rheaView.startAnew(rheaDragStep);', source('xpu2/interactive/xpu2_session.cc'))
        anew = source('rhea/rhea_realtime.h').split('    void startAnew(bool step = false) {')[1].split('\n    }\n')[0]
        self.assertIn('objectWarp.lampsStale = objectWarp.lampsStale || !step;', anew)
        self.assertIn('picturesGone(step);', anew)

    def test_the_memory_of_the_last_picture_stays_through_a_pull(self):
        """Given back to Windows with the first step, and asked for again at the release: 8 to 26 ms, and 16 (2027-01-01)."""
        realtime = source('rhea/rhea_realtime.h')
        gone = realtime.split('    void picturesGone(bool kept) {')[1].split('\n    }\n')[0]
        whole, kept = gone.split('            return;\n')
        self.assertIn('last = Shown{}, warped = Warped{};', whole)
        # Nothing of what they were is left to be taken for a picture of the scene as it is now ...
        for held in ('last.valid = false', 'warped.valid = warped.meshed = false', 'last.depth.clear()', 'last.depthFar.clear()', 'emptied(last.result), emptied(warped.screen);',
                     'r.rgba.clear(), r.counts.clear(), r.aov.clear();'):
            self.assertIn(held, kept)
        self.assertIn('away = outputsDue = false;', whole)
        # ... and nothing of it is given back.
        for lets in ('Shown{}', 'Warped{}', 'shrink_to_fit', 'std::move', 'swap('):
            self.assertNotIn(lets, kept)
        for edit in ('thingsMoved()', 'materialsEdited()', 'cutsEdited(const cpu::Plan& b, bool step = false)'):
            self.assertIn('picturesGone(true);', realtime.split('    void %s {' % edit)[1].split('\n    }\n')[0], edit)


if __name__ == '__main__':
    unittest.main()

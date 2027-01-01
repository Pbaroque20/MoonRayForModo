# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Turns given to the preview between two moves of the mouse, where Modo is so busy with a drag that no timer comes round (drag_turns.py)."""
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / 'kit/MoonRayForModo/python/moonray_modo/drag_turns.py'
MOVE, OTHER = 5, 12


class Drag(unittest.TestCase):
    def setUp(self):
        self.clock, self.filters, self.given = 100.0, [], []
        core = types.ModuleType('PySide2.QtCore')
        core.QObject = type('QObject', (), {'__init__': lambda self, parent=None: None})
        core.QEvent = types.SimpleNamespace(MouseMove=MOVE)

        def closed(one):
            if self.gone:
                raise RuntimeError('Internal C++ object (PySide2.QtGui.QWindow) already deleted.')
            self.filters.remove(one)
        # (Modo's window alone is listened at, which Qt hands the mouse's events first: nothing that goes to what is in it, or to one that nobody sees.)
        self.gone = False
        gui = types.ModuleType('PySide2.QtGui')
        gui.QGuiApplication = types.SimpleNamespace(allWindows=lambda: [
            types.SimpleNamespace(isVisible=lambda: True, installEventFilter=self.filters.append, removeEventFilter=closed),
            types.SimpleNamespace(isVisible=lambda: False, installEventFilter=lambda one: self.fail('an unseen window'))])

        def posted():
            self.given.append(round(self.clock - 100.0, 3))
            self.within()
        # (No processEvents: with or without the mouse's moves it takes them off Windows' queue, and Modo was handed each of them later.)
        core.QCoreApplication = types.SimpleNamespace(sendPostedEvents=posted)
        qt = types.ModuleType('PySide2')
        qt.QtCore, qt.QtGui = core, gui
        self.within = lambda: None
        spec = importlib.util.spec_from_file_location('drag_turns_alone', PATH)
        module = importlib.util.module_from_spec(spec)
        with mock.patch.dict(sys.modules, {'PySide2': qt, 'PySide2.QtCore': core, 'PySide2.QtGui': gui}):
            spec.loader.exec_module(module)
        self.busy = self.over = False
        self.apart = []
        self.turns = module.Turns(busy=lambda: self.busy, clock=lambda: self.clock, over=lambda: self.over, apart=lambda seconds: self.apart.append(round(seconds, 3)))

    def moves(self, count, every, kind=MOVE):
        for _ in range(count):
            self.clock += every
            for one in list(self.filters):
                # (The move goes on to Modo, but for one that it is not to have.)
                self.assertEqual(one.eventFilter(None, types.SimpleNamespace(type=lambda: kind)), self.over and kind == MOVE)

    def test_where_no_timer_comes_round(self):
        self.moves(10, .05)
        self.assertEqual(self.given, [])            # (the mouse is not down: nothing is watched)
        self.turns.watch(True)
        self.moves(10, .05)
        self.assertEqual(self.given, [round(.55 + .05 * k, 3) for k in range(10)])
        self.turns.watch(False)
        self.moves(10, .05)
        self.assertEqual((len(self.given), self.filters), (10, []))

    def test_each_move_is_told_of(self):
        told = []
        self.turns.moved = lambda: told.append(round(self.clock - 100.0, 3))
        self.turns.watch(True)
        self.turns.came()
        self.moves(3, .008)
        self.moves(2, .008, kind=OTHER)
        self.assertEqual((told, self.given), ([.008, .016, .024], []))
        self.turns.watch(False)
        self.moves(3, .008)
        self.assertEqual(len(told), 3)

    def test_a_move_that_modo_is_not_to_have_is_none(self):
        told = []
        self.turns.moved = lambda: told.append(round(self.clock - 100.0, 3))
        self.turns.watch(True)
        self.over = True
        self.moves(3, .05)
        self.assertEqual((told, self.given), ([], []))
        self.over = False
        self.moves(1, .05)
        # (The turn first: what is asked for at a move comes after Modo has had it.)
        self.within = lambda: self.assertEqual(told, [.2])
        self.moves(1, .05)
        self.assertEqual((told, self.given), ([.2, .25], [.2, .25]))

    def test_how_long_modo_takes_over_a_move(self):
        """From one move that Modo is handed to the next (the user's own pulls took it 120 ms each where a test's took 53, 2027-01-01)."""
        self.turns.watch(True)
        self.moves(3, .12)
        self.assertEqual(self.apart, [.12, .12])
        self.turns.watch(False)                     # (the next pull begins anew)
        self.turns.watch(True)
        self.moves(1, 5)
        self.assertEqual(self.apart, [.12, .12])

    def test_a_window_closed_in_the_middle_of_a_pull(self):
        self.turns.watch(True)
        self.gone = True
        self.turns.watch(False)
        self.assertEqual((self.turns.on, self.turns.ears.windows), (False, []))

    def test_not_where_they_do(self):
        self.turns.watch(True)
        for _ in range(20):
            self.moves(3, .008)
            self.turns.came()
        self.assertEqual(self.given, [])

    def test_not_in_a_command_nor_within_one_another_nor_for_other_events(self):
        self.turns.watch(True)
        self.busy = True
        self.moves(5, .05)
        self.busy = False
        self.moves(5, .05, OTHER)
        self.assertEqual(self.given, [])
        self.within = lambda: self.moves(3, .05)
        self.moves(1, .05)
        self.assertEqual(len(self.given), 1)

    def test_the_panel_watches_while_the_mouse_is_down(self):
        text = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        self.assertIn('self.turns=Turns(self,busy=host.command_running,moved=self._mouse_moved,over=passed_over,', text)
        poll = text[text.index('    def _poll_press(self):'):]
        self.assertLess(poll.index('self.turns.came()'), poll.index("begun=getattr(self,'_press_from',None)"))


if __name__ == '__main__':
    unittest.main()

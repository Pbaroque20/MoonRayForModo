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
        core.QEventLoop = types.SimpleNamespace(ExcludeUserInputEvents='but the mouse')
        application = types.SimpleNamespace(installEventFilter=self.filters.append, removeEventFilter=self.filters.remove)

        def process(what, most):
            self.given.append((round(self.clock - 100.0, 3), what, most))
            self.within()
        core.QCoreApplication = types.SimpleNamespace(instance=lambda: application, processEvents=process)
        qt = types.ModuleType('PySide2')
        qt.QtCore = core
        self.within = lambda: None
        spec = importlib.util.spec_from_file_location('drag_turns_alone', PATH)
        module = importlib.util.module_from_spec(spec)
        with mock.patch.dict(sys.modules, {'PySide2': qt, 'PySide2.QtCore': core}):
            spec.loader.exec_module(module)
        self.busy = False
        self.turns = module.Turns(busy=lambda: self.busy, clock=lambda: self.clock)

    def moves(self, count, every, kind=MOVE):
        for _ in range(count):
            self.clock += every
            for one in list(self.filters):
                self.assertFalse(one.eventFilter(None, types.SimpleNamespace(type=lambda: kind)))      # (the move goes on to Modo)

    def test_where_no_timer_comes_round(self):
        self.moves(10, .05)
        self.assertEqual(self.given, [])            # (the mouse is not down: nothing is watched)
        self.turns.watch(True)
        self.moves(10, .05)
        self.assertEqual([one[1:] for one in self.given], [('but the mouse', 12)] * 10)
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
        self.assertIn('self.turns=Turns(self,busy=host.command_running,moved=self._mouse_moved)', text)
        poll = text[text.index('    def _poll_press(self):'):]
        self.assertLess(poll.index('self.turns.came()'), poll.index("begun=getattr(self,'_press_from',None)"))


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A render goes on as the preview window is maximized, and as it is put back (preview_place). The user, 2026-12-29: "while rendering, if
the preview window is maximized, the render will stop. this shouldn't happen". Modo's log of that minute has viewport.maximize three
times: each ends the view the preview stands in and begins another. The views are Modo's part, played here; seen in Modo itself with
tools/probe_gui_maximize.py."""
import importlib
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class Preview:
    """The kit's panel, as far as its place goes."""
    made = []

    def __init__(self, parent):
        self.parent, self.shown, self.ended, self.deleted = parent, False, 0, False
        self.made.append(self)

    def show(self):
        self.shown = True

    def hide(self):
        self.shown = False

    def setParent(self, parent):
        self.parent, self.shown = parent, False

    def dispose(self):
        self.ended += 1

    def deleteLater(self):
        self.deleted = True


class Layout:
    def __init__(self, parent):
        self.parent, parent.held = parent, self

    def setContentsMargins(self, *margins):
        pass

    def addWidget(self, widget):
        widget.parent = self.parent


class Widget:
    """One of Modo's, that a view is begun in."""
    held = None

    def layout(self):
        return self.held


class Case(unittest.TestCase):
    def setUp(self):
        Preview.made = []
        self.turns = []
        qt = types.ModuleType('PySide2')
        qt.QtCore = types.SimpleNamespace(QTimer=types.SimpleNamespace(singleShot=lambda ms, run: self.turns.append(run)),
                                          QCoreApplication=types.SimpleNamespace(instance=lambda: None))
        qt.QtWidgets = types.SimpleNamespace(QVBoxLayout=Layout)
        package = types.ModuleType('moonray_modo')
        package.__path__ = [str(ROOT / 'kit/MoonRayForModo/python/moonray_modo')]
        panel = types.ModuleType('moonray_modo.panel')
        panel.Panel = Preview
        held = {name: module for name, module in sys.modules.items() if name == 'moonray_modo' or name.startswith('moonray_modo.')}
        for name in held:
            del sys.modules[name]
        self.addCleanup(self.put_back, held)
        patched = patch.dict(sys.modules, {'PySide2': qt, 'moonray_modo': package, 'moonray_modo.panel': panel})
        patched.start()
        self.addCleanup(patched.stop)
        self.release = importlib.import_module('moonray_modo.quit_release')
        self.place = importlib.import_module('moonray_modo.preview_place')

    @staticmethod
    def put_back(held):
        for name in [name for name in sys.modules if name == 'moonray_modo' or name.startswith('moonray_modo.')]:
            del sys.modules[name]
        sys.modules.update(held)

    def pass_turns(self, count):
        for _ in range(count):
            now, self.turns[:] = list(self.turns), []
            for run in now:
                run()

    def test_maximized_and_put_back_it_is_the_same_preview(self):
        first = self.place.enter(Widget())
        for _ in range(3):
            self.place.leave(first)
            self.assertEqual((first.shown, first.parent), (False, None), 'left in the widget that Modo destroys')
            view = Widget()
            self.assertIs(self.place.enter(view), first)
            self.assertEqual((first.shown, first.parent), (True, view))
            self.pass_turns(4)
        self.pass_turns(50)
        self.assertEqual((first.ended, first.deleted, len(Preview.made)), (0, False, 1))

    def test_closed_it_is_ended_a_moment_later(self):
        preview = self.place.enter(Widget())
        self.place.leave(preview)
        self.pass_turns(self.place.TURNS - 1)
        self.assertEqual(preview.ended, 0)
        self.pass_turns(1)
        self.assertEqual((preview.ended, preview.deleted), (1, True))
        self.pass_turns(20)
        self.assertEqual((preview.ended, self.turns), (1, []))
        self.assertIsNot(self.place.enter(Widget()), preview)

    def test_the_moment_is_whole_each_time(self):
        # Put away twice between two turns: the first wait counts nothing off the second.
        preview = self.place.enter(Widget())
        self.place.leave(preview)
        self.pass_turns(self.place.TURNS - 1)
        self.place.enter(Widget())
        self.place.leave(preview)
        self.pass_turns(self.place.TURNS - 1)
        self.assertEqual(preview.ended, 0)
        self.pass_turns(1)
        self.assertEqual(preview.ended, 1)

    def test_a_second_preview_is_one_of_its_own(self):
        one, other = self.place.enter(Widget()), self.place.enter(Widget())
        self.assertIsNot(one, other)
        self.place.leave(one)
        self.place.leave(other)
        self.assertIs(self.place.enter(Widget()), other)
        self.pass_turns(self.place.TURNS)
        self.assertEqual((one.ended, other.ended), (1, 0))

    def test_modo_quits_while_one_waits(self):
        preview = self.place.enter(Widget())
        self.place.leave(preview)
        self.release.release()
        self.assertEqual((preview.ended, preview.deleted), (1, True))
        self.pass_turns(20)
        self.assertEqual(preview.ended, 1)

    def test_modo_quits_before_the_view_goes(self):
        preview = self.place.enter(Widget())
        self.release.release()
        self.place.leave(preview)
        self.assertEqual((preview.ended, preview.deleted, self.turns), (1, True, []))


class Wired(unittest.TestCase):
    def test_modos_view_leaves_it_to_this(self):
        source = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_commands.py').read_text(encoding='utf-8')
        view = source[source.index('class MoonRayView('):source.index('class OpenPreview(')]
        self.assertIn('self.panel = preview_place.enter(parent)', view)
        self.assertIn('preview_place.leave(panel)', view)
        self.assertNotIn('dispose', view)


if __name__ == '__main__':
    unittest.main()

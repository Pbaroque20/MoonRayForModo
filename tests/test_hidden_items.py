# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What Modo's hide commands take out of the view is not rendered, as in Modo's own renderer, in scenes rendered as modeled too
(the user, 2026-12-29). Nothing in Modo tells that an item is hidden: changes.py follows each command as it runs, and as it is
undone and done again. The rules here are Modo 16.1's own, held against its renderer by tools/check_hidden_items.py."""
import importlib
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
EVERY = {name: ord(name) for name in 'ABCD'}


def some(names):
    return {name: EVERY.get(name, 7) for name in names}


class Item:
    def __init__(self, identity, address):
        self.identity, self.address = identity, address

    def Ident(self):
        return self.identity

    def __peekobj__(self):
        return self.address


class Modo:
    """As much of Modo as changes.py asks: items, what is selected, commands run from the root, and its list of steps."""
    def __init__(self):
        self.items, self.chosen, self.mode, self.steps, self.redo, self.at_the_end = [Item(*pair) for pair in EVERY.items()], [], 1, [], [], []
        self.scene, self.listener = 'scene', None
        lx, lxifc = types.ModuleType('lx'), types.ModuleType('lxifc')
        lxifc.SceneItemListener, lxifc.CmdSysListener, lxifc.Undo, lxifc.Visitor = (type(name, (), {}) for name in ('A', 'B', 'C', 'D'))
        lx.symbol = types.SimpleNamespace(iSEL_ITEM=1, iSEL_POLYGON=2, iSEL_EDGE=3, iSEL_VERTEX=4)
        lx.object = types.SimpleNamespace(Item=lambda item: item, Unknown=lambda held: held, Command=lambda name: types.SimpleNamespace(Name=lambda: name),
                                          storage=lambda kind, size: types.SimpleNamespace(set=lambda values: None))
        lx.service = types.SimpleNamespace(Selection=lambda: types.SimpleNamespace(CurrentType=lambda held: self.mode),
                                           Command=lambda: types.SimpleNamespace(DoAtEndOfRootLevelUndoableCommand=self.at_the_end.append),
                                           Undo=lambda: types.SimpleNamespace(Record=self.steps.append))
        select = types.ModuleType('lxu.select')
        select.ItemSelection = lambda: types.SimpleNamespace(current=lambda: list(self.chosen))
        lxu = types.ModuleType('lxu')
        lxu.select = select
        modo = types.ModuleType('modo')
        modo.Scene = lambda: types.SimpleNamespace(scene=self.scene, items=lambda kind, superType: [types.SimpleNamespace(_item=item) for item in self.items])
        self.modules = {'lx': lx, 'lxifc': lxifc, 'lxu': lxu, 'lxu.select': select, 'modo': modo}

    def take(self, names):
        self.chosen = [item for item in self.items if item.identity in names]

    def run(self, name, works=True):
        self.redo.clear()
        self.listener.cmdsysevent_ExecutePre(name, 0, False, False)
        for visitor in self.at_the_end:
            visitor.vis_Evaluate()
        self.at_the_end.clear()
        if works:
            self.listener.cmdsysevent_ExecutePost(name, False, False)

    def undo(self):
        self.redo.append(self.steps.pop())
        self.redo[-1].undo_Reverse()

    def again(self):
        self.steps.append(self.redo.pop())
        self.steps[-1].undo_Forward()


class Followed(unittest.TestCase):
    def setUp(self):
        import moonray_modo
        self.modo, self.closed = Modo(), []
        saved = {name: sys.modules.get(name) for name in ('moonray_modo.changes', 'moonray_modo.quit_release', 'moonray_modo.scene_watch')}
        attributes = {name: moonray_modo.__dict__.get(name) for name in ('changes', 'quit_release', 'scene_watch')}

        def back():
            for name, module in saved.items():
                sys.modules.pop(name, None) if module is None else sys.modules.__setitem__(name, module)
            for name, module in attributes.items():
                moonray_modo.__dict__.pop(name, None) if module is None else setattr(moonray_modo, name, module)
        self.addCleanup(back)
        patched = mock.patch.dict(sys.modules, self.modo.modules)
        patched.start()
        self.addCleanup(patched.stop)
        for name, held in (('quit_release', {'listen': lambda listener, **asked: setattr(self.modo, 'listener', listener)}),
                           ('scene_watch', {'watch': self.closed.append, 'key': lambda scene: scene})):
            stand_in = types.ModuleType('moonray_modo.' + name)
            stand_in.__dict__.update(held)
            sys.modules['moonray_modo.' + name] = stand_in
            setattr(moonray_modo, name, stand_in)
        sys.modules.pop('moonray_modo.changes', None)
        self.changes = importlib.import_module('moonray_modo.changes')
        self.assertTrue(self.changes.watch_hiding(True))

    def hidden(self):
        return ''.join(item.identity for item in self.modo.items if self.changes.gone(item))

    def after(self, *steps):
        """What is hidden after the steps: names selected, or commands."""
        for step in steps:
            self.modo.run(step) if '.' in step or step in ('unhide', 'renderUnhide') else self.modo.take(step)
        return self.hidden()

    def test_nothing_is_at_first(self):
        self.assertEqual(self.hidden(), '')

    def test_h_hides_what_is_selected(self):
        self.assertEqual(self.after('AB', 'hide.sel'), 'AB')
        self.assertEqual(self.after('C', 'renderHide.sel'), 'ABC')
        self.assertEqual(self.after('B', 'item.unhide'), 'AC')
        self.assertEqual(self.after('unhide'), '')

    def test_all_but_the_selected(self):
        self.assertEqual(self.after('A', 'hide.sel', 'hide.unsel'), 'ABCD')
        self.assertEqual(self.after('unhide', 'B', 'hide.unsel'), 'ACD')
        self.assertEqual(self.after('hide.invert'), 'B')

    def test_solo(self):
        self.assertEqual(self.after('A', 'hide.sel', 'B', 'layer.hideUnselected'), 'ACD')
        self.assertEqual(self.after('A', 'layer.hideUnselected'), 'BCD')
        self.assertEqual(self.after('layer.hideUnselected'), '')
        # Nothing but B is shown by any other way: it shows everything too; and so where B itself is hidden.
        self.assertEqual(self.after('B', 'hide.unsel', 'layer.hideUnselected'), '')
        self.assertEqual(self.after('AB', 'hide.sel', 'D', 'hide.unsel', 'D', 'hide.sel', 'layer.hideUnselected'), '')

    def test_polygons_hidden_leave_the_items(self):
        self.modo.mode = 2
        self.assertEqual(self.after('A', 'hide.sel', 'renderHide.sel', 'hide.unsel', 'hide.invert'), '')
        # (A solo is of items whatever is selected.)
        self.assertEqual(self.after('A', 'layer.hideUnselected'), 'BCD')
        self.assertEqual(self.after('unhide', 'renderUnhide'), 'BCD')

    def test_undo_shows_again_what_was_hidden(self):
        self.after('A', 'hide.sel', 'B', 'hide.sel')
        self.modo.undo()
        self.assertEqual(self.hidden(), 'A')
        self.modo.undo()
        self.assertEqual(self.hidden(), '')
        self.modo.again()
        self.modo.again()
        self.assertEqual(self.hidden(), 'AB')

    def test_undo_swaps_what_the_command_changed_whatever_came_between(self):
        # As Modo does: B, shown by hand since, is hidden by the Undo of the command that hid it.
        self.after('AB', 'hide.sel', 'B', 'item.unhide')
        self.modo.undo()
        self.assertEqual(self.hidden(), 'B')
        self.modo.again()
        self.assertEqual(self.hidden(), 'A')

    def test_a_solo_is_no_step_of_undo(self):
        self.after('A', 'hide.sel', 'B', 'layer.hideUnselected')
        self.assertEqual(len(self.modo.steps), 1)

    def test_a_command_modo_refused_changes_nothing(self):
        self.modo.take('')
        self.modo.run('hide.unsel', works=False)
        self.assertEqual(self.after('A', 'hide.sel'), 'A')
        while self.modo.steps:
            self.modo.undo()
        self.assertEqual(self.hidden(), '')

    def test_every_preview_reads_the_scene_again(self):
        listener = types.SimpleNamespace(full=False)
        # (Items hidden: which are rendered now is looked at, Changes.shown. Polygons: the scene is read whole.)
        listeners = [type('Held', (), {'full': False, 'shown': lambda self: setattr(self, 'full', 'seen')})() for _ in range(2)]
        for listener in listeners:
            self.changes._LIVE.add(listener)
        self.after('A', 'hide.sel')
        self.assertEqual([listener.full for listener in listeners], ['seen', 'seen'])
        for turn in (self.modo.undo, self.modo.again):
            before = self.changes.HIDDEN[0]
            for listener in listeners:
                listener.full = False
            turn()
            self.assertEqual([listener.full for listener in listeners], ['seen', 'seen'])
            self.assertGreater(self.changes.HIDDEN[0], before)

    def test_an_identity_given_again_is_another_items(self):
        self.after('A', 'hide.sel')
        self.modo.items[0] = Item('A', 99)
        self.assertEqual(self.hidden(), '')

    def test_a_scene_closed_is_forgotten(self):
        self.after('A', 'hide.sel')
        for told in self.closed:
            told('scene')
        self.assertEqual(self.hidden(), '')

    def test_a_script_run_in_a_sandbox_is_not_followed(self):
        self.modo.take('A')
        self.modo.listener.cmdsysevent_ExecutePre('hide.sel', 0, True, False)
        self.modo.listener.cmdsysevent_ExecutePost('hide.sel', True, False)
        self.assertEqual(self.hidden(), '')


class Rendered(unittest.TestCase):
    def test_what_is_hidden_is_not_rendered_whatever_its_render_says(self):
        import ast
        tree = ast.parse((ROOT / 'kit/MoonRayForModo/python/moonray_modo/host.py').read_text(encoding='utf-8'))
        found = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'render_visible')
        for hidden in (True, False):
            space = {'hidden_by_command': lambda item: hidden, 'channel': lambda item, name, default=None: 'on' if name == 'render' else default}
            exec(compile(ast.Module(body=[found], type_ignores=[]), 'host.py', 'exec'), space)
            self.assertEqual(space['render_visible'](object()), not hidden)


if __name__ == '__main__':
    unittest.main()

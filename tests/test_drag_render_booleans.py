# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A drag of a Render Boolean, or of what it cuts, waits for the release, Follow drags or not (panel._touches_booleans;
the user, 2026-12-13: "we need to disable RT updates for render booleans, even if realtime drag is on for moonlightIPR and
for XPU2 Rhea"), but in MoonLightIPR, which follows it again once its cuts were made fast (2026-12-14: "moonlight IPR
should follow drags live again"), and under XPU2 RT, which takes their places and the cut faces as a change (cut_steps; 2026-12-30:
"have the geometry update in realtime if possible")."""
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
start = source.index('    def _touches_booleans(self,items):')
end = source.index('    def _live_tick(self):')


class Item:
    def __init__(self, id, type, children=(), owner=None):
        self.id, self.type, self._children, self._owner = id, type, list(children), owner

    def children(self, recursive=False):
        found = []
        for child in self._children:
            found.append(child)
            if recursive:
                found += child.children(True)
        return found

    def itemGraph(self, name):
        assert name == 'xfrmCore'
        return types.SimpleNamespace(forward=lambda: [self._owner] if self._owner else [])


def panel_with(scene_items, cutters):
    by_id = {item.id: item for item in scene_items}

    def item(identity):
        if identity not in by_id:
            raise LookupError(identity)
        return by_id[identity]
    namespace = {'__package__': 'moonray_modo', '__name__': 'moonray_modo.panel'}
    exec('class Panel:\n    _geometry_cache = None\n' + source[start:end], namespace)
    panel = namespace['Panel']()
    panel._geometry_cache = {'render_booleans': cutters}
    sys.modules['modo'] = types.SimpleNamespace(Scene=lambda: types.SimpleNamespace(item=item))
    return panel


class DragRenderBooleans(unittest.TestCase):
    def setUp(self):
        self.kept = sys.modules.get('modo')
        boolean = Item('bool', 'renderBool')
        cut = Item('part', 'mesh')
        other = Item('other', 'mesh')
        blade = Item('blade', 'mesh')
        group = Item('group', 'groupLocator', [cut])
        self.items = [boolean, cut, other, blade, group,
                      Item('bool_xfrm', 'translation', owner=boolean), Item('part_rot', 'rotation', owner=cut),
                      Item('other_xfrm', 'translation', owner=other), Item('group_xfrm', 'translation', owner=group),
                      Item('camera', 'camera')]
        self.cutters = [{'identity': 'bool', 'cuts': ['part|0'], 'surface': None},
                        {'identity': 'cutter2', 'cuts': [], 'surface': 'blade'}]

    def tearDown(self):
        if self.kept is None:
            sys.modules.pop('modo', None)
        else:
            sys.modules['modo'] = self.kept

    def test_what_changes_a_cut_waits(self):
        panel = panel_with(self.items, self.cutters)
        for told in ({'bool'}, {'bool_xfrm'}, {'part'}, {'part_rot'}, {'blade'}, {'group_xfrm'}, {'camera', 'bool_xfrm'}):
            self.assertTrue(panel._touches_booleans(told), told)

    def test_the_rest_is_followed(self):
        panel = panel_with(self.items, self.cutters)
        for told in ({'other'}, {'other_xfrm'}, {'camera'}, set(), {'gone'}):
            self.assertFalse(panel._touches_booleans(told), told)
        # No Render Boolean in the scene as last read (none, or hidden): nothing waits for them.
        self.assertFalse(panel_with(self.items, [])._touches_booleans({'bool_xfrm'}))

    def test_the_live_tick_asks_it_before_any_step_is_followed(self):
        tick = source[source.index('    def _live_tick(self):'):]
        asked = tick.index("cutting=held and self._engine()!='moonlightipr' and self._touches_booleans(items)")
        self.assertLess(tick.index('self._drag_told(items)'), asked)
        self.assertLess(asked, tick.index('reuse=not full and (not changed or render_alone)'))
        self.assertLess(asked, tick.index('self._submit('))
        block = tick[asked:tick.index('reuse=not full and (not changed or render_alone)')]
        self.assertIn('if cutting and not self._cuts_followed():', block)
        self.assertIn('self.release_timer.start();return', block)
        # Put back for the release with what was told of (changes.put_back keeps the channel marks too).
        self.assertIn('self.changes.put_back(full,items)', block)

    def test_a_cut_followed_is_a_move_alone_or_waits(self):
        # Read the usual way in the middle of a drag, a cut that reaches a new part would have the whole scene loaded anew.
        tick = source[source.index('    def _live_tick(self):'):]
        self.assertIn("if cutting and reuse not in (True,'transforms') and getattr(self,'_live_drag_read',False):", tick)
        refused = tick[tick.index('                    if cutting:\n'):]
        self.assertLess(refused.index('self.changes.put_back(full,items);self.release_timer.start();return'), refused.index("'read the usual way: '"))

    def test_the_kit_moves_a_cutter_only_where_that_is_asked_for(self):
        import ast
        text = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/incremental.py').read_text(encoding='utf-8')
        moves = next(node for node in ast.parse(text).body if isinstance(node, ast.FunctionDef) and node.name == 'move_only')
        asked = dict(zip([one.arg for one in moves.args.args][-len(moves.args.defaults):], moves.args.defaults))
        self.assertIs(asked['cuts'].value, False)
        body = ast.get_source_segment(text, moves)
        self.assertLess(body.index('targets-=cutters'), body.index('named=named_among'))      # (the scene names it in its own record)
        self.assertLess(body.index('refresh_transforms('), body.index('followed(result'))     # (the cuts of the meshes where they now are)
        self.assertIn('if targets&cutting and not cuts:', body)


if __name__ == '__main__':
    unittest.main()

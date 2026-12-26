# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""An edit held back to the mouse's release keeps the mark of a channel changed. The user, 2026-12-21: "it's when i
apply the invert option where moonlight has trouble updating". A texture layer's Invert changes as the mouse button goes
down; realtime, finding the button held, put the edit back for the release without the mark of a channel changed
(changes.consumed_channels), and at the release it was taken for a material's settings written again with nothing to
render anew (panel._materials_as_rendered): MoonLightIPR kept the picture from before the click until some other edit.
Opacity and Enable read the scene whole, so they never met it."""
import pathlib
import re
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python'
sys.path.insert(0, str(KIT))


class HeldChannelEdits(unittest.TestCase):
    def setUp(self):
        sys.modules.setdefault('lx', types.ModuleType('lx'))
        sys.modules.setdefault('lxifc', types.ModuleType('lxifc'))
        lxifc = sys.modules['lxifc']
        for kind in ('SceneItemListener', 'CmdSysListener'):
            if not hasattr(lxifc, kind):
                setattr(lxifc, kind, type(kind, (), {}))
        # Imported for these tests alone and taken away again after: test_hide_commands imports its own, and a package
        # attribute left behind would hand it this one while geometry_cache imported another.
        self.had = 'moonray_modo.changes' in sys.modules
        import importlib
        self.changes = importlib.import_module('moonray_modo.changes')

    def tearDown(self):
        if not self.had:
            sys.modules.pop('moonray_modo.changes', None)
            package = sys.modules.get('moonray_modo')
            if package is not None and getattr(package, 'changes', None) is self.changes:
                delattr(package, 'changes')

    def listener(self):
        held = self.changes.Changes.__new__(self.changes.Changes)
        held.full = False
        held.registered = True
        held.items = set()
        held.channel_items = set()
        held.consumed_channels = set()
        return held

    def test_a_channel_edit_put_back_is_still_a_channel_edit(self):
        held = self.listener()
        # Invert clicked: Modo tells of the layer's channel.
        held.items.add('layer'); held.channel_items.add('layer')
        full, items = held.consume()
        self.assertEqual(held.consumed_channels, {'layer'})
        # The mouse button still down: put back for the release.
        held.put_back(full, items)
        # At the release (or the next look while it is held) the layer is still told of as a channel changed.
        full, items = held.consume()
        self.assertEqual(items, {'layer'})
        self.assertEqual(held.consumed_channels, {'layer'})
        self.assertFalse(full)

    def test_an_item_told_of_by_a_tag_alone_stays_so(self):
        held = self.listener()
        held.items.update({'material', 'layer'}); held.channel_items.add('layer')
        full, items = held.consume()
        held.put_back(True, items)
        full, items = held.consume()
        self.assertTrue(full)
        self.assertEqual(items, {'material', 'layer'})
        self.assertEqual(held.consumed_channels, {'layer'})

    def test_put_back_keeps_what_was_told_since(self):
        held = self.listener()
        held.items.add('layer'); held.channel_items.add('layer')
        full, items = held.consume()
        held.items.add('light'); held.channel_items.add('light')
        held.put_back(full, items)
        full, items = held.consume()
        self.assertEqual(items, {'layer', 'light'})
        self.assertEqual(held.consumed_channels, {'layer', 'light'})

    def test_the_panel_puts_back_through_put_back(self):
        # Every edit consumed and held back for later goes back with its channel marks: no bare items.update(items).
        source = (KIT / 'moonray_modo/panel.py').read_text(encoding='utf-8')
        self.assertEqual(re.findall(r'changes\.items\.update\(items\)', source), [])
        self.assertGreaterEqual(source.count('self.changes.put_back('), 5)

    def test_a_material_edit_is_judged_only_once_taken_up(self):
        # Judging an edit notes the material's form (nodes.FORMS). Judged on the first look with the mouse button down and
        # then held back for the release, a graph edit (an image node's Invert on a presence, 2026-12-21, the library
        # scene) was at the release the form already noted, and dropped: MoonLightIPR was never sent it.
        source = (KIT / 'moonray_modo/panel.py').read_text(encoding='utf-8')
        tick = source[source.index('    def _live_tick(self):'):]
        waits = tick.index("if held and ipr and reuse not in (True,'transforms') and (")
        judged = tick.index('self._materials_as_rendered(items,self.changes.consumed_channels)')
        self.assertLess(waits, judged)
        # A value followed in the drag is judged as it is taken up; one found then to have to wait all the same has its
        # release sent whatever it finds (_drag_held makes it `released`, which is not judged).
        self.assertIn("if reuse=='materials' and not settling and not released and self._materials_as_rendered(items,self.changes.consumed_channels):return", tick)
        self.assertIn("released=not held and getattr(self,'_drag_held',False)", tick)
        self.assertLess(judged, tick.index('self._pull_waits=self._drag_held=True'))
        self.assertEqual(source.count('self._materials_as_rendered(items,self.changes.consumed_channels)'), 1)


if __name__ == '__main__':
    unittest.main()

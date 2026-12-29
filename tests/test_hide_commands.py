# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's hide commands read the scene whole again. A 0.6.3.4 tester (2026-12-20, the DeLorean): everything but the
selection hidden, then shown again, and the preview kept rendering only the selection, RT restarted or not, until a
mesh's Render was switched to Yes and back. Found in a test Modo (tools/probe_gui_hide_by_hand.py): Hide Unselected
hides the items in the viewport and Modo's render cache leaves them out (one surface of three cubes), but no channel
and no polygon changes, so the scene listener heard nothing and the reading kept from while they were hidden was taken
again."""
import importlib
import pathlib
import sys
import threading
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python'
sys.path.insert(0, str(KIT))


def stubs():
    lx = types.ModuleType('lx')
    lxifc = types.ModuleType('lxifc')
    lxifc.SceneItemListener = type('SceneItemListener', (), {})
    lxifc.CmdSysListener = type('CmdSysListener', (), {})
    return {'lx': sys.modules.get('lx') or lx, 'lxifc': sys.modules.get('lxifc') or lxifc}


class HideCommands(unittest.TestCase):
    def setUp(self):
        import moonray_modo
        self.saved = {name: sys.modules.get(name) for name in ('lx', 'lxifc', 'moonray_modo.changes')}
        self.package, self.attribute = moonray_modo, moonray_modo.__dict__.get('changes')
        for name, module in stubs().items():
            sys.modules.setdefault(name, module)
        lxifc = sys.modules['lxifc']
        for kind in ('SceneItemListener', 'CmdSysListener'):
            if not hasattr(lxifc, kind):
                setattr(lxifc, kind, type(kind, (), {}))
        # (Imported anew by its name: the package may still hold one from another test, which geometry_cache would not find.)
        sys.modules.pop('moonray_modo.changes', None)
        self.changes = importlib.import_module('moonray_modo.changes')

    def tearDown(self):
        for name, module in self.saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
        if self.attribute is None:
            self.package.__dict__.pop('changes', None)
        else:
            self.package.changes = self.attribute

    def test_the_commands_heard(self):
        self.assertEqual(self.changes.HIDE_COMMANDS, ('hide.sel', 'hide.selLink', 'hide.unsel', 'hide.invert', 'unhide', 'item.unhide',
                                                      'layer.hideUnselected', 'renderHide.sel', 'renderUnhide'))

    def test_each_reads_every_live_listener_whole(self):
        class Listener:
            full = False
        held = [Listener(), Listener()]
        for listener in held:
            self.changes._LIVE.add(listener)
        before = self.changes.HIDDEN[0]
        self.changes.hidden_changed()
        self.assertEqual(self.changes.HIDDEN[0], before + 1)
        self.assertTrue(all(listener.full for listener in held))

    def test_the_listener_is_made_with_each_panels_changes_and_hears_only_them(self):
        source = (KIT / 'moonray_modo/changes.py').read_text(encoding='utf-8')
        self.assertIn('_LIVE.add(self);watch_hiding()', source)
        self.assertIn('if name in HIDE_COMMANDS:hidden_changed(name)', source)
        self.assertIn('if isSandboxed:return', source)
        self.assertIn("_HIDING.update(listener=held,com=quit_release.listen(held))", source)

    def test_a_reading_kept_before_is_not_taken_again(self):
        # geometry_cache.shown holds how often the commands ran: the kept reading's standing no longer matches.
        modo = types.ModuleType('modo')
        modo.Scene = lambda: types.SimpleNamespace(items=lambda kind, superType=False: [])
        host = types.ModuleType('moonray_modo.host')
        host.render_visible = lambda item: True
        from unittest import mock
        with mock.patch.dict(sys.modules, {'modo': modo, 'moonray_modo.host': host}):
            from moonray_modo import geometry_cache
            before = geometry_cache.shown()
            with mock.patch.object(self.changes, 'SESSION', b'another'):
                self.assertEqual(geometry_cache.shown(), before)
            self.changes.hidden_changed()
            self.assertNotEqual(geometry_cache.shown(), before)
            # Nor one kept in another session of Modo, in which as many were run on other items.
            here = geometry_cache.shown()
            with mock.patch.object(self.changes, 'SESSION', b'another'):
                self.assertNotEqual(geometry_cache.shown(), here)

    def test_a_reading_with_something_hidden_is_not_kept_on_disk(self):
        # Hiding is not saved with a scene: opened again it shows everything, and what was kept from before is right for it.
        from unittest import mock
        from moonray_modo import cache_folder, geometry_cache, scene_reading
        kept, done = [], threading.Event()
        with mock.patch.object(cache_folder, 'keep', lambda *held: kept.append(held)), \
                mock.patch.object(scene_reading, 'noted', lambda *held: done.set()):
            for hiding, count in ((True, 0), (False, 1), (None, 2)):
                with mock.patch.object(self.changes, 'hiding', lambda: hiding):
                    done.clear()
                    geometry_cache.keep(('geometry',), {}, {'surfaces': []}, {})
                    if not hiding:
                        self.assertTrue(done.wait(10))
                self.assertEqual(len(kept), count)


if __name__ == '__main__':
    unittest.main()

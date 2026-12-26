# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What Modo tells of a Shader Tree layer (changes.Changes): its opacity, and a texture layer switched on or off, are edits of its
material, read with it alone; a material switched off, a displacement, an effect chosen have the scene read. And a material that
smooths its meshes otherwise has them read again (host.asked_anew, smoothing_said)."""
import ast
import importlib
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python'
sys.path.insert(0, str(KIT))


class Item:
    """An item as Modo's listener is handed it, its channels by number."""

    def __init__(self, kind, effect='diffColor', names=('opacity', 'enable', 'effect', 'gamma', 'smAngle', 'smooth', 'ptag')):
        self.kind, self.effect, self.names = kind, effect, names

    def Type(self): return self.kind
    def Ident(self): return self.kind + '001'
    def Context(self): return self
    def ChannelName(self, index): return self.names[index]

    def ChannelLookup(self, name):
        if self.effect is None:
            raise LookupError(name)
        return self.names.index(name)

    def Channels(self, action, time): return self
    def String(self, item, index): return {'effect': self.effect}[self.names[index]]


class Told(unittest.TestCase):
    def setUp(self):
        lx, lxifc = types.ModuleType('lx'), types.ModuleType('lxifc')
        lxifc.SceneItemListener = lxifc.CmdSysListener = type('Listener', (), {})
        lx.symbol = SimpleNamespace(s_ACTIONLAYER_EDIT='edit')
        lx.object = SimpleNamespace(Item=lambda item: item, Scene=lambda scene: scene, StringTag=lambda item: item)
        lx.service = SimpleNamespace(Scene=lambda: SimpleNamespace(ItemTypeName=lambda kind: kind, ItemTypeLookup=lambda name: name))
        import moonray_modo
        before = moonray_modo.__dict__.get('changes')
        patched = mock.patch.dict(sys.modules, {'lx': lx, 'lxifc': lxifc})
        patched.start()
        self.addCleanup(lambda: moonray_modo.__dict__.pop('changes', None) if before is None else setattr(moonray_modo, 'changes', before))
        self.addCleanup(patched.stop)
        sys.modules.pop('moonray_modo.changes', None)
        changes = importlib.import_module('moonray_modo.changes')
        self.held = changes.Changes.__new__(changes.Changes)
        self.held.full, self.held.registered = False, True
        self.held.items, self.held.channel_items, self.held.consumed_channels = set(), set(), set()
        self.held._records = {'a': 'record'}

    def read_whole(self, item, name):
        self.held.sil_ChannelValue(0, item, item.names.index(name))
        whole, items = self.held.consume()
        self.assertEqual(items, {item.Ident()})
        return whole

    def test_an_opacity_is_the_material_s(self):
        for kind in ('imageMap', 'constant', 'noise', 'gradient', 'advancedMaterial', 'material.dw.DwaMetalMaterial', 'material.moonrayMoonShine'):
            self.assertFalse(self.read_whole(Item(kind), 'opacity'), kind)
        # A group's is over all that is in it, and what an item not known holds with its own cannot be told.
        for kind in ('mask', 'furMaterial', 'val.something', 'lightMaterial'):
            self.assertTrue(self.read_whole(Item(kind), 'opacity'), kind)

    def test_a_texture_layer_switched(self):
        for effect in ('diffColor', 'rough', 'normal', 'bump', 'stencil', 'layerMask', 'groupMask', 'driverA'):
            self.assertFalse(self.read_whole(Item('imageMap', effect), 'enable'), effect)
        for effect in ('displace', 'furLength', '', None):
            self.assertTrue(self.read_whole(Item('imageMap', effect), 'enable'), effect)

    def test_what_has_the_scene_read_as_before(self):
        for kind in ('advancedMaterial', 'material.dw.DwaMetalMaterial', 'mask', 'mesh', 'defaultShader'):
            self.assertTrue(self.read_whole(Item(kind), 'enable'), kind)
        for name in ('effect', 'ptag'):
            self.assertTrue(self.read_whole(Item('imageMap'), name), name)
        self.assertFalse(self.read_whole(Item('imageMap'), 'gamma'))

    def test_the_smoothing_is_in_the_meshes(self):
        for name in ('smAngle', 'smooth'):
            self.assertTrue(self.read_whole(Item('advancedMaterial'), name), name)


class Smoothed(unittest.TestCase):
    """The kit's own setting of it, written with the material's record, is told of as the material's edit: then its meshes are
    asked."""

    def setUp(self):
        tree = ast.parse((KIT / 'moonray_modo/host.py').read_text(encoding='utf-8'))
        held = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in ('smoothing_said', 'asked_anew')]
        self.assertEqual(len(held), 2)
        self.space = {'__package__': 'moonray_modo', '__name__': 'moonray_modo.host', 'tension_maps': lambda materials: set(),
                      'painted_wanted': lambda reading: {}, 'maps_newly_wanted': lambda wanted, meshes: False}
        exec(compile(ast.Module(body=held, type_ignores=[]), 'host.py', 'exec'), self.space)

    def test_the_topmost_that_says_it(self):
        said = self.space['smoothing_said']
        self.assertIsNone(said(None))
        self.assertIsNone(said({}))
        self.assertEqual(said({'modo_smoothing_angle': 40.0}), (False, 40.0))
        self.assertEqual(said({'smoothing_angle': 0.0, 'modo_smoothing_angle': 40.0}), (True, 0.0))
        stack = [{'modo_smoothing_angle': 10.0, 'smoothing_angle': 5.0}, {'modo_smoothing_angle': 40.0, 'smoothing_angle': None}]
        self.assertEqual(said({'material_stack': stack}), (True, 5.0))
        self.assertEqual(said({'material_stack': stack[1:] + [{'modo_smoothing_angle': 20.0}]}), (False, 20.0))

    def test_another_angle_has_the_meshes_read(self):
        asked = self.space['asked_anew']
        then = {'paint': {'modo_smoothing_angle': 40.0}, 'glass': {'modo_smoothing_angle': 40.0}}
        for now, expected in (({'paint': {'modo_smoothing_angle': 40.0}}, ''), ({'paint': {'modo_smoothing_angle': 10.0}}, 'smoothing'),
                              ({'paint': {'modo_smoothing_angle': 40.0, 'smoothing_angle': 40.0}}, 'smoothing'), ({}, '')):
            self.assertEqual(asked(now, {tag: then[tag] for tag in now}, {'materials': now}, []), expected)

    def test_the_meshes_go_by_the_same(self):
        source = (KIT / 'moonray_modo/host.py').read_text(encoding='utf-8')
        self.assertIn('own, said = smoothing_said(worn) or (False, None)', source)
        self.assertEqual(source.count("layer.get('modo_smoothing_angle')"), 0)


if __name__ == '__main__':
    unittest.main()

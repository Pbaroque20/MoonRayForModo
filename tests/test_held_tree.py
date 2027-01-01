# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The Shader Tree is walked once for a reading of the scene (layers.held_tree), not again for each material's stack, and
found anew at the next reading."""
import random
import sys
import types
import unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
from moonray_modo import layers


class Item:
    def __init__(self, identity, children=()):
        self.id = identity
        self._children = list(children)
        self.walked = 0

    def children(self):
        self.walked += 1
        return self._children


class Held(unittest.TestCase):
    def test_walked_once_while_held_and_again_after(self):
        render = Item('render', [Item('a'), Item('b', [Item('c')])])
        with layers.held_tree():
            first = layers.ordered(render)
            again = layers.ordered(render)
            with layers.held_tree():
                inner = layers.ordered(render)
        self.assertIs(first, again)
        self.assertIs(first, inner)
        self.assertEqual([i.id for i in first], ['b', 'c', 'a'])
        self.assertEqual(render.walked, 1)
        self.assertIsNone(layers._HELD)
        layers.ordered(render)
        self.assertEqual(render.walked, 2)

    def test_mask_targets_found_once_while_held(self):
        layer = types.SimpleNamespace(id='m', parent=None)
        found = mock.Mock(return_value='target')
        with mock.patch.object(layers, '_layer_mask_target', found):
            with layers.held_tree():
                self.assertEqual(layers.layer_mask_target(layer, None), 'target')
                self.assertEqual(layers.layer_mask_target(layer, None), 'target')
            layers.layer_mask_target(layer, None)
        self.assertEqual(found.call_count, 2)


class Row:
    """A row of a made-up Shader Tree; asked: how often anything wanted its name."""
    asked = 0

    def __init__(self, identity, kind, parent=None, **channels):
        self._id, self.type, self.parent, self.name, self.channels, self.rows = identity, kind, parent, identity, channels, []
        if parent is not None:
            parent.rows.append(self)

    @property
    def id(self):
        Row.asked += 1
        return self._id

    def children(self):
        return self.rows


def a_tree(chance, materials, most):
    """Groups of a material's or of none, one in another, with materials, layers and layer masks in them in any order."""
    render = Row('render', 'polyRender')
    groups, bases = [render], []
    for k in range(most):
        parent, kind = chance.choice(groups), chance.random()
        if kind < .25:
            tag = chance.choice(materials + ['', ''])
            groups.append(Row('mask%d' % k, 'mask', parent, ptyp='Material' if tag else '', ptag=tag, enable=int(chance.random() > .1)))
        elif kind < .45:
            bases.append(Row('material%d' % k, 'advancedMaterial', parent))
        else:
            Row('layer%d' % k, 'imageMap', parent, effect=chance.choice(('layerMask', 'diffColor', 'bump')))
    return render, bases


def through_all(tree, candidates, tag, membership, channel):
    """The rows each material of a stack is handed (layers.material_stack), by going through every row for each, as it did until 2027-01-01."""
    positions, out, taken = {item.id: i for i, item in enumerate(tree)}, [], set()
    candidates = sorted(candidates, key=lambda item: positions[item.id])
    for index, base in reversed(list(enumerate(candidates))):
        allowed, upper = set(), positions[candidates[index - 1].id] if index else -1
        for layer in tree[upper + 1:positions[base.id]]:
            if membership is not None and layer.id not in membership:
                continue
            try:
                if membership is not None or layers.material_tag(layer, texture=True) in (tag, ''):
                    allowed.add(layer.id)
            except ValueError:
                continue
        scopes = {group['id'] for group in layers.texture_groups(base, channel) or []}
        for layer in tree:
            target = layers.layer_mask_target(layer, channel)
            if membership is not None and layer.id not in membership:
                continue
            if target == base.id:
                allowed.add(layer.id)
            elif target in scopes and layer.id not in taken:
                allowed.add(layer.id)
                taken.add(layer.id)
            elif layer.id in taken:
                allowed.discard(layer.id)
        out.append((base.id, allowed))
    return out


class Stacks(unittest.TestCase):
    """A material's stack looks at its own rows alone (layers.Rows), and is the one that going through all of them makes."""
    def setUp(self):
        self.channel = lambda item, name, default=None: item.channels.get(name, default)
        self.handed = []
        host = types.SimpleNamespace(channel=self.channel, material_values=lambda item, warnings: {'of': item._id})
        for patch in (mock.patch.dict(sys.modules, {'moonray_modo.host': host}), mock.patch.object(sys.modules['moonray_modo'], 'host', host, create=True),
                      mock.patch.object(layers, 'whole_stacks', lambda candidates, held=None: {}),
                      mock.patch.object(layers, 'collect', lambda scene, materials, warnings, layer_filter=None, **asked: self.handed.append(
                          (next(iter(materials.values()))['of'], set(layer_filter))))):
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_same_rows_as_by_going_through_all(self):
        chance, stacks = random.Random(16), 0
        for _ in range(60):
            render, bases = a_tree(chance, ['Steel', 'Glass', 'Paint'], chance.randrange(8, 90))
            scene = types.SimpleNamespace(renderItem=render)
            with layers.held_tree():
                tree = layers.ordered(render)
                for tag in ('Steel', 'Glass', '', None):
                    candidates = [base for base in bases if chance.random() < .5]
                    membership = chance.choice((None, {item._id for item in tree if chance.random() < .6} | {base._id for base in candidates}))
                    del self.handed[:]
                    layers.material_stack(scene, candidates, [], tag, membership)
                    self.assertEqual(self.handed, through_all(tree, candidates, tag, membership, self.channel))
                    stacks += len(candidates)
        self.assertGreater(stacks, 500)

    def test_each_row_is_asked_for_its_name_a_few_times_whatever_the_materials(self):
        """Going through all of them for each of these materials asked 600,000 times. (What is left is a layer mask's look for the row beneath it.)"""
        render, bases = a_tree(random.Random(3), ['Tag%d' % k for k in range(40)], 800)
        scene = types.SimpleNamespace(renderItem=render)
        with layers.held_tree():
            Row.asked = 0
            for base in bases:
                layers.material_stack(scene, [base], [], 'Tag1')
        self.assertGreater(len(bases), 120)
        self.assertLess(Row.asked, 40 * 800)


if __name__ == '__main__':
    unittest.main()

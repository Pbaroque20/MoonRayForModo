# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's procedural textures as MoonShine graph nodes (procedural_nodes): one node kind for each procedural the plugin
draws, its settings by Modo's names and defaults, read by the same reader as a Shader Tree layer of that kind and drawn
as its Modo Procedural node in every engine."""
import sys
import types
import unittest
from pathlib import Path

for name in ('modo', 'lx', 'lxifc', 'lxu', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import nodes, procedural_nodes, procedurals  # noqa: E402

IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def graph(kind, params=None):
    return {'version': 1, 'root': 'out', 'nodes': {
        'out': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'albedo': 'p'}},
        'p': {'type': kind, 'parameters': dict(params or {}), 'inputs': {}}}}


class ProceduralNodes(unittest.TestCase):
    def test_every_procedural_is_a_node_the_graph_takes(self):
        kinds = procedural_nodes.kinds()
        self.assertIn('modo_procedural_Organic_Cellular', kinds)
        self.assertIn('modo_procedural_noise', kinds)
        self.assertGreater(len(kinds), 150)
        for kind in kinds:
            nodes.validate(graph(kind))

    def test_settings_by_modo_names_and_defaults(self):
        spec = nodes.specs('modo_procedural_Organic_Cellular')
        self.assertEqual(spec['Octaves']['default_value'], 3.0)
        self.assertEqual(spec['Fractalize']['default_value'], 0.0)
        self.assertIn('F1', spec['CellOrder']['enum'])

    def test_read_as_the_shader_tree_reads_it(self):
        values = {'Octaves': 6.0, 'Fractalize': 1.0, 'Seed': 42.0, 'CellOrder': 2}
        made = nodes.effective(graph('modo_procedural_Organic_Cellular', values))['nodes']['p']
        self.assertEqual(made['type'], 'modo_procedural')
        layer = types.SimpleNamespace(type='val.Organic_Cellular.RJJ', name='x')
        from moonray_modo import procedural_defaults
        held = dict(procedural_defaults.DEFAULTS['val.Organic_Cellular.RJJ'], **dict(values, CellOrder='F3'))
        data = procedurals.enhance(layer, lambda _l, k, d=None: held.get(k, d), lambda _l, k, d=(0, 0, 0): list(d), True, IDENTITY)
        self.assertEqual(made['parameters']['pattern'], data['pattern'])
        self.assertEqual(made['parameters']['type'], 2)
        self.assertEqual(made['parameters']['settings'][:8], [float(v) for v in data['settings'][:8]])

    def test_placed_by_its_locator(self):
        moved = nodes.effective(graph('modo_procedural_noise', {'center': [1.0, 0.0, 0.0], 'size': [2.0, 2.0, 2.0]}))['nodes']['p']
        # Into the locator's space: x halved, then moved back by half a unit.
        self.assertAlmostEqual(moved['parameters']['rows'][0], 0.5)
        self.assertAlmostEqual(moved['parameters']['rows'][3], -0.5, places=3)


if __name__ == '__main__':
    unittest.main()

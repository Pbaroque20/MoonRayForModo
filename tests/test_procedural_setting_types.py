# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The graph's Modo procedural nodes edit each setting as Modo keeps it (the user, 2026-12-03: "seed shouldnt be in
float"): switches as boxes, whole numbers (counts, seeds, octaves) in steps of one, the rest as decimals; Modo's storage of
each channel from tools/probe_cl_procedural_channel_types.py. Graphs saved with the old decimal values still load, and
draw the same. Run outside Modo."""
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for _m in ('lx', 'lxu', 'lxifc', 'modo'):
    sys.modules.setdefault(_m, types.ModuleType(_m))
from moonray_modo import node_defaults, nodes, procedural_nodes  # noqa: E402


def graph(kind, parameters):
    return {'version': 1, 'root': 'm', 'nodes': {'p': {'type': kind, 'parameters': parameters, 'inputs': {}},
                                                 'm': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'albedo': 'p'}}}}


class ProceduralSettingTypes(unittest.TestCase):
    def test_cellular(self):
        types_ = {name: spec['type'] for name, spec in procedural_nodes.specs('modo_procedural_Organic_Cellular').items()}
        self.assertEqual(types_['Seed'], 'Int')
        self.assertEqual(types_['Octaves'], 'Int')
        self.assertEqual(types_['Fractalize'], 'Bool')
        self.assertEqual(types_['Regions'], 'Bool')
        self.assertEqual(types_['Frequency'], 'Float')

    def test_every_seed_and_octave_count_is_whole(self):
        for kind in procedural_nodes.kinds():
            for name, spec in procedural_nodes.specs(kind).items():
                if name.endswith('Seed') or name.endswith('Octaves'):
                    self.assertIn(spec['type'], ('Int',), (kind, name))
                    self.assertIsInstance(spec['default_value'], int)

    def test_old_decimal_values_load_and_draw_the_same(self):
        for kind in procedural_nodes.kinds():
            new = node_defaults.parameters(kind)
            old = {name: float(value) if isinstance(value, (bool, int)) and not isinstance(value, float) else value
                   for name, value in new.items()}
            nodes.validate(graph(kind, old))
            self.assertEqual(nodes.effective(graph(kind, old))['nodes']['p'], nodes.effective(graph(kind, new))['nodes']['p'], kind)


if __name__ == '__main__':
    unittest.main()

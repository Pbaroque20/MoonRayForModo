# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A Modo procedural picked from the graph editor's node list is made and drawn (the user, 2026-12-02: "the procedural
nodes are listed but there's no actual node that gets created"; the editor said a node could not be drawn). The editor
drew each node as nodes.effective made it, where a procedural is the Modo Procedural node with an Input socket its own
kind has not, and looked that socket's colour up in its own kind: KeyError 'input'. It now draws a procedural as its own
kind (nodes.drawn). All 157 kinds were made as the editor's Node items in Modo's Python, offscreen (scratchpad
node_check.py). Run outside Modo."""
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for _m in ('lx', 'lxu', 'lxifc', 'modo'):
    sys.modules.setdefault(_m, types.ModuleType(_m))
from moonray_modo import node_defaults, nodes, procedural_nodes  # noqa: E402


def graph_of(kind):
    return {'version': 1, 'root': 'm', 'nodes': {'p': {'type': kind, 'parameters': node_defaults.parameters(kind), 'inputs': {}},
                                                 'm': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'albedo': 'p'}}}}


class ProceduralNodesDrawn(unittest.TestCase):
    def test_every_procedural_is_drawn_as_its_own_kind(self):
        for kind in procedural_nodes.kinds():
            with self.subTest(kind=kind):
                source = graph_of(kind)
                shown = nodes.drawn(source, nodes.effective(source)['nodes']['p'], 'p')
                self.assertEqual(shown['type'], kind)
                # Every socket the drawn node has is one its kind in the editor's graph knows (socket_category).
                held = nodes.specs(source['nodes']['p']['type'])
                for key in nodes.specs(shown['type']):
                    if nodes.connectable(shown['type'], key):
                        self.assertIn(key, held)

    def test_a_procedural_alone_has_no_input_its_kind_lacks(self):
        source = graph_of('modo_procedural_Organic_Cellular')
        effective = nodes.effective(source)['nodes']['p']
        self.assertIn('input', [k for k in nodes.specs(effective['type']) if nodes.connectable(effective['type'], k)])
        self.assertNotIn('input', nodes.specs('modo_procedural_Organic_Cellular'))
        self.assertEqual(nodes.drawn(source, effective, 'p')['type'], 'modo_procedural_Organic_Cellular')

    def test_other_nodes_are_drawn_as_effective_makes_them(self):
        source = graph_of('modo_procedural_noise')
        effective = nodes.effective(source)
        self.assertIs(nodes.drawn(source, effective['nodes']['m'], 'm'), effective['nodes']['m'])


if __name__ == '__main__':
    unittest.main()

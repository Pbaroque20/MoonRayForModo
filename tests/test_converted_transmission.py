# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A Shader Tree material converted to MoonShine is drawn as the Shader Tree's: its Transmission, which nothing drives,
is written through a map as the Shader Tree's layers give it, so that MoonRay sets its transmission up as it does for
the Shader Tree's material (Modo's own render of the materials soak's roughness series, 2026-12-02: the converted
material was up to 2.5 times brighter). A graph made in MoonShine itself is left as it is. No Modo."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import nodes  # noqa: E402


def emitted(marked):
    graph = nodes.new()
    if marked:
        graph['shader_tree_transfer'] = {'version': 1}
    lines = []
    nodes.emit({'node_graph': graph, 'color': [.5] * 3}, '/m', [0], lines, {})
    return lines


class ConvertedTransmission(unittest.TestCase):
    def test_converted_binds_it(self):
        lines = emitted(True)
        self.assertIn('OpMap("/m/node/0_surface/transmission") {', lines)
        self.assertIn('  ["transmission"] = bind(OpMap("/m/node/0_surface/transmission"), 1),', lines)

    def test_moonshine_graph_left_alone(self):
        self.assertFalse(any('/transmission")' in line for line in emitted(False)))


if __name__ == '__main__':
    unittest.main()

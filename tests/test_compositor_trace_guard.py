# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The compositor's image-tool path says plainly when a node has no step of its own (a Cryptomatte node not yet made
its matte picture), where it failed on a name it never set; the wiring test's compositor group
(tools/soak/trace_compositor.py) runs every node's settings and inputs through both paths."""
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import compositor  # noqa: E402


class Guard(unittest.TestCase):
    def test_a_cryptomatte_node_unlowered_is_named(self):
        graph = {'nodes': {'c': {'type': 'cryptomatte', 'parameters': {'category': 'object', 'matte': 'x'}, 'inputs': {}, 'position': [0, 0]},
                           'out': {'type': 'output', 'parameters': {}, 'inputs': {'image': 'c'}, 'position': [0, 0]}}, 'root': 'out'}
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError) as caught:
                compositor.jobs(graph, {'beauty': 'B.exr'}, {'beauty': 'beauty'}, folder)
        self.assertIn('cryptomatte', str(caught.exception))

    def test_the_wiring_group_is_there(self):
        self.assertTrue((ROOT / 'tools/soak/trace_compositor.py').is_file())


if __name__ == '__main__':
    unittest.main()

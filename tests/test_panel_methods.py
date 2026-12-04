# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The preview panel defines each method once: a second definition of a name replaces the first for every caller.
(2026-11-29: the timers' gate for Modo's commands was named _settled, which the panel already had with no argument;
the preview said "Render unavailable: _settled() missing 1 required positional argument: 'slot'".)"""
import ast
import collections
import unittest
from pathlib import Path

PANEL = Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python/moonray_modo/panel.py'


class PanelMethods(unittest.TestCase):
    def test_no_method_is_defined_twice(self):
        tree = ast.parse(PANEL.read_text(encoding='utf-8'))
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                names = collections.Counter(item.name for item in node.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)))
                twice = sorted(name for name, count in names.items() if count > 1)
                self.assertEqual(twice, [], '%s defines %s more than once' % (node.name, ', '.join(twice)))

    def test_the_command_gate_wraps_the_timers(self):
        text = PANEL.read_text(encoding='utf-8')
        self.assertIn('def _out_of_commands(self, slot):', text)
        self.assertIn('self.timer.timeout.connect(self._out_of_commands(self._live_tick))', text)


if __name__ == '__main__':
    unittest.main()

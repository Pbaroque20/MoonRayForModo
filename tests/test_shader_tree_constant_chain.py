# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Shader Tree -> MoonShine on a material of many stacked layers (the user, 2026-12-07: the mosquito scene's Material (3),
never finished). Working out whether a material's values are constant (shader_tree_transfer.evaluate) went over a node
again for every path to it: a stack whose layers each take the one below as background and as mask doubled with each
layer. Each node is now worked out once an evaluation; the answer is the same."""
import sys
import time
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for name in ('lx', 'lxu', 'lxifc', 'modo', 'lxu.command', 'lxu.select', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
from moonray_modo import shader_tree_transfer as stt  # noqa: E402


def stack(depth):
    """A chain of ModoTextureMap layers: each the one below as its background and its mask, a constant foreground."""
    found = {'/l0': ('ConstantColorMap', {'color_value': 'Rgb(0.5, 0.25, 0.125)'})}
    for k in range(1, depth + 1):
        below = 'bind(%s("/l%d"), 1)' % (found['/l%d' % (k - 1)][0], k - 1)
        found['/l%d' % k] = ('ModoTextureMap', {'mode': '0', 'blend': '0', 'background': below, 'mask': below,
                                                'foreground': 'Rgb(0.2, 0.4, 0.6)', 'opacity': '0.5'})
    return found


class ConstantChain(unittest.TestCase):
    def test_a_deep_stack_is_worked_out_quickly(self):
        found = stack(60)  # 2^60 paths without the memo
        began = time.perf_counter()
        colour = stt.evaluate(found, ('bind', '/l60', 1.0))
        self.assertLess(time.perf_counter() - began, 1.0)
        self.assertEqual(len(colour), 3)

    def test_the_answer_is_the_same_as_without_the_memo(self):
        found = stack(8)
        once = stt.evaluate(found, ('bind', '/l8', 1.0))

        def plain(name):  # the colour worked out directly, every path anew
            kind, a = found[name]
            if kind == 'ConstantColorMap':
                return [0.5, 0.25, 0.125]
            below = plain('/l%d' % (int(name[2:]) - 1))
            alpha = max(0.0, min(1.0, 0.5 * sum(below) / 3))
            return [x * (1 - alpha) + y * alpha for x, y in zip(below, [0.2, 0.4, 0.6])]
        for a, b in zip(once, plain('/l8')):
            self.assertAlmostEqual(a, b, places=6)

    def test_a_cycle_is_still_not_constant(self):
        found = {'/a': ('ModoTextureMap', {'mode': '0', 'blend': '0', 'background': 'bind(ModoTextureMap("/b"), 1)'}),
                 '/b': ('ModoTextureMap', {'mode': '0', 'blend': '0', 'background': 'bind(ModoTextureMap("/a"), 1)'})}
        with self.assertRaises(stt.NotConstant):
            stt.evaluate(found, ('bind', '/a', 1.0))


if __name__ == '__main__':
    unittest.main()

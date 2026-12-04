# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Enhance: Modo's EasyGrad reads what is beneath it as Modo weighs it: Rec. 601 luma on its linear values (Modo's own
render of the processing suite, 2026-12-02: linear red 0.72 lands at 0.23 on its gradient, blue 0.72 at 0.11, greys at
their own value). MoonRay's graph (which XPU2 draws) and MoonLightIPR's kernel use the same weights."""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit' / 'MoonRayForModo' / 'python'))
from moonray_modo import gradients  # noqa: E402


class EasyGradWeights(unittest.TestCase):
    def test_modo_weights(self):
        r, g, b = gradients.EASYGRAD_WEIGHTS
        self.assertAlmostEqual(r + g + b, 1.0, places=3)
        self.assertAlmostEqual(r * 0.718 + (g + b) * 0.02, 0.229, places=2)
        self.assertAlmostEqual(r * 0.02 + g * 0.047 + b * 0.718, 0.111, places=2)

    def test_graph_uses_them(self):
        made = []

        def node(kind, attributes):
            made.append((kind, attributes))
            return kind + str(len(made))
        data = {'input': 'lumiCol', 'luminance': True, 'positions': [0.0, 1.0], 'colors': [[0, 0, 0], [1, 1, 1]]}
        gradients.emit(data, {'lumiCol': 'beneath'}, node, lambda value: str(value))
        op = next(attributes for kind, attributes in made if kind == 'OpMap')
        self.assertEqual(op['op2'], str(gradients.EASYGRAD_WEIGHTS))

    def test_moonlightipr_kernel_uses_them(self):
        kernel = (ROOT / 'moonlightipr' / 'src' / 'device' / 'kernel.cu').read_text(encoding='utf-8')
        self.assertIn('0.299f * channel[layer.uvSlot].x + 0.587f * channel[layer.uvSlot].y + 0.114f * channel[layer.uvSlot].z', kernel)


if __name__ == '__main__':
    unittest.main()

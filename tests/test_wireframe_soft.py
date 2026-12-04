# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's Wireframe softened over its Transition Width in MoonRay (and XPU2, which draws MoonRay's graph): MoonRay's
WireframeMap is hard, so the line's share at a point is the mean of graph.WIRE_STEPS of them at widths stepped across
the soft band, as MoonLightIPR's kernel ramps it (Modo's render of the processing suite, 2026-12-02). No Modo."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import graph  # noqa: E402


class WireSoft(unittest.TestCase):
    def made(self, width, soft):
        nodes = []

        def node(kind, attributes):
            nodes.append((kind, attributes))
            return '%s%d' % (kind, len(nodes))
        graph.wire_share(width, soft, node, lambda v: '%g' % v, lambda v: str(v))
        return nodes

    def test_widths_step_across_the_band_inward(self):
        # Whole out to (1 - soft) of the reach, gone at the reach (Modo's render: Transition Width 0.25 darker than 0.5).
        nodes = self.made(0.02, 0.5)
        widths = [float(a['line_width']) * graph.WIRE_REACH for k, a in nodes if k == 'WireframeMap']
        self.assertEqual(len(widths), graph.WIRE_STEPS)
        self.assertAlmostEqual(min(widths), 0.02 * (1 - 0.5 + 0.5 * 0.5 / graph.WIRE_STEPS))
        self.assertAlmostEqual(max(widths), 0.02 * (1 - 0.5 / graph.WIRE_STEPS * 0.5))
        # At the default 0.5 the mean reach is 0.75 of the width, as matched to Modo before.
        self.assertAlmostEqual(sum(widths) / len(widths), 0.02 * 0.75)
        narrow = [float(a['line_width']) * graph.WIRE_REACH for k, a in self.made(0.02, 0.25) if k == 'WireframeMap']
        self.assertGreater(sum(narrow), sum(widths))

    def test_bias_and_gain_shape_the_share(self):
        source = (Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python/moonray_modo/graph.py').read_text(encoding='utf-8')
        self.assertIn("share=node('RemapMap',{'input':share,'midpoint_bias':number(wire['bias'])})", source)
        self.assertIn("share=node('ModoTextureMap',{'mode':'8','foreground':share,'distance':number(wire['gain'])})", source)
        kernel = (Path(__file__).resolve().parents[1] / 'moonlightipr/src/device/kernel.cu').read_text(encoding='utf-8')
        self.assertIn('const float t = gainCurve(biasCurve(1.0f - clamp((edge - (reach - soft)) / soft, 0.0f, 1.0f), layer.settings[2]),', kernel)
        # Defined before the wireframe reads them (NVRTC refuses a use before its definition).
        self.assertLess(kernel.index('ML_INLINE float biasCurve'), kernel.index('LAYER_WIREFRAME) {'))

    def test_mean_of_them(self):
        kind, last = self.made(0.02, 0.25)[-1]
        self.assertEqual((kind, last['operation'], last['op2']), ('OpMap', '2', str(1.0 / graph.WIRE_STEPS)))


if __name__ == '__main__':
    unittest.main()

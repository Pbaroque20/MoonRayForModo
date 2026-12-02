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

    def test_widths_step_across_the_band(self):
        nodes = self.made(0.02, 0.5)
        widths = [float(a['line_width']) for k, a in nodes if k == 'WireframeMap']
        self.assertEqual(len(widths), graph.WIRE_STEPS)
        self.assertAlmostEqual(min(widths), 0.02 * (1 - 0.5 + 0.5 / graph.WIRE_STEPS))
        self.assertAlmostEqual(max(widths), 0.02 * (1 + 0.5 - 0.5 / graph.WIRE_STEPS))
        self.assertAlmostEqual(sum(widths) / len(widths), 0.02)

    def test_mean_of_them(self):
        kind, last = self.made(0.02, 0.25)[-1]
        self.assertEqual((kind, last['operation'], last['op2']), ('OpMap', '2', str(1.0 / graph.WIRE_STEPS)))


if __name__ == '__main__':
    unittest.main()

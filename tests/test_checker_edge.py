"""The plugin's checker (ModoTextureMap mode 2) a hair past each edge, in every engine: a surface lying on an edge (a
floor at a whole square under a planar projection across it) reads one square everywhere. MoonRay's hit points fell
a few millionths either side of it and half the checker became diagonal hatching through glass (interactions soak,
2026-12-03), where XPU2 met the plane exactly."""
import math
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def square(u, v):
    return (math.floor(u * 2 + 1e-4) + math.floor(v * 2 + 1e-4)) & 1


class CheckerEdge(unittest.TestCase):
    def test_either_side_of_an_edge_reads_one_square(self):
        self.assertEqual(square(0.3, 1e-7), square(0.3, -1e-7))
        self.assertEqual(square(0.3, 0.5 + 2e-7), square(0.3, 0.5 - 2e-7))
        # A whole square away it still changes.
        self.assertNotEqual(square(0.3, 0.25), square(0.3, 0.75))

    def test_every_engine_has_the_same_tolerance(self):
        sources = {
            'native-port/maps/ModoTexture/ModoTextureMap.cc': 'floor(uv.x*2+1e-4f)',
            'native-port/maps/ModoTexture/ModoTextureMap.ispc': 'floor(x*2+1e-4f)',
            'xpu2/interactive/shade_mapnodes.h': 'floorf(x * 2 + 1e-4f)',
            'moonlightipr/src/device/kernel.cu': 'floorf(u * 2.0f + 1e-4f)',
        }
        for path, needle in sources.items():
            self.assertIn(needle, (ROOT / path).read_text(encoding='utf-8'), path)


if __name__ == '__main__':
    unittest.main()

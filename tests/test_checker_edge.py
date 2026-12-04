# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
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



class CheckerEdgeOnAverage(unittest.TestCase):
    """A Checker under a planar projection on a surface edge on to it (its normal at right angles to the axis) is the
    two colours' average, as Modo draws it (tools/probe_cl_checker_floor.py: a floor under a Z projection renders flat
    0.5; at 85 degrees the whole checker), in every engine."""

    def test_every_engine_averages_edge_on(self):
        projection = (ROOT / 'native-port/maps/ModoProjection/ModoProjectionMap.cc').read_text(encoding='utf-8')
        self.assertIn('if (std::fabs(n.z) <= 1e-4f * std::sqrt(n.x * n.x + n.y * n.y + n.z * n.z)) edgeOn = 1.0f;', projection)
        self.assertIn('tv.x * u + tv.y * v + tv.z, edgeOn);', projection)
        vector = (ROOT / 'native-port/maps/ModoProjection/ModoProjectionMap.ispc').read_text(encoding='utf-8')
        self.assertIn('edgeOn = 1.0f;', vector)
        texture = (ROOT / 'native-port/maps/ModoTexture/ModoTextureMap.cc').read_text(encoding='utf-8')
        self.assertIn('if(me->get(attrUseCoordinates)&&st.b>0.5f) value=0.5f;', texture)
        self.assertIn('if(getAttrUseCoordinates(me)&&st.b>0.5f) value=0.5f;',
                      (ROOT / 'native-port/maps/ModoTexture/ModoTextureMap.ispc').read_text(encoding='utf-8'))
        xpu2 = (ROOT / 'xpu2/interactive/shade_mapnodes.h').read_text(encoding='utf-8')
        self.assertIn('if (q.use_coordinates != 0 && c.z > 0.5f) value = 0.5f;', xpu2)
        kernel = (ROOT / 'moonlightipr/src/device/kernel.cu').read_text(encoding='utf-8')
        self.assertIn('vec(edgeOn ? 0.5f : pattern(layer, u, v))', kernel)


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay's RectLight Spread in MoonLightIPR (lights suite: MoonLightIPR 0.874 at every spread, MoonRay 0.39, 0.59,
0.87 at 0.1, 0.5, 1): the kit sends it as 90 degrees times it in a rect light's cone, the renderer turns it into the
tangent of MoonRay's pyramid, and the kernel shines a tent across it (RectLight.cc). No GPU here."""
import pathlib
import struct
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import entities, moonlightipr_scene  # noqa: E402

IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def cone(light):
    _, local = moonlightipr_scene.lights({'lights': [light]}, [])
    return struct.unpack_from('<I20fiI', local[0])[19]


def rect(**more):
    return dict({'kind': 'RectLight', 'identity': 'r', 'name': 'Rect', 'color': [1, 1, 1], 'intensity': 1.0, 'matrix': IDENTITY}, **more)


class RectSpread(unittest.TestCase):
    def test_cone_is_ninety_times_spread(self):
        self.assertAlmostEqual(cone(rect()), 90.0)
        self.assertAlmostEqual(cone(rect(spread=0.5)), 45.0)
        self.assertAlmostEqual(cone(rect(spread=0.1)), 9.0, places=4)

    def test_a_moonray_rect_light_keeps_its_spread(self):
        entity = {'class': 'RectLight', 'name': 'Rect', 'identity': 'e', 'matrix': IDENTITY, 'parameters': {'spread': 0.25}}
        preview = entities.preview({'camera': {'matrix': IDENTITY}, 'lights': [], 'environments': [], 'meshes': [],
                                    'entities': [entity]}, [])
        self.assertAlmostEqual(preview['lights'][0]['spread'], 0.25)

    def test_renderer_and_kernel(self):
        renderer = (ROOT / 'moonlightipr/src/renderer.cpp').read_text(encoding='utf-8')
        kernel = (ROOT / 'moonlightipr/src/device/kernel.cu').read_text(encoding='utf-8')
        self.assertIn('light.kind == Light::Rect && light.outerConeDegrees < 89.99f', renderer)
        self.assertEqual(kernel.count('radiance = radiance * rectSpread(light, p - onLight);'), 2)


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's render cache places its surfaces where they stand as the render camera's shutter opens, not at the time it
is read for, when the camera's Motion Blur is on (tools/probe_cl_tire_cache.py, probe_cl_tire_direct.py). The kit reads
the shutter's ends itself, so its blur fell half a shutter early and a turning tyre's frame stood where it was a moment
before (the user, 2026-12-17: "The labeling on the tires should be unreadable when downing the shutter speed").
evaluated.placed_at_time puts each surface back where its item stands at time."""
import math
import sys
import types
import unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import evaluated

FPS = 25.0


def turned(degrees, x=0.0, y=0.0, z=0.0):
    """A row-major matrix (row vectors) turning about X, then moved."""
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return [1, 0, 0, 0, 0, c, s, 0, 0, -s, c, 0, x, y, z, 1]


def angle(m):
    return round(math.degrees(math.atan2(m[6], m[5])), 6)


class Channel:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


class Camera:
    def __init__(self, blur, length, offset):
        self.values = {'motionBlur': blur, 'blurLen': length, 'blurOff': offset}

    def channel(self, name):
        return Channel(self.values[name])


def fake_modo(camera):
    scene = types.SimpleNamespace(renderCamera=camera, fps=FPS, item=lambda identity: identity)
    return types.SimpleNamespace(Scene=lambda: scene)


def wheel(item, time):
    """A wheel item turning 182 degrees a frame about X, its axle at (0, 0.5, 2)."""
    return turned(182 * time * FPS, 0, 0.5, 2)


class ShutterOpen(unittest.TestCase):
    def test_half_the_shutter_before_its_offset(self):
        with mock.patch.dict(sys.modules, {'modo': fake_modo(Camera(1, 0.5, 0.0))}):
            self.assertAlmostEqual((evaluated.shutter_open(10 / FPS) - 10 / FPS) * FPS, -0.25)
        with mock.patch.dict(sys.modules, {'modo': fake_modo(Camera(1, 1.0, 0.5))}):
            self.assertAlmostEqual(evaluated.shutter_open(10 / FPS), 10 / FPS)
        with mock.patch.dict(sys.modules, {'modo': fake_modo(Camera(1, 0.5, -0.25))}):
            self.assertAlmostEqual((evaluated.shutter_open(10 / FPS) - 10 / FPS) * FPS, -0.5)

    def test_the_time_itself_without_motion_blur(self):
        with mock.patch.dict(sys.modules, {'modo': fake_modo(Camera(0, 0.5, 0.0))}):
            self.assertEqual(evaluated.shutter_open(10 / FPS), 10 / FPS)


class PlacedAtTime(unittest.TestCase):
    def _read(self, camera, offset_in_item=None):
        time = 10 / FPS
        opened = (10 + camera.values['blurOff'] - camera.values['blurLen'] / 2) / FPS if camera.values['motionBlur'] else time
        local = offset_in_item or [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
        # As the cache gives it: the surface's own place in its item, then the item as the shutter opens.
        data = {'surfaces': [{'source_item': 'tyre', 'matrix': evaluated._product(local, wheel('tyre', opened))},
                             {'source_item': '', 'matrix': turned(5)}]}
        # The kit's host module needs Modo: one with world_matrix alone stands in for it.
        with mock.patch.dict(sys.modules, {'modo': fake_modo(camera), 'moonray_modo.host': types.SimpleNamespace(world_matrix=wheel)}):
            moved = evaluated.placed_at_time(data, time)
        return moved, data['surfaces']

    def test_a_turning_tyre_stands_where_it_does_at_the_frame(self):
        moved, surfaces = self._read(Camera(1, 0.5, 0.0))
        self.assertEqual(moved, 1)
        expected = wheel('tyre', 10 / FPS)
        for got, want in zip(surfaces[0]['matrix'], expected):
            self.assertAlmostEqual(got, want, places=9)
        # A surface with no item to ask is left as the cache gave it.
        self.assertEqual(surfaces[1]['matrix'], turned(5))

    def test_a_surface_placed_within_its_item_keeps_that_place(self):
        local = turned(30, 0.1, 0.2, 0.3)
        moved, surfaces = self._read(Camera(1, 1.0, 0.0), local)
        want = evaluated._product(local, wheel('tyre', 10 / FPS))
        for got, value in zip(surfaces[0]['matrix'], want):
            self.assertAlmostEqual(got, value, places=9)

    def test_nothing_moved_without_motion_blur(self):
        moved, surfaces = self._read(Camera(0, 0.5, 0.0))
        self.assertEqual(moved, 0)
        self.assertAlmostEqual(angle(surfaces[0]['matrix']), angle(wheel('tyre', 10 / FPS)))

    def test_the_inverse_undoes_a_turn_and_a_move(self):
        m = turned(73, 1, 2, 3)
        identity = evaluated._product(m, evaluated._inverse(m))
        for got, want in zip(identity, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]):
            self.assertAlmostEqual(got, want, places=12)


class Wired(unittest.TestCase):
    def test_every_render_cache_reading_is_put_back(self):
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/evaluated.py').read_text(encoding='utf-8')
        self.assertIn('try:placed_at_time(data,time)', source)
        cache = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/geometry_cache.py').read_text(encoding='utf-8')
        # A reading kept under the same time with another shutter is not taken.
        self.assertIn("('moment', round(shutter_open(time), 9))", cache)
        self.assertIn("watched.get('moment') == _moment(time)", cache)


if __name__ == '__main__':
    unittest.main()

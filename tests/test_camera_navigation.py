# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Camera Navigation in RT (the user, 2026-12-17; camera_navigation): an Alt drag in the preview moves the render camera
as a Modo viewport does. The camera's moves themselves (tumble about a point ahead, pan along its own axes, dolly down its
view), a parent's space undone (local_of), and the preview's switch (off by default) and its command. Placing the camera
in Modo through a parent and each rotation order is tools/probe_cl_camera_place.py's (exact to 1e-15)."""
import math
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import camera_navigation as nav  # noqa: E402

# A camera 4 units back on +z, 1 up, looking down -z.
CAMERA = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 1, 4, 1]


def rows(m):
    return [m[0:3], m[4:7], m[8:11], m[12:15]]


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


class Moves(unittest.TestCase):
    def assertOrthonormal(self, m):
        x, y, z, _ = rows(m)
        for a in (x, y, z):
            self.assertAlmostEqual(dot(a, a), 1.0, places=9)
        for a, b in ((x, y), (y, z), (x, z)):
            self.assertAlmostEqual(dot(a, b), 0.0, places=9)

    def test_tumble_keeps_the_pivot(self):
        pivot = [0.0, 1.0, 0.0]  # 4 ahead
        for yaw, pitch in ((30, 0), (0, -20), (75, 40), (-120, 10)):
            m = nav.tumbled(CAMERA, yaw, pitch, 4.0)
            self.assertOrthonormal(m)
            _, _, z, p = rows(m)
            ahead = [p[i] - z[i] * 4.0 for i in range(3)]
            for i in range(3):
                self.assertAlmostEqual(ahead[i], pivot[i], places=9)

    def test_tumble_yaw_turns_about_world_up(self):
        m = nav.tumbled(CAMERA, 90.0, 0.0, 4.0)
        _, y, _, p = rows(m)
        self.assertAlmostEqual(p[1], 1.0, places=9)  # height kept
        self.assertAlmostEqual(y[1], 1.0, places=9)  # still upright
        self.assertAlmostEqual(abs(p[0]), 4.0, places=9)

    def test_pan_and_dolly(self):
        m = nav.panned(CAMERA, 2.0, -1.0)
        self.assertEqual(rows(m)[3], [2.0, 0.0, 4.0])
        m = nav.dollied(CAMERA, 1.5)
        self.assertEqual(rows(m)[3], [0.0, 1.0, 2.5])
        self.assertEqual(rows(m)[:3], rows(CAMERA)[:3])

    def test_mouse_steps(self):
        right = nav.step(CAMERA, 'pan', 10, 0, 100, 4.0, math.radians(40))
        self.assertLess(rows(right)[3][0], 0.0)  # the camera moves left as the picture is dragged right
        forward = nav.step(CAMERA, 'dolly', 0, -10, 100, 4.0, math.radians(40))
        self.assertLess(rows(forward)[3][2], 4.0)  # dragging up moves in
        turned = nav.step(CAMERA, 'tumble', 10, 0, 100, 4.0, math.radians(40))
        self.assertNotEqual(turned, CAMERA)
        self.assertEqual(nav.step(CAMERA, 'other', 5, 5, 100, 4.0, 1.0), CAMERA)

    def test_local_of_undoes_a_parent(self):
        parent = [0, 0, -1, 0, 0, 1, 0, 0, 1, 0, 0, 0, 5, 0, 2, 1]  # turned 90 degrees about y, moved
        world = nav.tumbled(CAMERA, 25.0, 10.0, 4.0)
        local = nav.local_of(world, parent)
        back = [sum(local[4 * i + k] * parent[4 * k + j] for k in range(4)) for i in range(4) for j in range(4)]
        for a, b in zip(back, world):
            self.assertAlmostEqual(a, b, places=9)
        self.assertEqual(nav.local_of(world, None), world)


class Wiring(unittest.TestCase):
    def test_off_by_default_and_wired(self):
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/preferences.py').read_text(encoding='utf-8')
        self.assertIn("'rt_camera_navigation': (False, bool)", source)
        panel = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        self.assertIn("checkable(menu,'Camera Navigation in RT')", panel)
        self.assertIn("moonray.preview.placeCamera", panel)
        commands = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_commands.py').read_text(encoding='utf-8')
        self.assertIn("lx.bless(PlaceCamera, 'moonray.preview.placeCamera')", commands)


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR through a MoonRay camera item's Inside Out (SphericalCamera) and Zenith Mode (DomeMaster3DCamera): both
are the camera's ordinary rays through turned axes (entities.camera_view), so MoonLightIPR's kernel needs nothing new.
They fell back to the Modo camera before (soak cameras, 2026-12-01: frames s_inside_out, s_offset_radius, d_zenith; an
offset radius without Inside Out, which MoonRay ignores, fell back too). Each direction here is checked against
MoonRay's own formula (SphericalCamera.cc, DomeMaster3DCamera.cc) through the kernel's (kernel.cu cameraDirection)."""
import math
import pathlib
import sys
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
_lxu = types.ModuleType('lxu')
_lxu.utils = types.ModuleType('lxu.utils')
_stubs = {'lx': types.ModuleType('lx'), 'lxu': _lxu, 'lxu.utils': _lxu.utils, 'lxifc': types.ModuleType('lxifc'),
          'modo': types.ModuleType('modo')}
with mock.patch.dict(sys.modules, {name: module for name, module in _stubs.items() if name not in sys.modules}):
    from moonray_modo import entities  # noqa: E402

# A camera turned and moved: its rows are right, up and back (it looks down -back).
C, S = math.cos(0.7), math.sin(0.7)
PLACE = [C, 0, -S, 0, 0, 1, 0, 0, S, 0, C, 0, 2, 1.6, 5, 1]
MODO = {'identity': 'cam', 'matrix': PLACE, 'projection': 'persp', 'focal_mm': 50.0, 'film_mm': 36.0}


def kernel(view, sx, sy):
    """kernel.cu cameraDirection for a spherical camera: sx, sy from -1 to 1."""
    lens, m = view['projection_values'], view['matrix']
    right, up, forward = m[0:3], m[4:7], [-v for v in m[8:11]]
    lat = lens[0] * (0.5 * sy + 0.5) + lens[1]
    lon = lens[2] * (0.5 * sx + 0.5) + lens[3]
    return [r * math.cos(lat) * math.sin(lon) + u * math.sin(lat) + f * math.cos(lat) * math.cos(lon)
            for r, u, f in zip(right, up, forward)]


def world(local):
    return [sum(local[i] * PLACE[i * 4 + j] for i in range(3)) for j in range(3)]


class TurnedCameras(unittest.TestCase):
    def view(self, name, parameters):
        entity = {'class': name, 'parameters': dict(parameters, modo_render_camera=True), 'matrix': PLACE}
        notes = []
        return entities.camera_view(MODO, entity, PLACE, notes.append), notes

    def test_inside_out_is_each_ray_the_other_way(self):
        plain, _ = self.view('SphericalCamera', {})
        inside, notes = self.view('SphericalCamera', {'inside_out': True})
        self.assertIsNotNone(inside)
        self.assertEqual(inside['matrix'][12:15], PLACE[12:15])   # from the same place
        for sx in (-.9, -.3, 0.0, .4, .8):
            for sy in (-.7, 0.0, .5):
                for a, b in zip(kernel(inside, sx, sy), kernel(plain, sx, sy)):
                    self.assertAlmostEqual(a, -b, places=6)

    def test_an_offset_radius_without_inside_out_changes_nothing(self):
        # MoonRay reads it with Inside Out alone.
        plain, _ = self.view('SphericalCamera', {})
        offset, _ = self.view('SphericalCamera', {'offset_radius': 1.0})
        self.assertEqual(offset['projection_values'], plain['projection_values'])
        self.assertEqual(offset['matrix'], plain['matrix'])

    def test_inside_out_with_an_offset_radius_is_drawn(self):
        # Each ray starts off the middle and is turned back, which MoonLightIPR's camera does since scene form 'i'
        # (2026-12-07; before it, the Modo camera was drawn with a notice): the view is not turned, its radius given.
        view, _ = self.view('SphericalCamera', {'inside_out': True, 'offset_radius': 1.0})
        self.assertIsNotNone(view)
        self.assertEqual(view.get('inside_out_radius'), 1.0)

    def test_zenith_mode_is_moonrays_zenith(self):
        across, up = 240.0, 150.0
        view, _ = self.view('DomeMaster3DCamera', {'zenith_mode': True, 'FOV_horizontal_angle': across, 'FOV_vertical_angle': up})
        self.assertIsNotNone(view)
        for x in (-.9, -.2, 0.0, .5, .95):
            for y in (-.8, 0.0, .6):
                # DomeMaster3DCamera: phi = x * H / 2, theta = pi / 2 - y * V / 2, (sin phi sin theta, -cos phi sin theta, -cos theta).
                phi, theta = x * math.radians(across) / 2, math.pi / 2 - y * math.radians(up) / 2
                moonray = world([math.sin(phi) * math.sin(theta), -math.cos(phi) * math.sin(theta), -math.cos(theta)])
                for a, b in zip(kernel(view, x, y), moonray):
                    self.assertAlmostEqual(a, b, places=6)

    def test_the_dome_without_zenith_mode_is_as_before(self):
        across, up = 180.0, 180.0
        view, _ = self.view('DomeMaster3DCamera', {'FOV_horizontal_angle': across, 'FOV_vertical_angle': up})
        self.assertEqual(view['matrix'][:12], [float(v) for v in PLACE[:12]])
        for x in (-.5, .3):
            for y in (-.4, .7):
                phi, theta = x * math.radians(across) / 2, y * math.radians(up) / 2
                moonray = world([math.sin(phi) * math.cos(theta), math.sin(theta), -math.cos(phi) * math.cos(theta)])
                for a, b in zip(kernel(view, x, y), moonray):
                    self.assertAlmostEqual(a, b, places=6)


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Fit to Camera (entities.curtain_fit, lxserv/moonray_volume_fit.py; the user, 2026-12-14: "a button to set the size of
the volume to fit in a camera's frame"): a rain, fog or ice curtain sized to the render camera's frame where it stands."""
import math
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import entities  # noqa: E402
from moonray_modo.backplate import inverse, transform, turn  # noqa: E402

# A camera at the origin looking down -Z, its frame half as wide as it is far (36 mm film, 36 mm lens), the picture
# twice as wide as high: at 100 the frame is 100 by 50.
CAMERA = {'matrix': list(entities.IDENTITY), 'projection': 'persp', 'focal_mm': 36.0, 'film_mm': 36.0,
          'film_offset': [0.0, 0.0], 'pixel_aspect': 1.0}
ASPECT = 2.0


def placed(x, y, z, turn_y=0.0, scale=(1.0, 1.0, 1.0)):
    """A Modo matrix (rows: axes, then the place): scaled, turned about Y, then placed."""
    c, s = math.cos(turn_y), math.sin(turn_y)
    sx, sy, sz = scale
    return [c * sx, 0, -s * sx, 0, 0, sy, 0, 0, s * sz, 0, c * sz, 0, x, y, z, 1]


def present():
    """The curtain volumes this kit has: dwRainVolume, and dwFogVolume and dwIceCloud with Atmospherics (0.6.4)."""
    return [name for name in entities.CURTAINS if name in entities.catalog()]


def hits(matrix, camera, aspect):
    """Where the frame's corner rays cross the curtain's middle plane, in its own frame."""
    from moonray_modo.backplate import card
    to_local = inverse(matrix)
    near, _, _ = card(camera, aspect, 0.0)
    far, _, _ = card(camera, aspect, 1.0)
    out = []
    for a, b in zip(near, far):
        o, d = transform(to_local, a), turn(to_local, [b[k] - a[k] for k in range(3)])
        t = -o[2] / d[2]
        out.append((o[0] + t * d[0], o[1] + t * d[1]))
    return out


class Fit(unittest.TestCase):
    def test_a_curtain_facing_the_camera_takes_the_frame(self):
        where, size = entities.curtain_fit(placed(0, 0, -100), [2000, 1000, 200], CAMERA, ASPECT)
        self.assertEqual([round(v, 9) for v in where], [0.0, 0.0, -100.0])
        self.assertEqual([round(v, 9) for v in size], [100.0, 50.0, 200.0])  # its depth kept

    def test_an_off_centre_curtain_slides_into_the_frame(self):
        # Off to the side and up, at the same distance: slid back to the middle of the view, not grown.
        where, size = entities.curtain_fit(placed(30, 10, -100), [10, 10, 4], CAMERA, ASPECT)
        self.assertEqual([round(v, 9) for v in where], [0.0, 0.0, -100.0])
        self.assertEqual([round(v, 9) for v in size], [100.0, 50.0, 4.0])

    def test_a_turned_curtain_covers_the_frame_edge_to_edge(self):
        matrix = placed(-40, 5, -300, turn_y=math.radians(35))
        where, size = entities.curtain_fit(matrix, [1, 1, 7], CAMERA, ASPECT)
        fitted = list(matrix[:12]) + list(where) + [1]
        corners = hits(fitted, CAMERA, ASPECT)
        xs, ys = [c[0] for c in corners], [c[1] for c in corners]
        # Its sides on the outermost corners: every corner of the frame on the curtain, none of it beyond the frame.
        self.assertAlmostEqual(max(xs), size[0] / 2, places=6)
        self.assertAlmostEqual(min(xs), -size[0] / 2, places=6)
        self.assertAlmostEqual(max(ys), size[1] / 2, places=6)
        self.assertAlmostEqual(min(ys), -size[1] / 2, places=6)
        self.assertEqual(size[2], 7.0)
        # Slid within its own plane: its distance along its own Z unchanged.
        self.assertAlmostEqual(transform(inverse(matrix), where)[2], 0.0, places=6)

    def test_a_scaled_curtain_is_sized_in_its_own_units(self):
        # Scaled twice along X: half the size makes the same width in the world.
        _, size = entities.curtain_fit(placed(0, 0, -100, scale=(2.0, 1.0, 1.0)), [1, 1, 1], CAMERA, ASPECT)
        self.assertEqual([round(v, 9) for v in size[:2]], [50.0, 50.0])

    def test_an_orthographic_camera_fits_its_width(self):
        ortho = dict(CAMERA, projection='ortho', ortho_width=40.0)
        where, size = entities.curtain_fit(placed(3, 0, -100), [1, 1, 1], ortho, ASPECT)
        self.assertEqual([round(v, 9) for v in size[:2]], [40.0, 20.0])
        self.assertEqual([round(v, 9) for v in where], [0.0, 0.0, -100.0])

    def test_the_film_offset_moves_the_frame(self):
        # Film shifted right by a tenth of the film: the frame's middle moves right by a tenth of its width at 100.
        shifted = dict(CAMERA, film_offset=[3.6, 0.0])
        where, size = entities.curtain_fit(placed(0, 0, -100), [1, 1, 1], shifted, ASPECT)
        self.assertEqual([round(v, 9) for v in size[:2]], [100.0, 50.0])
        self.assertAlmostEqual(where[0], 10.0, places=9)

    def test_a_curtain_behind_or_edge_on_is_left_alone(self):
        self.assertIsNone(entities.curtain_fit(placed(0, 0, 100), [1, 1, 1], CAMERA, ASPECT))
        # Edge-on: its plane holds the view's axis, so the frame's corners meet it on both sides of the camera.
        self.assertIsNone(entities.curtain_fit(placed(0, 0, -100, turn_y=math.radians(90)), [1, 1, 1], CAMERA, ASPECT))

    def test_every_curtain_volume_is_sized(self):
        # dwRainVolume's always (0.6.3.4); dwFogVolume's and dwIceCloud's where Atmospherics are in (0.6.4).
        self.assertIn('RainVolume', present())
        for name in present():
            self.assertIn('modo_size', entities.catalog()[name]['attributes'], name)


class Wiring(unittest.TestCase):
    def test_the_button_follows_each_curtain_size(self):
        form = (ROOT / 'kit/MoonRayForModo/entities.cfg').read_text(encoding='utf-8')
        self.assertEqual(form.count('<list type="Control" val="cmd moonray.volume.fitCamera">'), len(present()))
        for name in present():
            size = form.index('$%smodo_size ?">' % entities.CHANNEL_PREFIX, form.index('moonray.%s$' % name))
            self.assertLess(form.index('cmd moonray.volume.fitCamera', size) - size, 600, name)

    def test_the_command_fits_the_selected_curtains_in_one_undo(self):
        command = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_volume_fit.py').read_text(encoding='utf-8')
        self.assertIn("lx.bless(Fit, 'moonray.volume.fitCamera')", command)
        self.assertIn('lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO', command)
        self.assertIn('entities.class_of(item) in entities.CURTAINS', command)
        # The camera the renderers render through, framed as the reading frames it.
        self.assertIn('host.rendered_view(scene)', command)
        host = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/host.py').read_text(encoding='utf-8')
        self.assertIn('def rendered_view(scene):', host)
        self.assertIn('camera = rendered_camera(scene)', host[host.index('def rendered_view(scene):'):])


if __name__ == '__main__':
    unittest.main()

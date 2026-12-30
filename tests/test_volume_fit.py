# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Fit to Camera (entities.curtain_fit, lxserv/moonray_volume_fit.py): a rain, fog or ice curtain brought before the
render camera, facing it and filling its frame, wherever it stood (the user, 2026-12-14: "a button to set the size of the
volume to fit in a camera's frame"; 2026-12-26: "the curtain itself should just position itself to where the user already
has the camera oriented")."""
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


def camera_at(x, y, z, turn_y=0.0, pitch=0.0, roll=0.0, scale=1.0):
    """CAMERA rolled, pitched up and turned (radians), then placed."""
    def times(a, b):
        return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    cz, sz, cx, sx, cy, sy = (f(v) for v in (roll, pitch, turn_y) for f in (math.cos, math.sin))
    axes = times(times([[cz, sz, 0], [-sz, cz, 0], [0, 0, 1]], [[1, 0, 0], [0, cx, sx], [0, -sx, cx]]), [[cy, 0, -sy], [0, 1, 0], [sy, 0, cy]])
    return dict(CAMERA, matrix=[v * scale for v in axes[0]] + [0] + [v * scale for v in axes[1]] + [0] + [v * scale for v in axes[2]] + [0, x, y, z, 1])


def hits(matrix, camera, aspect):
    """Where the frame's corner rays cross the curtain's middle plane, in its own frame; ahead of the camera, all four."""
    from moonray_modo.backplate import card
    to_local = inverse(matrix)
    near, _, _ = card(camera, aspect, 0.0)
    far, _, _ = card(camera, aspect, 1.0)
    out = []
    for a, b in zip(near, far):
        o, d = transform(to_local, a), turn(to_local, [b[k] - a[k] for k in range(3)])
        t = -o[2] / d[2]
        assert t > 0
        out.append((o[0] + t * d[0], o[1] + t * d[1]))
    return out


def deep(matrix, camera):
    """How far before the camera the curtain's middle is, along the view."""
    m = camera['matrix']
    length = math.sqrt(sum(v * v for v in m[8:11]))
    return -sum((matrix[12 + k] - m[12 + k]) * m[8 + k] for k in range(3)) / length


class Fit(unittest.TestCase):
    def fills(self, matrix, size, camera, aspect=ASPECT):
        """The curtain's four corners are the frame's, and its near face looks at the camera."""
        for (x, y), (right, up) in zip(hits(matrix, camera, aspect), ((-1, -1), (1, -1), (1, 1), (-1, 1))):
            self.assertAlmostEqual(x, right * size[0] / 2, places=6)
            self.assertAlmostEqual(y, up * size[1] / 2, places=6)
        self.assertGreater(sum(matrix[8 + k] * camera['matrix'][8 + k] for k in range(3)), 0.0)

    def test_a_curtain_facing_the_camera_takes_the_frame(self):
        matrix, size = entities.curtain_fit(placed(0, 0, -100), [2000, 1000, 20], CAMERA, ASPECT)
        self.assertEqual([round(v, 9) for v in matrix], placed(0, 0, -100))
        self.assertEqual([round(v, 9) for v in size], [100.0, 50.0, 20.0])  # its depth kept

    def test_an_off_centre_curtain_comes_to_the_middle(self):
        # Off to the side and up, as deep in the view: brought to the middle of it, not grown.
        matrix, size = entities.curtain_fit(placed(30, 10, -100), [10, 10, 4], CAMERA, ASPECT)
        self.assertEqual([round(v, 9) for v in matrix], placed(0, 0, -100))
        self.assertEqual([round(v, 9) for v in size], [100.0, 50.0, 4.0])

    def test_it_faces_the_camera_however_it_was_turned(self):
        # Edge-on and turned away among them: the camera is asked for nothing (it was told to turn, until 2026-12-26).
        for degrees in (35, 90, 150, 180, -90):
            matrix, size = entities.curtain_fit(placed(-40, 5, -300, turn_y=math.radians(degrees)), [1, 1, 7], CAMERA, ASPECT)
            self.assertEqual([round(v, 9) for v in matrix], placed(0, 0, -300), degrees)
            self.assertEqual([round(v, 9) for v in size], [300.0, 150.0, 7.0], degrees)

    def test_a_curtain_out_of_the_view_comes_into_it_as_far_away(self):
        for x, y, z in ((0, 0, 100), (100, 0, 0), (60, 0, 80), (0, -100, 0), (-99, 0, -math.sqrt(10000 - 99 ** 2))):
            matrix, size = entities.curtain_fit(placed(x, y, z), [1, 1, 1], CAMERA, ASPECT)
            self.assertEqual([round(v, 6) for v in matrix], placed(0, 0, -100), (x, y, z))
            self.assertEqual([round(v, 6) for v in size], [100.0, 50.0, 1.0], (x, y, z))

    def test_it_goes_where_the_camera_looks(self):
        # Up, down, tilted, straight down, and of a scale: always the frame, corner for corner, and square to the view.
        for camera in (camera_at(5, 2, 9, math.radians(140), math.radians(25)), camera_at(-3, 40, 0, 0.3, math.radians(-90)),
                       camera_at(1, 1, 1, -2.0, -0.4, math.radians(20)), camera_at(0, 0, 0, 1.0, 0.2, 0.0, scale=3.0)):
            for curtain in (placed(400, 30, -900, 0.7), placed(-20, 0, 700, 1.5), placed(5, 2, 9)):
                matrix, size = entities.curtain_fit(curtain, [2000, 1000, 200], camera, ASPECT)
                self.fills(matrix, size, camera)
                self.assertEqual(size[2], 200.0)
                self.assertGreaterEqual(deep(matrix, camera), 101.0 - 1e-9)

    def test_the_camera_never_stands_in_it(self):
        # A fog bank about the camera: before it, its near face just ahead.
        matrix, size = entities.curtain_fit(placed(0, 0, -5), [2000, 50, 200], CAMERA, ASPECT)
        self.assertAlmostEqual(deep(matrix, CAMERA), 101.0, places=9)
        self.fills(matrix, size, CAMERA)
        # Its depth is in its own units: three times as deep in the world where it is scaled so.
        matrix, _ = entities.curtain_fit(placed(0, 0, 0, scale=(1.0, 1.0, 3.0)), [1, 1, 200], CAMERA, ASPECT)
        self.assertAlmostEqual(deep(matrix, CAMERA), 303.0, places=9)

    def test_a_scaled_curtain_is_sized_in_its_own_units(self):
        # Scaled twice along X: half the size makes the same width in the world, and the scale stays.
        matrix, size = entities.curtain_fit(placed(0, 0, -100, turn_y=0.4, scale=(2.0, 1.0, 1.0)), [1, 1, 1], CAMERA, ASPECT)
        self.assertEqual([round(v, 9) for v in size[:2]], [50.0, 50.0])
        self.assertEqual([round(v, 9) for v in matrix], placed(0, 0, -100, scale=(2.0, 1.0, 1.0)))

    def test_an_orthographic_camera_fits_its_width(self):
        ortho = dict(CAMERA, projection='ortho', ortho_width=40.0)
        for curtain in (placed(3, 0, -100), placed(0, 0, 100, 1.0)):
            matrix, size = entities.curtain_fit(curtain, [1, 1, 1], ortho, ASPECT)
            self.assertEqual([round(v, 9) for v in size[:2]], [40.0, 20.0])
            self.assertEqual([round(v, 9) for v in matrix], placed(0, 0, -100))

    def test_the_film_offset_moves_the_frame(self):
        # Film shifted right by a tenth of the film: the frame's middle moves right by a tenth of its width at 100.
        shifted = dict(CAMERA, film_offset=[3.6, 0.0])
        matrix, size = entities.curtain_fit(placed(0, 0, -100), [1, 1, 1], shifted, ASPECT)
        self.assertEqual([round(v, 9) for v in size[:2]], [100.0, 50.0])
        self.assertAlmostEqual(matrix[12], 10.0, places=9)

    def test_fitting_again_changes_nothing(self):
        # From in front, from behind and from around the camera, a film shifted far among the cameras.
        cameras = [CAMERA, camera_at(5, 2, 9, 2.0, 0.5, 0.3), dict(camera_at(1, 0, 0, 0.4), film_offset=[90.0, -20.0]),
                   dict(camera_at(0, 3, 0, 0.1, -0.7), projection='ortho', ortho_width=12.0)]
        for camera in cameras:
            for curtain in (placed(30, 10, -100, 0.5), placed(0, 0, 900), placed(1, 0, 0)):
                first, size = entities.curtain_fit(curtain, [10, 10, 40], camera, ASPECT)
                again, same = entities.curtain_fit(first, size, camera, ASPECT)
                for a, b in zip(first + size, again + same):
                    self.assertAlmostEqual(a, b, places=6)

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
        # It tells nobody how to turn the camera: its only message is for a scene without one to fit to.
        self.assertEqual(command.count('editor_style.say('), 1)
        self.assertIn('needs a perspective or orthographic render camera', command)
        # The camera the renderers render through, framed as the reading frames it.
        self.assertIn('host.rendered_view(modo.Scene())', command)
        host = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/host.py').read_text(encoding='utf-8')
        self.assertIn('def rendered_view(scene):', host)
        self.assertIn('camera = rendered_camera(scene)', host[host.index('def rendered_view(scene):'):])


if __name__ == '__main__':
    unittest.main()

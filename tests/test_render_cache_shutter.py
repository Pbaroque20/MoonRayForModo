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


class RotationBlur(unittest.TestCase):
    """A mesh turning while the shutter is open is written for MoonRay's rotation motion blur, so its points follow the
    arc: blended in a straight line, a wheel shrank toward its middle halfway through the shutter."""
    def test_a_turning_mesh_follows_the_arc(self):
        from moonray_modo import rdla
        self.assertTrue(rdla.turns_in_shutter({'matrix': turned(0), 'matrix_close': turned(91)}))

    def test_a_mesh_that_only_moves_or_stands_still_is_left_as_it_was(self):
        from moonray_modo import rdla
        self.assertFalse(rdla.turns_in_shutter({'matrix': turned(10, 0, 0, 0), 'matrix_close': turned(10, 5, 1, 2)}))
        self.assertFalse(rdla.turns_in_shutter({'matrix': turned(10)}))

    def test_it_is_written_on_the_mesh(self):
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/rdla.py').read_text(encoding='utf-8')
        self.assertIn('*rotation_lines(mesh, scene),', source)


class CameraControls(unittest.TestCase):
    """Every camera's Rotation Motion Blur and Rotation Motion Keys (camera_motion; the user, 2026-12-17: "XPU
    use_rotation_motion_blur flag should be available in the kit and the user can set the number of keys")."""
    def test_defaults_and_bounds(self):
        from moonray_modo import camera_motion
        self.assertEqual(camera_motion.values({}), {'rotation_blur': True, 'rotation_keys': 16})
        self.assertEqual(camera_motion.values({'rotation_keys': 1000})['rotation_keys'], 129)
        self.assertEqual(camera_motion.values({'rotation_keys': 0})['rotation_keys'], 2)
        self.assertFalse(camera_motion.values({'rotation_blur': False})['rotation_blur'])

    def test_the_mesh_takes_the_cameras_keys(self):
        from moonray_modo import rdla
        mesh = {'matrix': turned(0), 'matrix_close': turned(91)}
        self.assertEqual(rdla.rotation_lines(mesh, {'camera': {'rotation_keys': 40}}),
                         ['    ["use_rotation_motion_blur"] = true,', '    ["curved_motion_blur_sample_count"] = 40,'])
        # The defaults where the camera says nothing (a scene read by an older kit).
        self.assertIn('    ["curved_motion_blur_sample_count"] = 16,', rdla.rotation_lines(mesh, {}))

    def test_switched_off_on_the_camera_the_mesh_blurs_as_before(self):
        from moonray_modo import rdla
        mesh = {'matrix': turned(0), 'matrix_close': turned(91)}
        self.assertEqual(rdla.rotation_lines(mesh, {'camera': {'rotation_blur': False}}), [])

    def test_every_camera_shows_them(self):
        layout = (ROOT / 'kit/MoonRayForModo/layout.cfg').read_text(encoding='utf-8')
        self.assertIn('<atom type="FilterCommand">moonray.camera.filter</atom>', layout)
        for name in ('rotation_blur', 'rotation_keys'):
            self.assertIn('cmd moonray.camera.%s ?' % name, layout)
        commands = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_commands.py').read_text(encoding='utf-8')
        self.assertIn("lx.bless(camera_command('rotation_keys'), 'moonray.camera.rotation_keys')", commands)
        host = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/host.py').read_text(encoding='utf-8')
        self.assertEqual(host.count('_camera_motion('), 3)


class XpuOverride(unittest.TestCase):
    """The Source Override "Rotation motion keys" is MoonRay XPU's alone: on, MoonRay XPU takes the camera's keys and the
    camera's MoonRay XPU Standard Keys line is greyed out; XPU2 and MoonLightIPR follow the camera natively."""
    def test_the_render_hands_moonray_xpu_the_cameras_keys_only_with_the_override(self):
        from moonray_modo import native
        with mock.patch.object(native, 'rotation_keys', return_value=True):
            self.assertEqual(native.rotation_keys_value({'camera': {'rotation_keys': 24}}), '24')
            self.assertEqual(native.rotation_keys_value({}), '16')
        with mock.patch.object(native, 'rotation_keys', return_value=False):
            self.assertEqual(native.rotation_keys_value({'camera': {'rotation_keys': 24}}), '0')

    def test_the_standard_line_is_greyed_while_the_override_is_on(self):
        commands = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_commands.py').read_text(encoding='utf-8')
        self.assertIn('return bool(camera_motion.selected_cameras()) and not native.rotation_keys()', commands)
        layout = (ROOT / 'kit/MoonRayForModo/layout.cfg').read_text(encoding='utf-8')
        self.assertIn('cmd moonray.camera.xpu_standard_keys ?', layout)

    def test_the_port_reads_the_count(self):
        port = (ROOT / 'patches/native-windows/features/rotation-keys.patch').read_text(encoding='utf-8')
        self.assertIn('+        const char *value = std::getenv("MOONRAY_MODO_ROTATION_KEYS");', port)
        self.assertIn('+        return asked >= 2 && asked <= sMaxMotionKeys ? asked : sNumMotionKeys;', port)


class TurnAxis(unittest.TestCase):
    """A turning part turns about the turn's own axis, not its origin (Source Override "Rotation blur about the turn's
    axis", tools/port_rotation_axis.py, XPU2's turnAxis): a rim modelled with its origin off the axle flew off its tyre."""
    def test_moonray_and_xpu2_are_patched_the_same_way(self):
        port = (ROOT / 'patches/native-windows/features/rotation-axis.patch').read_text(encoding='utf-8')
        xpu2 = (ROOT / 'xpu2/interactive/cpu_scene.h').read_text(encoding='utf-8')
        for text in (port, xpu2):
            self.assertIn('MOONRAY_MODO_ROTATION_AXIS', text)
            self.assertIn('1e-7', text)
        self.assertIn('return turnedAt(c0,c1,turnAxis(item.sample[0],item.sample[1])', xpu2)
        self.assertIn('const sm::Xform3f p2r=turning?turnedAt(c0,c1,axis,t):', xpu2)

    def test_the_kit_starts_the_renderers_with_it(self):
        native = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/native.py').read_text(encoding='utf-8')
        self.assertIn("env['MOONRAY_MODO_ROTATION_AXIS'] = '1' if rotation_axis() else '0'", native)
        self.assertIn('rotation_keys(), rotation_axis())', native)
        cfg = (ROOT / 'kit/MoonRayForModo/preferences.cfg').read_text(encoding='utf-8')
        self.assertIn('cmd moonray.pref.rotationAxis ?', cfg)
        self.assertIn('cmd moonray.pref.rotationKeys ?', cfg)


class FeaturePatches(unittest.TestCase):
    """MoonRay's source changes for rotation blur are patch files of their own, not edits made by a script (the user,
    2026-12-18: "they should be patches"), each named in features/series.json with its repository and switch, after
    the patches split from the older port scripts."""
    def test_each_is_a_patch_in_the_series(self):
        import json
        features = ROOT / 'patches/native-windows/features'
        series = json.loads((features / 'series.json').read_text(encoding='utf-8'))['patches']
        # The rotation patches, after every patch split from the port scripts; other changes' own patches may follow
        # (the AVX2 and XPU preview patches, 2026-12-19).
        names = [entry['patch'] for entry in series]
        own = [entry for entry in series if entry['patch'] in ('rotation-axis.patch', 'rotation-keys.patch')]
        self.assertEqual([entry['patch'] for entry in own], ['rotation-axis.patch', 'rotation-keys.patch'])
        last_split = max(i for i, entry in enumerate(series) if entry.get('split'))
        self.assertGreater(names.index('rotation-axis.patch'), last_split)
        self.assertFalse(any(entry.get('split') for entry in own))
        for entry in own:
            text = (features / entry['patch']).read_text(encoding='utf-8')
            self.assertTrue(text.startswith('diff --git a/lib/rendering/'), entry['patch'])
            self.assertIn(entry['switch'], text)
        self.assertFalse((ROOT / 'tools/port_rotation_axis.py').exists())
        self.assertFalse((ROOT / 'tools/port_rotation_keys.py').exists())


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

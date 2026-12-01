"""MoonRay's render and camera settings MoonLightIPR follows since scene form 'g': the frame's noise (lock_frame_noise),
the pixel filter, texture blur, presence threshold, shadows, subsurface samples, Lights Seen by the Camera, Clamp From
Bounce, a camera's pixel aspect ratio, a MoonRay camera item's clipping planes and a DomeMaster3D camera's stereo eye.
Run outside Modo; no GPU needed."""
import math
import pathlib
import struct
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import entities, moonlightipr_scene, scene_settings  # noqa: E402

IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 1, 5, 1]


def scene(camera=None, **settings):
    return {'camera': dict({'matrix': IDENTITY, 'focal_mm': 50.0, 'film_mm': 36.0}, **(camera or {})),
            'materials': {'': {'color': [.5, .5, .5], 'roughness': .6}},
            'meshes': [{'name': 'Quad', 'identity': 'quad', 'vertices': [[-1, 0, -1], [1, 0, -1], [1, 0, 1], [-1, 0, 1]],
                        'faces': [[0, 3, 2, 1]]}],
            'lights': [], 'environments': [], 'render_settings': settings}


def read(payload):
    """The header's numbers this test looks at, by the form 'g' layout (scene_loader.cpp)."""
    at = 4
    numbers = struct.unpack_from('<9I', payload, at)
    at += 36
    clamp = struct.unpack_from('<fIIf', payload, at)
    at += 16 + 12 + 36
    pose = struct.unpack_from('<10f', payload, at)
    at += 40 + 16
    projection = struct.unpack_from('<I4f', payload, at)
    at += 20 + 20 + 8 + 8
    clip = struct.unpack_from('<4f', payload, at)
    at += 16
    rendering = struct.unpack_from('<IIfffII', payload, at)
    return {'depths': numbers[2:7], 'clamp_depth': clamp[1], 'fov': pose[9], 'projection': projection, 'clip': clip,
            'noise': rendering[0], 'filter': rendering[1:3], 'blur': rendering[3], 'threshold': rendering[4],
            'shadowing': rendering[5], 'bssrdf': rendering[6]}


def packed(held):
    return read(moonlightipr_scene.pack(held, 320, 180, 0.0)[0])


class FormG(unittest.TestCase):
    def test_the_mark_is_g_in_kit_and_session(self):
        self.assertEqual(moonlightipr_scene.pack(scene(), 320, 180)[0][:4], b'MLSg')
        loader = (ROOT / 'moonlightipr/session/scene_loader.cpp').read_text(encoding='utf-8')
        self.assertIn('0x67534c4d', loader)

    def test_each_frame_has_its_own_noise_unless_locked(self):
        a, b = packed(dict(scene(), frame=1)), packed(dict(scene(), frame=2))
        self.assertNotEqual(a['noise'], b['noise'])
        self.assertNotEqual(a['noise'], 0)
        # MoonRay's getInitialSeed: (frame + 8429) x (2 (1193047 + eye + 6037) + 1), 32 bits.
        self.assertEqual(a['noise'], ((1 + 8429) * (2 * (1193047 + 6037) + 1)) & 0xffffffff)
        locked = [packed(dict(scene(lock_frame_noise=1), frame=f))['noise'] for f in (1, 2)]
        self.assertEqual(locked, [0, 0])

    def test_path_settings(self):
        values = packed(scene(pixel_filter=5, pixel_filter_width=2.0, texture_blur=0.2, presence_threshold=0.3,
                              enable_shadowing=0, bssrdf_samples=4))
        self.assertEqual(values['filter'], (5, 2.0))
        self.assertAlmostEqual(values['blur'], 0.2, places=6)
        self.assertAlmostEqual(values['threshold'], 0.3, places=6)
        self.assertEqual((values['shadowing'], values['bssrdf']), (0, 4))
        defaults = packed(scene())
        self.assertEqual(defaults['filter'], (1, 3.0))     # MoonRay's own: cubic B-spline, 3 pixels
        self.assertEqual((defaults['shadowing'], defaults['bssrdf']), (1, 2))

    def test_mirror_depth_reaches_the_session(self):
        self.assertEqual(packed(scene(max_mirror_depth=0))['depths'][4], 0)
        self.assertEqual(packed(scene(max_mirror_depth=8, max_depth=8))['depths'], (8, 2, 2, 1, 8))

    def test_clamp_from_bounce_follows_moonray_until_set(self):
        self.assertEqual(packed(scene(sample_clamping_depth=0))['clamp_depth'], 0)
        self.assertEqual(packed(dict(scene(sample_clamping_depth=0), _moonlightipr_clamp_depth=2))['clamp_depth'], 2)
        self.assertEqual(scene_settings.complete({'render': {'sample_clamping_depth': 0}})['moonlightipr']['clamp_depth'], 0)
        self.assertEqual(scene_settings.complete({'render': {'sample_clamping_depth': 0},
                                                  'moonlightipr': {'clamp_depth': 3}})['moonlightipr']['clamp_depth'], 3)

    def test_pixel_aspect(self):
        plain, tall = packed(scene()), packed(scene({'pixel_aspect': 1.5}))
        # The field of view's height over the pixel aspect ratio, as MoonRay's window.
        self.assertAlmostEqual(math.tan(math.radians(tall['fov']) / 2) * 1.5, math.tan(math.radians(plain['fov']) / 2), places=5)
        ortho = packed(scene({'projection': 'ortho', 'ortho_width': 4.0, 'pixel_aspect': 1.5}))
        self.assertEqual(ortho['projection'][0], 3)
        self.assertAlmostEqual(ortho['projection'][2], 1.5)
        _, _, warnings = moonlightipr_scene.pack(scene({'pixel_aspect': 1.5}), 320, 180)
        self.assertFalse([w for w in warnings if 'aspect' in w])

    def test_a_moonray_cameras_clipping_planes(self):
        self.assertEqual(packed(scene())['clip'], (0.0, 0.0, 0.0, 0.0))
        item = {'class': 'PerspectiveCamera', 'name': 'P', 'identity': 'p', 'parameters': {'near': 2.0, 'far': 30.0}}
        view = entities.camera_view({'matrix': IDENTITY, 'focal_mm': 50.0, 'film_mm': 36.0}, item, IDENTITY, lambda what: None)
        self.assertEqual((view['near'], view['far']), (2.0, 30.0))
        self.assertEqual(packed(scene(view))['clip'][:2], (2.0, 30.0))
        # Unset, MoonRay is given the kit's near and keeps its own far (10000).
        item = {'class': 'PerspectiveCamera', 'name': 'P', 'identity': 'p', 'parameters': {}}
        view = entities.camera_view({'matrix': IDENTITY, 'focal_mm': 50.0, 'film_mm': 36.0}, item, IDENTITY, lambda what: None)
        self.assertEqual((view['near'], view['far']), (entities.CAMERA_NEAR, 10000.0))

    def test_a_dome_cameras_stereo_eye(self):
        notes = []
        for eye, sign in ((1, -1.0), (2, 1.0)):
            item = {'class': 'DomeMaster3DCamera', 'name': 'D', 'identity': 'd',
                    'parameters': {'stereo_view': eye, 'stereo_interocular_distance': 10.0, 'stereo_convergence_distance': 50.0}}
            view = entities.camera_view({'matrix': IDENTITY, 'focal_mm': 50.0, 'film_mm': 36.0}, item, IDENTITY, notes.append)
            self.assertEqual(view['projection'], 'spherical')
            self.assertEqual(packed(scene(view))['clip'][2:], (sign * 5.0, 50.0))
        self.assertFalse(notes)
        # Flipped across, the eye is on the other side (the kit flips the longitude).
        item['parameters']['flip_ray_x'] = True
        view = entities.camera_view({'matrix': IDENTITY, 'focal_mm': 50.0, 'film_mm': 36.0}, item, IDENTITY, notes.append)
        self.assertEqual(packed(scene(view))['clip'][2], -5.0)

    def test_lights_seen_by_the_camera(self):
        def seen(**settings):
            held = scene(**settings)
            held['lights'] = [{'kind': 'SphereLight', 'identity': 'l', 'name': 'L', 'color': [1, 1, 1], 'intensity': 1.0,
                               'matrix': IDENTITY, 'radius': .1},
                              {'kind': 'SphereLight', 'identity': 'm', 'name': 'M', 'color': [1, 1, 1], 'intensity': 1.0,
                               'matrix': IDENTITY, 'radius': .1, 'camera_visible': False, 'camera_global': False}]
            _, local = moonlightipr_scene.lights(held, [])
            return [struct.unpack_from('<I', record, 4 + 20 * 4 + 4)[0] & 1 for record in local]
        self.assertEqual(seen(), [0, 0])
        # Left to the default, the Modo light is seen; the item forced off is not.
        self.assertEqual(seen(lights_visible_in_camera=1), [1, 0])


if __name__ == '__main__':
    unittest.main()

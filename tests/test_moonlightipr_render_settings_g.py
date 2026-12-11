# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What MoonLightIPR follows since scene form 'g': each frame's own noise, a camera's pixel aspect ratio, a MoonRay camera
item's clipping planes and a DomeMaster3D camera's stereo eye. MoonRay's render settings stay MoonRay's (his word,
2026-11-30): MoonLightIPR keeps its own simple controls. Run outside Modo; no GPU needed."""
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
    noise = struct.unpack_from('<I', payload, at)[0]
    return {'depths': numbers[2:7], 'clamp_depth': clamp[1], 'fov': pose[9], 'projection': projection, 'clip': clip,
            'noise': noise}


def packed(held):
    return read(moonlightipr_scene.pack(held, 320, 180, 0.0)[0])


class FormG(unittest.TestCase):
    def test_the_mark_is_g_in_kit_and_session(self):
        self.assertEqual(moonlightipr_scene.pack(scene(), 320, 180)[0][:4], b'MLSl')
        loader = (ROOT / 'moonlightipr/session/scene_loader.cpp').read_text(encoding='utf-8')
        self.assertIn('0x6c534c4d', loader)

    def test_each_frame_has_its_own_noise(self):
        a, b = packed(dict(scene(), frame=1)), packed(dict(scene(), frame=2))
        self.assertNotEqual(a['noise'], b['noise'])
        self.assertNotEqual(a['noise'], 0)
        # MoonRay's getInitialSeed: (frame + 8429) x (2 (1193047 + eye + 6037) + 1), 32 bits.
        self.assertEqual(a['noise'], ((1 + 8429) * (2 * (1193047 + 6037) + 1)) & 0xffffffff)
        # Same Noise Every Frame is MoonRay's: MoonLightIPR's frames keep their own noise.
        held = [packed(dict(scene(lock_frame_noise=1), frame=f))['noise'] for f in (1, 2)]
        self.assertNotEqual(held[0], held[1])

    def test_mirror_depth_reaches_the_session(self):
        self.assertEqual(packed(scene(max_mirror_depth=0))['depths'][4], 0)
        self.assertEqual(packed(scene(max_mirror_depth=8, max_depth=8))['depths'], (8, 2, 2, 1, 8))

    def test_the_scenes_bounces_are_not_held_to_8(self):
        # The Dose scene (the user, 2026-12-05): 16 Total and 8 Glossy bounces, held to 8 before, left its water drops black
        # where the light trapped between a drop and the can ran out; the scene's own numbers now, as MoonRay takes them.
        self.assertEqual(packed(scene(max_depth=16, max_glossy_depth=8, max_mirror_depth=8))['depths'], (16, 2, 8, 1, 8))
        self.assertEqual(packed(scene(max_depth=64, max_diffuse_depth=12, max_mirror_depth=64))['depths'], (64, 12, 2, 1, 16))

    def test_pixel_aspect(self):
        plain, tall = packed(scene()), packed(scene({'pixel_aspect': 1.5}))
        # The window's height over the pixel aspect ratio, as MoonRay's, its width kept: the field of view as before and
        # the ratio beside it for the session (Renderer cameraFrame); dividing the field of view zoomed both ways.
        self.assertAlmostEqual(tall['fov'], plain['fov'], places=5)
        self.assertEqual(tall['projection'][0], 0)
        self.assertAlmostEqual(tall['projection'][2], 1.5)
        self.assertEqual(plain['projection'][2], 0.0)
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



if __name__ == '__main__':
    unittest.main()

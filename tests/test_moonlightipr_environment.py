# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR's environment image as MoonRay is given it: a plain HDRI turned half a turn about the vertical in its
own space (environments.emit), a baked stack not; and textures larger than the limit fitted with their shape kept."""
import pathlib
import struct
import sys
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import moonlightipr_materials, moonlightipr_scene  # noqa: E402

IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def axes(item):
    """The image axes MoonLightIPR is sent for one environment, as nine numbers."""
    with patch.object(moonlightipr_scene, 'environment_image', return_value='env.pfm'):
        parts = moonlightipr_scene.environment_section({'environments': [item]}, 0.0, [], None)
    record = parts[1 + len(moonlightipr_scene.ENVIRONMENT_PARTS)]  # after the row count and each part's rows, the lighting image
    return [round(v, 6) for v in struct.unpack('<10f', record[-40:])[1:]]


class EnvironmentTurn(unittest.TestCase):
    def test_a_plain_image_is_turned_as_moonray_is_given_it(self):
        plain = {'kind': 'image', 'intensity': 1.0, 'path': 'a.exr', 'matrix': IDENTITY}
        self.assertEqual(axes(plain), [-1, 0, 0, 0, 1, 0, 0, 0, -1])

    def test_a_turned_image_keeps_its_turn_beneath_the_half_turn(self):
        quarter = [0, 0, -1, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 1]
        self.assertEqual(axes({'kind': 'image', 'intensity': 1.0, 'path': 'a.exr', 'matrix': quarter}), [0, 0, 1, 0, 1, 0, -1, 0, 0])

    def test_a_moonray_envlight_item_is_placed_as_moonray_places_it(self):
        """A MoonRay EnvLight item's image is placed by its own matrix in MoonRay's render (no half turn): MoonLightIPR's
        preview of it showed MoonRay's picture half a turn round."""
        from moonray_modo import entities
        quarter = [0, 0, -1, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 1]
        scene = {'camera': {'matrix': IDENTITY}, 'environments': [], 'lights': [], 'meshes': [], 'materials': {},
                 'entities': [{'identity': 'env', 'name': 'Env', 'class': 'EnvLight', 'matrix': quarter,
                               'parameters': {'texture': 'a.exr'}, 'attributes': {}}]}
        (item,) = entities.preview(scene, [])['environments']
        self.assertTrue(item['moonray_light'])
        self.assertEqual(axes(item), [0, 0, -1, 0, 1, 0, 1, 0, 0])

    def test_a_baked_stack_is_not_turned(self):
        stack = {'kind': 'stack', 'intensity': 1.0, 'matrix': IDENTITY, 'layers': []}
        self.assertEqual(axes(stack), [1, 0, 0, 0, 1, 0, 0, 0, 1])


def seen(item, preview=0.0):
    """Each part's brightness at the horizon (lighting, background, reflected, through) for one constant environment."""
    parts = moonlightipr_scene.environment_section({'environments': [item]}, preview, [], None)
    rows = moonlightipr_scene.ENVIRONMENT_ROWS
    middle = rows // 2 * 3
    return {name: round(struct.unpack('<%df' % (rows * 3), parts[1 + i])[middle], 6)
            for i, name in enumerate(moonlightipr_scene.ENVIRONMENT_PARTS)}


class EnvironmentVisibility(unittest.TestCase):
    """Modo's Visible to Camera, Indirect, Reflection and Refraction Rays on an environment, as MoonRay's EnvLight takes
    them (environments.emit): each kind of ray sees only the environments visible to it."""
    BASE = {'kind': 'constant', 'intensity': 2.0, 'zenith': [1.0, 1.0, 1.0], 'nadir': [1.0, 1.0, 1.0]}

    def test_every_ray_sees_an_environment_by_default(self):
        self.assertEqual(set(seen(self.BASE).values()), {2.0})

    def test_each_switch_hides_it_from_its_rays_alone(self):
        for flag, part in (('camera', 'background'), ('indirect', 'lighting'), ('reflection', 'reflected'), ('refraction', 'through')):
            got = seen(dict(self.BASE, **{flag: False}))
            self.assertEqual(got[part], 0.0, flag)
            self.assertEqual([v for name, v in got.items() if name != part], [2.0] * 3, flag)

    def test_the_preview_light_is_seen_by_all_but_the_camera(self):
        got = seen(dict(self.BASE, intensity=0.0), preview=0.5)
        self.assertEqual(got, {'lighting': 0.5, 'background': 0.0, 'reflected': 0.5, 'through': 0.5})

    def test_a_solid_background_colour_is_seen_by_the_camera_alone(self):
        """Render Settings > Background: Solid color. The scene's environment still lights everything but is hidden from
        the camera, which sees the colour alone (background.apply), and the colour lights nothing."""
        from moonray_modo import background
        scene = {'environments': [dict(self.BASE)]}
        background.apply(scene, {'mode': 'color', 'color': '#ffffff', 'intensity': 0.25})
        parts = moonlightipr_scene.environment_section(scene, 0.0, [], None)
        rows = moonlightipr_scene.ENVIRONMENT_ROWS
        got = {name: round(struct.unpack('<%df' % (rows * 3), parts[1 + i])[rows // 2 * 3], 6)
               for i, name in enumerate(moonlightipr_scene.ENVIRONMENT_PARTS)}
        self.assertEqual(got, {'lighting': 2.0, 'background': 0.25, 'reflected': 2.0, 'through': 2.0})


class TextureFit(unittest.TestCase):
    def test_the_shape_is_kept(self):
        self.assertEqual(moonlightipr_materials.fitted(2103, 1673), (1024, 815))
        self.assertEqual(moonlightipr_materials.fitted(512, 4096), (128, 1024))
        self.assertEqual(moonlightipr_materials.fitted(4096, 4096), (1024, 1024))

    def test_a_larger_image_is_resized_not_padded(self):
        compiler = moonlightipr_materials.Compiler()
        commands = []

        def run(args, name):
            commands.append(args)
            return '2103 x 1673, 4 channel' if args[0] == '--info' else ''
        with patch.object(compiler, 'run', side_effect=run), patch('pathlib.Path.replace'), patch('pathlib.Path.mkdir'):
            compiler.convert(pathlib.Path('label.png'), pathlib.Path('label.tga'), False)
        written = commands[-1]
        self.assertNotIn('--fit', written)
        self.assertEqual(written[written.index('--resize') + 1], '1024x815')


if __name__ == '__main__':
    unittest.main()

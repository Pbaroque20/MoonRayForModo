# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What the images of a set are for, by their names (texture_set.py), for MoonShine's Texture Set window (the user, 2026-12-30). The
window and the nodes it makes: tools/check_graph_drop_images.py, with Modo's Qt."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
sys.path.insert(0, str(PACKAGE.parent))
from moonray_modo import graph_images, nodes, texture_set  # noqa: E402

# As the texture libraries and the painting programs write them.
NAMES = {
    'Base color': ('rock_diff_4k.jpg', 'Rocks011_2K_Color.jpg', 'T_Rock_D.tga', 'T_Rock_BC.png', 'hero_BaseColor.1001.png', 'hero_Base_color_sRGB.png',
                   'Poliigon_Wood_COL_VAR1_3K.jpg', 'xyz_4K_Albedo.jpg'),
    'Roughness': ('rock_rough_4k.exr', 'metal_plate_rough.png', 'hero_Roughness.1001.png', 'T_Rock_R.tga'),
    'Glossiness': ('Poliigon_Wood_GLOSS_3K.jpg', 'metalness-smooth.png'),
    'Metallic': ('Metal032_2K-PNG_Metalness.png', 'hero_Metallic.1002.png'),
    'Normal': ('rock_nor_gl_4k.exr', 'rock_nor_dx_4k.exr', 'Rocks011_2K_NormalGL.jpg', 'T_Rock_N.tga', 'body_<UDIM>_Normal_OpenGL.png', 'Poliigon_Wood_NRM_3K.png', 'brick wall normal map.png'),
    'Height': ('rock_disp_4k.png', 'Rocks011_2K-JPG_Displacement.jpg', 'hero_Height.png'),
    'Bump': ('Poliigon_Wood_BUMP_3K.jpg',),
    'Opacity': ('Leaf_2K_Opacity.png',),
    'Emission': ('hero_Emissive.png',),
    'Subsurface': ('skin_SSS.png',),
    'Specular': ('rock_spec_4k.png', 'Poliigon_Wood_REFL_3K.jpg'),
    'Clearcoat': ('car_coat.png',),
    'Clearcoat roughness': ('car_ClearcoatRoughness.png',),
    'Ambient occlusion': ('rock_ao_4k.jpg', 'Rocks011_2K_AmbientOcclusion.jpg'),
    'Occlusion, roughness, metallic': ('rock_arm_4k.jpg', 'T_Rock_ORM.1001.png'),
    'Roughness and metallic': ('floor_metallicRoughness.png',),
    '': ('wood.png', 'IMG_2034.JPG', 'R.png'),
}


class TextureSet(unittest.TestCase):
    def test_the_names(self):
        for use, names in NAMES.items():
            for name in names:
                self.assertEqual(texture_set.use_of('C:/Textures/diffuse/' + name), use, name)     # (the folder's name says nothing)
        self.assertTrue(texture_set.directx('rock_nor_dx_4k.exr') and texture_set.directx('Rocks011_2K_NormalDX.jpg'))
        self.assertFalse(texture_set.directx('rock_nor_gl_4k.exr') or texture_set.directx('dx_rock_diff.png'))

    def test_every_use_goes_to_inputs_that_take_an_image(self):
        for kind in ('DwaBaseMaterial', 'DwaSolidDielectricMaterial', 'DwaMetalMaterial', 'DwaSkinMaterial', 'UsdPreviewSurface', 'HairMaterial_v3'):
            for use in texture_set.USES:
                for key, _, _ in texture_set.takers(use, kind):
                    self.assertTrue(key in (texture_set.DISPLACEMENT, texture_set.BUMP) or graph_images.takes_image(kind, key), (kind, use, key))
            listed = [key for key, _ in texture_set.inputs(kind)]
            self.assertEqual(sorted(listed), sorted(key for key in nodes.specs(kind) if graph_images.takes_image(kind, key)), kind)
        self.assertEqual(texture_set.takers('Base color', 'DwaBaseMaterial'), [('albedo', 0, False)])
        self.assertEqual(texture_set.takers('Base color', 'DwaMetalMaterial'), [('metallic_color', 0, False)])
        self.assertEqual(texture_set.takers('Glossiness', 'DwaBaseMaterial'), [('roughness', 0, True)])
        self.assertEqual(texture_set.takers('Occlusion, roughness, metallic', 'DwaBaseMaterial'), [('roughness', 2, False), ('metallic', 3, False)])
        self.assertEqual(texture_set.takers('Ambient occlusion', 'DwaBaseMaterial'), [])
        self.assertEqual(texture_set.takers('Ambient occlusion', 'UsdPreviewSurface'), [('occlusion', 0, False)])

    def goes(self, *names, kind='DwaBaseMaterial'):
        return {row.path: [key for key, _, _ in row.takers] for row in texture_set.rows(names, kind)}

    def test_no_input_is_given_to_two(self):
        # An image of its own before one that is turned about, or shares, whichever comes first.
        self.assertEqual(self.goes('a_gloss.png', 'a_arm.png', 'a_rough.png'), {'a_gloss.png': [], 'a_arm.png': ['metallic'], 'a_rough.png': ['roughness']})
        self.assertEqual(self.goes('a_diff.png', 'a_albedo.png'), {'a_diff.png': ['albedo'], 'a_albedo.png': []})
        # A bump and a normal map go to the same input: the normal map.
        self.assertEqual(self.goes('a_bump.png', 'a_nor.png'), {'a_bump.png': [], 'a_nor.png': ['input_normal']})
        self.assertEqual(self.goes('a_bump.png'), {'a_bump.png': [texture_set.BUMP]})

    def test_in_words(self):
        self.assertEqual([texture_set.title(key) for key in ('albedo', 'input_normal', 'clearcoat_roughness', 'emissiveColor', texture_set.DISPLACEMENT, texture_set.NOTHING)],
                         ['Albedo (base color)', 'Normal', 'Clearcoat roughness', 'Emissive color', 'Displacement', 'Not connected'])
        for use in texture_set.NOTES:
            self.assertIn(use, texture_set.USES)

    def test_the_editor_has_it(self):
        source = (PACKAGE / 'node_editor.py').read_text(encoding='utf-8')
        self.assertIn("('Texture Set...',self.texture_set)", source)


if __name__ == '__main__':
    unittest.main()

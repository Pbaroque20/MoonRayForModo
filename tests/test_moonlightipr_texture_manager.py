"""MoonLightIPR's Texture Manager: each texture's realtime size past the 1024 cap, the scene's default, Fit to preview,
UDIM sets together, a Render always full size (moonlightipr_textures, moonlightipr_materials.Compiler)."""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import moonlightipr_materials as mm, moonlightipr_textures as mt, scene_settings  # noqa: E402


class TextureManager(unittest.TestCase):
    def test_udim_tiles_share_one_key(self):
        a, b = mt.texture_key(r'C:\maps\skin.1001.exr'), mt.texture_key('C:/maps/skin.1012.exr')
        self.assertEqual(a, b)
        self.assertEqual(a, 'C:/maps/skin.<UDIM>.exr')
        self.assertEqual(mt.texture_key('C:/maps/wood.png'), 'C:/maps/wood.png')

    def test_fit_to_preview(self):
        self.assertEqual(mt.fit_side(640), 1024)
        self.assertEqual(mt.fit_side(1550), 2048)
        self.assertEqual(mt.fit_side(3000), 4096)
        self.assertEqual(mt.fit_side(9000), 4096)

    def test_choices(self):
        settings = {'texture_sizes': {'C:/maps/skin.<UDIM>.exr': 4096, 'C:/maps/hero.png': 'full', 'C:/maps/a.png': 2048},
                    'texture_default': 1024}
        side = mt.chooser(settings, 1550, 1024)
        self.assertEqual(side('C:/maps/skin.1003.exr'), 4096)
        self.assertEqual(side('C:/maps/hero.png'), 0)
        self.assertEqual(side('C:/maps/a.png'), 2048)
        self.assertEqual(side('C:/maps/other.png'), 1024)
        fit = mt.chooser({'texture_default': 'fit'}, 1550, 1024)
        self.assertEqual(fit('C:/maps/other.png'), 2048)

    def test_a_render_is_always_full_size(self):
        side = mt.chooser({'texture_sizes': {'C:/maps/a.png': 2048}}, 1550, 0)
        self.assertEqual(side('C:/maps/a.png'), 0)

    def test_the_compiler_asks_each_image(self):
        sides = {'big.png': 4096}
        compiler = mm.Compiler(None, 1024, lambda path: sides.get(pathlib.Path(path).name, 1024))
        self.assertEqual(compiler.side_for(pathlib.Path('C:/x/big.png')), 4096)
        self.assertEqual(compiler.side_for(pathlib.Path('C:/x/small.png')), 1024)
        self.assertEqual(mm.Compiler(None, 0, lambda path: 4096).side_for(pathlib.Path('C:/x/big.png')), 0)
        self.assertEqual(mm.Compiler(None, 1024).side_for(pathlib.Path('C:/x/big.png')), 1024)

    def test_kept_with_the_scene(self):
        own = scene_settings.complete({})['moonlightipr']
        self.assertEqual((own['texture_sizes'], own['texture_default']), ({}, 1024))
        held = scene_settings.complete({'moonlightipr': {'texture_sizes': {'C:/a.png': 2048}}})['moonlightipr']
        self.assertEqual(held['texture_sizes'], {'C:/a.png': 2048})
        self.assertEqual(held['render_samples'], 300)

    def test_memory(self):
        self.assertEqual(mt.memory_bytes(4096, 4096, 1024, False), int(1024 * 1024 * 4 * 4 / 3))
        self.assertEqual(mt.memory_bytes(4096, 4096, 0, True), int(4096 * 4096 * 16 * 4 / 3))

    def test_offered_in_render_settings_and_the_menu(self):
        fields = [f['key'] for group in scene_settings.GROUPS for f in group[2]]
        self.assertIn('moonlightipr_textures', fields)
        kit = ROOT / 'kit/MoonRayForModo'
        self.assertIn("'moonlightipr_textures'", (kit / 'python/moonray_modo/panel_tools.py').read_text(encoding='utf-8'))
        self.assertIn("MoonLightIPR Texture Manager...", (kit / 'python/moonray_modo/panel.py').read_text(encoding='utf-8'))
        self.assertIn('moonray.page moonlightipr_textures', (kit / 'render_settings.cfg').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()

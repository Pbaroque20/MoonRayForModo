# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR's Render and Render Animation have each image at its full size; realtime's are fitted to 1024. No Modo."""
import pathlib
import sys
import unittest

KIT = pathlib.Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'
sys.path.insert(0, str(KIT))

from moonray_modo import moonlightipr_materials as materials  # noqa: E402


class FullTexturesForRender(unittest.TestCase):
    def test_realtime_keeps_the_limit(self):
        self.assertEqual(materials.Compiler().side, materials.MAX_TEXTURE_SIDE)
        self.assertEqual(materials.MAX_TEXTURE_SIDE, 1024)

    def test_render_and_animation_ask_for_full_size(self):
        render = (KIT / 'moonray_modo/render.py').read_text(encoding='utf-8')
        self.assertIn('_flat_out=True,_full_textures=True', render)
        playblast = (KIT / 'moonray_modo/playblast.py').read_text(encoding='utf-8')
        self.assertIn("snapshot['_full_textures'] = True", playblast)

    def test_the_scene_chooses_the_size(self):
        scene = (KIT / 'moonray_modo/moonlightipr_scene.py').read_text(encoding='utf-8')
        self.assertIn("realtime_side = 0 if scene.get('_full_textures') else MAX_TEXTURE_SIDE", scene)
        self.assertIn("Compiler(runtime, realtime_side, chooser(scene.get('_moonlightipr_textures'), width, realtime_side))", scene)
        self.assertIn("environment_image(baked, runtime, bool(scene.get('_full_textures')))", scene)

    def test_full_size_is_cached_apart(self):
        source = (KIT / 'moonray_modo/moonlightipr_materials.py').read_text(encoding='utf-8')
        # 1024 keeps the cache key it had; a Render's full size has its own, named anew ('full-rows') once its rows
        # were written in order (pfm_files): the full-size copies made before had their bands out of order.
        # Each image's own side (the Texture Manager's), 1024 unless chosen: its key as it had, full size 'full-rows'.
        self.assertIn("stat.st_mtime_ns, side or 'full-rows', 'moonlightipr-v4'", source)
        self.assertIn("side = self.side_for(source, relief)", source)
        self.assertIn("elif (self.side if side is None else side) and max(width, height) > (self.side if side is None else side):", source)


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import moonray_menu


class PlayblastMenu(unittest.TestCase):
    def test_a_playblast_blurs_where_motion_blur_is_active(self):
        root = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
        tools = (root / 'panel_tools.py').read_text(encoding='utf-8')
        self.assertIn("motion = self._motion_wanted()\n", tools)
        self.assertNotIn('preview_motion', tools)
        self.assertIn('samples=dialog.samples.value(), motion=motion)', tools)
        self.assertIn("self.motion, self.fps, preview=True)", (root / 'playblast.py').read_text(encoding='utf-8'))

    def test_a_playblast_renders_flat_out_and_a_preview_does_not(self):
        root = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
        self.assertIn("snapshot['_flat_out'] = True", (root / 'playblast.py').read_text(encoding='utf-8'))
        # A realtime preview stays paced; the one flat-out request in the panel is Draft's lines (they were drawn over
        # MoonLightIPR's eight-second pace, and Draft waited that long for each edit).
        panel = (root / 'panel.py').read_text(encoding='utf-8')
        asks = [line for line in panel.splitlines() if '_flat_out=True' in line]
        self.assertEqual(len(asks), 1)
        self.assertTrue(asks[0].strip().startswith('if self._draft_engine:scene=dict(scene,_draft=2,_flat_out=True'))
        scene = (root / 'moonlightipr_scene.py').read_text(encoding='utf-8')
        self.assertIn("SCENE_FLAT_OUT if scene.get('_flat_out')", scene)
        self.assertIn('SCENE_FLAT_OUT = 1, 2, 4, 8, 16', scene)
        loader = (ROOT / 'moonlightipr/session/scene_loader.cpp').read_text(encoding='utf-8')
        self.assertIn('SCENE_FLAT_OUT = 16', loader)
        self.assertIn('settings.flatOut ? 0.0f', loader)
        session = (ROOT / 'moonlightipr/session/moonlightipr_session.cpp').read_text(encoding='utf-8')
        self.assertIn('settings.flatOut ? std::chrono::duration<double>(0.0) : pace', session)

    def test_kit_menu_has_the_playblast_after_the_animation(self):
        text = (ROOT / 'kit/MoonRayForModo/layout.cfg').read_text(encoding='utf-8')
        self.assertEqual(text.count('cmd moonray.page playblast'), 1)
        self.assertLess(text.index('cmd moonray.page animation'), text.index('cmd moonray.page playblast'))
        self.assertLess(text.index('cmd moonray.page playblast'), text.index('cmd moonray.page bake'))

    def test_the_window_knows_the_page(self):
        text = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel_tools.py').read_text(encoding='utf-8')
        self.assertIn("'playblast': self.render_playblast", text)
        self.assertIn("'preview', 'playblast'", text)

    def test_an_installed_menu_gains_the_entry_once(self):
        old = ('<list type="Control" val="cmd moonray.page animation">\r\n<atom type="Label">Render Animation...</atom>\r\n</list>\r\n'
               '<list type="Control" val="cmd moonray.page bake"></list>\r\n')
        new = moonray_menu.playblast_entry(old)
        self.assertEqual(new.count('cmd moonray.page playblast'), 1)
        self.assertLess(new.index('Render Animation'), new.index('MoonLightIPR Playblast...'))
        self.assertLess(new.index('MoonLightIPR Playblast...'), new.index('moonray.page bake'))
        self.assertEqual(moonray_menu.playblast_entry(new), new)


class PreviewTitle(unittest.TestCase):
    def test_set_into_the_layout_it_is_moonray_and_its_window_moonray_preview(self):
        text = (ROOT / 'kit/MoonRayForModo/layout.cfg').read_text(encoding='utf-8')
        self.assertIn('<atom type="ViewportTitle">MoonRay</atom>', text)
        self.assertIn('<atom type="UserName">MoonRay Preview</atom>', text)
        old = '<atom type="ViewportTitle">MoonRay Preview</atom>'
        self.assertEqual(moonray_menu.viewport_title(old), '<atom type="ViewportTitle">MoonRay</atom>')


class RdlLoader(unittest.TestCase):
    def test_the_kit_offers_moonray_scenes_to_file_open(self):
        text = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_rdl_loader.py').read_text(encoding='utf-8')
        self.assertIn("lx.symbol.sLOD_DOSPATTERN: '*.rdla;*.rdlb'", text)
        self.assertIn('lx.symbol.sLOD_CLASSLIST: lx.symbol.a_SCENE', text)
        # Without a root type Modo fell over as it made the scene.
        self.assertIn('SetRootType', text)


if __name__ == '__main__':
    unittest.main()

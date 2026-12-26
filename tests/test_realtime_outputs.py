# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay's realtime preview renders the beauty and the buffer looked at, not every buffer: each was rendered, and
each edit renamed their files, so that a move of the camera was never the camera's alone."""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import entities, outputs, rdla


class RealtimeOutputs(unittest.TestCase):
    def test_a_preview_rendered_once_has_every_buffer(self):
        self.assertGreater(len(outputs.preview({})), 2)

    def test_realtime_has_the_beauty_and_the_buffer_looked_at(self):
        self.assertEqual(set(outputs.preview({'_geometry_detail': 'fine'})), {'beauty'})
        chosen = next(key for key in outputs.preview({}) if key != 'beauty')
        self.assertEqual(set(outputs.preview({'_geometry_detail': 'fine', 'preview_buffer': chosen})), {'beauty', chosen})

    def test_the_scene_is_written_with_the_buffer_looked_at(self):
        # As a render hands it over (render._begin_pass): the scene names the beauty, its own picture's buffer, whatever is
        # looked at, and the files say what that is. Every buffer but the beauty ended MoonRay's realtime ("Render
        # unavailable: Unknown preview buffer", found 2026-12-24 with a film), the Composite's too.
        film = {'identity': 'film9', 'name': 'Film', 'class': 'VintageFilter', 'matrix': rdla.IDENTITY, 'parameters': {'input': 'Beauty', 'stock': 4}}
        scene = {'camera': {'matrix': rdla.IDENTITY, 'focal_mm': 35, 'film_mm': 24.0}, 'meshes': [], 'entities': [film], 'aovs': ['alpha', 'normal', 'depth'],
                 '_geometry_detail': 'fine'}
        for chosen in ('beauty', 'normal', 'depth', entities.filter_key(film), 'composite'):
            files = {key: 'C:/none/%s.exr' % key for key in outputs.preview(dict(scene, preview_buffer=chosen))}
            if chosen != 'composite':
                self.assertEqual(set(files), {'beauty', chosen})
            text = rdla.scene_text(dict(scene, preview_buffer='beauty', preview_buffer_files=files), 64, 64, 2, 0.0)
            for key in files:
                self.assertIn('RenderOutput("/modo/preview/%s") {' % key, text, chosen)
        with self.assertRaisesRegex(ValueError, 'Unknown preview buffer'):
            rdla.scene_text(dict(scene, preview_buffer='beauty', preview_buffer_files={'nothing_of_the_kind': 'C:/none/x.exr'}), 64, 64, 2, 0.0)

    def test_realtime_composite_keeps_what_it_is_made_of(self):
        self.assertEqual(outputs.preview({'_geometry_detail': 'coarse', 'preview_buffer': 'composite'}), outputs.preview({}))


if __name__ == '__main__':
    unittest.main()

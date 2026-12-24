# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The geometry adapter's text (geometry_cache.adapter_text): UTF-8, but a polygon tag as Modo's render cache gives it
(MaterialPTag, PartPTag) in Windows' own code page. A tester's scene, 2026-12-13: the material tag
'SteckerSchwarz_Glänzend' came as 0xE4 for its 'ä', and reading Modo's evaluated geometry failed (UnicodeDecodeError)."""
import json
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import geometry_cache  # noqa: E402


class AdapterText(unittest.TestCase):
    def test_a_tag_in_the_system_code_page_reads_as_the_shader_tree_has_it(self):
        raw = b'{"surfaces":[{"material":"SteckerSchwarz_Gl\xe4nzend","part":"","source_item":"mesh004"}]}'
        with self.assertRaises(UnicodeDecodeError):
            raw.decode('utf-8')
        data = json.loads(geometry_cache.adapter_text(raw))
        self.assertEqual(data['surfaces'][0]['material'], 'SteckerSchwarz_Glänzend')

    def test_utf8_and_plain_text_are_as_they_were(self):
        self.assertEqual(geometry_cache.adapter_text('Glänzend Grün'.encode('utf-8')), 'Glänzend Grün')
        self.assertEqual(geometry_cache.adapter_text(b'mesh004'), 'mesh004')
        # Both in one text: each read as it came.
        self.assertEqual(geometry_cache.adapter_text('Grün '.encode('utf-8') + b'Gl\xe4nzend'), 'Grün Glänzend')

    def test_every_reading_of_the_adapter_goes_through_it(self):
        evaluated = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/evaluated.py').read_text(encoding='utf-8')
        straight = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/scene_meshes.py').read_text(encoding='utf-8')
        self.assertNotIn("output.open(encoding='utf-8')", evaluated)
        self.assertEqual(evaluated.count('adapter_text('), 2)
        # Meshes read straight from themselves: the names of their UV maps, and their surfaces' tags.
        self.assertIn('adapter_text(one.names[u])', straight)
        self.assertIn('tuple(adapter_text(tag) for tag in surface.tags)', straight)


if __name__ == '__main__':
    unittest.main()

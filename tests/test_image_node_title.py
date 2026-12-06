# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""An image node's header names the image it reads (the user, 2026-12-06: "add the selected image name to the header of
the image node"): image · albedo.png; a name given to the node wins; the header follows a file chosen anew."""
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python'
sys.path.insert(0, str(KIT))


class ImageNodeTitle(unittest.TestCase):
    def setUp(self):
        for name in ('lx', 'lxu', 'lxifc', 'modo', 'lxu.command', 'lxu.select', 'lxu.utils'):
            sys.modules.setdefault(name, types.ModuleType(name))
        sys.modules['lxu'].__path__ = []
        try:
            from moonray_modo import node_editor
        except ImportError as exc:  # PySide2 is Modo's: without it, the source is checked instead
            self.skipTest('node_editor needs PySide2: %s' % exc)
        self.node_editor = node_editor

    def test_image_nodes_name_their_image(self):
        title = self.node_editor.image_title
        self.assertEqual(title('image', {'parameters': {'file': r'C:\textures\robot\albedo.png'}}), 'image · albedo.png')
        self.assertEqual(title('ImageMap', {'parameters': {'texture': 'D:/maps/normal_map.exr'}}), 'ImageMap · normal_map.exr')
        self.assertEqual(title('image', {'parameters': {}}), 'image')
        self.assertEqual(title('normalmap', {'parameters': {'file': 'x.png'}}), 'normalmap')


class ImageNodeTitleSource(unittest.TestCase):
    def test_the_header_uses_it_and_follows_edits(self):
        text = (KIT / 'moonray_modo/node_editor.py').read_text(encoding='utf-8')
        self.assertIn("value.get('label') or image_title(kind,value)", text)
        self.assertIn('self.edges();self.retitle(identity)', text)                       # a control's value
        self.assertIn('self.edges();self.retitle(identity);self.material_preview', text)  # a typed value
        self.assertIn("IMAGE_NODES = {'image': 'file', 'ImageMap': 'texture'}",
                      (KIT / 'moonray_modo/node_previews.py').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()

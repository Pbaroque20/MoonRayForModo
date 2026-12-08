# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The Texture Manager's Normal and bump maps section (moonlightipr_textures): normal and bump maps have a default of
their own, On demand unless set, as made smaller they show weaker and blurrier, not only softer (the user, 2026-12-07:
"normals and bumps"). A texture's own choice still wins; Render gives every image at its full size."""
import pathlib
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for name in ('lx', 'lxu', 'lxifc', 'modo', 'lxu.command', 'lxu.select', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
from moonray_modo import moonlightipr_materials as mm  # noqa: E402
from moonray_modo import moonlightipr_textures as mt  # noqa: E402


class ReliefDefault(unittest.TestCase):
    def setUp(self):
        self.kept = dict(mt.DEMANDED)
        mt.DEMANDED.clear()
        mt.DEMANDED[mt.texture_key('C:/maps/bumps.png')] = 3000

    def tearDown(self):
        mt.DEMANDED.clear()
        mt.DEMANDED.update(self.kept)

    def test_normal_and_bump_maps_start_on_demand(self):
        side = mt.chooser(None, 1550, 1024)
        self.assertEqual(side('C:/maps/bumps.png', True), 4096)      # as large as the camera read it
        self.assertEqual(side('C:/maps/bumps.png', False), 1024)     # as a colour map, the usual 1024

    def test_each_section_its_own_default(self):
        side = mt.chooser({'texture_default': 'fit', 'texture_default_relief': 1024}, 1550, 1024)
        self.assertEqual(side('C:/maps/colour.png', False), 2048)
        self.assertEqual(side('C:/maps/bumps.png', True), 1024)

    def test_a_textures_own_choice_wins(self):
        side = mt.chooser({'texture_sizes': {'C:/maps/bumps.png': 2048}}, 1550, 1024)
        self.assertEqual(side('C:/maps/bumps.png', True), 2048)

    def test_a_render_is_full_size(self):
        self.assertEqual(mt.chooser(None, 1550, 0)('C:/maps/bumps.png', True), 0)

    def test_the_compiler_passes_what_the_layer_is(self):
        asked = []
        compiler = mm.Compiler(None, 1024, lambda path, relief=False: asked.append(relief) or 1024)
        compiler.side_for(pathlib.Path('C:/x/n.png'), True)
        compiler.side_for(pathlib.Path('C:/x/c.png'), False)
        self.assertEqual(asked, [True, False])


class Sections(unittest.TestCase):
    def test_shader_tree_and_moonshine_relief_maps_are_found(self):
        scene = {'materials': {
            'tree': {'layers': [{'effect': 'normal', 'path': 'C:/maps/n.png'}, {'effect': 'bump', 'path': 'C:/maps/h.png'},
                                {'effect': 'diffCol', 'path': 'C:/maps/c.png'}]},
            'graph': {'node_graph': {'root': 'surface', 'nodes': {
                'surface': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'input_normal': 'nm', 'albedo': 'col'}},
                'nm': {'type': 'ImageNormalMap', 'parameters': {'tangent_space_normal_texture': 'C:/maps/g.png'}, 'inputs': {}},
                'col': {'type': 'image', 'parameters': {'file': 'C:/maps/albedo.png'}, 'inputs': {}}}}}}}
        found = mt.relief_keys(scene)
        for path in ('C:/maps/n.png', 'C:/maps/h.png', 'C:/maps/g.png'):
            self.assertIn(mt.texture_key(path), found)
        for path in ('C:/maps/c.png', 'C:/maps/albedo.png'):
            self.assertNotIn(mt.texture_key(path), found)

    def test_the_dialog_saves_both_defaults(self):
        text = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel_tools.py').read_text(encoding='utf-8')
        self.assertIn('texture_default_relief=dialog.default_relief', text)


if __name__ == '__main__':
    unittest.main()

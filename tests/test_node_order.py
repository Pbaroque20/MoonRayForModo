# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The order a node's inputs are listed in (node_order.py): what it works on first (the user, 2026-12-30)."""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python'
sys.path.insert(0, str(KIT))
from moonray_modo import node_order, nodes  # noqa: E402
from moonray_modo.file_inputs import file_parameter  # noqa: E402

MAPS = json.loads((KIT / 'moonray_modo/map_catalog.json').read_text(encoding='utf-8'))
MATERIALS = json.loads((KIT / 'moonray_modo/material_catalog.json').read_text(encoding='utf-8'))


class NodeOrder(unittest.TestCase):
    def shown(self, kind):
        return node_order.ordered(kind, nodes.specs(kind), nodes.category(kind) == 'material')

    def test_nothing_is_lost(self):
        for kind in [*MAPS, *MATERIALS]:
            self.assertEqual(sorted(self.shown(kind)), sorted(nodes.specs(kind)), kind)

    def test_the_main_input_is_on_top(self):
        self.assertEqual(self.shown('ColorCorrectMap')[0], 'input')  # (the user's own example: it was sixth)
        for kind in MAPS:
            specs = nodes.specs(kind)
            if 'input' in specs and nodes.connectable(kind, 'input'):
                self.assertEqual(self.shown(kind)[0], 'input', kind)
            files = [key for key in specs if file_parameter(specs[key])]
            if len(files) == 1:
                self.assertEqual(self.shown(kind)[0], files[0], kind)
        self.assertEqual(self.shown('BlendMap')[:3], ['color_A', 'color_B', 'blend_amount'])
        self.assertEqual(self.shown('FloatToRgbMap'), ['R', 'G', 'B'])
        self.assertEqual(self.shown('ProjectTriplanarMap_v2')[:4], ['number_of_textures', 'positive_x_texture', 'positive_y_texture', 'positive_z_texture'])

    def test_what_a_wire_let_go_in_open_space_goes_to(self):
        """MoonShine's node list for a wire's end, and which input of the chosen node takes it (Editor.wired_ways)."""
        def wanted(kind, key):
            spec = nodes.specs(kind)[key]
            if spec['type'] != 'SceneObject*':
                return 'map'
            return {'INTERFACE_NORMALMAP': 'normal', 'INTERFACE_MAP': 'map', 'INTERFACE_DISPLACEMENT': 'displacement'}.get(spec.get('interface'), 'material')
        first = lambda kind, source: (node_order.takers(kind, source, wanted) or [None])[0]
        for kind, key in (('ColorCorrectMap', 'input'), ('BlendMap', 'color_A'), ('normalmap', 'in'), ('bump', 'height'), ('multiply', 'in1'), ('mix', 'bg'),
                          ('RampMap', 'input'), ('DwaBaseMaterial', 'albedo'), ('UsdPreviewSurface', 'diffuseColor'), ('NormalDisplacement', 'height')):
            self.assertEqual(first(kind, 'image'), key, kind)
        self.assertEqual(first('DwaBaseMaterial', 'normalmap'), 'input_normal')
        self.assertEqual(first('DwaLayerMaterial', 'DwaBaseMaterial'), 'material_A')
        # A colour is no texture coordinate; what makes those goes to nothing else.
        self.assertIsNone(first('image', 'ColorCorrectMap'))
        self.assertEqual(first('image', 'texcoord'), 'texcoord')
        self.assertIsNone(first('ColorCorrectMap', 'texcoord'))

    def test_numbers_count(self):
        self.assertEqual(self.shown('SwitchColorMap')[:4], ['choice', 'input0', 'input1', 'input2'])
        for kind in ('ListMap', 'SwitchFloatMap', 'SwitchDisplacement', 'DwaMixMaterial'):
            numbers = [int(re.search(r'\d+$', key).group()) for key in self.shown(kind) if re.match(r'(map|input|displacement|material)\d+$', key)]
            self.assertEqual(numbers, sorted(numbers), kind)
            self.assertGreater(len(numbers), 10)

    def test_a_materials_order_is_its_forms(self):
        for kind in ('DwaBaseMaterial', 'DwaMetalMaterial', 'HairMaterial_v3'):
            self.assertEqual(self.shown(kind), list(nodes.specs(kind)), kind)

    def test_the_names_are_the_shaders(self):
        for kind, keys in node_order.KINDS.items():
            if kind in ('ProjectTriplanarMap', 'ProjectTriplanarNormalMap'):
                keys = keys[1:]  # (the first versions have all six sides always)
            self.assertLessEqual(set(keys), set(nodes.specs(kind)), kind)


if __name__ == '__main__':
    unittest.main()

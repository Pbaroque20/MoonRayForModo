# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay's combining materials in MoonLightIPR (moonlightipr_layered): DwaLayerMaterial, DwaMixMaterial and
DwaSwitchMaterial as one surface, their materials blended setting by setting as MoonRay's blendParameters blends them
(a lerp by the mask or mix, colours in the Blend Color Space); a Two-Sided material its front material for now."""
import colorsys
import sys
import types
import unittest
from pathlib import Path

for name in ('modo', 'lx', 'lxifc', 'lxu', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import moonlightipr_layered as layered, moonlightipr_materials as mm  # noqa: E402

RED = {'albedo': [0.8, 0.1, 0.1], 'roughness': 0.2}
BLUE = {'albedo': [0.1, 0.1, 0.8], 'roughness': 0.6}
GREEN = {'albedo': [0.1, 0.8, 0.1], 'roughness': 0.4}


def graph(root_type, root_params, inputs, leaves):
    nodes = {'out': {'type': root_type, 'parameters': root_params, 'inputs': inputs}}
    for key, params in leaves.items():
        nodes[key] = {'type': 'DwaBaseMaterial', 'parameters': dict(params), 'inputs': {}}
    return {'version': 1, 'root': 'out', 'nodes': nodes}


def made(g):
    notes = []
    surface, source = layered.surface({'node_graph': g, 'native_shader': g['nodes']['out']['type'], 'native_parameters': {}},
                                      notes.append, mm.native_surface)
    return surface, source, notes


def plain(params):
    return mm.native_surface('DwaBaseMaterial', dict(params), lambda what: None)


class Layer(unittest.TestCase):
    def test_mask_blends_b_to_a(self):
        surface, source, _ = made(graph('DwaLayerMaterial', {'mask': 0.25}, {'material_A': 'a', 'material_B': 'b'},
                                        {'a': RED, 'b': BLUE}))
        a, b = plain(RED), plain(BLUE)
        for got, x, y in zip(surface['color'], b['color'], a['color']):
            self.assertAlmostEqual(got, x + (y - x) * 0.25, places=5)
        self.assertAlmostEqual(surface['roughness'], b['roughness'] + (a['roughness'] - b['roughness']) * 0.25, places=5)
        # The graph read on from the material that weighs most: B at a mask of 0.25.
        self.assertEqual(source['node_graph']['root'], 'b')
        self.assertEqual(source['native_shader'], 'DwaBaseMaterial')

    def test_whole_mask_is_material_a(self):
        surface, _, _ = made(graph('DwaLayerMaterial', {'mask': 1.0}, {'material_A': 'a', 'material_B': 'b'}, {'a': RED, 'b': BLUE}))
        self.assertEqual([round(c, 5) for c in surface['color']], [round(c, 5) for c in plain(RED)['color']])

    def test_hsv_colour_space(self):
        surface, _, _ = made(graph('DwaLayerMaterial', {'mask': 0.5, 'blend_color_space': 1}, {'material_A': 'a', 'material_B': 'b'},
                                   {'a': RED, 'b': BLUE}))
        a, b = plain(RED)['color'], plain(BLUE)['color']
        ha, hb = colorsys.rgb_to_hsv(*b), colorsys.rgb_to_hsv(*a)
        want = colorsys.hsv_to_rgb(*[x + (y - x) * 0.5 for x, y in zip(ha, hb)])
        for got, w in zip(surface['color'], want):
            self.assertAlmostEqual(got, w, places=5)

    def test_wired_mask_is_named(self):
        g = graph('DwaLayerMaterial', {'mask': 0.5}, {'material_A': 'a', 'material_B': 'b', 'mask': 'chk'}, {'a': RED, 'b': BLUE})
        g['nodes']['chk'] = {'type': 'checker', 'parameters': {}, 'inputs': {}}
        _, _, notes = made(g)
        self.assertTrue(any('mask' in n for n in notes), notes)


class Mix(unittest.TestCase):
    def test_remapped_mix_reaches_each_input(self):
        g = graph('DwaMixMaterial', {'mix': 0.5}, {'material0': 'r', 'material1': 'g', 'material2': 'b'}, {'r': RED, 'g': GREEN, 'b': BLUE})
        surface, source, _ = made(g)
        self.assertEqual([round(c, 5) for c in surface['color']], [round(c, 5) for c in plain(GREEN)['color']])
        self.assertEqual(source['node_graph']['root'], 'g')

    def test_between_two_inputs(self):
        g = graph('DwaMixMaterial', {'mix': 0.75}, {'material0': 'r', 'material1': 'g', 'material2': 'b'}, {'r': RED, 'g': GREEN, 'b': BLUE})
        surface, _, _ = made(g)
        g_, b_ = plain(GREEN)['roughness'], plain(BLUE)['roughness']
        self.assertAlmostEqual(surface['roughness'], g_ + (b_ - g_) * 0.5, places=5)


class Switch(unittest.TestCase):
    def test_the_chosen_material(self):
        g = graph('DwaSwitchMaterial', {'choice': 1}, {'material0': 'r', 'material1': 'b'}, {'r': RED, 'b': BLUE})
        surface, source, _ = made(g)
        self.assertEqual([round(c, 5) for c in surface['color']], [round(c, 5) for c in plain(BLUE)['color']])
        self.assertEqual(source['node_graph']['root'], 'b')

    def test_two_sided_front_is_the_material(self):
        g = graph('DwaTwoSidedMaterial', {}, {'front_material': 'r', 'back_material': 'b'}, {'r': RED, 'b': BLUE})
        surface, _, notes = made(g)
        self.assertEqual([round(c, 5) for c in surface['color']], [round(c, 5) for c in plain(RED)['color']])
        self.assertFalse(any('Two-Sided' in n for n in notes), notes)

    def test_two_sided_one_side_wired_is_named(self):
        g = graph('DwaTwoSidedMaterial', {}, {'front_material': 'r'}, {'r': RED})
        _, _, notes = made(g)
        self.assertTrue(any('Two-Sided' in n for n in notes), notes)


class Wrappers(unittest.TestCase):
    def wrapped(self, kind, params, key='input_material'):
        nodes = {'out': {'type': kind, 'parameters': params, 'inputs': {key: 'r'}},
                 'r': {'type': 'DwaBaseMaterial', 'parameters': dict(RED), 'inputs': {}}}
        surface, _, _ = made({'version': 1, 'root': 'out', 'nodes': nodes})
        return surface

    def test_color_correct_gain_and_saturation(self):
        surface = self.wrapped('DwaColorCorrectMaterial', {'gain': 0.5})
        for got, want in zip(surface['color'], plain(dict(RED, albedo=[0.4, 0.05, 0.05]))['color']):
            self.assertAlmostEqual(got, want, places=5)
        grey = self.wrapped('DwaColorCorrectMaterial', {'saturation': 0.0})['color']
        self.assertAlmostEqual(grey[0], grey[1], places=5)
        self.assertAlmostEqual(grey[1], grey[2], places=5)

    def test_color_correct_mix_and_off(self):
        half = self.wrapped('DwaColorCorrectMaterial', {'gain': 0.0, 'mix': 0.5})['color']
        self.assertAlmostEqual(half[0], plain(dict(RED, albedo=[0.4, 0.05, 0.05]))['color'][0], places=5)
        off = self.wrapped('DwaColorCorrectMaterial', {'gain': 0.0, 'on': False})['color']
        self.assertEqual([round(c, 5) for c in off], [round(c, 5) for c in plain(RED)['color']])

    def test_adjust_turns_the_diffuse_off(self):
        surface = self.wrapped('DwaAdjustMaterial', {'disable_diffuse': True})
        self.assertEqual([round(c, 5) for c in surface['color']], [0.0, 0.0, 0.0])

    def test_ray_switch_is_its_camera_material(self):
        nodes = {'out': {'type': 'RaySwitchMaterial', 'parameters': {}, 'inputs': {'default_material': 'r', 'camera_ray_material': 'b'}},
                 'r': {'type': 'DwaBaseMaterial', 'parameters': dict(RED), 'inputs': {}},
                 'b': {'type': 'DwaBaseMaterial', 'parameters': dict(BLUE), 'inputs': {}}}
        surface, _, _ = made({'version': 1, 'root': 'out', 'nodes': nodes})
        self.assertEqual([round(c, 5) for c in surface['color']], [round(c, 5) for c in plain(BLUE)['color']])

    def test_plain_switch(self):
        g = graph('SwitchMaterial', {'choice': 1}, {'material0': 'r', 'material1': 'b'}, {'r': RED, 'b': BLUE})
        surface, _, _ = made(g)
        self.assertEqual([round(c, 5) for c in surface['color']], [round(c, 5) for c in plain(BLUE)['color']])


class TwoSided(unittest.TestCase):
    def test_its_back_is_a_material_of_its_own(self):
        g = graph('DwaTwoSidedMaterial', {}, {'front_material': 'r', 'back_material': 'b'}, {'r': RED, 'b': BLUE})
        materials = {'': {'color': [.5] * 3}, 'two': {'shader': 'DwaBaseMaterial', 'native_shader': 'DwaTwoSidedMaterial', 'node_graph': g}}
        backs = layered.two_sided(materials)
        self.assertEqual(backs, {'two': 'two' + layered.BACK})
        back = materials['two' + layered.BACK]
        self.assertEqual(back['node_graph']['root'], 'b')
        self.assertEqual(back['native_shader'], 'DwaBaseMaterial')

    def test_the_record_says_so(self):
        import struct
        g = graph('DwaTwoSidedMaterial', {}, {'front_material': 'r', 'back_material': 'b'}, {'r': RED, 'b': BLUE})
        compiler = mm.Compiler()
        material = {'color': [.5] * 3, 'shader': 'DwaBaseMaterial', 'native_shader': 'DwaTwoSidedMaterial', 'node_graph': g, '_back_index': 3}
        record = compiler.material(material, 'two')
        flags = struct.unpack_from('<I', record, 46 * 4)[0]
        self.assertTrue(flags & mm.MATERIAL_TWO_SIDED)
        self.assertEqual(struct.unpack_from('<I', record, len(record) - 4)[0], 3)

    def test_the_kernel_picks_the_back(self):
        kernel = (ROOT / 'moonlightipr/src/device/kernel.cu').read_text(encoding='utf-8')
        self.assertIn('ML_INLINE unsigned sidedMaterial(', kernel)
        self.assertEqual(kernel.count('sidedMaterial(mesh.materialIds'), 2)
        loader = (ROOT / 'moonlightipr/session/scene_loader.cpp').read_text(encoding='utf-8')
        self.assertIn('material.backMaterial = int(in.value<uint32_t>());', loader)
        self.assertIn('if (mark != 0x68534c4d)', loader)


class Scene(unittest.TestCase):
    def test_the_mask_reaches_moonlightipr(self):
        sys.path.insert(0, str(ROOT / 'tools/soak'))
        import trace_properties as trace
        from moonray_modo import scene_settings
        values = scene_settings.complete({})
        values['preview_buffer'] = 'beauty'
        packed = []
        for mask in (0.2, 0.8):
            g = graph('DwaLayerMaterial', {'mask': mask}, {'material_A': 'a', 'material_B': 'b'}, {'a': RED, 'b': BLUE})
            made_ = trace.engines(trace.graph_scene(g, values), values)
            self.assertFalse(isinstance(made_['moonlightipr'], str) and made_['moonlightipr'].startswith('error'), made_['moonlightipr'])
            packed.append(made_['moonlightipr'])
        self.assertNotEqual(packed[0], packed[1])


if __name__ == '__main__':
    unittest.main()

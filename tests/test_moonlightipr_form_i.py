# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Scene form 'i' (the GPU ranks 1 to 3, 2026-12-07): what a MoonRay light gives MoonLightIPR beyond its shape and colour
(its shadow distances, ray termination, sidedness, a spot's falloff curve, aspect ratio and focal plane), a spherical
camera's Inside Out with an offset radius, and the session and kernel reading them."""
import struct
import sys
import types
import unittest
from pathlib import Path

for name in ('modo', 'lx', 'lxifc', 'lxu', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import entities, moonlightipr_scene as scene  # noqa: E402


def entity(kind, **parameters):
    return {'class': kind, 'identity': 'l', 'name': 'L', 'parameters': parameters}


class Extras(unittest.TestCase):
    def test_defaults_give_nothing(self):
        self.assertEqual(entities.light_extras(entity('RectLight'), 'RectLight', 'L', []), {})
        self.assertEqual(scene.light_extras({}, 'RectLight'), [0.0, 0.0, 1.0, 1.0e10, 4 << scene.EXTRA_FALLOFF_SHIFT])

    def test_shadow_distances_and_termination(self):
        held = entities.light_extras(entity('SphereLight', min_shadow_distance=0.5, max_shadow_distance=3.0, ray_termination=True),
                                     'SphereLight', 'L', [])
        self.assertEqual(held, {'shadow_near': 0.5, 'shadow_far': 3.0, 'ray_termination': True})
        packed = scene.light_extras(held, 'SphereLight')
        self.assertEqual(packed[:2], [0.5, 3.0])
        self.assertTrue(packed[4] & scene.EXTRA_TERMINATOR)

    def test_sidedness(self):
        self.assertEqual(entities.light_extras(entity('RectLight', sidedness=1), 'RectLight', 'L', []), {'reverse': True})
        self.assertEqual(entities.light_extras(entity('DiskLight', sidedness=2), 'DiskLight', 'L', []), {'two_sided': True})
        warnings = []
        entities.light_extras(entity('SphereLight', sidedness=1), 'SphereLight', 'L', warnings)
        self.assertTrue(warnings)
        self.assertTrue(scene.light_extras({'two_sided': True}, 'RectLight')[4] & scene.EXTRA_TWO_SIDED)

    def test_a_spots_falloff_aspect_and_focal_plane(self):
        held = entities.light_extras(entity('SpotLight', angle_falloff_type=1, aspect_ratio=2.0, focal_plane_distance=5.0), 'SpotLight', 'L', [])
        self.assertEqual(held, {'falloff_type': 1, 'aspect': 2.0, 'focal_plane': 5.0})
        packed = scene.light_extras(held, 'SpotLight')
        self.assertEqual(packed[2:4], [2.0, 5.0])
        self.assertEqual(packed[4] >> scene.EXTRA_FALLOFF_SHIFT, 1)


class Camera(unittest.TestCase):
    def test_inside_out_with_an_offset_radius_is_drawn(self):
        lens = entities.camera_projection(entity('SphericalCamera', inside_out=True, offset_radius=2.5))
        self.assertIsNotNone(lens)
        self.assertEqual(lens['inside_out_radius'], 2.5)
        self.assertNotIn('inside_out', lens)


class Session(unittest.TestCase):
    def test_the_loader_and_kernel_read_form_i(self):
        loader = (ROOT / 'moonlightipr/session/scene_loader.cpp').read_text(encoding='utf-8')
        self.assertIn('0x6b534c4d', loader)
        self.assertIn('light.twoSided = (extras & 2u) != 0;', loader)
        self.assertIn('camera.offsetRadius = in.value<float>();', loader)
        kernel = (ROOT / 'moonlightipr/src/device/kernel.cu').read_text(encoding='utf-8')
        for word in ('LIGHT_TWO_SIDED', 'terminatorLight(', 'params.cameraInsideOut', 'params.separation', 'light.rcpAspect',
                     'HIDDEN_FROM_MIRROR_THROUGH', 'shadowNear'):
            self.assertIn(word, kernel)
        self.assertIn(b'MLSk', (ROOT / 'kit/MoonRayForModo/python/moonray_modo/moonlightipr_scene.py').read_bytes())


class Materials(unittest.TestCase):
    """GPU ranks 4 and 5: a metal's edge colour (metallic_edge_color) and a normal given as a direction in render space
    (an RgbToNormalMap fed a colour)."""
    def test_a_metals_edge_colour_follows_its_record(self):
        from moonray_modo import moonlightipr_materials as mm
        compiler = mm.Compiler()
        plain = compiler.material({'shader': 'DwaBaseMaterial', 'color': [.5] * 3, 'native_shader': 'DwaMetalMaterial',
                                   'native_parameters': {}}, 'plain')
        edged = compiler.material({'shader': 'DwaBaseMaterial', 'color': [.5] * 3, 'native_shader': 'DwaMetalMaterial',
                                   'native_parameters': {'metallic_edge_color': [1.0, 0.2, 0.1]}}, 'edged')
        flags = lambda record: struct.unpack_from('<I', record, 46 * 4)[0]  # noqa: E731
        self.assertFalse(flags(plain) & mm.MATERIAL_EDGE_COLOR)
        self.assertTrue(flags(edged) & mm.MATERIAL_EDGE_COLOR)
        self.assertEqual([round(v, 5) for v in struct.unpack_from('<3f', edged, len(edged) - 12)], [1.0, 0.2, 0.1])

    def test_an_rgb_to_normal_map_fed_a_colour_is_a_render_space_normal(self):
        from moonray_modo import moonlightipr_materials as mm
        graph = {'version': 1, 'root': 'out', 'nodes': {
            'out': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'input_normal': 'n'}},
            'n': {'type': 'RgbToNormalMap', 'parameters': {'input': [0.0, 1.0, 0.0]}, 'inputs': {}}}}
        layers = mm.graph_layers({'node_graph': graph, 'native_parameters': {}}, lambda what: None)
        self.assertEqual([(layer['kind'], layer['effect'], layer.get('world_normal')) for layer in layers], [('constant', 'normal', True)])
        compiler = mm.Compiler()
        record = compiler.material({'shader': 'DwaBaseMaterial', 'color': [.5] * 3, 'native_shader': 'DwaBaseMaterial',
                                    'native_parameters': {}, 'node_graph': graph}, 'tilted')
        self.assertTrue(struct.unpack_from('<I', record, 46 * 4)[0] & mm.MATERIAL_WORLD_NORMAL)


class CoatNormal(unittest.TestCase):
    """The clear coat's own normal map (independent_clearcoat_normal, Use Independent Clearcoat Normal on): its layers on
    the coat's channel at the Clearcoat Normal Dial, and the material flagged. The user, 2026-12-07: the graph editor
    marked it as not drawn by MoonLightIPR."""
    def graph(self, independent=True, same=False):
        nodes = {'out': {'type': 'DwaBaseMaterial',
                         'parameters': {'clearcoat': 1.0, 'show_clearcoat': True, 'use_independent_clearcoat_normal': independent,
                                        'clearcoat_normal_dial': 0.5},
                         'inputs': {'input_normal': 'base', 'independent_clearcoat_normal': 'base' if same else 'coat'}},
                 'base': {'type': 'image', 'parameters': {'file': 'C:/nowhere/base.png', 'srgb': False}, 'inputs': {}},
                 'coat': {'type': 'image', 'parameters': {'file': 'C:/nowhere/coat.png', 'srgb': False}, 'inputs': {}}}
        return {'version': 1, 'root': 'out', 'nodes': nodes}

    def layers(self, graph):
        from moonray_modo import moonlightipr_materials as mm
        return mm.graph_layers({'node_graph': graph, 'native_parameters': graph['nodes']['out']['parameters']}, lambda what: None)

    def test_its_own_map_is_on_the_coats_channel_at_its_dial(self):
        coat = [layer for layer in self.layers(self.graph()) if layer['effect'] == 'normalCoat']
        self.assertEqual(len(coat), 1)
        self.assertTrue(coat[0]['path'].endswith('coat.png'))
        self.assertEqual(coat[0]['opacity'], 0.5)

    def test_off_or_the_surfaces_own_map_adds_nothing(self):
        self.assertFalse([l for l in self.layers(self.graph(independent=False)) if l['effect'] == 'normalCoat'])
        self.assertFalse([l for l in self.layers(self.graph(same=True)) if l['effect'] == 'normalCoat'])


if __name__ == '__main__':
    unittest.main()

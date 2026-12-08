# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay's normal map nodes in MoonLightIPR (graph_bake.bake_normal, moonlightipr_materials.graph_layers): baked by
MoonRay as the tangent-space normal map image they come to, and read as one. The user, 2026-12-07: "moonlightIPR needs
better support for nodes related to normal maps, like rgbtonormal converters". RgbToNormalMap takes its colour as a
normal in render space: baked where that colour is a normal TransformNormalMap brought from tangent space, said
otherwise. Projections, and a noise laid in space, are said too."""
import pathlib
import struct
import subprocess
import sys
import tempfile
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for name in ('lx', 'lxu', 'lxifc', 'modo', 'lxu.command', 'lxu.select', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
from moonray_modo import graph_bake, moonlightipr_materials as materials  # noqa: E402

RUNTIME = ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime'


def graph(**extra):
    nodes = {'surface': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'input_normal': 'n'}}}
    nodes.update(extra)
    return {'version': 1, 'root': 'surface', 'overrides': [], 'nodes': nodes}


def through_tangent(colour):
    return graph(t={'type': 'TransformNormalMap', 'parameters': {'transform': 0, 'decode_input_normal': True, 'input_normal': colour}, 'inputs': {}},
                 n={'type': 'RgbToNormalMap', 'parameters': {}, 'inputs': {'input': 't'}})


class Reasons(unittest.TestCase):
    def test_rgb_to_normal_through_tangent_space_bakes(self):
        self.assertIsNone(graph_bake.normal_reason(through_tangent([0.85, 0.5, 0.65]), 'n'))

    def test_a_render_space_colour_is_said(self):
        why = graph_bake.normal_reason(graph(n={'type': 'RgbToNormalMap', 'parameters': {'input': [0.5, 0.5, 1.0]}, 'inputs': {}}), 'n')
        self.assertIn('render space', why)

    def test_a_projection_is_said(self):
        why = graph_bake.normal_reason(graph(n={'type': 'ProjectTriplanarNormalMap', 'parameters': {}, 'inputs': {}}), 'n')
        self.assertIn('UVs alone', why)

    def test_render_to_tangent_is_said(self):
        made = through_tangent([0.5, 0.5, 1.0])
        made['nodes']['t']['parameters']['transform'] = 1
        self.assertIn('render to tangent', graph_bake.normal_reason(made, 'n'))

    def test_without_a_runtime_it_is_said_not_baked(self):
        source = {'native_shader': 'DwaBaseMaterial', 'native_parameters': {}, 'node_graph': through_tangent([0.5, 0.5, 1.0])}
        said = []
        made = materials.graph_layers(source, said.append, None)
        self.assertFalse([layer for layer in made if layer.get('effect') == 'normal'])
        self.assertTrue(any('RgbToNormalMap' in line for line in said), said)


class Switch(unittest.TestCase):
    """A SwitchNormalMap: its own choice is followed to the input it picks (cycling through 64, as MoonRay's); one whose
    choice a map makes is baked whole (the wiring audit, 2026-12-07), not taken at its own value."""
    def switched(self, **inputs):
        image = {'type': 'ImageNormalMap', 'parameters': {'texture': 'C:/nowhere/n.png'}, 'inputs': {}}
        return {'native_shader': 'DwaBaseMaterial', 'native_parameters': {},
                'node_graph': graph(n={'type': 'SwitchNormalMap', 'parameters': {'choice': 65}, 'inputs': dict({'input1': 'a'}, **inputs)},
                                    a=image, c={'type': 'CheckerboardMap', 'parameters': {}, 'inputs': {}})}

    def test_its_own_choice_reads_the_input_it_picks(self):
        said = []
        materials.graph_layers(self.switched(), said.append, None)
        # Choice 65 is input 1, the ImageNormalMap (said as that without a runtime), not the switch.
        self.assertTrue(any('ImageNormalMap' in line for line in said), said)

    def test_a_mapped_choice_is_baked(self):
        said = []
        made = materials.graph_layers(self.switched(choice='c'), said.append, None)
        self.assertFalse(made)
        self.assertTrue(any('SwitchNormalMap' in line for line in said), said)
        self.assertFalse(any('at its own value' in line for line in said), said)


class ImageNormalMapRead(unittest.TestCase):
    """An ImageNormalMap used as a normal map image is (0 to 1, by the UVs, not moved) is its image itself, at its own
    size (the user, 2026-12-07: "it cant do higher than 2K?"); one moved or read otherwise is baked."""
    def test_plain_is_the_image_itself(self):
        with tempfile.TemporaryDirectory() as folder:
            image = pathlib.Path(folder) / 'bumps.png'
            image.write_bytes(b'\0')
            made = graph(n={'type': 'ImageNormalMap', 'parameters': {'tangent_space_normal_texture': str(image)}, 'inputs': {}})
            said = []
            layers = materials.graph_layers({'native_shader': 'DwaBaseMaterial', 'native_parameters': {}, 'node_graph': made}, said.append, None)
        normal = [layer for layer in layers if layer.get('effect') == 'normal']
        self.assertEqual(said, [])
        self.assertEqual(len(normal), 1)
        self.assertEqual(normal[0]['path'], str(image))
        self.assertFalse(normal[0]['srgb'])

    def test_moved_or_encoded_otherwise_is_baked(self):
        for parameters in ({'scale': [2.0, 2.0]}, {'offset': [0.1, 0.0]}, {'rotation_angle': 30.0}, {'normal_encoding': 1}):
            node = {'type': 'ImageNormalMap', 'parameters': dict({'tangent_space_normal_texture': 'C:/maps/n.png'}, **parameters), 'inputs': {}}
            self.assertIsNone(materials.plain_image_normal(node), parameters)

    def test_a_bake_goes_past_2k(self):
        self.assertEqual(graph_bake.FINAL_TILE_LIMIT, 8192)


@unittest.skipUnless((RUNTIME / 'moonray.exe').is_file(), 'needs the kit runtime')
class Baked(unittest.TestCase):
    def test_the_bake_is_the_tangent_space_image(self):
        from moonray_modo import native, pfm_files
        env = native.environment(RUNTIME)
        for colour in ([0.5, 0.5, 1.0], [0.85, 0.5, 0.65]):
            path = graph_bake.bake_normal(through_tangent(colour), 'n', str(RUNTIME))
            with tempfile.TemporaryDirectory() as folder:
                target = pathlib.Path(folder) / 'baked.pfm'
                pfm_files.through_tiff(lambda tiff: subprocess.run(
                    [str(RUNTIME / 'oiiotool.exe'), str(path), '--ch', 'R,G,B', '-d', 'float', '--compression', 'none', '-o', str(tiff)],
                    env=env, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT), target)
                data = target.read_bytes()
            parts = data.split(b'\n', 3)
            w, h = map(int, parts[1].split())
            values = struct.unpack('<%df' % (w * h * 3), parts[3][:w * h * 12])
            middle = ((h // 2) * w + w // 2) * 3
            for got, wanted in zip(values[middle:middle + 3], colour):
                self.assertAlmostEqual(got, wanted, places=3)

    def test_moonlightipr_reads_it_as_a_normal_layer(self):
        source = {'native_shader': 'DwaBaseMaterial', 'native_parameters': {}, 'node_graph': through_tangent([0.85, 0.5, 0.65])}
        said = []
        made = materials.graph_layers(source, said.append, str(RUNTIME))
        normal = [layer for layer in made if layer.get('effect') == 'normal']
        self.assertEqual(len(normal), 1, said)
        self.assertTrue(normal[0]['path'].endswith('.exr'))
        self.assertFalse(normal[0]['srgb'])


if __name__ == '__main__':
    unittest.main()

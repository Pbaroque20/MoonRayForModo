# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR's averages of graph inputs it has no channel for (moonlightipr_materials.graph_averages).

A converted Shader Tree material wires its specular through Modo's strength curve: a Modo Blend dividing the specular
amount by an input-driven RampMap of the roughness layer. The baker refuses input-driven ramps, so the specular stayed
at its default of 1 where the form path had 0.8 over the curve, and the converted roughness-map cell came out 1.45x
MoonRay (materials soak, 2026-12-03). And oiiotool gives an 8-bit image's statistics in its own steps ("(of 255)"),
which were read as they stood: an 8-bit image averaged 130."""
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))

from moonray_modo import moonlightipr_materials as mm  # noqa: E402

STRENGTH = {'colors': [[0.99] * 3] * 5 + [[1.16745283019] * 3, [1.29921259843] * 3, [1.29921259843] * 3],
            'interpolations': [1] * 8, 'positions': [0.0, 0.1, 0.2, 0.35, 0.5, 0.7, 0.9, 1.0], 'ramp_type': 8}


def converted(file='checker.png'):
    return {'nodes': {
        'layer': {'type': 'modo_texture', 'parameters': {'file': file, 'color_space': 'raw', 'brightness': 1.0,
                                                         'contrast': 1.0, 'opacity': 1.0, 'gamma': 1.0}},
        'strength': {'type': 'RampMap', 'parameters': STRENGTH, 'inputs': {'input': 'layer'}},
        'fresnel': {'type': 'modo_blend', 'parameters': {'bg': [0.8, 0.8, 0.8], 'blend': 5}, 'inputs': {'fg': 'strength'}},
    }}


class GraphAverages(unittest.TestCase):
    def test_ramp_reads_its_keys_linearly(self):
        self.assertAlmostEqual(mm.ramp_at(STRENGTH, 0.3)[0], 0.99)
        self.assertAlmostEqual(mm.ramp_at(STRENGTH, 0.6)[0], (0.99 + 1.16745283019) / 2)
        self.assertAlmostEqual(mm.ramp_at(STRENGTH, 2.0)[0], 1.29921259843)
        self.assertIsNone(mm.ramp_at(dict(STRENGTH, interpolations=[2] * 8), 0.3))

    def test_converted_specular_is_the_amount_over_the_strength_curve(self):
        with mock.patch.object(mm, 'image_average', return_value=[0.5, 0.47, 0.5]):
            value = mm.expression_average(converted(), 'fresnel')
        self.assertAlmostEqual(value[0], 0.8 / 0.99, places=5)

    def test_an_unreadable_layer_gives_no_average(self):
        with mock.patch.object(mm, 'image_average', return_value=None):
            self.assertIsNone(mm.expression_average(converted(), 'fresnel'))
        graph = converted()
        graph['nodes']['layer']['parameters']['brightness'] = 1.5    # a correction the average would not follow
        with mock.patch.object(mm, 'image_average', return_value=[0.5] * 3):
            self.assertIsNone(mm.expression_average(graph, 'fresnel'))

    def test_converted_curves_are_left_to_the_gpu_as_the_forms(self):
        gtr = {'colors': [[v] * 3 for v in (0.0, 0.16, 0.22, 0.36, 0.5, 0.7, 0.9, 0.9)], 'interpolations': [1] * 8,
               'positions': [0.0, 0.1, 0.2, 0.35, 0.5, 0.7, 0.9, 1.0], 'ramp_type': 8}
        graph = converted()
        graph['nodes']['roughness'] = {'type': 'RampMap', 'parameters': gtr, 'inputs': {'input': 'layer'}}
        graph['nodes']['surface'] = {'type': 'DwaBaseMaterial', 'parameters': {},
                                     'inputs': {'roughness': 'roughness', 'specular': 'fresnel'}}
        graph['root'], graph['version'] = 'surface', 1
        source = {'shading_model': 'gtr', 'raw_roughness': 0.4, 'node_graph': graph}
        self.assertAlmostEqual(mm.transferred_curves(source), 0.8 / 0.99, places=6)
        # Another model's curve, or a roughness not wired through one, is not the Shader Tree's.
        self.assertIsNone(mm.transferred_curves(dict(source, shading_model='blinn')))
        del graph['nodes']['surface']['inputs']['roughness']
        self.assertIsNone(mm.transferred_curves(source))

    def test_eight_bit_statistics_are_made_zero_to_one(self):
        out = ('  256 x  256, 3 channel, float png\n    Stats Min: 40 40 40 (of 255)\n'
               '    Stats Avg: 130.35 120.27 129.65 (of 255)\n')
        made = subprocess.CompletedProcess([], 0, stdout=out)
        mm._AVERAGES.clear()
        with mock.patch('subprocess.run', return_value=made), \
                mock.patch('moonray_modo.native.tool', return_value=Path('oiiotool.exe')), \
                mock.patch('moonray_modo.native.environment', return_value={}):
            found = mm.image_average(__file__)
        mm._AVERAGES.clear()
        self.assertAlmostEqual(found[0], 130.35 / 255, places=6)
        self.assertAlmostEqual(found[1], 120.27 / 255, places=6)


if __name__ == '__main__':
    unittest.main()

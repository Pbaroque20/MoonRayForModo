# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A converted Shader Tree material inside a masked group, in MoonLightIPR (a can, 2026-12-04): its specular amount is
the group's where the mask is (0.04 under the label) and the material's elsewhere (0.67), a Modo Blend wired beneath the
strength curve. transferred_curves refused a wired amount, so the converter's refractive index (~398, a whole
reflectance weighted down by the amount) rendered as a mirror and the label vanished; now the amount is each point's
share of the lobe. And the Layer material the converter splits subsurface into is masked by a group value that is 0 on
both sides of the mask: read as 0, not the node's own Mask of 1."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))

from moonray_modo import moonlightipr_layered as ml, moonlightipr_materials as mm  # noqa: E402

GTR = {'colors': [[v] * 3 for v in (0.0, 0.16, 0.22, 0.36, 0.5, 0.7, 0.9, 0.9)], 'interpolations': [1] * 8,
       'positions': [0.0, 0.1, 0.2, 0.35, 0.5, 0.7, 0.9, 1.0], 'ramp_type': 8}
STRENGTH = {'colors': [[0.99] * 3] * 5 + [[1.16745283019] * 3, [1.29921259843] * 3, [1.29921259843] * 3],
            'interpolations': [1] * 8, 'positions': [0.0, 0.1, 0.2, 0.35, 0.5, 0.7, 0.9, 1.0], 'ramp_type': 8}


def can():
    return {'root': 'surface', 'version': 1, 'nodes': {
        'mask': {'type': 'modo_texture', 'parameters': {'file': 'mask.png', 'effect': 'groupMask'}},
        'rough': {'type': 'modo_texture', 'parameters': {'file': 'rough.png', 'effect': 'rough'}},
        'roughness': {'type': 'RampMap', 'parameters': GTR, 'inputs': {'input': 'rough'}},
        'strength': {'type': 'RampMap', 'parameters': STRENGTH, 'inputs': {'input': 'rough'}},
        'amount': {'type': 'modo_blend', 'parameters': {'bg': [0.67] * 3, 'fg': [0.04] * 3, 'blend': 0, 'opacity': 1.0},
                   'inputs': {'mask': 'mask'}},
        'fresnel': {'type': 'modo_blend', 'parameters': {'blend': 5}, 'inputs': {'bg': 'amount', 'fg': 'strength'}},
        'surface': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'roughness': 'roughness', 'specular': 'fresnel'}},
    }}


class MaskedGroupSpecular(unittest.TestCase):
    def test_a_wired_amount_is_handed_on_as_a_map(self):
        source = {'shading_model': 'gtr', 'raw_roughness': 0.2, 'node_graph': can()}
        self.assertIsNone(mm.transferred_curves(source))     # no list to take it: refused, as before
        maps = []
        self.assertEqual(mm.transferred_curves(source, maps), 1.0)
        self.assertEqual(maps, [('amount', 0.99)])

    def test_the_compiler_lays_the_amount_on_as_a_share(self):
        source = {'shading_model': 'gtr', 'raw_roughness': 0.2, 'node_graph': can()}
        baked = [{'kind': 'imageMap', 'path': 'amount.exr', 'effect': 'diffCol', 'blend': 'normal', 'opacity': 1.0}]
        original = mm.graph_layers
        seen = []
        mm.graph_layers = lambda src, note, runtime=None, **k: seen.append(src['node_graph']['nodes'][src['node_graph']['root']]) or baked
        try:
            layers = mm.specular_map_layers(source, 'amount', lambda what: None)
        finally:
            mm.graph_layers = original
        self.assertEqual(seen[0]['inputs'], {'albedo': 'amount'})
        self.assertEqual([layer['effect'] for layer in layers], ['specAmt'])

    def test_a_masked_group_value_the_same_both_sides_is_a_constant(self):
        graph = {'nodes': {'mask': {'type': 'modo_texture', 'parameters': {'file': 'mask.png'}},
                           'zero': {'type': 'modo_blend', 'parameters': {'bg': [0.0] * 3, 'fg': [0.0] * 3, 'blend': 0, 'opacity': 1.0},
                                    'inputs': {'mask': 'mask'}},
                           'apart': {'type': 'modo_blend', 'parameters': {'bg': [0.67] * 3, 'fg': [0.04] * 3, 'blend': 0},
                                     'inputs': {'mask': 'mask'}}}}
        self.assertEqual(mm.expression_average(graph, 'zero'), [0.0] * 3)
        self.assertIsNone(mm.expression_average(graph, 'apart'))

    def test_a_layer_material_masked_by_a_constant_takes_it(self):
        graph = {'root': 'layer', 'nodes': {
            'mask': {'type': 'modo_texture', 'parameters': {'file': 'mask.png'}},
            'zero': {'type': 'modo_blend', 'parameters': {'bg': [0.0] * 3, 'fg': [0.0] * 3, 'blend': 0, 'opacity': 1.0}, 'inputs': {'mask': 'mask'}},
            'A': {'type': 'DwaBaseMaterial', 'parameters': {'scattering_radius': 0.005}},
            'B': {'type': 'DwaBaseMaterial', 'parameters': {}},
            'layer': {'type': 'DwaLayerMaterial', 'parameters': {}, 'inputs': {'mask': 'zero', 'material_A': 'A', 'material_B': 'B'}}}}
        notes = []
        found, _ = ml.leaves(graph, 'layer', {}, notes.append)
        self.assertEqual(dict((i, w) for i, w, _ in found if w > 0), {'B': 1.0})
        self.assertEqual(notes, [])


if __name__ == '__main__':
    unittest.main()

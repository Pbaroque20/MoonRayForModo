# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR's Specular Amount layers (soak, materials 2026-12-01: a specular map on the form path changed the picture
1% in MoonLightIPR, 22% in MoonRay and XPU2). The layer goes to the _specShare channel as its share of the lobe, which is
then the most any amount can be, and each material row's amount its share too."""
import struct
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import moonlightipr_materials as materials


def row(layers):
    return {'name': 'm', 'base_layer_id': 'm', 'shader': 'DwaBaseMaterial', 'standard_material': True, 'color': [.5, .5, .5],
            'raw_color': [.5, .5, .5], 'roughness': .2, 'specular': [.8, .8, .8], 'layer_opacity': 1.0, 'layer_blend': 'normal',
            'material_groups': [], 'layers': layers}


class SpecularAmount(unittest.TestCase):
    def rows(self, layers):
        compiler = materials.Compiler()
        compiler.material({'material_stack': [row(layers)]}, 'spec')
        return [(struct.unpack_from('<I', r)[0], r) for r in compiler.layers], compiler

    def test_a_specular_amount_layer_reaches_the_share_channel(self):
        layer = {'kind': 'constant', 'effect': 'specAmount', 'value': [.4, .4, .4], 'opacity': 1.0, 'blend': 'normal', 'invert': False, 'groups': []}
        rows, compiler = self.rows([layer])
        share = materials.CHANNELS['_specShare']
        self.assertIn(share, [c for c, _ in rows])
        self.assertFalse(any('Specular Amount' in str(n) or 'specularAmount' in str(n) for n in getattr(compiler, 'notes', [])))

    def test_no_layer_no_share_rows(self):
        rows, _ = self.rows([])
        self.assertNotIn(materials.CHANNELS['_specShare'], [c for c, _ in rows])


if __name__ == '__main__':
    unittest.main()

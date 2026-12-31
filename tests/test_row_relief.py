# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What a Material row of the Shader Tree does to the relief of the rows under it, as Modo's own renderer has it (tools/probe_cl_row_blend_bump.py):
it takes their bumps and normal maps away where it covers in full, whatever its Blend Mode, and leaves them whole where it does not; a displacement
goes by its opacity. They were blended as colours are: two normals that lean nowhere, multiplied, made one that does, and the shading was tilted."""
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import graph, moonlightipr_materials as mm, moonshine, shader_tree_transfer  # noqa: E402
from moonray_modo.layers import BLENDS  # noqa: E402

BASE = {'color': [.8, .1, .05], 'raw_color': [.8, .1, .05], 'roughness': .3, 'metallic': 0, 'specular': [.04] * 3, 'standard_material': True, 'layers': []}
HEIGHT = {'kind': 'constant', 'effect': 'bump', 'value': [.5] * 3, 'opacity': 1.0, 'groups': []}
MOVED = dict(HEIGHT, effect='displace')


def stack(over, layer=HEIGHT, groups=()):
    """A row with relief on it, and another over it."""
    return [dict(BASE, base_layer_id='under', material_groups=[], layers=[dict(layer)]), dict(BASE, base_layer_id='over', material_groups=list(groups), **over)]


def relief(rows):
    """(the height a material's normal is bent by, the normal map under it, the height it is moved by) in MoonRay's scene."""
    lines, graph.DISPLACEMENT = [], []
    try:
        moonshine.emit_stack(rows, 'paint', 3, lines, {}, [1000000000])
        moved = [height for height, _ in graph.DISPLACEMENT]
    finally:
        graph.DISPLACEMENT = None
    found = shader_tree_transfer.objects(lines)
    known = lambda text: shader_tree_transfer.evaluate(found, shader_tree_transfer.literal(text))
    bent = next(held for kind, held in found.values() if kind == 'ModoTextureMap' and held.get('mode') == '1')
    return round(known(bent['height'])[0], 6), [round(v, 6) for v in known(bent['normal'])], round(known(moved[-1])[0], 6) if moved else None


def rows_of(rows):
    """MoonLightIPR's rows on the card: (channel, blend, value, opacity)."""
    compiler = mm.Compiler()
    compiler.material(dict(rows[-1], material_stack=rows), 'paint')
    names = {number: name for name, number in mm.CHANNELS.items()}
    return [(names.get(held[0], held[0]), held[1]) for held in (struct.unpack_from('<3I', layer) for layer in compiler.layers)]


class RowsOverRelief(unittest.TestCase):
    def test_one_that_covers_takes_it_away_whatever_its_blend_mode(self):
        for blend in BLENDS:
            with self.subTest(blend):
                self.assertEqual(relief(stack({'layer_blend': blend})), (0.0, [.5, .5, 1.0], None))

    def test_one_that_does_not_leaves_it_whole(self):
        for blend, opacity in (('normal', .05), ('normal', .5), ('normal', .95), ('multiply', .5), ('add', .5)):
            with self.subTest('%s %s' % (blend, opacity)):
                self.assertEqual(relief(stack({'layer_blend': blend, 'layer_opacity': opacity})), (.5, [.5, .5, 1.0], None))

    def test_in_a_group(self):
        for blend in ('normal', 'multiply', 'add'):
            with self.subTest(blend):
                self.assertEqual(relief(stack({}, groups=[{'id': 'g', 'blend': blend, 'opacity': 1.0}])), (0.0, [.5, .5, 1.0], None))
                self.assertEqual(relief(stack({}, groups=[{'id': 'g', 'blend': blend, 'opacity': .5}])), (.5, [.5, .5, 1.0], None))
        self.assertEqual(relief(stack({'layer_opacity': .5}, groups=[{'id': 'g', 'blend': 'normal', 'opacity': 1.0}])), (.5, [.5, .5, 1.0], None))

    def test_a_displacement_goes_by_opacity(self):
        for blend in ('normal', 'multiply', 'add', 'screen'):
            for opacity in (.25, 1.0):
                with self.subTest('%s %s' % (blend, opacity)):
                    self.assertEqual(relief(stack({'layer_blend': blend, 'layer_opacity': opacity}, MOVED))[2], .5 * (1 - opacity))
            self.assertEqual(relief(stack({}, MOVED, [{'id': 'g', 'blend': blend, 'opacity': .5}]))[2], .25)

    def test_moonlightipr_lays_its_rows_so(self):
        raised, flat = ('bump', 0), ('bump', 0)
        for blend in ('normal', 'multiply', 'add'):
            with self.subTest(blend):
                self.assertEqual([row for row in rows_of(stack({'layer_blend': blend})) if row[0] == 'bump'], [raised, flat])
                self.assertEqual([row for row in rows_of(stack({'layer_blend': blend, 'layer_opacity': .5})) if row[0] == 'bump'], [raised])
        # In a group that multiplies: before it opens, as every channel set in it is multiplied at its end.
        names = [name for name, _ in rows_of(stack({}, groups=[{'id': 'g', 'blend': 'multiply', 'opacity': 1.0}])) if name in ('bump', mm.LAYER_GROUP_BEGIN, mm.LAYER_GROUP_END)]
        self.assertEqual(names, ['bump', 'bump', mm.LAYER_GROUP_BEGIN, mm.LAYER_GROUP_END])
        self.assertEqual([row for row in rows_of(stack({'layer_blend': 'add', 'layer_opacity': .5}, MOVED)) if row[0] in ('displace', '_disp0')][-1][1], 0)


if __name__ == '__main__':
    unittest.main()

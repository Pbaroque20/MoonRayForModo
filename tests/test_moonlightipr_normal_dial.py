# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A material's normal dial in MoonLightIPR (moonlightipr_materials.normal_dial): how far its normal map bends the
surface, a number as the normal layers' opacity, a map wired to it as their mask. The user, 2026-12-07: the graph editor
said MoonLightIPR did not draw it; it was followed only as a number on an image's single layer, and the wiring audit
wires a map (a checker) to it."""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import moonlightipr_materials as materials  # noqa: E402
from moonray_modo import nodes  # noqa: E402


def material(parameters, normal_node=False, dial_image=False):
    graph = nodes.new('DwaBaseMaterial', dict(parameters))
    graph['nodes']['bumps'] = {'type': 'image', 'parameters': {'file': 'C:/maps/bumps.png', 'srgb': False}, 'inputs': {}}
    if normal_node:
        graph['nodes']['nm'] = {'type': 'normalmap', 'parameters': {}, 'inputs': {'in': 'bumps'}}
        graph['nodes']['surface']['inputs']['input_normal'] = 'nm'
    else:
        graph['nodes']['surface']['inputs']['input_normal'] = 'bumps'
    if dial_image:
        graph['nodes']['dial'] = {'type': 'image', 'parameters': {'file': 'C:/maps/dial.png', 'srgb': False}, 'inputs': {}}
        graph['nodes']['surface']['inputs']['input_normal_dial'] = 'dial'
    return {'native_shader': 'DwaBaseMaterial', 'native_parameters': dict(parameters), 'node_graph': graph}


def layers(source):
    said = []
    return materials.graph_layers(source, said.append, None), said


class NormalDial(unittest.TestCase):
    def test_a_number_is_the_normal_layers_opacity(self):
        made, said = layers(material(dict(input_normal_dial=0.4)))
        self.assertEqual(said, [])
        normal = [layer for layer in made if layer['effect'] == 'normal']
        self.assertEqual(len(normal), 1)
        self.assertAlmostEqual(normal[0]['opacity'], 0.4)

    def test_through_a_normal_map_node_too(self):
        made, _ = layers(material(dict(input_normal_dial=0.25), normal_node=True))
        normal = [layer for layer in made if layer['effect'] == 'normal']
        self.assertTrue(normal)
        self.assertTrue(all(abs(layer['opacity'] - 0.25) < 1e-9 for layer in normal))

    def test_full_by_default(self):
        made, _ = layers(material({}))
        self.assertEqual([layer['opacity'] for layer in made if layer['effect'] == 'normal'], [1.0])

    def test_a_map_wired_to_it_masks_the_normal_layer(self):
        made, said = layers(material({}, dial_image=True))
        self.assertFalse(any('average' in line for line in said), said)
        mask = next(layer for layer in made if layer['effect'] == 'layerMask')
        normal = next(layer for layer in made if layer['effect'] == 'normal')
        self.assertTrue(mask['path'].endswith('dial.png'))
        self.assertEqual(mask['mask_target'], normal['identity'])
        self.assertLess(made.index(mask), made.index(normal))
        self.assertEqual(normal['opacity'], 1.0)

    def test_the_dial_is_not_shown_at_its_average(self):
        said = []
        found = materials.graph_averages(material({}, dial_image=True), said.append, None)
        self.assertNotIn('input_normal_dial', found)
        self.assertEqual(said, [])


class ClearcoatNormal(unittest.TestCase):
    """A MoonShine material's coat as MoonRay draws it (graph_coat_bump): smooth over the material's normal map unless
    Use Independent Clearcoat Normal gives it one. The user, 2026-12-07: a normal map in MoonLightIPR also bent the coat."""
    def test_the_coat_is_smooth_over_a_normal_map(self):
        self.assertEqual(materials.graph_coat_bump(material(dict(clearcoat=1.0))), 0.0)

    def test_an_independent_coat_normal_that_is_the_normal_map_at_its_dial(self):
        source = material(dict(clearcoat=1.0, use_independent_clearcoat_normal=True, clearcoat_normal_dial=0.3))
        source['node_graph']['nodes']['surface']['inputs']['independent_clearcoat_normal'] = 'bumps'
        self.assertAlmostEqual(materials.graph_coat_bump(source), 0.3)

    def test_a_coat_normal_of_its_own_takes_no_share_of_the_surfaces(self):
        # Its own map is drawn on the coat's own channel since 2026-12-07 (graph_layers' coat rows); before, the coat was
        # drawn smooth, with a notice. It takes none of the surface's tilt.
        source = material(dict(clearcoat=1.0, use_independent_clearcoat_normal=True))
        graph = source['node_graph']
        graph['nodes']['coat'] = {'type': 'image', 'parameters': {'file': 'C:/maps/coat.png', 'srgb': False}, 'inputs': {}}
        graph['nodes']['surface']['inputs']['independent_clearcoat_normal'] = 'coat'
        said = []
        self.assertEqual(materials.graph_coat_bump(source, said.append), 0.0)
        self.assertEqual(said, [])

    def test_a_modo_material_keeps_its_clearcoat_bump_strength(self):
        self.assertEqual(materials.graph_coat_bump({'clearcoat_bump': 0.6}), 0.6)
        self.assertEqual(materials.graph_coat_bump({}), 1.0)


if __name__ == '__main__':
    unittest.main()

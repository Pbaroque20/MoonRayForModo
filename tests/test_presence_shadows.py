# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Automatic Presence Shadows: on where a material is cut out by a map, off where none is, whatever Render Settings say;
Render Settings' own while it is not chosen. What each renderer is given. No Modo or renderer launch."""
import sys
import unittest
from unittest import mock
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import presence_shadows, shader_tree_transfer


def graph(kind='DwaMetalMaterial', parameters=None, **inputs):
    return {'node_graph': {'root': 'surface', 'nodes': {'surface': {'type': kind, 'parameters': parameters or {}, 'inputs': inputs}}}}


def converted(effect, driver=None):
    """A graph Move Shader Tree Textures made of one texture layer: its presence is wired whatever the layer drives."""
    texture = shader_tree_transfer.PREFIX + 'texture'
    nodes = {'surface': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'presence': driver or texture}},
             texture: {'type': 'modo_texture', 'parameters': {'effect': effect}, 'inputs': {}, shader_tree_transfer.NODE_KEY: {'layer': 'a'}}}
    if driver:
        nodes[driver] = {'type': 'ImageMap', 'parameters': {}, 'inputs': {}}
    return {'node_graph': {'root': 'surface', 'nodes': nodes, 'shader_tree_transfer': {'version': 1}}}


class CutsOutTests(unittest.TestCase):
    def test_what_counts(self):
        self.assertTrue(presence_shadows.cuts_out({'layers': [{'effect': 'diffCol'}, {'effect': 'stencil'}]}))
        self.assertTrue(presence_shadows.cuts_out({'textures': {'stencil': {}}}))
        self.assertTrue(presence_shadows.cuts_out(graph(presence='img')))
        self.assertTrue(presence_shadows.cuts_out({'node_graph': {'nodes': {}, 'overrides': [{'inputs': {'presence': 'img'}}]}}))

    def test_a_texture_on_dissolve_counts(self):
        # A tester's planets, 2026-12-28: with nothing but these in the scene, the Earth under them was black.
        for kind in ('imageMap', 'gradient', 'noise', 'process'):
            self.assertTrue(presence_shadows.cuts_out({'presence': 1.0, 'layers': [{'effect': 'diffCol'}, {'kind': kind, 'effect': 'dissolve'}]}), kind)
        self.assertTrue(presence_shadows.cuts_out({'textures': {'dissolve': {}}}))

    def test_an_amount_of_its_own_counts(self):
        self.assertTrue(presence_shadows.cuts_out({'presence': .4}))
        self.assertTrue(presence_shadows.cuts_out(graph(parameters={'presence': .5})))
        self.assertTrue(presence_shadows.cuts_out({'native_shader': 'DwaMetalMaterial', 'native_parameters': {'presence': .3}}))
        self.assertFalse(presence_shadows.cuts_out(graph(parameters={'presence': 1.0})))

    def test_a_usd_surface_is_there_by_its_opacity(self):
        self.assertTrue(presence_shadows.cuts_out(graph('UsdPreviewSurface', opacity='img')))
        self.assertTrue(presence_shadows.cuts_out(graph('UsdPreviewSurface', {'opacity': .2})))
        # A map's own opacity says nothing of the surface.
        self.assertFalse(presence_shadows.cuts_out(graph('modo_blend', {'opacity': .2})))

    def test_every_row_of_a_stack_counts(self):
        cut, whole = {'layers': [{'effect': 'dissolve'}]}, {'layers': [], 'presence': 1.0}
        self.assertTrue(presence_shadows.cuts_out({'layers': [], 'material_stack': [cut, whole]}))
        self.assertTrue(presence_shadows.cuts_out({'layers': [], 'material_stack': [whole, dict(whole, presence=.5)]}))
        self.assertFalse(presence_shadows.cuts_out({'layers': [], 'material_stack': [whole, whole]}))

    def test_a_material_a_graph_takes_in_counts(self):
        self.assertTrue(presence_shadows.cuts_out({'material_stack': [dict(graph(albedo='img'), native_dependencies=[graph(presence='img')])]}))
        self.assertFalse(presence_shadows.cuts_out({'material_stack': [dict(graph(albedo='img'), native_dependencies=[graph(albedo='img')])]}))

    def test_a_converted_graph_counts_where_its_layers_did(self):
        self.assertTrue(presence_shadows.cuts_out(converted('stencil')))
        self.assertTrue(presence_shadows.cuts_out(converted('dissolve')))
        self.assertFalse(presence_shadows.cuts_out(converted('diffCol')))
        self.assertTrue(presence_shadows.cuts_out(converted('diffCol', driver='other')))

    def test_what_does_not(self):
        for material in ({}, {'layers': []}, {'layers': [{'effect': 'diffCol'}]}, graph(albedo='img'), {'node_graph': None}):
            self.assertFalse(presence_shadows.cuts_out(material))


class RenderValuesTests(unittest.TestCase):
    def values(self, chosen, material, typed):
        scene = {'materials': {'a': material}, 'render_settings': {'enable_presence_shadows': typed}}
        with mock.patch.object(presence_shadows, 'automatic', lambda: chosen):
            return presence_shadows.render_values(scene)['enable_presence_shadows']

    def test_automatic_decides_whatever_is_typed(self):
        stencil = {'layers': [{'effect': 'stencil'}]}
        self.assertTrue(self.values(True, stencil, 0))
        self.assertFalse(self.values(True, {}, 1))

    def test_a_dissolve_texture_lets_light_through(self):
        self.assertTrue(self.values(True, {'layers': [{'effect': 'dissolve'}]}, 0))

    def test_thin_glass_in_any_row(self):
        glass = {'thin_geometry': True, 'transmission': 1.0}
        for chosen in (True, False):
            with mock.patch('moonray_modo.native.thin_glass_shadows', lambda: chosen):
                self.assertEqual(self.values(True, {'material_stack': [glass, {}]}, 0), chosen)

    def test_not_chosen_leaves_render_settings(self):
        self.assertFalse(self.values(False, {'layers': [{'effect': 'stencil'}]}, 0))
        self.assertTrue(self.values(False, {}, 1))

    def test_off_unless_chosen_outside_modo(self):
        self.assertFalse(presence_shadows.automatic())


if __name__ == '__main__':
    unittest.main()

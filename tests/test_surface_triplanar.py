# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's Triplanar projection on surfaces (the user, 2026-12-03: "we also need to make sure triplanar projection works as
well"), as measured on Modo's renders (tools/probe_cl_surface_triplanar.py, tools/fit_surface_triplanar.py): three
planar images, X (z, y), Y (x, z), Z (x, y), in the locator's space, weighted by max(|n_i| - 0.5, 0) to the power
1 + 25 x Blending Hardness. MoonRay and XPU2 draw it through ModoProjectionMap projection 6 (a plane's coordinates, or
its weight), the kit adding the three images up; MoonLightIPR through its LAYER_TRIPLANAR rows. No Modo."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import coordinates  # noqa: E402

LAYER = {'projection': 'triplanar', 'locator_matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
         'uv_matrix': [1, 0, 0, 0, 1, 0], 'rotation': 0, 'scale': [1, 1], 'axis': 'z', 'triplanar_hardness': 0.5}


class SurfaceTriplanar(unittest.TestCase):
    def test_each_plane_and_its_weight_is_a_projection_map(self):
        for plane in range(3):
            for output in (0, 1):
                values = coordinates.per_point(dict(LAYER, triplanar_plane=plane, triplanar_output=output))
                self.assertEqual(values['projection'], 6)
                self.assertEqual((values['plane'], values['output']), (plane, output))
                self.assertEqual(values['hardness'], 0.5)

    def test_the_corners_hold_its_z_plane(self):
        placed = coordinates.corner_layer(LAYER)
        self.assertEqual((placed['projection'], placed['axis']), ('planar', 'z'))
        self.assertIs(coordinates.corner_layer(dict(LAYER, projection='cubic'))['projection'], 'cubic')

    def test_the_layer_is_three_images_added_by_their_weights(self):
        from moonray_modo import graph, native
        made = []

        def node(kind, attributes):
            made.append((kind, dict(attributes)))
            return 'n%d' % (len(made) - 1)

        held = native.surface_projections
        native.surface_projections = lambda: True
        held_over = graph.layer_over
        try:
            def drawn(layer, *args, **kwargs):
                if layer.get('triplanar_plane') is None:
                    return held_over(layer, *args, **kwargs)
                return ('image%d' % layer['triplanar_plane'], None, 'normal')
            graph.layer_over = drawn
            result = graph.triplanar_over(dict(LAYER, coordinate_key='k'), 'diffCol', None, {}, node, lambda v: str(v), {}, False, False)
        finally:
            graph.layer_over = held_over
            native.surface_projections = held
        weights = [a for k, a in made if k == 'ModoProjectionMap']
        self.assertEqual(sorted(a['plane'] for a in weights), ['0', '1', '2'])
        self.assertTrue(all(a['output'] == '1' and a['projection'] == '6' for a in weights))
        products = [a for k, a in made if k == 'OpMap' and a['operation'] == '2']
        self.assertEqual(sorted(a['op1'] for a in products), ['image0', 'image1', 'image2'])
        self.assertIsNone(result[1])
        self.assertEqual(result[2], 'normal')


if __name__ == '__main__':
    unittest.main()

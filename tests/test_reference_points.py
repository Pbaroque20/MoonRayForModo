# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Rest positions (ref_P) are asked for only where glitter or a graph's node is in reference space, and are written as MoonRay
reads them."""
import re
import sys
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import map_library, rdla, reference_points
SOURCES = ROOT / 'upstream/openmoonray/moonray'


def native(**parameters):
    return {'native_shader': 'DwaBaseMaterial', 'native_parameters': parameters}


class Wanted(unittest.TestCase):
    def test_only_glitter_in_reference_space_asks(self):
        self.assertFalse(reference_points.wanted({'': native()}))
        self.assertFalse(reference_points.wanted({'': native(show_glitter=True, glitter_space=4)}))
        self.assertTrue(reference_points.wanted({'': native(show_glitter=True, glitter_space=5)}))
        # Glitter's space left unset is MoonRay's own, reference space.
        self.assertTrue(reference_points.wanted({'': native(show_glitter=True)}))
        self.assertFalse(reference_points.wanted({'': native(glitter_space=5)}))

    def test_a_graph_node_or_a_layer_of_the_stack_asks_too(self):
        graph = {'nodes': {'n': {'type': 'DwaMetalMaterial', 'parameters': {'show_glitter': True, 'glitter_space': 5}}}}
        self.assertTrue(reference_points.wanted({'a': {'node_graph': graph}}))
        self.assertTrue(reference_points.wanted({'a': {'material_stack': [native(show_glitter=True)]}}))
        self.assertFalse(reference_points.wanted({'a': {'native_shader': 'DwaEmissiveMaterial', 'native_parameters': {'show_glitter': True}}}))

    def asks(self, kind, **parameters):
        return reference_points.wanted({'a': {'node_graph': {'nodes': {'n': {'type': kind, 'parameters': parameters}}}}})

    def test_a_node_of_the_library_in_reference_space_asks(self):
        # (Until 2026-12-29 only glitter did: MoonRay drew a surface with a projection in reference space pink or black.)
        self.assertTrue(self.asks('ProjectPlanarMap', use_reference_space=True))
        self.assertFalse(self.asks('ProjectPlanarMap', use_reference_space=False))
        self.assertFalse(self.asks('ProjectPlanarMap'))
        for kind, setting, elsewhere in (('ProjectTriplanarMap_v2', 'input_position_source', (0, 2)), ('NoiseMap_v2', 'space', (0, 2, 4, 6, 7)),
                                         ('GradientMap', 'space', (0, 2, 4)), ('DistortNormalMap', 'noise_space', (2, 4)),
                                         ('OpenVdbMap', 'texture_coordinates', (0, 2)), ('TransformSpaceMap', 'to_space', (0, 2, 4))):
            asks = 1 if setting in ('input_position_source', 'texture_coordinates') else 5
            self.assertTrue(self.asks(kind, **{setting: asks}), kind)
            for value in elsewhere:
                self.assertFalse(self.asks(kind, **{setting: value}), (kind, value))
            self.assertFalse(self.asks(kind), kind)
        self.assertFalse(self.asks('TransformSpaceMap', from_space=5), 'out of tangent space it goes by the surface as it is')
        self.assertTrue(self.asks('DeformationMap'))
        for kind in ('ImageMap', 'image', 'surface', None):
            self.assertFalse(self.asks(kind), kind)

    def test_what_a_material_takes_in_asks_too_and_is_looked_at_once(self):
        inner = native(show_glitter=True)
        layered = {'native_shader': 'DwaLayerMaterial', 'native_dependencies': [native(), inner]}
        layered['material_stack'] = [layered]
        self.assertTrue(reference_points.wanted({'a': layered}))
        inner['native_parameters'] = {}
        inner['native_dependencies'] = [layered]
        self.assertFalse(reference_points.wanted({'a': layered, 'b': None}))

    @unittest.skipUnless(SOURCES.is_dir(), "needs MoonRay's sources")
    def test_every_node_that_needs_them_is_known(self):
        found = set()
        for folder in ('moonshine/dso', 'moonray/dso'):
            for path in (SOURCES / folder).glob('*map/**/*.cc'):
                if re.search(r'mRequiredAttributes\.push_back\([\w.]*mRefPKey\)', path.read_text(encoding='utf-8', errors='replace')):
                    found.add(path.stem)
        known = {kind for kind in map_library.catalog() if reference_points.asking(kind) or kind in reference_points.ALWAYS}
        # (The library has the second OpenVdbMap under the first's name.)
        self.assertGreater(len(known), 20)
        self.assertEqual(known, {kind for kind in found if kind in map_library.catalog()})


class Written(unittest.TestCase):
    def test_rest_positions_are_a_vector_at_each_point_named_ref_P(self):
        rest = [[0, 0, 0], [1, 0, 0], [0, 1, 0]]
        scene = {'camera': {'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 4, 1], 'focal_mm': 50, 'film_mm': 36},
                 'materials': {'': {'color': [.5, .5, .5]}},
                 'meshes': [{'name': 'T', 'identity': 't', 'vertices': rest, 'faces': [[0, 1, 2]], 'matrix': rdla.IDENTITY,
                             'point_attributes': {'ref_P': {'kind': 'vec3', 'values': rest}}}]}
        text = rdla.scene_text(scene)
        self.assertIn('["vec3f_key"] = "ref_P"', text)
        block = text[text.index('["vec3f_key"] = "ref_P"'):]
        self.assertIn('["rate"] = 4', block[:200])
        self.assertIn('["vec3f_values_0"]', block[:300])



class RestNormals(unittest.TestCase):
    """A node in reference space goes by the surface's normal there too: worked out from the positions it is each polygon's own, and
    a projection's sides met in strips along a column's polygons (2026-12-29)."""
    def fold(self, **more):
        # Two squares that meet along an edge, bent by 90 degrees as rendered and by 20 at rest.
        import math
        side = lambda degrees: [math.cos(math.radians(degrees)), math.sin(math.radians(degrees))]
        points = lambda degrees: [[-1.0, 0.0, z] for z in (0.0, 1.0)] + [[0.0, 0.0, z] for z in (0.0, 1.0)] + [side(degrees) + [z] for z in (0.0, 1.0)]
        return dict({'name': 'fold', 'material': 'a', 'vertices': points(90), 'faces': [[0, 1, 3, 2], [2, 3, 5, 4]],
                     'point_attributes': {'ref_P': {'kind': 'vec3', 'values': points(20)}}}, **more)

    def normals(self, mesh):
        held = (reference_points.with_rest_normals(mesh).get('corner_attributes') or {}).get('ref_N')
        return None if held is None else [[round(v, 3) for v in normal] for normal in held['values']]

    def test_they_are_smoothed_as_the_mesh_is(self):
        flat, bent = [0.0, 1.0, 0.0], [-0.342, 0.94, 0.0]
        smooth = [-0.174, 0.985, 0.0]
        self.assertEqual(self.normals(self.fold(material_smoothing={'a': 40.0})), [flat, flat, smooth, smooth, smooth, smooth, bent, bent])
        # (By how far it bends at rest: as rendered it has a hard edge there.)
        self.assertEqual(self.normals(self.fold(material_smoothing={'a': 10.0})), [flat] * 4 + [bent] * 4)

    def test_none_where_they_would_say_nothing_or_nobody_knows_them(self):
        for more in ({'subdivision': True}, {'smooth': False}, {'point_attributes': {}}, {'normals': [[0.0, 1.0, 0.0]] * 8}):
            mesh = self.fold(**more)
            self.assertIs(reference_points.with_rest_normals(mesh), mesh, more)

    def test_only_on_what_wears_a_node_in_reference_space(self):
        graph = {'node_graph': {'nodes': {'n': {'type': 'ProjectPlanarMap', 'parameters': {'use_reference_space': True}}}}}
        flakes = native(show_glitter=True)
        self.assertEqual(reference_points.facing({'a': graph, 'b': flakes, 'c': {}, 'd': {'material_stack': [graph]}}), {'a', 'd'})


if __name__ == '__main__':
    unittest.main()

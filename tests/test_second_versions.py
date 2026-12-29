# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""ProjectTriplanarMap and ProjectTriplanarNormalMap reach the renderers as their second versions (map_library.written),
the ones XPU2 has: a tester's scene with the first on its displacement went to MoonRay XPU whole (2026-12-29). No Modo,
no renderer."""
import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tests'))
from moonray_modo import map_library, nodes, rdla  # noqa: E402
from test_production import scene  # noqa: E402


class SecondVersions(unittest.TestCase):
    def graph(self, **settings):
        graph = nodes.new()
        graph['nodes']['tri'] = {'type': 'ProjectTriplanarMap', 'parameters': dict({'number_of_textures': 3, 'transition_width': .3}, **settings)}
        graph['nodes']['height'] = {'type': 'NormalDisplacement', 'parameters': {'height_multiplier': .1}, 'inputs': {'height': 'tri'}}
        graph['nodes']['bumps'] = {'type': 'ProjectTriplanarNormalMap', 'parameters': dict({'random_seed': 4}, **settings)}
        graph['nodes']['surface']['inputs'].update(albedo='tri', input_normal='bumps')
        graph['displacement'] = 'height'
        return graph

    def written(self, graph):
        value = scene()
        value['materials']['']['node_graph'] = graph
        return rdla.scene_text(value)

    def test_written_as_the_version_xpu2_has(self):
        graph = self.graph()
        given = copy.deepcopy(graph)
        text = self.written(graph)
        for kind in ('ProjectTriplanarMap', 'ProjectTriplanarNormalMap'):
            self.assertIn(kind + '_v2(', text)
            self.assertNotIn(kind + '(', text)
        # Its own settings with it, on the surface and on the displacement alike.
        self.assertEqual(text.count('["transition_width"] = 0.3'), 2)
        self.assertIn('["random_seed"] = 4', text)
        self.assertRegex(text, r'\["height"\] = bind\(ProjectTriplanarMap_v2\(')
        # The artist's graph keeps the nodes it has.
        self.assertEqual(graph, given)

    def test_settings_the_second_has_not_are_left_out(self):
        graph = self.graph(use_reference_space=False)
        graph['nodes']['tri']['parameters']['debug_mode'] = 0
        text = self.written(graph)
        self.assertIn('ProjectTriplanarMap_v2(', text)
        self.assertNotIn('use_reference_space', text)
        self.assertNotIn('debug_mode', text)

    def test_reference_space_stays_with_the_first(self):
        # The normal maps' two versions turn their normals another way there, and XPU2 follows it in neither.
        text = self.written(self.graph(use_reference_space=True))
        self.assertNotIn('_v2(', text)
        self.assertIn('ProjectTriplanarNormalMap(', text)
        self.assertIn('["use_reference_space"] = true', text)

    def test_the_two_versions_take_the_same_settings(self):
        catalog = map_library.catalog()
        for first, second in map_library.SECOND_VERSIONS.items():
            own, other = catalog[first]['attributes'], catalog[second]['attributes']
            self.assertEqual(set(own) - set(other) - {'debug_mode'}, {'use_reference_space'}, first)
            for key in set(own) & set(other):
                for told in ('type', 'default', 'enum', 'flags', 'interface'):
                    self.assertEqual(own[key].get(told), other[key].get(told), (first, key, told))
            # And left alone the second works from the surface's own positions and normals, as the first does.
            self.assertEqual(int(other['input_position_source']['default']), 0, second)

    def test_xpu2_has_what_is_written(self):
        text = (ROOT / 'xpu2/interactive/map_admission.h').read_text(encoding='utf-8')
        for second in map_library.SECOND_VERSIONS.values():
            self.assertIn('m.emplace("%s"' % second, text)


if __name__ == '__main__':
    unittest.main()

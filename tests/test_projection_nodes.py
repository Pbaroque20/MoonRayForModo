# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The projections MoonRay has two versions of reach every renderer as the artist's graph has them, and XPU2 shades both: a
tester's scene with a ProjectTriplanarMap on its displacement went to MoonRay XPU whole (2026-12-29). No Modo, no renderer."""
import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tests'))
sys.path.insert(0, str(ROOT / 'tools/soak'))
from moonray_modo import nodes, rdla  # noqa: E402
import make_moonshine_support  # noqa: E402
from test_production import scene  # noqa: E402


class Projections(unittest.TestCase):
    def test_written_as_the_graph_has_them(self):
        for version, reference in (('', {'use_reference_space': True}), ('_v2', {'input_position_source': 1})):
            graph = nodes.new()
            graph['nodes']['tri'] = {'type': 'ProjectTriplanarMap' + version, 'parameters': dict({'transition_width': .3}, **reference)}
            graph['nodes']['height'] = {'type': 'NormalDisplacement', 'parameters': {'height_multiplier': .1}, 'inputs': {'height': 'tri'}}
            graph['nodes']['bumps'] = {'type': 'ProjectTriplanarNormalMap' + version, 'parameters': {'random_seed': 4}}
            graph['nodes']['surface']['inputs'].update(albedo='tri', input_normal='bumps')
            graph['displacement'] = 'height'
            given = copy.deepcopy(graph)
            value = scene()
            value['materials']['']['node_graph'] = graph
            text = rdla.scene_text(value)
            with self.subTest(version=version):
                self.assertRegex(text, r'\["height"\] = bind\(ProjectTriplanarMap%s\(' % version)
                self.assertIn('ProjectTriplanarNormalMap%s("' % version, text)
                self.assertNotIn('ProjectTriplanarMap%s("' % ('' if version else '_v2'), text)
                self.assertIn('["use_reference_space"] = true' if not version else '["input_position_source"] = 1', text)
                self.assertEqual(graph, given)

    def test_xpu2_has_every_version(self):
        for kind in ('ProjectTriplanarMap', 'ProjectTriplanarNormalMap', 'ProjectCameraMap', 'ProjectTriplanarMap_v2',
                     'ProjectTriplanarNormalMap_v2', 'ProjectCameraMap_v2', 'ProjectCameraNormalMap', 'ProjectPlanarNormalMap',
                     'ProjectPlanarMap', 'ProjectSphericalMap', 'ProjectCylindricalMap', 'ProjectTriplanarUdimMap'):
            self.assertIn(kind, make_moonshine_support.SHADED)


if __name__ == '__main__':
    unittest.main()

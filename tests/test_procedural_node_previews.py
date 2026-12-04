# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo procedurals in the MoonShine graph editor draw a picture on their node (node_previews: the user, 2026-12-02,
"node previews are critical"). In 0.5 only image nodes had one; nodes MoonRay works out came out white in Modo, as of a
texture it could not open. A node MoonRay can draw on its own that reads no image file is rendered for its picture again;
a procedural's picture is framed over a few of its features (its Scale times its locator's size) and off the plane
z = 0, where Organic Scatter and Skins FrogSkin drew black; a Waveform or Process with nothing wired in reshapes a ramp
across the picture, so that its curve shows (alone it reshaped black). The previews of all 157 procedural kinds were
rendered outside Modo with these: none flat (scratchpad preview_check2.py)."""
import ast
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python'
sys.path.insert(0, str(KIT))
for _m in ('lx', 'lxu', 'lxifc', 'modo'):
    sys.modules.setdefault(_m, types.ModuleType(_m))
from moonray_modo import graph_bake, node_defaults, nodes  # noqa: E402

NAMES = ('rendered', 'preview_graph', 'frame', 'PREVIEW_RAMP')


def functions():
    tree = ast.parse((KIT / 'moonray_modo/node_previews.py').read_text(encoding='utf-8'))
    body = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name in NAMES)
            or (isinstance(n, ast.Assign) and any(getattr(t, 'id', None) in NAMES for t in n.targets))]
    space = {'graph_bake': graph_bake, 'nodes': nodes, '__name__': 'moonray_modo.node_previews', '__package__': 'moonray_modo'}
    exec(compile(ast.Module(body=body, type_ignores=[]), 'node_previews', 'exec'), space)
    return types.SimpleNamespace(**{name: space[name] for name in NAMES})


def graph_of(kind, **values):
    params = dict(node_defaults.parameters(kind), **values)
    return {'version': 1, 'root': 'm', 'nodes': {'p': {'type': kind, 'parameters': params, 'inputs': {}},
                                                 'm': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'albedo': 'p'}}}}


class ProceduralNodePreviews(unittest.TestCase):
    def setUp(self):
        self.f = functions()

    def test_a_procedural_is_rendered_for_its_picture(self):
        source = graph_of('modo_procedural_Organic_Cellular')
        self.assertTrue(self.f.rendered(nodes.effective(source), 'p'))

    def test_a_procedural_is_framed_by_its_scale_and_size_off_the_plane(self):
        source = graph_of('modo_procedural_Skins_Camo')
        framed = self.f.frame(source, nodes.effective(source), 'p')
        self.assertEqual(framed['extent'], 8.0)
        self.assertGreater(framed['depth'], 0.0)
        small = graph_of('modo_procedural_Organic_Cellular', size=[0.5, 0.5, 0.5])
        self.assertEqual(self.f.frame(small, nodes.effective(small), 'p')['extent'], 1.0)

    def test_other_maps_keep_one_unit_of_uv(self):
        source = {'version': 1, 'root': 'm', 'nodes': {'r': {'type': 'RampMap', 'parameters': {'space': nodes.SPACE_TEXTURE}, 'inputs': {}},
                                                       'm': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'albedo': 'r'}}}}
        self.assertIsNone(self.f.frame(source, nodes.effective(source), 'r'))

    def test_a_waveform_alone_reshapes_a_ramp(self):
        graph = nodes.effective(graph_of('modo_procedural_Waveforms_Ramp'))
        shown = self.f.preview_graph(graph, 'p')
        self.assertEqual(shown['nodes']['p']['inputs']['input'], self.f.PREVIEW_RAMP)
        self.assertNotIn(self.f.PREVIEW_RAMP, graph['nodes'])          # the editor's graph is left as it is
        self.assertTrue(self.f.rendered(graph, 'p'))

    def test_a_wired_waveform_reshapes_what_is_wired(self):
        source = graph_of('modo_procedural_Waveforms_Ramp')
        source['nodes']['n'] = {'type': 'modo_procedural_noise', 'parameters': node_defaults.parameters('modo_procedural_noise'), 'inputs': {}}
        source['nodes']['p']['inputs']['input'] = 'n'
        graph = nodes.effective(source)
        self.assertIs(self.f.preview_graph(graph, 'p'), graph)

    def test_a_chain_with_an_image_keeps_its_file_picture(self):
        graph = {'version': 1, 'root': 'm', 'nodes': {
            'i': {'type': 'image', 'parameters': {'file': 'C:/nowhere/x.png'}, 'inputs': {}},
            'c': {'type': 'invert', 'parameters': {}, 'inputs': {'input': 'i'}},
            'm': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'albedo': 'c'}}}}
        self.assertFalse(self.f.rendered(nodes.effective(graph), 'c'))


if __name__ == '__main__':
    unittest.main()

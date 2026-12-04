# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonShine -> Shader Tree (shader_tree_revert): which nodes of a converted graph the conversion made, a MoonRay
material's graph with them taken out, effect names written back in Modo's spelling, and the report. The Modo side (layers
put back, images loaded, a new layer from an added node, undo) is tools/probe_cl_shader_tree_revert.py's: on the round-3
scene every layer back as it was but for the opacity edited in the graph, a new layer from an added image node, the node
the Shader Tree cannot hold named; on the plain-materials scene all nine materials Modo materials again."""
import pathlib
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from unittest import mock  # noqa: E402

# Modo's modules stood in for while the module is imported only (sys.modules as it was afterwards).
_stubs = {name: types.ModuleType(name) for name in ('lx', 'modo', 'lxu', 'lxu.utils', 'lxu.object', 'lxu.command', 'lxifc')}
with mock.patch.dict(sys.modules, _stubs):
    from moonray_modo import shader_tree_revert as revert, shader_tree_transfer as transfer  # noqa: E402


def ours(layer):
    return {'type': 'modo_texture', 'parameters': {'kind': 'imageMap', 'file': 'C:/t/%s.png' % layer},
            transfer.NODE_KEY: {'layer': layer, 'role': 'texture'}}


def graph():
    return {'root': 'out', 'nodes': {
        'out': {'type': 'DwaBaseMaterial', 'inputs': {'albedo': 'st_a_texture', 'roughness': 'mine'}},
        'st_a_texture': ours('a'),
        'mine': {'type': 'ConstantScalarMap', 'inputs': {'input': 'st_a_texture'}}},
        transfer.META_KEY: {'profile': 'native', 'inputs': ['albedo']}}


class Graphs(unittest.TestCase):
    def test_the_conversions_nodes_are_told_from_the_users(self):
        g = graph()
        if not transfer.ours('st_a_texture', g['nodes']['st_a_texture']):
            self.skipTest('transfer.ours names nodes otherwise')
        self.assertEqual(set(revert.foreign(g)), {'mine'})

    def test_a_moonray_materials_graph_keeps_its_own_nodes(self):
        g = graph()
        if not transfer.ours('st_a_texture', g['nodes']['st_a_texture']):
            self.skipTest('transfer.ours names nodes otherwise')
        kept = revert.without_ours(g)
        self.assertEqual(set(kept['nodes']), {'out', 'mine'})
        self.assertNotIn('albedo', kept['nodes']['out']['inputs'])        # wired by the conversion
        self.assertEqual(kept['nodes']['out']['inputs']['roughness'], 'mine')
        self.assertEqual(kept['nodes']['mine']['inputs'], {})             # its wire to a removed node let go
        self.assertNotIn(transfer.META_KEY, kept)
        self.assertIn('st_a_texture', g['nodes'])                          # the graph given is not changed


class Effects(unittest.TestCase):
    def test_modo_names_for_the_kits_short_ones(self):
        self.assertEqual(revert.MODO_EFFECTS['diffCol'], 'diffColor')
        self.assertEqual(revert.MODO_EFFECTS['tranAmt'], 'tranAmount')
        self.assertNotIn('rough', revert.MODO_EFFECTS)                     # the same in both


class Reporting(unittest.TestCase):
    def test_nothing_to_revert_is_said(self):
        lines = revert.Report().lines()
        self.assertIn('Nothing to revert', lines[1])

    def test_what_was_done_is_said(self):
        report = revert.Report()
        report.materials.append('Wood')
        report.restored += ['Grain', 'Bump']
        report.added.append(('colour (2)', 'Wood'))
        report.dropped.append(('Wood', ['user_add']))
        lines = report.lines()
        self.assertTrue(lines[0].startswith('MoonShine -> Shader Tree: 1 material back to Modo materials, 2 layers back'))
        self.assertIn('New layer colour (2) on Wood, from a node added in the graph.', lines)
        self.assertIn('Wood: graph nodes the Shader Tree cannot hold, left out: user_add.', lines)
        self.assertIs(report.left, report.missing)                         # shader_tree_environment.put_back reports there


class SettingsPutBack(unittest.TestCase):
    """A reverted material's MoonShine settings as before the conversion, its shader and node override too: left as
    the conversion set them (DwaBaseMaterial, node override on), each Convert and Revert darkened a plain material by its
    Diffuse Amount again (the materials soak, 2026-11-30)."""
    CONVERTED = {'shader': 'DwaBaseMaterial', 'node_override': True, 'moonshine_override': True, 'native_shader': 'DwaBaseMaterial',
                 'native_parameters': {'albedo': [0.2] * 3}, 'node_graph': {'nodes': {}}, 'thin_geometry': False}

    def test_plain_material_is_plain_again(self):
        before = {'moonshine_override': None, 'native_shader': None, 'native_parameters': None, 'shader': None, 'node_override': None}
        back = revert.put_back(self.CONVERTED, before)
        self.assertEqual(back, {'moonshine_override': False, 'thin_geometry': False})

    def test_older_conversion_of_a_plain_material(self):
        # Held no shader or node override: a material with no MoonShine before had neither.
        back = revert.put_back(self.CONVERTED, {'moonshine_override': None, 'native_shader': None, 'native_parameters': None})
        self.assertNotIn('shader', back)
        self.assertNotIn('node_override', back)

    def test_moonray_material_keeps_its_own(self):
        before = {'moonshine_override': True, 'native_shader': 'DwaToonMaterial', 'native_parameters': {'albedo': [1, 0, 0]},
                  'shader': 'DwaBaseMaterial', 'node_override': False}
        back = revert.put_back(self.CONVERTED, before)
        self.assertEqual((back['shader'], back['node_override'], back['native_shader']), ('DwaBaseMaterial', False, 'DwaToonMaterial'))
        self.assertNotIn('node_graph', back)


class NoDialogs(unittest.TestCase):
    """An empty UV map written back as 'item.channel txtrLocator$uvMap {}' made Modo ask for the value in its modal
    "Item Channel Value" dialog, and Revert waited there (the materials soak, frame 3's procedurals, 2026-12-01)."""

    def setUp(self):
        self.evals = []
        self.lx = types.SimpleNamespace(eval=self.evals.append)
        self.patch = mock.patch.object(revert, 'lx', self.lx)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_every_channel_is_set_without_a_dialog(self):
        revert._set(types.SimpleNamespace(id='L'), 'textureLayer$opacity', 0.5)
        self.assertEqual(self.evals, ['!item.channel textureLayer$opacity 0.5 item:{L}'])

    def test_an_empty_value_is_not_written(self):
        with self.assertRaises(RuntimeError):
            revert._set(types.SimpleNamespace(id='L'), 'txtrLocator$uvMap', '')
        self.assertEqual(self.evals, [])

    def test_an_empty_uv_map_on_a_locator_without_one_is_left(self):
        layer, locator = types.SimpleNamespace(id='L', name='Noise'), types.SimpleNamespace(id='T')
        report = revert.Report()
        with mock.patch.object(revert, 'locator_of', return_value=locator), \
                mock.patch.object(revert, 'channel', return_value=None):
            revert.write_back(layer, {'parameters': {'uv_map': ''}}, report)
        self.assertEqual(self.evals, [])
        self.assertEqual(report.not_carried, [])


if __name__ == '__main__':
    unittest.main()

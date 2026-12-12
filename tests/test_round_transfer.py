# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay > Transfer Modo Rounded Edges Values to MoonRay Meshes... (kit round_transfer.py; natively, the geometry
adapter's MR_round_edges_transfer in native-modo/round_transfer.cpp). In Modo: tools/probe_cl_round_transfer.py (the
transfer, the selected meshes only, Remove, the summary) and Undo and Redo as commands of their own."""
import json
import math
import os
import pathlib
import random
import re
import subprocess
import sys
import tempfile
import types
import unittest

for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'kit/MoonRayForModo/python')]
from moonray_modo import round_transfer  # noqa: E402

COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
TAG_CHECK = r'''
#include <iostream>
#include <string>
#include "tag_settings.h"
// stdin, one a line: a float (written back as Python's repr would) or a JSON object (parsed and written back; "set" in
// front: the rounding keys set first; "drop" in front: taken off), each answer one a line.
int main() {
    std::string line;
    while (std::getline(std::cin, line)) {
        if (line.empty()) continue;
        if (line.rfind("set ", 0) == 0 || line.rfind("drop ", 0) == 0) {
            const bool set = line[0] == 's';
            mrtag::Settings s;
            if (!s.parse(line.substr(set ? 4 : 5))) { std::cout << "!\n"; continue; }
            if (set) {
                s.values["round_width"] = mrtag::pyFloat(0.004);
                s.values["round_angle"] = mrtag::pyFloat(20.0);
                s.values["round_same_surface"] = "true";
            } else {
                s.values.erase("round_width"); s.values.erase("round_angle"); s.values.erase("round_same_surface");
            }
            std::cout << s.text() << "\n";
        } else if (line[0] == '{') {
            mrtag::Settings s;
            std::cout << (s.parse(line) ? s.text() : std::string("!")) << "\n";
        } else {
            std::cout << mrtag::pyFloat(std::stod(line)) << "\n";
        }
    }
    return 0;
}
'''


def compact(values):
    return json.dumps(values, sort_keys=True, separators=(',', ':'))


@unittest.skipUnless(COMPILER.is_file(), 'Native compiler required')
class TagSettings(unittest.TestCase):
    """native-modo/tag_settings.h: the MRAY tag read and written from C++ as Python's properties.write writes it."""
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        folder = pathlib.Path(cls.folder.name)
        source, cls.exe = folder / 'check.cpp', folder / 'check.exe'
        source.write_text(TAG_CHECK, encoding='utf-8')
        cls.env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
        built = subprocess.run([str(COMPILER), '-std=c++17', '-I', str(ROOT / 'native-modo'), str(source), '-o', str(cls.exe)],
                               capture_output=True, text=True, env=cls.env)
        assert built.returncode == 0, built.stderr[-2000:]

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def ask(self, lines):
        done = subprocess.run([str(self.exe)], input='\n'.join(lines) + '\n', capture_output=True, text=True, env=self.env)
        return done.stdout.splitlines()

    def test_numbers_as_pythons_repr(self):
        rng = random.Random(7)
        values = [0.001, 0.002, 0.003, 0.005, 0.0005, 40.0, 30.0, 20.000000000000004, 1e-05, 1.5e-05, 0.0001, 123.456,
                  1e16, 1.5e16, 9999999999999998.0, 0.1 + 0.2, 3e-4, -0.004, 1.0, 180.0, 2.5e-07, 12345678.9]
        values += [10 ** rng.uniform(-7, 17) for _ in range(300)] + [rng.uniform(0, 0.01) for _ in range(300)]
        answers = self.ask([repr(v) for v in values])
        self.assertEqual(answers, [repr(float(v)) for v in values])
        for answer in answers:
            self.assertIsInstance(json.loads(answer), float)  # read back as a float (options.object_values checks)

    def test_a_tag_comes_back_byte_for_byte(self):
        tags = [compact({'adaptive_error': 0.0, 'crypto_name': 'keep, me {"x"}', 'curve_root_width': 2.0, 'hair_scalp': 'a\\b"c',
                         'level': 3, 'override': False, 'round_width': 0.01, 'nested': {'a': [1, {'b': '}'}], 'c': None}}),
                '{}', compact({'crypto_name': 'café'})]
        self.assertEqual(self.ask(tags), tags)

    def test_the_rounding_set_and_taken_off_alone(self):
        held = {'crypto_name': 'keep me', 'level': 3, 'round_width': 0.01, 'subdivision': True}
        made, dropped = self.ask(['set ' + compact(held), 'drop ' + compact(held)])
        self.assertEqual(made, compact(dict(held, round_width=0.004, round_angle=20.0, round_same_surface=True)))
        self.assertEqual(json.loads(made)['round_angle'], 20.0)
        self.assertEqual(dropped, compact({'crypto_name': 'keep me', 'level': 3, 'subdivision': True}))
        self.assertEqual(self.ask(['{not json', '{"a":1,}', '{"a" 1}']), ['!', '!', '!'])  # left as it is


ANSWER = '\n'.join([
    'mesh045\tbox\t0.005\t30\t1\t0\t40\t0\tset\t\tM_round=0.005/30/1',
    'mesh049\ttwo\t0.004\t20\t0\t0\t40\t0\tset\tmixed\tM_a=0.002/40/0;M_b=0.004/20/0',
    'mesh053\tplain\t0\t40\t0\t0\t40\t0\tnone\t\t',
    'mesh057\ttabbed\t0\t40\t0\t0.01\t40\t0\tnone\t\t',
    'mesh041\tsmooth\t0.003\t40\t0\t0\t40\t0\tset\tsubd\tM_smooth=0.003/40/0', ''])


class Answers(unittest.TestCase):
    def test_the_adapters_answer_read(self):
        rows = round_transfer.parse(ANSWER)
        self.assertEqual([row.name for row in rows], ['box', 'two', 'plain', 'tabbed', 'smooth'])
        box, two = rows[0], rows[1]
        self.assertEqual((box.width, box.angle, box.same, box.done), (0.005, 30.0, True, 'set'))
        self.assertEqual(two.flags, {'mixed'})
        self.assertEqual(two.materials, [('M_a', 0.002, 40.0, False), ('M_b', 0.004, 20.0, False)])
        self.assertEqual(rows[3].tab_width, 0.01)
        with self.assertRaises(RuntimeError):
            round_transfer.parse('!No scene')

    def test_the_summary(self):
        lines = round_transfer.summary(round_transfer.TRANSFER, round_transfer.parse(ANSWER))
        self.assertTrue(lines[0].startswith('Rounded edges set on the MoonRay tab of 3 meshes, from their materials: box, two, smooth'))
        self.assertIn('box: 5 mm, 30 degrees, same surface only.', lines)
        self.assertTrue(any(line.startswith('two: its materials round differently (M_a 2 mm, M_b 4 mm); the widest was set') for line in lines))
        self.assertTrue(any(line.startswith('smooth: its subdivision surfaces are left sharp') for line in lines))
        self.assertIn('2 wear no material that rounds edges; their MoonRay tab is as it was.', lines)
        self.assertEqual(lines[-1], "Modo's materials are as they were. Ctrl+Z undoes it.")
        nothing = round_transfer.summary(round_transfer.REMOVE, round_transfer.parse(ANSWER.replace('\tset\t', '\tunset\t').replace('\tnone\t', '\tunset\t')))
        self.assertEqual(nothing, ['Nothing to remove: none of the meshes has rounded edges on its MoonRay tab.'])
        one = round_transfer.summary(round_transfer.TRANSFER, round_transfer.parse('m\tbox\t0.005\t30\t1\t0.005\t30\t1\tsame\t\tM=0.005/30/1\n'
                                                                                  'n\tplain\t0\t40\t0\t0\t40\t0\tnone\t\t\n'), selected=True)
        self.assertEqual(one, ["Nothing to change: the MoonRay tab of 1 mesh already had its materials' rounded edges.",
                               '1 wears no material that rounds edges; its MoonRay tab is as it was.'])


class Wiring(unittest.TestCase):
    def read(self, path):
        return (ROOT / path).read_text(encoding='utf-8')

    def test_in_the_moonray_menu(self):
        label = 'Transfer Modo Rounded Edges Values to MoonRay Meshes...'
        layout = self.read('kit/MoonRayForModo/layout.cfg')
        self.assertIn('<list type="Control" val="cmd moonray.roundEdges.transferDialog"><atom type="Label">%s</atom>' % label, layout)
        self.assertTrue(label.isascii())
        # After MoonShine -> Shader Tree (Revert), in the checkout and as the installer writes the menu (moonray_menu).
        self.assertLess(layout.index('moonray.material.moonShineToShaderTree'), layout.index('moonray.roundEdges.transferDialog'))
        import moonray_menu
        entries = [entry[0] for entry in moonray_menu.MENU if entry]
        self.assertEqual(entries.index('cmd moonray.roundEdges.transferDialog'), entries.index('cmd moonray.material.moonShineToShaderTree') + 1)

    def test_the_installer_keeps_every_entry_of_the_menu(self):
        # tidy writes the menu out again from MENU: an entry missing there was dropped from installed menus (the graph
        # editor's Open and MoonShine -> Shader Tree were, until 2026-12-12).
        import moonray_menu as m
        text = self.read('kit/MoonRayForModo/layout.cfg')
        made = m.lxo_convert_entry(m.graph_dock_entry(m.area_light_entries(m.rhizome_entry(m.camera_revert_entry(m.camera_sequence_entry(
            m.terminal_entry(m.context_menus(m.viewport_title(m.playblast_entry(m.rdl_entry(m.curve_controls(m.tidy(text)))))))))))))

        def menu(s):
            a = s.index('key="MoonRayForModoMenu:sheet"')
            b = s.index('</hash>', s.index('<list type="Control"', a))
            return re.findall(r'val="(cmd [^"]+|sub [^"]+)"', s[a:b])
        self.assertEqual(menu(made), menu(text))

    def test_the_commands(self):
        commands = self.read('kit/MoonRayForModo/lxserv/moonray_round_transfer.py')
        self.assertIn("lx.bless(RoundEdgesTransferDialog, 'moonray.roundEdges.transferDialog')", commands)
        self.assertIn("lx.bless(RoundEdgesTransfer, 'moonray.roundEdges.transfer')", commands)
        self.assertIn('lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO', commands)

    def test_native(self):
        # The user, 2026-12-12: "make this transfer native into a c++ code".
        self.assertIn("str(root/'native-modo/round_transfer.cpp')", self.read('tools/build_modo_bridge.py'))
        source = self.read('native-modo/round_transfer.cpp')
        self.assertIn('extern "C" __declspec(dllexport) const char* MR_round_edges_transfer(', source)
        self.assertIn('stacks.matches(material, surface, sources)', source)
        # The adapter built (kit/bin is a build output, not in git: tools/build_modo_bridge.py), where it is there.
        adapter = ROOT / 'kit/MoonRayForModo/bin/MoonRayGeometry.lx'
        if adapter.is_file():
            self.assertIn(b'MR_round_edges_transfer\0', adapter.read_bytes())
        self.assertIn('bridge.MR_round_edges_transfer', self.read('kit/MoonRayForModo/python/moonray_modo/round_transfer.py'))

    def test_the_shader_tree_rule_reads_text_channels(self):
        # ILxItem::ChannelType is a channel's kind (LXiCHANTYPE_*), not a value type: read as LXi_TYPE_STRING, no mask's
        # Polygon Tag was ever read, and every surface took the topmost material.
        header = self.read('native-modo/shader_stacks.h')
        self.assertIn('if(type==LXiCHANTYPE_STORAGE) chan.GetString(item,index,value);', header)
        self.assertNotIn('LXi_TYPE_STRING', header)


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Report a Problem keeps what helps: a tester's report (2026-12-21, XPU2 left the scene: "CUDA error 719") was its Render
Log of MoonRay XPU's tile rectangles and its Terminal of one block of OptiX statistics 28 times over, all of it after
XPU2 had gone, and nothing XPU2 said before. Tile lists now go, said once; repeats are kept once, with how many times;
XPU2's own last lines have a section of their own (XPU2's error names: test_xpu2_error_names). No Modo."""
import pathlib
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for _name in ('lx', 'modo'):
    sys.modules.setdefault(_name, types.ModuleType(_name))
from moonray_modo import engine_report as er  # noqa: E402

STATS = ['GPU: Info: Pipeline statistics', '\tmodule(s) : 1', '\tentry function(s) : 12', '\ttrace call(s) : 2']


class Tidy(unittest.TestCase):
    def test_tile_lists_go_said_once(self):
        tiles = ' '.join('%d,%d,%d,%d' % (x, 0, x + 8, 8) for x in range(0, 400, 8))
        lines = er.tidied(['Rendering [ 10%]', tiles, '36,424 ' + tiles, 'Rendering [ 20%]'])
        self.assertEqual(lines, ["(2 lines of MoonRay's tile lists left out)", 'Rendering [ 10%]', 'Rendering [ 20%]'])
        self.assertFalse(er.tile_list('MoonRay XPU2: memory ceiling 48516 MB'))

    def test_a_block_repeated_is_kept_once_with_how_many_times(self):
        stamped = ['13:11:25 out    MoonRay Auto: ' + line for line in STATS]
        lines = er.collapse(stamped * 28 + ['13:11:26 out    MoonRay Auto: GPU: Setup complete'])
        self.assertEqual(lines[:4], stamped)
        self.assertEqual(lines[4], '(the 4 lines above, 28 times in all)')
        self.assertEqual(lines[5], '13:11:26 out    MoonRay Auto: GPU: Setup complete')
        # Their times aside: the same lines a second apart are a repeat too.
        later = ['13:11:26 out    MoonRay Auto: ' + line for line in STATS]
        self.assertEqual(len(er.collapse(stamped + later + stamped)), 5)
        # Lines that differ are left as they are.
        self.assertEqual(er.collapse(['a', 'b', 'c']), ['a', 'b', 'c'])

    def test_blank_lines_in_a_row_are_one(self):
        self.assertEqual(er.tidied(['a', '', '', '', 'b']), ['a', '', 'b'])

    def test_xpu2s_own_lines_are_their_own_section(self):
        entries = [(1, 0, 'out', 'MoonRay XPU2', 'MoonRay XPU2: memory ceiling 48516 MB'),
                   (2, 0, 'out', 'MoonRay XPU2', 'XPU2 fallback: CUDA error 719 (an unspecified launch failure, after XPU2\'s path tracing)')]
        entries += [(3 + k, 0, 'out', 'MoonRay Auto', line) for k, line in enumerate(STATS * 200)]
        xpu2 = er.xpu2_text(entries)
        self.assertIn('memory ceiling', xpu2)
        self.assertIn('after XPU2\'s path tracing', xpu2)
        self.assertNotIn('Pipeline statistics', xpu2)
        report = er.compose('XPU2 left this scene to MoonRay XPU: CUDA error 719', '', [], 'log', er.terminal_text(entries), xpu2=xpu2)
        self.assertLess(report.index("### XPU2's last lines"), report.index('### MoonRay Terminal'))
        self.assertNotIn("### XPU2's last lines", er.compose('r', '', [], 'log', 'terminal'))
        url, _cut = er.issue_link('t', 'r', 'd', [], 'log', 'terminal', 'r.md', xpu2)
        self.assertIn('memory%20ceiling', url)


if __name__ == '__main__':
    unittest.main()

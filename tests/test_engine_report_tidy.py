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
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for _name in ('lx', 'modo'):
    sys.modules.setdefault(_name, types.ModuleType(_name))
from moonray_modo import engine_report as er, options  # noqa: E402

STATS = ['GPU: Info: Pipeline statistics', '\tmodule(s) : 1', '\tentry function(s) : 12', '\ttrace call(s) : 2']


class Picture(unittest.TestCase):
    """The size a report gives is the one that is rendered: a camera's own, or its locked film gate's (2026-12-27: it was the
    Render item's always)."""

    def said(self, host):
        class Scene:
            filename = None
            renderItem = types.SimpleNamespace(channel=lambda name: types.SimpleNamespace(get=lambda: {'resX': 1920, 'resY': 1080, 'first': 1.0, 'last': 120.0}[name]))

            def items(self, *kinds, **more):
                return []
        with mock.patch.dict(sys.modules, {'modo': types.SimpleNamespace(Scene=Scene), 'moonray_modo.host': host}):
            with mock.patch.object(sys.modules['moonray_modo'], 'host', host, create=True):
                return dict(er.scene_summary())['Picture']

    def camera(self, size):
        return types.SimpleNamespace(rendered_camera=lambda scene: 'camera', picture_size=lambda scene, camera: size)

    def test_a_camera_with_a_size_of_its_own(self):
        self.assertEqual(self.said(self.camera((1920, 1280))), "1920 x 1280 (the camera's; 1920 x 1080 in the Render item), frames 1 to 120")

    def test_the_render_items_where_the_camera_has_none_or_cannot_be_asked(self):
        self.assertEqual(self.said(self.camera((1920, 1080))), '1920 x 1080, frames 1 to 120')
        self.assertEqual(self.said(types.SimpleNamespace()), '1920 x 1080, frames 1 to 120')


class ChangedSettings(unittest.TestCase):
    """What a scene's Render Settings hold that the kit does not ship: a tester's clouds were solid and their spheres flat-sided
    (2026-12-28) by two of them, and the report said nothing of it."""

    def test_a_scene_left_as_it_comes(self):
        self.assertEqual(er.changed_settings({}), 'all as the kit ships them')

    def test_each_one_changed_with_what_it_was(self):
        stored = {'surface': 1, 'subdivision_level': 4, 'render': dict(options.render_values({}), max_presence_depth=0, enable_max_geometry_resolution=1,
                                                                     max_geometry_resolution=1, pixel_filter_width=0.1)}
        said = er.changed_settings(stored)
        for one in ('Bounces: Presence 0 (16)', 'Limit Geometry Resolution On (Off)', 'Geometry Resolution Limit 1 (1024)', 'Pixel Filter Width 0.1 (3)',
                    'Surfaces Smooth subdivision (As modeled)', 'Subdivision Level 4 (3)'):
            self.assertIn(one, said)
        self.assertEqual(said.count('('), 6, said)

    def test_no_file_is_named(self):
        said = er.changed_settings({'background': {'mode': 'image', 'image': 'C:/Users/somebody/Pictures/studio.exr'}})
        self.assertNotIn('studio', said)
        self.assertNotIn('somebody', said)
        self.assertIn('chosen', said)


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

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Bake Selected Mesh to Texture's Include rounded edges (the user, 2026-12-16: "there should be a check box to include
rounded edge in the bake"): on, the bake's scene carries the rounding meshes' edges as any render's does; off, none
(round_edges.emit leaves them out of a scene marked _no_round_edges)."""
import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import bake, round_edges  # noqa: E402

SNAPSHOT = {'entities': [], 'meshes': [{'name': 'Box', 'identity': 'box', 'vertices': [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
                                        'faces': [[0, 1, 2]], 'normals': [[0, 0, 1]] * 3}]}


class BakeRoundEdges(unittest.TestCase):
    def test_on_by_default_marks_nothing(self):
        made = bake.scene(SNAPSHOT, 'Box', 1024)
        self.assertNotIn('_no_round_edges', made)

    def test_off_marks_the_scene(self):
        self.assertTrue(bake.scene(SNAPSHOT, 'Box', 1024, round_edges=False)['_no_round_edges'])

    def test_a_marked_scene_writes_no_edges(self):
        with mock.patch.object(round_edges, 'on', lambda: True), \
                mock.patch.object(round_edges, 'description', lambda scene, names: 'edges'):
            lines = []
            self.assertEqual(round_edges.emit({'_no_round_edges': True}, {}, lines), '')
            self.assertEqual(lines, [])
            lines = []
            self.assertEqual(round_edges.emit({}, {}, lines), 'edges')
            self.assertTrue(any(round_edges.NAME in line for line in lines))

    def test_in_the_dialog(self):
        tools = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel_tools.py').read_text(encoding='utf-8')
        self.assertIn("QtWidgets.QCheckBox('Include rounded edges')", tools)
        self.assertIn('round_edges=rounding.isChecked()', tools)


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Invert on the image nodes is a box to tick, not an Off/On list (the user, 2026-12-15: "let's have invert for image
nodes into a toggle instead of a drop-down to select between On/Off"). The other switches keep their list."""
import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EDITOR = ROOT / 'kit/MoonRayForModo/python/moonray_modo/node_editor.py'


class EditorChoosesTheToggle(unittest.TestCase):
    def test_the_editor_makes_a_toggle_where_toggled_says(self):
        text = EDITOR.read_text(encoding='utf-8')
        ast.parse(text)
        self.assertIn("ToggleField if toggled(node['type'],key,spec) else ChoiceField", text)
        self.assertIn('ToggleField,toggled', text)


try:
    from PySide2 import QtWidgets
except ImportError:
    QtWidgets = None


@unittest.skipIf(QtWidgets is None, 'Requires Modo-compatible PySide2')
class ToggleFieldWorks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        from moonray_modo import node_widgets
        cls.widgets = node_widgets

    def test_only_the_image_nodes_invert(self):
        toggled, spec = self.widgets.toggled, {'type': 'Bool'}
        self.assertTrue(toggled('image', 'invert', spec))
        self.assertTrue(toggled('modo_environment_image', 'invert', spec))
        self.assertFalse(toggled('modo_texture', 'invert', spec))
        self.assertFalse(toggled('image', 'swizzle', spec))
        self.assertFalse(toggled('image', 'invert', {'type': 'Int'}))

    def test_a_click_says_on_and_off(self):
        said = []
        field = self.widgets.ToggleField('n', 'invert', -1, {'type': 'Bool'}, False, kind='image')
        field.changed.connect(lambda *a: said.append(a))
        self.assertIsInstance(field, QtWidgets.QCheckBox)
        self.assertFalse(field.isChecked())
        field.click()
        field.click()
        self.assertEqual(said, [('n', 'invert', -1, 1), ('n', 'invert', -1, 0)])

    def test_it_shows_the_stored_value(self):
        for stored, shown in ((True, True), (False, False), (None, False), ('true', True), (1, True), (0, False)):
            field = self.widgets.ToggleField('n', 'invert', -1, {'type': 'Bool'}, stored, kind='image')
            self.assertEqual(field.isChecked(), shown, stored)

    def test_set_from_the_graph_says_nothing(self):
        said = []
        field = self.widgets.ToggleField('n', 'invert', -1, {'type': 'Bool'}, False, kind='image')
        field.changed.connect(lambda *a: said.append(a))
        field.setChecked(True)
        self.assertEqual(said, [])


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Light Links, Emitters and Volumes opens on what is selected in Modo (2026-12-04): each tab takes the first selected
item it lists, the dialog shows the tab of the first selected item (a light, listed on both tabs, on Lights), and with
nothing selected it opens as before, on 'Select an item…'."""
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))

# Qt and Modo stand-ins while the module is read (the method under test only asks the item menus and the tabs); taken
# away again after, so no other test sees them.
_qt = types.ModuleType('PySide2')
_qt.QtCore = types.SimpleNamespace()
_qt.QtWidgets = types.SimpleNamespace(QDialog=object)
with mock.patch.dict(sys.modules, {'PySide2': _qt, 'modo': types.ModuleType('modo')}):
    import importlib.util
    _spec = importlib.util.spec_from_file_location('moonray_modo.production_dialog_under_test',
                                                   ROOT / 'kit/MoonRayForModo/python/moonray_modo/production_dialog.py')
    production_dialog = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(production_dialog)


class Pick:
    def __init__(self, identities):
        self.data = [None] + list(identities)
        self.index = 0

    def findData(self, identity):
        return self.data.index(identity) if identity in self.data else -1

    def currentIndex(self):
        return self.index

    def setCurrentIndex(self, index):
        self.index = index


class Tabs:
    index = 0

    def setCurrentIndex(self, index):
        self.index = index


def opened(selected, objects, lights):
    dialog = types.SimpleNamespace(selectors={'objects': Pick(objects), 'lights': Pick(lights)})
    scene = types.SimpleNamespace(selected=[types.SimpleNamespace(id=i) for i in selected])
    tabs = Tabs()
    production_dialog.Controls._select_current(dialog, scene, tabs)
    return dialog.selectors['objects'].data[dialog.selectors['objects'].index], dialog.selectors['lights'].data[dialog.selectors['lights'].index], tabs.index


class SelectedItem(unittest.TestCase):
    def test_a_selected_mesh_is_chosen_on_objects(self):
        self.assertEqual(opened(['mesh1'], ['mesh1', 'mesh2', 'light1'], ['light1']), ('mesh1', None, 0))

    def test_a_selected_light_opens_on_lights(self):
        self.assertEqual(opened(['light1'], ['mesh1', 'light1'], ['light1']), ('light1', 'light1', 1))

    def test_each_tab_takes_its_first_selected_item(self):
        self.assertEqual(opened(['mesh2', 'light1', 'mesh1'], ['mesh1', 'mesh2'], ['light1']), ('mesh2', 'light1', 0))

    def test_nothing_selected_opens_as_before(self):
        self.assertEqual(opened([], ['mesh1'], ['light1']), (None, None, 0))
        self.assertEqual(opened(['camera'], ['mesh1'], ['light1']), (None, None, 0))


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Assign MoonShine Material's Assign Material to Selected (2026-12-07): an existing material's colour shown in the
dialog (materials.existing_look) and put on the selection as it is (materials.assign_existing); greyed out while the
name is not an existing material group. Checked in Modo by tools/probe_cl_assign_existing.py. No Modo here."""
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
# Stand-ins for Modo's and Qt's modules only while these two are imported: left in sys.modules, a PySide2 stand-in
# made every later test in the run that looks for PySide2 or Qt take it for the real one.
_STANDINS = {name: sys.modules.get(name) or types.ModuleType(name) for name in ('lx', 'modo')}
_STANDINS['PySide2'] = sys.modules.get('PySide2') or mock.MagicMock()
with mock.patch.dict(sys.modules, _STANDINS):
    from moonray_modo import material_editor, materials  # noqa: E402


class Item:
    def __init__(self, kind, name, channels, children=()):
        self.type, self.name, self._channels, self._children = kind, name, channels, list(children)

    def channel(self, key):
        if key not in self._channels:
            raise LookupError(key)
        return types.SimpleNamespace(get=lambda: self._channels[key])

    def children(self):
        return self._children


class Scene:
    def __init__(self, masks):
        self._masks = masks

    def items(self, kind):
        return self._masks if kind == 'mask' else []


class AssignExisting(unittest.TestCase):
    def setUp(self):
        # existing_look imports the dialog's module as it runs: the stand-ins again, for this test alone.
        held = mock.patch.dict(sys.modules, dict(_STANDINS, **{'moonray_modo.material_editor': material_editor,
                                                               'moonray_modo.materials': materials}))
        held.start()
        self.addCleanup(held.stop)
        self.material = Item('material.moonrayMoonShine', 'dwa_material', {'diffCol': (0.5, 0.5, 0.5)})
        self.red = Item('mask', 'Red', {'ptyp': 'Material', 'ptag': 'Red'}, [self.material])
        self.part = Item('mask', 'Wheel', {'ptyp': 'Part', 'ptag': 'Wheel'})
        self.scene = Scene([self.red, self.part])

    def test_its_own_colour(self):
        values = {'moonshine_override': True, 'native_shader': 'DwaBaseMaterial', 'native_parameters': {'albedo': [0.8, 0.05, 0.05]}}
        with mock.patch.object(materials.properties, 'is_material', lambda item: item is self.material), \
                mock.patch.object(materials.properties, 'read', lambda item: values), \
                mock.patch.object(material_editor, 'colour_attribute', lambda shader: 'albedo'):
            self.assertEqual(materials.existing_look(self.scene, 'Red'), {'shader': 'DwaBaseMaterial', 'color': [0.8, 0.05, 0.05]})

    def test_no_material_of_that_name_greys_the_button(self):
        with mock.patch.object(materials.properties, 'is_material', lambda item: item is self.material):
            self.assertIsNone(materials.existing_look(self.scene, 'Blue'))
            # A part group is not a material.
            self.assertIsNone(materials.existing_look(self.scene, 'Wheel'))
            self.assertIsNone(materials.existing_look(self.scene, ''))

    def test_shown_as_on_screen(self):
        for value in (0.0, 0.002, 0.05, 0.5, 1.0):
            self.assertAlmostEqual(material_editor.linear(material_editor.on_screen(value)), value, places=6)

    def test_the_dialog_offers_it(self):
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/material_editor.py').read_text(encoding='utf-8')
        self.assertIn("buttons.addButton('Assign Material to Selected'", source)
        self.assertIn('assign.setEnabled(found is not None)', source)
        self.assertIn("return {'existing':existing[0]}", source)
        commands = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_commands.py').read_text(encoding='utf-8')
        self.assertIn("assign_existing(chosen['existing'])", commands)


if __name__ == '__main__':
    unittest.main()

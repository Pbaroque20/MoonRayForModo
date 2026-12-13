# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Convert to MoonShine Network for the Shader Tree's selection (a user, 2026-12-13: "Convert to MoonShine network on a
per-MaterialGroup-Basis"): shader_tree_scene.selected_materials, run(only=...), the commands and the menu."""
import pathlib
import sys
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
# Modo's modules stood in for while the module is imported only (sys.modules as it was afterwards).
_stubs = {name: types.ModuleType(name) for name in ('lx', 'modo', 'lxu', 'lxu.utils', 'lxu.object', 'lxu.command', 'lxifc')}
with mock.patch.dict(sys.modules, _stubs):
    from moonray_modo import shader_tree_scene  # noqa: E402


class Item:
    def __init__(self, id, type, parent=None):
        self.id, self.type, self.parent = id, type, parent


def read(relative):
    return (ROOT / relative).read_text(encoding='utf-8')


class Selection(unittest.TestCase):
    def setUp(self):
        render = Item('render', 'polyRender')
        self.cars = Item('cars', 'mask', render)
        self.paint = Item('paint', 'advancedMaterial', self.cars)
        self.wheels = Item('wheels', 'mask', self.cars)
        self.rubber = Item('rubber', 'advancedMaterial', self.wheels)
        self.ground = Item('ground', 'mask', render)
        self.grass = Item('grass', 'advancedMaterial', self.ground)
        self.image = Item('image', 'imageMap', self.ground)
        self.tree = [self.cars, self.paint, self.wheels, self.rubber, self.ground, self.image, self.grass]

    def chosen(self, *items):
        return shader_tree_scene.selected_materials(items, self.tree)

    def test_a_material_alone(self):
        self.assertEqual(self.chosen(self.grass), ['grass'])

    def test_a_group_takes_every_material_inside_however_deep(self):
        self.assertEqual(self.chosen(self.cars), ['paint', 'rubber'])
        self.assertEqual(self.chosen(self.wheels), ['rubber'])

    def test_a_group_and_a_material_in_it_count_once(self):
        self.assertEqual(self.chosen(self.cars, self.rubber, self.grass), ['paint', 'rubber', 'grass'])

    def test_nothing_that_is_a_material_or_holds_one(self):
        self.assertEqual(self.chosen(self.image), [])
        self.assertEqual(self.chosen(), [])


class Wiring(unittest.TestCase):
    def test_the_run_converts_only_those_and_leaves_the_environments(self):
        text = read('kit/MoonRayForModo/python/moonray_modo/shader_tree_scene.py')
        self.assertIn('def run(progress=None, only=None):', text)
        # The layers above the groups are reached by every material all the same: they stay on for those left out.
        at = text.index('REACHED.setdefault(item.id, set()).add(material.id)')
        self.assertLess(at, text.index('if only is not None and material.id not in only:'))
        self.assertIn('shader_tree_environment.run(scene, report) if only is None else None', text)

    def test_the_commands_and_the_menu(self):
        commands = read('kit/MoonRayForModo/lxserv/moonray_material_properties.py')
        self.assertIn("lx.bless(SelectedToMoonShine,'moonray.material.selectedToMoonShine')", commands)
        self.assertIn("self.dyna_Add('selected',lx.symbol.sTYPE_BOOLEAN)", commands)
        self.assertIn("lx.eval('moonray.material.moveShaderTreeTextures true')",
                      read('kit/MoonRayForModo/python/moonray_modo/shader_tree_dialog.py'))
        self.assertIn('cmd moonray.material.selectedToMoonShine', read('kit/MoonRayForModo/layout.cfg'))
        self.assertIn("'cmd moonray.material.selectedToMoonShine'", read('tools/moonray_menu.py'))

    def test_the_shader_trees_right_click_menus(self):
        # Modo's own (resrc/inmapdefault.cfg): a shader item's right-click menu is 15219662521:sheet, a group's
        # 78840778grp:sheet. Each gets the entry, shown where it can run (a material or a group selected).
        import xml.etree.ElementTree as tree
        layout = read('kit/MoonRayForModo/layout.cfg')
        root = tree.fromstring(layout.encode('utf-8'))
        for key, parent in (('MoonRayShaderTreeContext:sheet', '15219662521:sheet#tail'),
                            ('MoonRayShaderTreeGroupContext:sheet', '78840778grp:sheet#tail')):
            sheet = root.find(".//hash[@key='%s']" % key)
            self.assertIsNotNone(sheet, key)
            self.assertEqual(sheet.find('hash[@type="InCategory"]').get('key'), parent)
            entry = sheet.find("list[@val='cmd moonray.material.selectedToMoonShine']")
            self.assertEqual(entry.find("atom[@type='Label']").text, 'Convert to MoonShine Network')
            self.assertEqual(entry.find("atom[@type='ShowWhenDisabled']").text, '0')
        # An installed layout that has the kit's other right-click entries gets these too, once.
        sys.path.insert(0, str(ROOT / 'tools'))
        import moonray_menu
        start = layout.index('    <!-- Right-clicking a material or a group in the Shader Tree')
        without = layout[:start] + layout[layout.index('    <hash type="Sheet" key="MoonRayForModoMenu:sheet">'):]
        self.assertEqual(moonray_menu.shader_tree_entries(without), layout)
        self.assertEqual(moonray_menu.shader_tree_entries(layout), layout)
        self.assertIn('moonray_menu.shader_tree_entries(', read('tools/install_moonlightipr.py'))


if __name__ == '__main__':
    unittest.main()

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


class Group:
    """A Shader Tree group (mask) or material for _material_scope: its polygon tag type and tag, its parent."""
    def __init__(self, id, type, ptyp='', ptag='', parent=None):
        self.id, self.type, self.parent, self.channels = id, type, parent, {'ptyp': ptyp, 'ptag': ptag}


class Apart(unittest.TestCase):
    """The user, 2026-12-13: converting one group "reads all the scene": every mesh's polygons were walked to tell
    whether each group above a material shares its polygons. Groups that go by material tags alone are told by the tags."""
    def setUp(self):
        render = Group('render', 'polyRender')
        self.render = render
        self.red = Group('red', 'mask', 'Material', 'Red', render)
        self.blue = Group('blue', 'mask', 'Material', 'Blue', render)
        self.every = Group('every', 'mask', '', '', render)
        self.inner = Group('inner', 'mask', 'Material', 'Red', self.blue)
        self.part = Group('part', 'mask', 'Part', 'Top', render)
        self.paint = Group('paint', 'advancedMaterial', parent=self.red)
        self.patches = [mock.patch.object(shader_tree_scene, 'channel', lambda item, name, default=None: item.channels.get(name, default)),
                        mock.patch.object(shader_tree_scene, 'mask_items', lambda mask: []),
                        mock.patch.object(shader_tree_scene, 'modo', types.SimpleNamespace(Scene=lambda: types.SimpleNamespace(renderItem=render)))]
        for patch in self.patches:
            patch.start()
            self.addCleanup(patch.stop)

    def test_by_material_tags_no_mesh_is_walked(self):
        with mock.patch.object(shader_tree_scene, 'scope_tags', side_effect=AssertionError('meshes walked')):
            self.assertTrue(shader_tree_scene.apart_mask(self.blue, self.paint))     # Blue against Red
            self.assertFalse(shader_tree_scene.apart_mask(self.red, self.paint))     # the same tag
            self.assertFalse(shader_tree_scene.apart_mask(self.every, self.paint))   # every polygon
            self.assertTrue(shader_tree_scene.apart_mask(self.inner, self.paint))    # Red inside Blue: no polygon

    def test_a_part_or_selection_set_still_walks_the_meshes(self):
        with mock.patch.object(shader_tree_scene, 'scope_tags', side_effect=[frozenset({'Red'}), frozenset({'Red'})]) as walked:
            self.assertFalse(shader_tree_scene.apart_mask(self.part, self.paint))
        self.assertEqual(walked.call_count, 2)


class Wiring(unittest.TestCase):
    def test_a_selection_reads_its_own_materials_and_those_sharing_their_layers(self):
        text = read('kit/MoonRayForModo/python/moonray_modo/shader_tree_scene.py')
        self.assertIn('chosen = materials if only is None else [material for material in materials if material.id in only]', text)
        self.assertIn("checking = progress.stage('Materials sharing their layers:'", text)
        self.assertNotIn('if only is not None and material.id not in only:', text)

    def test_the_conversion_selects_again_for_the_forms(self):
        text = read('kit/MoonRayForModo/lxserv/moonray_material_properties.py')
        execute = text[text.index('class MoveShaderTreeTextures'):text.index('def reselect():')]
        self.assertIn('        reselect()\n', execute)
        self.assertIn("lx.eval('select.drop item')", text[text.index('def reselect():'):])

    def test_the_run_converts_only_those_and_leaves_the_environments(self):
        text = read('kit/MoonRayForModo/python/moonray_modo/shader_tree_scene.py')
        self.assertIn('def run(progress=None, only=None):', text)
        # The layers above the groups are reached by every material all the same: they stay on for those left out.
        # The layers above the groups: worked out for the materials left out that they reach as well (they stay on).
        self.assertIn('REACHED[item.id].add(material.id)', text)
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

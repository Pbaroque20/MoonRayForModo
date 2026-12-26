# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Image files dropped on the MoonShine graph: which of them are images, which are one UDIM set, and what an input or a
node takes. No Modo and no Qt: tools/check_graph_drop_images.py does the dragging, with Modo's Qt."""
import ast
import pathlib
import sys
import tempfile
import types
import unittest

PACKAGE = pathlib.Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python/moonray_modo'
sys.path.insert(0, str(PACKAGE.parent))
for _name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(_name, types.ModuleType(_name))
from moonray_modo import file_inputs, graph_images, nodes, shader_library, textures  # noqa: E402

EDITOR = (PACKAGE / 'node_editor.py').read_text(encoding='utf-8')
WIDGETS = (PACKAGE / 'node_widgets.py').read_text(encoding='utf-8')
DOCK = (PACKAGE / 'graph_dock.py').read_text(encoding='utf-8')


def method(source, owner, name):
    for node in ast.parse(source).body:
        if isinstance(node, ast.ClassDef) and node.name == owner:
            for held in node.body:
                if isinstance(held, ast.FunctionDef) and held.name == name:
                    return ast.get_source_segment(source, held)
    raise LookupError(name)


class Folder(unittest.TestCase):
    def setUp(self):
        self.held = tempfile.TemporaryDirectory()
        self.folder = pathlib.Path(self.held.name)

    def tearDown(self):
        self.held.cleanup()

    def file(self, name):
        (self.folder / name).write_bytes(b'')
        return (self.folder / name).as_posix()


class Files(Folder):
    def test_the_chooser_and_a_drop_have_one_list(self):
        self.assertEqual(file_inputs.image_filter(),
                         'Textures (*.exr *.tx *.hdr *.png *.jpg *.jpeg *.tif *.tiff *.tga *.bmp *.dds *.pic *.rat);;All files (*)')
        for suffix in file_inputs.IMAGE_SUFFIXES:
            self.assertTrue(file_inputs.named_as_image('C:/images/wood' + suffix), suffix)
            self.assertTrue(file_inputs.named_as_image('C:/images/WOOD' + suffix.upper()), suffix)
        for name in ('notes.txt', 'scene.lxo', 'smoke.vdb', 'wood.png.lnk', 'textures', 'png', '.png'):
            self.assertFalse(file_inputs.named_as_image('C:/images/' + name), name)
        self.assertIn('image_filter()', method(EDITOR, 'Editor', 'choose_node_file'))
        self.assertNotIn('*.exr', EDITOR)

    def test_the_images_in_the_order_of_their_names_and_the_rest_by_name(self):
        wood = [self.file(name) for name in ('wood.png', 'wood_2.PNG', 'wood_10.exr')]
        notes = self.file('notes.txt')
        (self.folder / 'textures').mkdir()
        (self.folder / 'folder.png').mkdir()
        rest = [(self.folder / name).as_posix() for name in ('textures', 'folder.png', 'gone.png')]
        images, others = file_inputs.dropped([wood[2], notes, wood[0], rest[0], wood[1], rest[1], rest[2]])
        self.assertEqual(images, wood)
        self.assertEqual(others, ['notes.txt', 'textures', 'folder.png', 'gone.png'])
        self.assertEqual(file_inputs.dropped([]), ([], []))

    def test_a_name_may_hold_digits_of_any_kind(self):
        names = [self.file(name) for name in ('2\u00b2.png', '10.png', 'a.png', '\u0663.png')]
        self.assertEqual(sorted(file_inputs.dropped(names)[0]), sorted(names))

    def test_what_is_left_out_is_said_shortly(self):
        self.assertEqual(file_inputs.left_out(['notes.txt']), 'Left out, not an image: notes.txt')
        self.assertEqual(file_inputs.left_out(['a', 'b', 'c']), 'Left out, not images: a, b, c')
        self.assertEqual(file_inputs.left_out(list('abcdef')), 'Left out, not images: a, b, c and 3 more')


class Tiles(Folder):
    def test_the_tiles_of_a_set_are_one_image(self):
        tiles = [self.file('body.%d.exr' % number) for number in (1001, 1002, 1011)]
        pattern, numbers = textures.udim_set(tiles[1])
        self.assertEqual((pathlib.PurePosixPath(pattern).name, numbers), ('body.<UDIM>.exr', [1001, 1002, 1011]))
        self.assertTrue(textures.same_image(tiles))
        self.assertTrue(all(textures.is_tile(path, pattern) for path in tiles))
        self.assertTrue(textures.is_tile(tiles[0].replace('/', '\\'), pattern))

    def test_other_files_are_not(self):
        tile, pattern = 'C:/images/body.1001.exr', 'C:/images/body.<UDIM>.exr'
        for path in ('C:/images/body.exr', 'C:/images/body.2001.exr', 'C:/images/body.1001.png', 'C:/images/bodyX1001.exr',
                     'C:/images/body.11001.exr', 'C:/other/body.1001.exr'):
            self.assertFalse(textures.is_tile(path, pattern), path)
            self.assertFalse(textures.same_image([tile, path]), path)
        self.assertFalse(textures.is_tile(tile, tile))

    def test_one_file_is_one_image_and_none_is_not(self):
        self.assertTrue(textures.same_image(['C:/images/wood.png']))
        self.assertFalse(textures.same_image([]))


class Nodes(unittest.TestCase):
    def test_an_image_is_taken_where_the_graph_is_right_with_it(self):
        """By every input of every kind of node, as nodes.validate has it."""
        for kind in nodes.kinds():
            for key in nodes.specs(kind):
                if not nodes.connectable(kind, key):
                    self.assertFalse(graph_images.takes_image(kind, key), (kind, key))
                    continue
                graph = nodes.new()
                graph['nodes'].update(fed={'type': kind, 'parameters': {}, 'inputs': {key: 'image'}},
                                      image={'type': 'image', 'parameters': {'file': 'C:/images/wood.png'}, 'inputs': {}})
                if graph_images.takes_normal(kind, key):
                    graph['nodes']['normal'] = {'type': 'normalmap', 'parameters': {}, 'inputs': {'in': 'image'}}
                    graph['nodes']['fed']['inputs'][key] = 'normal'
                try:
                    nodes.validate(graph)
                    right = True
                except ValueError:
                    right = False
                self.assertEqual(graph_images.takes_image(kind, key), right, (kind, key))

    def test_the_materials_form_reads_each_input_as_it_did(self):
        colours = {'albedo', 'emission', 'transmission_color', 'scattering_color', 'metallic_color'}
        for shader in shader_library.catalog():
            for key in graph_images.offered(shader):
                self.assertEqual(graph_images.reads_colour(shader, key), key in colours, (shader, key))
                self.assertEqual(graph_images.takes_normal(shader, key), key == 'input_normal', (shader, key))

    def test_the_nodes_an_image_is_the_file_of(self):
        self.assertEqual(graph_images.file_key({'type': 'image'}), 'file')
        self.assertEqual(graph_images.file_key({'type': 'ImageMap'}), 'texture')
        self.assertEqual(graph_images.file_key({'type': 'modo_texture', 'parameters': {}}), 'file')
        for node in ({'type': 'modo_texture', 'parameters': {'kind': 'noise'}}, {'type': 'OpenVdbMap'}, {'type': 'constant'},
                     {'type': 'normalmap'}, {'type': 'DwaBaseMaterial'}):
            self.assertIsNone(graph_images.file_key(node), node)


class Canvas(unittest.TestCase):
    def test_a_drag_is_never_answered_with_a_move(self):
        """Explorer deletes the files it offered where a move is accepted."""
        self.assertIn('for held in (QtCore.Qt.CopyAction,QtCore.Qt.LinkAction)', WIDGETS)
        for source in (WIDGETS, DOCK, EDITOR):
            self.assertNotIn('Qt.MoveAction', source)
            self.assertNotIn('acceptProposedAction', source)

    def test_the_files_are_loaded_after_the_drop_has_returned(self):
        dropped = method(WIDGETS, 'GraphView', 'dropEvent')
        self.assertIn('QtCore.QTimer.singleShot(0,load)', dropped)
        self.assertLess(dropped.index('def load():'), dropped.index('editor.drop_images('))

    def test_a_drop_is_one_step_to_undo(self):
        dropped = method(EDITOR, 'Editor', 'drop_images')
        self.assertEqual((dropped.count('self.remember(before)'), dropped.count('self.rebuild()')), (1, 1))
        for made in ('image_nodes', 'feed_input', 'new_node'):
            self.assertNotIn('self.remember', method(EDITOR, 'Editor', made))


if __name__ == '__main__':
    unittest.main()

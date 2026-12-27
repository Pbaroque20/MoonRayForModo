# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Export as MoonRay Scene: textures collected beside the scene, and the strings of the RDLA MoonRay's converter writes."""
import sys
import tempfile
import types
import unittest
from pathlib import Path

for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
try:
    import PySide2  # noqa: F401
    stand_in = {}
except ImportError:
    # What is tested here needs no Qt: its window is given something to be made from, only while it is imported, so
    # that the other tests still find no Qt.
    qt = types.ModuleType('PySide2')
    qt.QtCore = types.ModuleType('PySide2.QtCore')
    qt.QtWidgets = types.ModuleType('PySide2.QtWidgets')
    qt.QtWidgets.QDialog = object
    stand_in = {'PySide2': qt, 'PySide2.QtCore': qt.QtCore, 'PySide2.QtWidgets': qt.QtWidgets}
sys.modules.update(stand_in)
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
try:
    from moonray_modo import scene_export
except ImportError:
    scene_export = None
finally:
    for name in stand_in:
        sys.modules.pop(name, None)


@unittest.skipIf(scene_export is None, 'needs Qt')
class Collect(unittest.TestCase):
    def test_textures_are_copied_and_named_from_the_scene(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / 'maps').mkdir()
            texture = folder / 'maps' / 'wood.tx'
            texture.write_bytes(b'tx')
            for tile in (1001, 1002):
                (folder / 'maps' / ('skin.%d.tx' % tile)).write_bytes(b'tile')
            escaped = str(texture).replace('\\', '\\\\')
            udim = str(folder / 'maps' / 'skin.<UDIM>.tx').replace('\\', '\\\\')
            text = '["texture"] = "%s",\n["udim"] = "%s",\n["label"] = "not a file.tx",\n["other"] = "plain"' % (escaped, udim)
            scene = folder / 'out' / 'shot.rdla'
            scene.parent.mkdir()
            collected, count = scene_export.collect_textures(text, scene)
            self.assertEqual(count, 3)
            copies = sorted(p.name for p in (scene.parent / 'shot_textures').iterdir())
            self.assertEqual(len(copies), 3)
            self.assertIn('"shot_textures/', collected)
            self.assertNotIn(escaped, collected)
            self.assertIn('skin.<UDIM>.tx"', collected)
            self.assertIn('"not a file.tx"', collected)
            self.assertIn('"plain"', collected)


@unittest.skipIf(scene_export is None, 'needs Qt')
class Escaped(unittest.TestCase):
    """MoonRay's converter reads a string's escapes and writes the string as it then is, in quotes: backslashes, quotes and line
    breaks inside one broke the RDLA it wrote (a Windows path, Cryptomatte's manifest, the render booleans' description)."""
    SCENE = r'''ImageMap("/a") {
    ["texture"] = "C:\\Users\\me\\010.tx",
    ["plain"] = "keep",
}
RdlMeshGeometry("/m") {
    ["part_list"] = { "a \"quoted\" part", "two\010lines"},
}
Metadata("/m") {
    {"cryptomatte/x/manifest", "string", "{\"Mesh (2)\":\"39766e7d\"}"},
}
'''

    @staticmethod
    def raw(text):
        """The text as the converter leaves it."""
        import re
        return re.sub(r'\\(010|.)', lambda match: '\n' if match.group(1) == '010' else match.group(1), text)

    def test_strings_come_back_from_the_converter_as_they_went(self):
        self.assertIn('"two\nlines"', self.raw(self.SCENE))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'scene.rdla'
            path.write_text(self.raw(scene_export.marked(self.SCENE)), encoding='utf-8')
            scene_export.escaped(path)
            self.assertEqual(path.read_text(encoding='utf-8'), self.SCENE)

    def test_a_split_scene_has_its_strings_whole_in_both_files(self):
        """And one of a frame range its number (scene.0007), which with_suffix would take for a suffix."""
        from unittest import mock
        given = []

        def convert(command, **_):
            source, output = Path(command[command.index('-i') + 1]), Path(command[command.index('-o') + 1])
            given.append(output.name)
            text = self.raw(source.read_text(encoding='utf-8'))
            output.with_suffix('.rdla').write_text(text, encoding='utf-8')
            output.with_suffix('.rdlb').write_text(text, encoding='utf-8')
            return mock.Mock(returncode=0)
        for scene, runs in ((self.SCENE, 2), ('SceneVariables {}', 1)):
            del given[:]
            with tempfile.TemporaryDirectory() as folder:
                folder = Path(folder)
                with mock.patch.object(scene_export, 'converter', return_value=Path('rdl2_convert.exe')), \
                        mock.patch.object(scene_export.subprocess, 'run', convert), \
                        mock.patch('moonray_modo.native.environment', return_value={}):
                    written = scene_export.write(scene, folder / 'scene.0007.rdla', 'split', folder)
                self.assertEqual(written, [folder / 'scene.0007.rdla', folder / 'scene.0007.rdlb'])
                self.assertEqual(sorted(p.name for p in folder.iterdir()), ['scene.0007.rdla', 'scene.0007.rdlb'])
                self.assertEqual(written[0].read_text(encoding='utf-8'), scene)
                # The binary file's own are no text to be read again: as they are.
                self.assertEqual(written[1].read_text(encoding='utf-8'), self.raw(scene))
            self.assertEqual(len(given), runs)
            self.assertFalse(any('.' in name for name in given), given)


@unittest.skipIf(scene_export is None, 'needs Qt')
class Binary(unittest.TestCase):
    def test_rdlb_leaves_only_the_rdlb_beside_the_scene(self):
        from unittest import mock
        read = []

        def convert(command, **_):
            source, output = Path(command[command.index('-i') + 1]), Path(command[command.index('-o') + 1])
            read.append((source.parent, source.read_text(encoding='utf-8')))
            output.write_bytes(b'rdlb')
            return mock.Mock(returncode=0)
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            with mock.patch.object(scene_export, 'converter', return_value=Path('rdl2_convert.exe')), \
                    mock.patch.object(scene_export.subprocess, 'run', convert), \
                    mock.patch('moonray_modo.native.environment', return_value={}):
                written = scene_export.write('SceneVariables {}', folder / 'scene.rdlb', 'rdlb', folder)
            self.assertEqual(written, [folder / 'scene.rdlb'])
            self.assertEqual(sorted(p.name for p in folder.iterdir()), ['scene.rdlb'])
            self.assertEqual(read[0][1], 'SceneVariables {}')
            self.assertNotEqual(read[0][0], folder)
            self.assertFalse(read[0][0].exists())


@unittest.skipIf(scene_export is None, 'needs Qt')
class GeometryAsBinary(unittest.TestCase):
    """The geometry's heavy lists collected as binary as the scene is written (write_binary, as Rhizome's export): RDLA +
    RDLB written as they are, one RDLB or one RDLA made of the two by MoonRay's converter."""

    def convert(self, made):
        from unittest import mock

        def run(command, **_):
            inputs = [Path(command[i + 1]) for i, word in enumerate(command) if word == '-i']
            made.append([(p.suffix, p.read_bytes()) for p in inputs])
            Path(command[command.index('-o') + 1]).write_bytes(b'merged \\ "x"' if command[command.index('-o') + 1].endswith('.rdla') else b'merged')
            return mock.Mock(returncode=0, stdout=b'')
        return run

    def test_split_is_written_as_it_is(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            written = scene_export.write_binary('SceneVariables {}', b'RDLB', folder / 'scene.rdla', 'split', folder)
            self.assertEqual(written, [folder / 'scene.rdla', folder / 'scene.rdlb'])
            self.assertEqual(((folder / 'scene.rdla').read_text(encoding='utf-8'), (folder / 'scene.rdlb').read_bytes()), ('SceneVariables {}', b'RDLB'))

    def test_rdla_is_written_by_the_kit_as_text(self):
        # MoonRay's converter writes the lists as text slower than the kit (a car: 41 s to 120 s): RDLA is not collected.
        source = (Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python/moonray_modo/scene_export.py').read_text(encoding='utf-8')
        self.assertIn("if native.binary_geometry() and choices['format'] in ('rdlb', 'split'):", source)

    def test_one_file_is_made_of_the_two(self):
        from unittest import mock
        for kind in ('rdlb', 'rdla'):
            made = []
            with tempfile.TemporaryDirectory() as folder:
                folder = Path(folder)
                with mock.patch.object(scene_export, 'converter', return_value=Path('rdl2_convert.exe')), \
                        mock.patch.object(scene_export.subprocess, 'run', self.convert(made)), \
                        mock.patch('moonray_modo.native.environment', return_value={}), \
                        mock.patch.object(scene_export, 'escaped') as escaped:
                    written = scene_export.write_binary('SceneVariables {}', b'RDLB', folder / 'scene.rdla', kind, folder)
                self.assertEqual(written, [folder / ('scene.' + kind)])
                self.assertEqual(sorted(p.name for p in folder.iterdir()), ['scene.' + kind])
                self.assertEqual(made, [[('.rdla', b'SceneVariables {}'), ('.rdlb', b'RDLB')]])
                # The converter's text has its strings escaped again.
                self.assertEqual(escaped.called, kind == 'rdla')


if __name__ == '__main__':
    unittest.main()

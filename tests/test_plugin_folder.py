# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The folder Modo loads the kit's plug-in from: a release's own, so that a package dropped on an open Modo never has to write
over the plug-in that Modo holds (the user, 2027-01-01: "when a user updates by an .LPK, does it overwrite files for sure?")."""
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import install_audit, plugin_folder

INDEX = '<configuration kit="MoonRayForModo" version="1.0">\n  <atom type="Extensions64">\n    <list type="AutoScan">%s</list>\n  </atom>\n</configuration>\n'


class PluginFolderTests(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.kit = Path(held.name)

    def index(self, said):
        (self.kit / 'index.cfg').write_text(INDEX % said, encoding='utf-8')
        return plugin_folder.named(self.kit)

    def test_it_is_the_one_index_cfg_names(self):
        self.assertEqual(plugin_folder.named(self.kit), 'bin', 'no index.cfg')
        self.assertEqual(self.index('bin'), 'bin')
        self.assertEqual(self.index(' bin/1.0 '), 'bin/1.0')
        self.assertEqual(self.index('bin\\\\1.0'.replace('\\\\', '\\')), 'bin/1.0')

    def test_nothing_outside_the_kit(self):
        for said in ('', '..', 'bin/../../other', 'C:/other'):
            self.assertEqual(self.index(said), 'bin', said)

    def test_the_checkout_has_bin(self):
        self.assertEqual(plugin_folder.FOLDER, 'bin')
        self.assertEqual(plugin_folder.held('MoonRayGeometry.lx'), plugin_folder.KIT / 'bin/MoonRayGeometry.lx')

    def test_a_release_has_its_own_and_every_loader_goes_there(self):
        # In a process of its own: the folder is read once, as the kit is imported.
        for name in ('__init__.py', 'plugin_folder.py'):
            target = self.kit / 'python/moonray_modo' / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((ROOT / 'kit/MoonRayForModo/python/moonray_modo' / name).read_bytes())
        self.index('bin/1.0')
        for name in ('bin/1.0/MoonRayGeometry.lx', 'bin/MoonRayGeometry.lx', 'bin/other.dll'):
            (self.kit / name).parent.mkdir(parents=True, exist_ok=True)
            (self.kit / name).write_bytes(b'x')
        script = ("import sys; sys.path.insert(0, sys.argv[1]); from moonray_modo import plugin_folder as p, __file__ as f; import pathlib\n"
                  "pathlib.Path(sys.argv[2]).write_text('other', encoding='utf-8')\n"
                  "print(*[p.held(n).relative_to(p.KIT).as_posix() for n in ('MoonRayGeometry.lx', 'other.dll')])")
        ran = subprocess.run([sys.executable, '-c', script, str(self.kit / 'python'), str(self.kit / 'index.cfg')], capture_output=True, text=True)
        self.assertEqual(ran.stdout.split(), ['bin/1.0/MoonRayGeometry.lx', 'bin/other.dll'], ran.stderr)

    def test_no_loader_names_bin_itself(self):
        for path in sorted((ROOT / 'kit/MoonRayForModo/python/moonray_modo').glob('*.py')):
            if path.name == 'plugin_folder.py':
                continue
            text = path.read_text(encoding='utf-8')
            self.assertIsNone(re.search(r"/ 'bin/MoonRayGeometry|/ 'bin' / LIBRARY|'bin', 'MoonRayGeometry", text), path.name)
        commands = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_commands.py').read_text(encoding='utf-8')
        self.assertLess(commands.index('import plugin_folder'), commands.index('import stale_files'))

    def test_the_packer_gives_the_release_a_folder_of_its_own(self):
        text = (ROOT / 'tools/package_development_release.py').read_text(encoding='utf-8')
        self.assertIn("own=prefix+'bin/'+version+'/'", text)
        for name in ('MoonRayGeometry.lx', 'modo_ocean.dll', 'modo_procedural_preview.dll'):
            self.assertIn("kit[own+'%s']" % name, text)
            self.assertNotIn("kit[prefix+'bin/%s']" % name, text)

    def test_the_check_of_the_files_looks_into_it(self):
        self.index('bin/1.0')
        (self.kit / 'bin/1.0').mkdir(parents=True)
        for name in ('bin/1.0/MoonRayGeometry.lx', 'bin/1.0/stray.lx', 'bin/MoonRayGeometry.lx'):
            (self.kit / name).write_bytes(b'x')
        files = {'bin/1.0/MoonRayGeometry.lx': (None, '', 1), 'bin/lxo2rdl.exe': (None, '', 1)}
        left, _ = install_audit.extra(self.kit, files, version='1.0')
        self.assertEqual(sorted(left), ['bin/1.0/stray.lx', 'bin/MoonRayGeometry.lx'])


if __name__ == '__main__':
    unittest.main()

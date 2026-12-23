# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Package for Render (render_package): the scene as MoonRay renders it, every file it reads copied beside it by paths
relative to the package, a flight check first, render.bat, manifest.json and README.txt, and the runtime where asked.
The user, 2026-12-18: a "consolidate" or "flightcheck" option that writes RDLA/B with all its textures, paths relative,
"to be passed over to someone to be rendered there". The renders checked against the scenes' own renders are in
tools/probe_cl_render_package.py (a tyre, its label, RDLA + RDLB, identical picture) and the test-results notes."""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import rdla, render_package as rp


class Folder(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix='render-package-test-'))
        self.addCleanup(shutil.rmtree, str(self.folder), True)

    def file(self, relative, data=b'data'):
        path = self.folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path


class Strings(unittest.TestCase):
    def test_lua_escapes_read_back(self):
        self.assertEqual(rp.unescape(r'C:\\Users\\a b.tx'), r'C:\Users\a b.tx')
        self.assertEqual(rp.unescape(r'say \"hi\"'), 'say "hi"')
        self.assertEqual(rp.unescape(r'a\009b\010c'), 'a\tb\nc')
        self.assertEqual(rp.unescape(r'a\tb\nc'), 'a\tb\nc')
        # Bytes beyond ASCII, as the kit writes them (rdla._string): a name in UTF-8.
        self.assertEqual(rp.unescape(rdla.string('Café.tx')[1:-1]), 'Café.tx')

    def test_the_kits_own_strings_read_back_whole(self):
        for value in ('C:/x/y.tx', 'cutter\tc0\t4\tC:/a/b.msdf\nface\tc0\tm\tC:/a/c.msdf', 'quote " and \\ back'):
            self.assertEqual(rp.unescape(rdla.string(value)[1:-1]), value)


class References(Folder):
    def test_whole_paths_and_a_descriptions_fields(self):
        texture = self.file('tex/wood.tx')
        grid = self.file('grids/cut.msdf')
        fur = self.file('fur/coat.0.mfc')
        description = 'cutter\tc0\t4\t0.5\t%s\nface\tc0\tm\t%s' % (grid.as_posix(), grid.as_posix())
        text = '\n'.join([
            'ImageMap("/a") { ["texture"] = %s, }' % rdla.string(str(texture)),
            'ModoFurGeometry("/f") { ["file"] = %s, }' % rdla.string(fur.as_posix()),
            'UserData("/b") { ["string_values"] = {%s}, }' % rdla.string(description),
            'RenderOutput("/o") { ["file_name"] = "output/beauty.exr", }',
            'Meta { ["modo_scene"] = %s, }' % rdla.string(str(self.file('scene.lxo'))),
            'Cache { ["folder"] = %s, }' % rdla.string(str(self.folder)),
            'Lost { ["texture"] = %s, }' % rdla.string(str(self.folder / 'gone.png'))])
        found = rp.references(text)
        self.assertEqual(found[str(texture)], 'texture')
        self.assertEqual(found[fur.as_posix()], 'file')
        self.assertEqual(found[grid.as_posix()], 'string_values')
        self.assertIn(str(self.folder / 'gone.png'), found)
        # A Modo scene a note names, a folder and a relative path are no files the scene reads.
        self.assertNotIn(str(self.folder / 'scene.lxo'), found)
        self.assertNotIn(str(self.folder), found)
        self.assertNotIn('output/beauty.exr', found)

    def test_paths_rewritten_whole_and_in_fields(self):
        grid = self.file('grids/cut.msdf')
        description = 'cutter\tc0\t%s\nface\tc0\tm\t%s' % (grid.as_posix(), grid.as_posix())
        text = 'A { ["texture"] = %s, ["string_values"] = {%s}, ["other"] = "C:/not/mapped.tx", }' % (
            rdla.string('C:/tex/wood.tx'), rdla.string(description))
        moved = rp.relocate(text, {'C:/tex/wood.tx': 'assets/textures/1/wood.tx', grid.as_posix(): 'assets/grids/2/cut.msdf'})
        values = [rp.unescape(m.group(1)) for m in rp.STRING.finditer(moved)]
        self.assertIn('assets/textures/1/wood.tx', values)
        self.assertIn('cutter\tc0\tassets/grids/2/cut.msdf\nface\tc0\tm\tassets/grids/2/cut.msdf', values)
        self.assertIn('C:/not/mapped.tx', values)

    def test_a_udim_sets_tiles(self):
        for tile in (1001, 1002, 1011):
            self.file('udim/skin.%d.tx' % tile)
        self.file('udim/skin.other.tx')
        tiles = rp.files_of(str(self.folder / 'udim' / 'skin.<UDIM>.tx'))
        self.assertEqual([p.name for p in tiles], ['skin.1001.tx', 'skin.1002.tx', 'skin.1011.tx'])


class Packing(Folder):
    def runtime(self):
        runtime = self.folder / 'runtime'
        for name in ('moonray.exe', 'librendering_rndr.dll', 'ModoTextureMap.so', 'moonlightipr/MoonLightIPRKernel.ptx'):
            path = runtime / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'x' * 10)
        return runtime

    def staged_scene(self, kind='rdla', frames=(None,)):
        texture = self.file('textures/wood.tx', b'wood')
        grid = self.file('grids/cut.msdf', b'grid')
        staged = rp.Staged(kind)
        self.addCleanup(staged.discard)
        for frame in frames:
            output = 'output/beauty.exr' if frame is None else 'output/beauty.%04d.exr' % frame
            text = '\n'.join([
                'ImageMap("/a") { ["texture"] = %s, }' % rdla.string(str(texture)),
                'UserData("/b") { ["string_values"] = {%s}, }' % rdla.string('cutter\tc0\t%s' % grid.as_posix()),
                'RenderOutput("/o") { ["file_name"] = %s, }' % rdla.string(output)])
            staged.add('scene' if frame is None else 'frame.%04d' % frame, text, b'BINARY' if kind == 'split' else None, frame,
                       '24', ['Texture not found, rendered without it: X:/gone/brakes.jpg', 'Some notice'])
        return staged, texture, grid

    def test_the_flight_check_lists_what_is_found_and_missing(self):
        staged, texture, grid = self.staged_scene()
        checked = rp.check(staged)
        kinds = {entry['kind'] for entry in checked['found']}
        self.assertEqual(kinds, {'Textures', 'Render boolean grids'})
        self.assertEqual(checked['bytes'], len(b'wood') + len(b'grid'))
        self.assertEqual([entry['path'] for entry in checked['missing']], ['X:/gone/brakes.jpg'])
        text = rp.report(staged, checked, self.runtime(), True)
        self.assertIn('MISSING: 1', text)
        self.assertIn('X:/gone/brakes.jpg', text)
        self.assertIn('Render boolean grids', text)

    def test_a_package_stands_on_its_own(self):
        staged, texture, grid = self.staged_scene()
        runtime = self.runtime()
        checked = rp.check(staged)
        package = rp.pack(staged, checked, self.folder / 'package', runtime, True, 'scalar', {'MOONRAY_MODO_ROTATION_AXIS': '1'}, '9.9')
        scene = (package / 'scene.rdla').read_text(encoding='utf-8')
        self.assertNotIn(str(self.folder), scene)
        self.assertNotIn(self.folder.as_posix(), scene)
        values = [rp.unescape(m.group(1)) for m in rp.STRING.finditer(scene)]
        placed = [v for v in values if v.startswith('assets/')]
        self.assertTrue(placed and all((package / v).is_file() for v in placed), placed)
        self.assertTrue(any(v.startswith('cutter\tc0\tassets/render-boolean-grids/') for v in values))
        # The runtime without MoonLightIPR's preview.
        self.assertTrue((package / 'runtime/moonray.exe').is_file())
        self.assertFalse((package / 'runtime/moonlightipr').exists())
        bat = (package / 'render.bat').read_bytes()
        self.assertIn(b'\r\n', bat)
        bat = bat.decode('utf-8')
        self.assertIn('cd /d "%~dp0"', bat)
        self.assertIn('set "RUNTIME=%~dp0runtime"', bat)
        self.assertIn('set "MOONRAY_MODO_ROTATION_AXIS=1"', bat)
        # The picture named exactly as the scene names it (another spelling was written twice over the same file).
        self.assertIn('call :moonray -in "scene.rdla" -out "output/beauty.exr"', bat)
        self.assertIn('"%RUNTIME%\\moonray.exe" %* -exec_mode %MODE% -info', bat)
        self.assertIn('set "MOONRAY_MODO_ROTATION_KEYS=24"', bat)
        self.assertIn('set "MODE=scalar"', bat)
        manifest = json.loads((package / 'manifest.json').read_text(encoding='utf-8'))
        for entry in manifest['assets']:
            self.assertEqual(entry['sha256'], hashlib.sha256((package / entry['file']).read_bytes()).hexdigest())
        self.assertEqual(manifest['missing'], ['X:/gone/brakes.jpg'])
        self.assertTrue(manifest['runtime']['packed'])
        self.assertIn('X:/gone/brakes.jpg', (package / 'README.txt').read_text(encoding='utf-8'))
        self.assertTrue((package / 'output').is_dir())

    @unittest.skipUnless(os.name == 'nt' and (ROOT / 'toolchain/msys64/ucrt64/bin/gcc.exe').is_file(), 'needs Windows and the toolchain gcc')
    def test_render_bat_goes_back_to_avx_where_avx2_will_not_start(self):
        # The user, 2026-12-19: "package for render should have the fallback". Stand-ins built here: the AVX2 MoonRay
        # stops with an illegal instruction (0xC000001D), the AVX one writes the picture; each says it ran.
        import subprocess
        import time
        gcc = ROOT / 'toolchain/msys64/ucrt64/bin/gcc.exe'
        env = dict(os.environ, PATH=str(gcc.parent) + os.pathsep + os.environ.get('PATH', ''))
        source = self.folder / 'stand_in.c'
        source.write_text('#include <stdio.h>\n#include <string.h>\nint main(int argc, char** argv) {\n'
                          '  FILE* log = fopen("ran.txt", "a"); fputs(NAME "\\n", log); fclose(log);\n'
                          '  for (int i = 1; i + 1 < argc; ++i) if (!strcmp(argv[i], "-out") && CODE == 0) {\n'
                          '    FILE* f = fopen(argv[i + 1], "w"); fputs(NAME, f); fclose(f); }\n'
                          '  return (int)CODE;\n}\n')
        package = self.folder / 'package'
        (package / 'runtime/avx2').mkdir(parents=True)
        (package / 'output').mkdir()
        def build(target, name, code):
            # Linked beside it, then put in its place, tried for a few seconds: Windows can still hold a program that has
            # just run, and the linker could not write over it (one run in five, 2026-12-23).
            fresh = target.with_suffix('.new')
            done = subprocess.run([str(gcc), '-O1', '-DNAME="%s"' % name, '-DCODE=%s' % code, str(source), '-o', str(fresh)],
                                  env=env, capture_output=True)
            self.assertEqual(done.returncode, 0, done.stderr[-500:])
            until = time.monotonic() + 15
            while True:
                try:
                    os.replace(fresh, target)
                    return
                except PermissionError:
                    if time.monotonic() > until:
                        raise
                    time.sleep(0.1)
        build(package / 'runtime/moonray.exe', 'avx', '0')
        build(package / 'runtime/avx2/moonray.exe', 'avx2', '0xC000001Du')
        (package / 'runtime/avx2/modo-avx2.json').write_text('{"isa": "avx2", "xpu": false}')
        def probe(answer):
            build(package / 'runtime/avx2/modo_cpu_isa.exe', 'probe', answer)
        bat = rp.render_bat([{'files': ['scene.rdla'], 'output': 'output/beauty.exr', 'rotation_keys': '0'}], 'runtime', 'xpu', {})
        (package / 'render.bat').write_bytes(bat.encode('utf-8'))
        def run():
            return subprocess.run(['cmd', '/c', str(package / 'render.bat')], cwd=str(package), env=env, capture_output=True,
                                  text=True, errors='replace')
        probe('0')  # AVX2 there: tried, would not start, the AVX build renders the scene
        done = run()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('rendering with the AVX build', done.stdout)
        self.assertEqual((package / 'ran.txt').read_text().split(), ['probe', 'avx2', 'avx'])
        self.assertEqual((package / 'output/beauty.exr').read_text(), 'avx')
        # Run again with the picture there, on a processor without AVX2 (the probe answers 1): passed over, not
        # taken for MoonRay stopping.
        probe('1')
        done = run()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('is there already', done.stdout)
        self.assertNotIn('MoonRay stopped', done.stdout)
        # A MoonRay that crashes otherwise (a negative code) stops the render, as before.
        (package / 'output/beauty.exr').unlink()
        build(package / 'runtime/moonray.exe', 'avx', '0xC0000005u')
        done = run()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('MoonRay stopped on scene.rdla', done.stdout)

    def test_frames_with_their_geometry_binary(self):
        staged, _, _ = self.staged_scene('split', frames=(1, 2))
        package = rp.pack(staged, rp.check(staged), self.folder / 'frames', self.runtime(), False, 'auto', {}, '9.9')
        for frame in (1, 2):
            self.assertTrue((package / ('scenes/frame.%04d.rdla' % frame)).is_file())
            self.assertEqual((package / ('scenes/frame.%04d.rdlb' % frame)).read_bytes(), b'BINARY')
        bat = (package / 'render.bat').read_text(encoding='utf-8')
        self.assertIn('-in "scenes\\frame.0001.rdla" -in "scenes\\frame.0001.rdlb" -out "output/beauty.0001.exr"', bat)
        self.assertIn('if exist "output\\beauty.0002.exr"', bat)
        # Without the runtime packed, render.bat is given one.
        self.assertIn('set "RUNTIME=%~1"', bat)
        self.assertFalse((package / 'runtime').exists())

    def test_a_folder_in_use_is_refused(self):
        staged, _, _ = self.staged_scene()
        self.file('used/keep.txt')
        with self.assertRaises(ValueError):
            rp.pack(staged, rp.check(staged), self.folder / 'used', self.runtime())


class Wired(unittest.TestCase):
    def test_the_menu_opens_it(self):
        layout = (ROOT / 'kit/MoonRayForModo/layout.cfg').read_text(encoding='utf-8')
        self.assertIn('val="cmd moonray.page render_package"><atom type="Label">Package for Render...</atom>', layout)
        tools = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel_tools.py').read_text(encoding='utf-8')
        self.assertIn("'render_package', 'preview'", tools)
        self.assertIn("'render_package': self._render_package", tools)
        # Read as MoonRay takes the scene, whichever engine the preview has.
        self.assertIn("with host.by_engine('moonray'):", tools)

    def test_the_one_packager(self):
        # The user, 2026-12-18: "merge all the package ones into Package for Render". The menu has it alone; the old
        # commands (a keymap or a form may hold them) open it, at Current frame and at Frames.
        layout = (ROOT / 'kit/MoonRayForModo/layout.cfg').read_text(encoding='utf-8')
        for gone in ('Package Render Scene...', 'Package Animation...', 'cmd moonray.page package"', 'cmd moonray.page package_sequence"'):
            self.assertNotIn(gone, layout)
        self.assertEqual(layout.count('Package for Render...'), 1)
        menu = (ROOT / 'tools/moonray_menu.py').read_text(encoding='utf-8')
        self.assertNotIn("'Package Render Scene...'", menu)
        self.assertNotIn("'Package Animation...'", menu)
        tools = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel_tools.py').read_text(encoding='utf-8')
        self.assertIn("'package': lambda: self._render_package(False)", tools)
        self.assertIn("'package_sequence': lambda: self._render_package(True)", tools)
        self.assertIn("setValue('range', 'true' if frames_chosen else 'false')", tools)
        for name in ('_package_assets', '_package_sequence', 'PackageSequence'):
            self.assertNotIn(name, tools)
        for name in ('package_sequence.py', 'package_runner.py'):
            self.assertFalse((ROOT / 'kit/MoonRayForModo/python/moonray_modo' / name).exists())

    def test_written_for_modos_python(self):
        # Modo's Python is 3.9: Path.write_text has no newline argument there (a probe in Modo stopped on it).
        for name in ('render_package.py', 'render_package_dialog.py'):
            self.assertNotIn('newline=', (ROOT / 'kit/MoonRayForModo/python/moonray_modo' / name).read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()

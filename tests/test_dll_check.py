# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The kit names the DLL a runtime program could not start without (the user, 2026-12-22: "make the kit name the missing
DLL in reports"). A tester's maketx.exe and oiiotool.exe exited with 0xC0000135 and the preview said only "Texture
conversion failed for ...:"; Windows' own dialog, when the tester ran maketx by hand, named avcodec-63.dll: the update to
0.6.4 had left 0.6.3's libOpenImageIO-3.1.dll, which needs FFmpeg, while FFmpeg had gone (0.6.4's OpenImageIO is built
without it). The import tables are read from the files (dll_check), the DLLs looked for where Windows looks, a file left
from an older runtime found by its build's list (build-manifest.json); said in the Terminal (and so in Report a
Problem), in the conversion's error, the session's, and a Runtime row of Report a Problem."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import dll_check  # noqa: E402

KIT = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
RELEASE = ROOT / 'runtime/release-0.6.4'
OLDER = ROOT / 'runtime/release-0.6.3.4.1'
WINDOWS = Path(os.environ.get('SystemRoot', r'C:\Windows'))


class Reading(unittest.TestCase):
    def test_a_windows_program(self):
        names = [n.lower() for n in dll_check.imports(WINDOWS / 'System32' / 'notepad.exe')]
        self.assertTrue(names)
        self.assertTrue(any(n.startswith(('kernel32', 'api-ms-win')) for n in names), names)

    @unittest.skipUnless((RELEASE / 'maketx.exe').is_file(), 'the 0.6.4 runtime is not here')
    def test_a_runtime_program(self):
        self.assertIn('libOpenImageIO-3.1.dll', dll_check.imports(RELEASE / 'maketx.exe'))
        self.assertEqual(dll_check.missing(RELEASE / 'maketx.exe', path=''), [])

    def test_not_a_program(self):
        with tempfile.TemporaryDirectory() as folder:
            text = Path(folder) / 'a.dll'
            text.write_bytes(b'not a program')
            self.assertEqual(dll_check.imports(text), [])
            self.assertEqual(dll_check.imports(Path(folder) / 'absent.dll'), [])


class Codes(unittest.TestCase):
    def test_what_each_says(self):
        self.assertEqual(dll_check.startup_failure(3221225781), 'Windows found no DLL it needs')
        self.assertIn('entry point', dll_check.startup_failure(0xC0000139))
        self.assertIsNone(dll_check.startup_failure(1))
        self.assertIsNone(dll_check.startup_failure(None))
        self.assertEqual(dll_check.explain(1, 'maketx.exe'), '')


@unittest.skipUnless((RELEASE / 'maketx.exe').is_file() and (OLDER / 'libOpenImageIO-3.1.dll').is_file(), 'runtimes not here')
class TheTestersRuntime(unittest.TestCase):
    """0.6.4's runtime with 0.6.3's libOpenImageIO-3.1.dll left in it, and no FFmpeg (its files hard links, never written)."""
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix='dll-check-', dir=str(ROOT / 'test-results')))
        for p in RELEASE.iterdir():
            if p.is_file() and p.name != 'libOpenImageIO-3.1.dll':
                os.link(p, self.folder / p.name)
        shutil.copy2(OLDER / 'libOpenImageIO-3.1.dll', self.folder / 'libOpenImageIO-3.1.dll')

    def tearDown(self):
        shutil.rmtree(self.folder, ignore_errors=True)

    def test_named_and_its_cause(self):
        said = dll_check.explain(0xC0000135, self.folder / 'maketx.exe', path='')
        self.assertIn('maketx.exe could not start: Windows found no DLL it needs', said)
        self.assertIn('avcodec-63.dll (needed by libOpenImageIO-3.1.dll)', said)
        self.assertIn('libOpenImageIO-3.1.dll is not the file this runtime was built with', said)
        self.assertIn('Close Modo and install the runtime again', said)

    def test_in_report_a_problems_row(self):
        row = dll_check.runtime_check([self.folder / 'moonray.exe', self.folder / 'maketx.exe'])
        self.assertIn('maketx.exe would not start: not found avcodec-63.dll (needed by libOpenImageIO-3.1.dll)', row)
        self.assertIn('libOpenImageIO-3.1.dll left from an older runtime', row)


class Missing(unittest.TestCase):
    @unittest.skipUnless((RELEASE / 'maketx.exe').is_file(), 'the 0.6.4 runtime is not here')
    def test_a_program_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'maketx.exe'
            os.link(RELEASE / 'maketx.exe', program)
            said = dll_check.explain(0xC0000135, program, path='')
            self.assertIn('libOpenImageIO-3.1.dll (needed by maketx.exe)', said)
            self.assertIn('It belongs in', said)

    def test_files_its_build_lists(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / 'here.dll').write_bytes(b'x')
            (folder / 'build-manifest.json').write_text(json.dumps({'here.dll': {'sha256': ''}, 'gone.dll': {'sha256': ''}}))
            self.assertEqual(dll_check.runtime_gaps(folder), ['gone.dll'])


class Said(unittest.TestCase):
    @unittest.skipUnless((RELEASE / 'maketx.exe').is_file(), 'the 0.6.4 runtime is not here')
    def test_in_the_terminal(self):
        from moonray_modo import terminal
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'maketx.exe'
            os.link(RELEASE / 'maketx.exe', program)
            ident = terminal.command(program, ['--help'], 'textures')
            terminal.ended(ident, 3221225781)
            lines = [str(entry) for entry in terminal.entries()[-3:]]
            self.assertTrue(any('libOpenImageIO-3.1.dll (needed by maketx.exe)' in line for line in lines), lines)

    def test_in_each_failure(self):
        for name, line in (('textures.py', 'explain(result.returncode, args[0]'),
                           ('moonlightipr_materials.py', 'explain(result.returncode, tool'),
                           ('persistent.py', 'why=explain(code,self.process.program())'),
                           ('moonlightipr_session.py', 'why = explain(code, self.process.program())'),
                           ('engine_report.py', "rows.append(('Runtime', dll_check.runtime_check(programs)")):
            self.assertIn(line, (KIT / name).read_text(encoding='utf-8'), name)


if __name__ == '__main__':
    unittest.main()

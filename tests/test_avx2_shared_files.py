# SPDX-License-Identifier: Apache-2.0
"""The AVX2 runtime's files shared with the AVX runtime: packed once (package_development_release.shared_with_avx), put
back by the kit the first time it chooses the AVX2 renderer (cpu_isa.complete), and the runtime's open-source libraries
cited in THIRD_PARTY.md (third_party_runtime). The user, 2026-12-20: "if we can cut download by not re-duplicating AVX
libraries. we also need to have this as third-party citation"."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tools'))
from moonray_modo import cpu_isa
import package_development_release as packager
import third_party_runtime


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Runtime:
    """A runtime folder with an AVX2 build beside it, as the zip unpacks it."""

    def __init__(self, root, shared=None):
        self.root = Path(root)
        self.avx2 = self.root / 'avx2'
        self.avx2.mkdir(parents=True)
        for name, data in (('moonray.exe', b'avx exe'), ('libembree4.dll', b'embree'), ('licenses/CUDA.txt', b'cuda'),
                           ('shaders/OptixGPUPrograms.ptx', b'ptx')):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_bytes(data)
        for name, data in (('moonray.exe', b'avx2 exe'), ('librendering_rndr.dll', b'rndr2'), ('libscene_rdl2.dll', b'rdl2'),
                           ('modo-session.json', b'{}')):
            (self.avx2 / name).write_bytes(data)
        (self.avx2 / 'modo-avx2.json').write_text(json.dumps({'isa': 'avx2', 'xpu': True}), encoding='utf-8')
        self.shared = shared if shared is not None else {
            'libembree4.dll': sha(b'embree'), 'licenses/CUDA.txt': sha(b'cuda'), 'shaders/OptixGPUPrograms.ptx': sha(b'ptx')}
        (self.avx2 / cpu_isa.SHARED).write_text(json.dumps({'from': '..', 'files': self.shared}), encoding='utf-8')


class CompleteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.runtime = Runtime(Path(self.temp.name) / 'runtime')

    def tearDown(self):
        self.temp.cleanup()

    def test_the_shared_files_are_copied_in_once(self):
        avx2 = self.runtime.avx2
        self.assertTrue(cpu_isa.complete(avx2))
        self.assertEqual((avx2 / 'libembree4.dll').read_bytes(), b'embree')
        self.assertEqual((avx2 / 'licenses/CUDA.txt').read_bytes(), b'cuda')
        self.assertEqual((avx2 / 'shaders/OptixGPUPrograms.ptx').read_bytes(), b'ptx')
        # Copies, not links: a release extracted over this one must not write through into the AVX runtime.
        self.assertEqual(os.stat(avx2 / 'libembree4.dll').st_nlink, 1)
        self.assertFalse([p.name for p in avx2.rglob('*.partial')])
        # Done: later looks read the stamp alone, so a file changed since is not looked at again.
        self.assertTrue((avx2 / cpu_isa.DONE).is_file())
        (self.runtime.root / 'libembree4.dll').write_bytes(b'changed')
        self.assertTrue(cpu_isa.complete(avx2))

    def test_a_new_listing_checks_again(self):
        avx2 = self.runtime.avx2
        self.assertTrue(cpu_isa.complete(avx2))
        (self.runtime.root / 'libembree4.dll').write_bytes(b'embree 2')
        (avx2 / cpu_isa.SHARED).write_text(json.dumps({'files': {'libembree4.dll': sha(b'embree 2')}}), encoding='utf-8')
        self.assertTrue(cpu_isa.complete(avx2))
        self.assertEqual((avx2 / 'libembree4.dll').read_bytes(), b'embree 2')

    def test_a_file_the_avx_runtime_does_not_hold_as_listed_leaves_it_incomplete(self):
        (self.runtime.root / 'libembree4.dll').write_bytes(b'another build')
        self.assertFalse(cpu_isa.complete(self.runtime.avx2))
        self.assertFalse((self.runtime.avx2 / 'libembree4.dll').exists())
        self.assertFalse((self.runtime.avx2 / cpu_isa.DONE).exists())

    def test_names_outside_the_folder_are_refused(self):
        (self.runtime.avx2 / cpu_isa.SHARED).write_text(json.dumps({'files': {'../moonray.exe': sha(b'avx exe')}}),
                                                        encoding='utf-8')
        self.assertFalse(cpu_isa.complete(self.runtime.avx2))

    def test_a_runtime_without_a_listing_is_whole(self):
        (self.runtime.avx2 / cpu_isa.SHARED).unlink()
        self.assertTrue(cpu_isa.complete(self.runtime.avx2))

    def test_select_chooses_avx2_once_it_is_whole_and_avx_where_it_cannot_be(self):
        with patch.object(cpu_isa, 'avx2_supported', return_value=True):
            self.assertEqual(cpu_isa.select(self.runtime.root), self.runtime.avx2)
            self.assertEqual((self.runtime.avx2 / 'libembree4.dll').read_bytes(), b'embree')
        other = Runtime(Path(self.temp.name) / 'other')
        (other.root / 'shaders/OptixGPUPrograms.ptx').unlink()
        with patch.object(cpu_isa, 'avx2_supported', return_value=True):
            self.assertEqual(cpu_isa.select(other.root), other.root)
        # On a CPU without AVX2 the AVX2 folder is never touched.
        third = Runtime(Path(self.temp.name) / 'third')
        with patch.object(cpu_isa, 'avx2_supported', return_value=False):
            self.assertEqual(cpu_isa.select(third.root), third.root)
        self.assertFalse((third.avx2 / 'libembree4.dll').exists())


class PackagerTests(unittest.TestCase):
    def test_only_files_the_avx_runtime_holds_byte_for_byte_are_shared(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime = Path(temp)
            (runtime / 'avx2/shaders').mkdir(parents=True)
            (runtime / 'shaders').mkdir()
            files = {'libembree4.dll': (b'embree', b'embree'), 'moonray.exe': (b'avx', b'avx2'),
                     'shaders/OptixGPUPrograms.ptx': (b'ptx', b'ptx'), 'build-manifest.json': (b'{}', b'{}'),
                     'modo-session.json': (b'{}', b'{}'), 'libonly2.dll': (None, b'x')}
            for name, (avx, avx2) in files.items():
                if avx is not None:
                    (runtime / name).write_bytes(avx)
                (runtime / 'avx2' / name).write_bytes(avx2)
            self.assertEqual(packager.shared_with_avx(runtime), {}, 'no marker, no AVX2 build')
            (runtime / 'avx2/modo-avx2.json').write_text('{"isa": "avx2", "xpu": true}', encoding='utf-8')
            self.assertEqual(packager.shared_with_avx(runtime), {'libembree4.dll': sha(b'embree'),
                                                                 'shaders/OptixGPUPrograms.ptx': sha(b'ptx')})
        self.assertEqual(packager.SHARED, cpu_isa.SHARED)
        source = (ROOT / 'tools/package_development_release.py').read_text(encoding='utf-8')
        self.assertIn("entries.pop(rprefix+'avx2/'+name)", source)
        self.assertIn("generated[rprefix+'avx2/'+SHARED]", source)
        self.assertIn('third_party_runtime.missing(', source)
        # The release check makes the unpacked AVX2 runtime whole with the kit's own code, then holds it to its manifest.
        self.assertIn('from moonray_modo.cpu_isa import complete', (ROOT / 'tools/check_release_package.py').read_text(encoding='utf-8'))


class CitationTests(unittest.TestCase):
    def test_packages_are_found_by_the_files_they_installed(self):
        with tempfile.TemporaryDirectory() as temp:
            db, runtime = Path(temp) / 'db', Path(temp) / 'runtime'
            for folder, desc, files in (
                    ('mingw-w64-ucrt-x86_64-ffmpeg-9.0.2-1', '%NAME%\nmingw-w64-ucrt-x86_64-ffmpeg\n\n%BASE%\nmingw-w64-ffmpeg\n\n'
                     '%VERSION%\n9.0.2-1\n\n%URL%\nhttps://ffmpeg.org/\n\n%LICENSE%\nspdx:GPL-3.0-or-later\n',
                     '%FILES%\nucrt64/bin/avcodec-63.dll\nucrt64/bin/avutil-61.dll\nucrt64/include/x.h\n'),
                    ('mingw-w64-ucrt-x86_64-zlib-1.3.2-2', '%NAME%\nmingw-w64-ucrt-x86_64-zlib\n\n%BASE%\nmingw-w64-zlib\n\n'
                     '%VERSION%\n1.3.2-2\n\n%URL%\nhttps://www.zlib.net/\n\n%LICENSE%\nspdx:Zlib\n',
                     '%FILES%\nucrt64/bin/zlib1.dll\n')):
                (db / folder).mkdir(parents=True)
                (db / folder / 'desc').write_text(desc, encoding='utf-8')
                (db / folder / 'files').write_text(files, encoding='utf-8')
            (runtime / 'avx2').mkdir(parents=True)
            for name in ('avcodec-63.dll', 'avutil-61.dll', 'moonray.exe', 'avx2/avcodec-63.dll'):
                (runtime / name).write_bytes(b'')
            found = third_party_runtime.packages(runtime, db=db)
        self.assertEqual(list(found), ['ffmpeg'])
        self.assertEqual(found['ffmpeg']['version'], '9.0.2-1')
        self.assertEqual(found['ffmpeg']['license'], 'GPL-3.0-or-later')
        self.assertEqual(found['ffmpeg']['files'], ['avcodec-63.dll', 'avutil-61.dll'])
        text = third_party_runtime.section(found)
        self.assertIn('| ffmpeg | 9.0.2-1 | GPL-3.0-or-later | https://ffmpeg.org/ | avcodec-63.dll, avutil-61.dll |', text)
        self.assertIn('ffmpeg (the GPL 3.0 or later', text)
        self.assertEqual(third_party_runtime.missing(found, text), [])
        found['ffmpeg']['version'] = '9.1-1'
        self.assertEqual(third_party_runtime.missing(found, text), ['ffmpeg 9.1-1'])
        # Put before MoonLightIPR's section the first time, in its own place after.
        notice = '# Notices\n\n## Release packages\n\nText.\n\n## MoonLightIPR\n\nMore.\n'
        once = third_party_runtime.replace(notice, text)
        self.assertLess(once.index('## Runtime libraries'), once.index('## MoonLightIPR'))
        self.assertEqual(third_party_runtime.replace(once, text), once)
        self.assertEqual(once.count('## Runtime libraries'), 1)

    def test_the_notice_cites_the_runtime_libraries(self):
        text = (ROOT / 'THIRD_PARTY.md').read_text(encoding='utf-8')
        start = text.index('## Runtime libraries\n')
        runtime = text[start:text.index('\n## ', start)]
        for row in ('| openimageio | ', '| embree | ', '| openimagedenoise | ', '| x265 | ', '| opencolorio | '):
            self.assertIn(row, runtime)
        # OpenImageIO built here without FFmpeg (tools/build_oiio.py, 2026-12-20): FFmpeg and what only it loaded are gone.
        self.assertIn('| openimageio | 3.1.17.0-3, built here without FFmpeg and OpenCV |', runtime)
        for gone in ('| ffmpeg | ', '| gstreamer | ', '| opencv | ', '| xvidcore | '):
            self.assertNotIn(gone, runtime)
        self.assertIn('https://repo.msys2.org/mingw/sources/', runtime)
        self.assertIn('`runtime/avx2/modo-avx2-shared.json`', runtime)
        self.assertLess(start, text.index('## MoonLightIPR'))


if __name__ == '__main__':
    unittest.main()

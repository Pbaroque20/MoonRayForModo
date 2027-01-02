# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The check of the installed files against the lists their release brings (install_audit), on small made-up kits: files of an
older version left by an update, what an older version had and this one has not, a runtime that was not updated, a runtime
somewhere else, development builds, the AVX2 renderer's copies, and what is said of each. No Modo or renderer launch."""
import hashlib
import json
import sys
import tempfile
import textwrap
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import cpu_isa, install_audit, kept_answers

NOW, BEFORE = '0.9.2', '0.9.1'
KIT = {'index.cfg': 'kit', 'layout.cfg': 'as shipped', 'python/moonray_modo/BUILD.txt': '300\n', 'python/moonray_modo/panel.py': 'the panel',
       'lxserv/moonray_commands.py': 'the commands', 'bin/MoonRayGeometry.lx': 'the adapter'}
RUNTIME = {'runtime/moonray.exe': 'moonray', 'runtime/libOpenImageIO-3.1.dll': 'openimageio 3', 'runtime/avx2/moonray.exe': 'moonray avx2',
           'runtime/avx2/' + cpu_isa.SHARED: '', 'runtime-xpu2/moonray_xpu2.exe': 'xpu2'}
SHARED = {'libOpenImageIO-3.1.dll': RUNTIME['runtime/libOpenImageIO-3.1.dll']}


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


RUNTIME['runtime/avx2/' + cpu_isa.SHARED] = json.dumps({'files': {name: sha(text) for name, text in SHARED.items()}})


class Installed(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.here = Path(held.name)
        self.root = self.here / 'MoonRayForModo'
        self.put(KIT)
        self.put(RUNTIME)
        self.listed('kit', KIT)
        self.listed('windows-runtime', RUNTIME)
        state = dict(install_audit._state)
        self.addCleanup(install_audit._state.update, state)
        install_audit._state.update(found=None, notice='', line=None)

    def put(self, files, root=None):
        for name, text in files.items():
            path = (root or self.root) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8', newline='')

    def listed(self, part, files, version=NOW, build=300, root=None, status='pre-production'):
        self.put({'MoonRayForModo-%s-%s-manifest.json' % (version, part): json.dumps({'version': version, 'build': build, 'status': status, 'files': {
            'MoonRayForModo/' + name: {'sha256': sha(text), 'bytes': len(text)} for name, text in files.items()}})}, root)

    def audit(self, **more):
        return install_audit.audit(self.root, version=NOW, **more)


class AuditTests(Installed):
    def test_a_whole_install(self):
        found = self.audit()
        self.assertEqual((found['missing'], found['different'], found['unread'], found['extra'], found['runtime'], found['elsewhere']), ([], [], [], [], '', ''))
        # Every file of both lists but layout.cfg, which Modo and the kit write.
        self.assertEqual(found['checked'], len(KIT) + len(RUNTIME) - 1)
        self.assertTrue(install_audit.whole(found))
        self.assertEqual(install_audit.notice(found), '')
        self.assertEqual(install_audit.said(found), 'all %d as released in 0.9.2' % found['checked'])

    def test_what_check_files_says(self):
        self.assertIn('Every one of the %d files is as released in 0.9.2' % (len(KIT) + len(RUNTIME) - 1), install_audit.told(self.audit()))
        self.put({'runtime/older.dll': 'left by the version before'})
        self.assertIn('runtime/older.dll', install_audit.told(self.audit()))
        self.put({'runtime/moonray.exe': 'older'})
        self.assertIn('runtime/moonray.exe', install_audit.told(self.audit()))
        self.assertIn('not installed from a release', install_audit.told(None))

    def test_a_file_the_update_could_not_write_over(self):
        self.put({'runtime/libOpenImageIO-3.1.dll': 'openimageio 2, asking for more'})
        for contents in (True, False):
            self.assertEqual(self.audit(contents=contents)['different'], ['runtime/libOpenImageIO-3.1.dll'])
        # One of the very same size is told by its contents alone.
        self.put({'runtime/libOpenImageIO-3.1.dll': 'openimageio 2'})
        self.assertEqual(self.audit(contents=False)['different'], [])
        found = self.audit()
        self.assertEqual(found['different'], ['runtime/libOpenImageIO-3.1.dll'])
        said = install_audit.notice(found)
        self.assertIn('MoonRay for Modo 0.9.2 is not installed whole: 1 file is of another version (runtime/libOpenImageIO-3.1.dll).', said)
        self.assertIn('Close Modo', said)
        self.assertIn('1 of %d not as released in 0.9.2; of another version: runtime/libOpenImageIO-3.1.dll' % found['checked'], install_audit.said(found))

    def test_a_file_that_is_not_there(self):
        (self.root / 'bin/MoonRayGeometry.lx').unlink()
        found = self.audit()
        self.assertEqual(found['missing'], ['bin/MoonRayGeometry.lx'])
        self.assertIn('1 file is missing (bin/MoonRayGeometry.lx)', install_audit.notice(found))

    def test_many_are_counted_and_a_few_named(self):
        many = {'runtime/lib%02d.dll' % n: 'one' for n in range(9)}
        self.listed('windows-runtime', dict(RUNTIME, **many))
        found = self.audit()
        self.assertEqual(len(found['missing']), 9)
        self.assertIn('9 files are missing (runtime/lib00.dll, runtime/lib01.dll, runtime/lib02.dll, runtime/lib03.dll and 5 more)', install_audit.notice(found))

    def test_what_nobody_listed(self):
        self.put({'runtime/avcodec-63.dll': 'an older one', 'runtime/notes.txt': 'mine', 'runtime/avx2/libOpenImageIO-3.1.dll': SHARED['libOpenImageIO-3.1.dll']})
        found = self.audit()
        self.assertEqual(found['extra'], ['runtime/avcodec-63.dll'])
        # Said in a report; nothing for the artist to do.
        self.assertIn('not part of this release: runtime/avcodec-63.dll', install_audit.said(found))
        self.assertEqual(install_audit.notice(found), '')

    def test_what_an_older_version_left_behind(self):
        # An update takes nothing away. What the kit and Modo write beside the files, and what nobody loads, is not meant.
        self.put({'old_forms.cfg': 'older', 'lxserv/old_commands.py': 'older', 'python/moonray_modo/drafts.py': 'older', 'runtime.json': 'mine',
                  'moonray_keys.cfg': 'mine', 'README.md': 'words', 'lxserv/__pycache__/moonray_commands.cpython-39.pyc': 'made'})
        found = self.audit()
        self.assertEqual(found['extra'], ['old_forms.cfg', 'lxserv/old_commands.py', 'python/moonray_modo/drafts.py'])
        self.assertEqual(install_audit.loaded(found['extra']), ['old_forms.cfg', 'lxserv/old_commands.py'])
        self.assertTrue(install_audit.whole(found))
        self.assertEqual(install_audit.notice(found), '', 'somebody may have put them there: the preview does not go on about it')
        # A module the kit once had is known by its name; what no list names may be somebody's own.
        self.assertEqual(found['from'], {'python/moonray_modo/drafts.py': ''})
        said = install_audit.told(found)
        self.assertIn('Left over from an older version (1):\n    python/moonray_modo/drafts.py\n', said)
        self.assertIn('In no list, perhaps your own (2):\n    old_forms.cfg (Modo loads it as it starts)\n    lxserv/old_commands.py (Modo loads it as it starts)\n', said)
        self.assertNotIn('install 0.9.2 again', said)

    def test_each_file_has_a_line_of_its_own(self):
        self.put({'runtime/moonray.exe': 'older', 'runtime/libOpenImageIO-3.1.dll': 'older'})
        (self.root / 'bin/MoonRayGeometry.lx').unlink()
        said = install_audit.told(self.audit())
        self.assertIn('3 of the %d files are not as released in 0.9.2.' % (len(KIT) + len(RUNTIME) - 1), said)
        self.assertIn('Stale: of another version (2):\n    runtime/libOpenImageIO-3.1.dll\n    runtime/moonray.exe\n', said)
        self.assertIn('Missing (1):\n    bin/MoonRayGeometry.lx\n', said)
        self.assertIn('install 0.9.2 again', said)
        self.assertNotIn('Remove Leftovers', said)
        many = {'runtime/lib%03d.dll' % n: 'one' for n in range(140)}
        self.listed('windows-runtime', dict(RUNTIME, **many))
        said = install_audit.told(self.audit())
        self.assertIn('Missing (141):', said)
        self.assertIn('and 41 more', said)

    def test_it_leaves_off_when_told_to(self):
        self.assertIsNone(self.audit(stop=lambda: True))
        told = []
        self.audit(each=lambda done, of: told.append((done, of)))
        self.assertEqual(told[-1], (len(told), len(told)))


class WhichListTests(Installed):
    def test_a_kit_without_its_versions_list_is_left_alone(self):
        self.assertIsNone(install_audit.audit(self.root, version='0.9.3'))
        self.assertEqual(install_audit.notice(None), '')
        self.assertIn('not installed from a release', install_audit.said(None))

    def test_a_development_build_over_a_release_is_left_alone(self):
        self.put({'python/moonray_modo/BUILD.txt': '301\n', 'python/moonray_modo/panel.py': 'the next panel'})
        self.assertIsNone(self.audit())
        # An older number is a file the update did not write.
        self.put({'python/moonray_modo/BUILD.txt': '299\n'})
        self.assertEqual(self.audit()['different'], ['python/moonray_modo/BUILD.txt', 'python/moonray_modo/panel.py'])

    def test_a_development_build_with_lists_of_its_own(self):
        self.listed('kit', KIT, build=300, status='development')
        found = self.audit()
        self.assertTrue(install_audit.whole(found))
        self.assertEqual(install_audit.said(found), 'all %d as installed with build 300' % found['checked'])
        self.assertIn('as installed with build 300', install_audit.told(found))
        self.put({'runtime/moonray.exe': 'older'})
        found = self.audit()
        self.assertIn('MoonRay for Modo 0.9.2 build 300 is not installed whole', install_audit.notice(found))
        self.assertIn('install 0.9.2 build 300 again', install_audit.told(found))
        # The next one put over it without any is left alone again.
        self.put({'python/moonray_modo/BUILD.txt': '301\n'})
        self.assertIsNone(self.audit())

    def test_lists_that_do_not_say_their_build(self):
        self.listed('kit', KIT, build=None)
        self.assertTrue(install_audit.whole(self.audit()))

    def test_an_older_versions_lists_stay_beside_the_new(self):
        self.listed('kit', {'index.cfg': 'older'}, version=BEFORE)
        self.listed('windows-runtime', {'runtime/moonray.exe': 'older'}, version=BEFORE)
        self.assertTrue(install_audit.whole(self.audit()))

    def test_a_runtime_that_was_not_updated_with_the_kit(self):
        (self.root / ('MoonRayForModo-%s-windows-runtime-manifest.json' % NOW)).unlink()
        self.listed('windows-runtime', RUNTIME, version='0.9.0')
        self.listed('windows-runtime', RUNTIME, version=BEFORE)
        self.put({'runtime/moonray.exe': 'older'})
        found = self.audit()
        self.assertEqual((found['runtime'], found['different'], found['checked']), (BEFORE, [], len(KIT) - 1))
        self.assertFalse(install_audit.whole(found))
        self.assertIn('its Windows runtime is of 0.9.1', install_audit.notice(found))
        self.assertIn('install the Windows runtime of 0.9.2 too', install_audit.notice(found))

    def test_a_release_that_changed_the_kit_alone(self):
        # Installed over the version before without its runtime, which is the same: whole, and gone through like any other.
        (self.root / ('MoonRayForModo-%s-windows-runtime-manifest.json' % NOW)).unlink()
        self.listed('kit', dict(KIT, **{'lxserv/older.py': 'gone since'}), version=BEFORE)
        self.listed('windows-runtime', RUNTIME, version=BEFORE)
        with mock.patch.dict(install_audit.SAME_RUNTIME, {NOW: BEFORE}, clear=True):
            found = self.audit()
            self.assertTrue(install_audit.whole(found))
            self.assertEqual((found['runtime'], found['extra'], found['checked']), ('', [], len(KIT) + len(RUNTIME) - 1))
            self.assertEqual(install_audit.notice(found), '')
            # A file of the runtime that is not as it should be is still said, and what the kit has no more use for.
            self.put({'runtime/moonray.exe': 'of another version', 'lxserv/older.py': 'gone since', 'runtime/older.dll': 'left'})
            found = self.audit()
            self.assertEqual((found['different'], found['from'], found['extra']), (['runtime/moonray.exe'], {'lxserv/older.py': BEFORE}, ['lxserv/older.py', 'runtime/older.dll']))
            self.assertIn('1 file is of another version (runtime/moonray.exe)', install_audit.notice(found))

    def test_only_the_version_named_is_the_same(self):
        (self.root / ('MoonRayForModo-%s-windows-runtime-manifest.json' % NOW)).unlink()
        with mock.patch.dict(install_audit.SAME_RUNTIME, {NOW: BEFORE}, clear=True):
            self.listed('windows-runtime', RUNTIME, version='0.9.0')
            self.assertEqual(self.audit()['runtime'], '0.9.0')
            # Beside a newer one it is the newer that was installed last.
            self.listed('windows-runtime', RUNTIME, version=BEFORE)
            self.assertEqual(self.audit()['runtime'], '')
            self.listed('windows-runtime', RUNTIME, version='0.10')
            self.assertEqual(self.audit()['runtime'], '0.10')
        with mock.patch.dict(install_audit.SAME_RUNTIME, clear=True):
            (self.root / 'MoonRayForModo-0.10-windows-runtime-manifest.json').unlink()
            self.assertEqual(self.audit()['runtime'], BEFORE)

    def test_a_runtime_without_a_list_is_not_judged(self):
        (self.root / ('MoonRayForModo-%s-windows-runtime-manifest.json' % NOW)).unlink()
        self.put({'runtime/moonray.exe': 'built here'})
        found = self.audit()
        self.assertTrue(install_audit.whole(found))
        self.assertEqual(found['extra'], [])

    def test_a_list_that_cannot_be_read(self):
        self.put({'MoonRayForModo-%s-kit-manifest.json' % NOW: '{"version": "0.9.2", "files": ['})
        self.assertIsNone(self.audit())


class LeftoverTests(Installed):
    """The user, 2026-12-28: "can't we remove leftover files". What an older version is known to have installed goes, and nothing else."""
    OLD_KIT = {'python/moonray_modo/panel.py': 'the older panel', 'python/moonray_modo/package_runner.py': 'the runner', 'lxserv/old_commands.py': 'its commands',
               'old_forms.cfg': 'its forms', 'assets/notes/old.txt': 'a note'}
    OLD_RUNTIME = {'runtime/moonray.exe': 'older', 'runtime-xpu2/avcodec-63.dll': 'a codec', 'runtime-xpu2/CODEC_LICENSE.txt': 'its license',
                   'runtime-xpu2/xpu2_notes.txt': 'as it came'}
    LEFT = ['assets/notes/old.txt', 'lxserv/old_commands.py', 'old_forms.cfg', 'python/moonray_modo/package_runner.py', 'runtime-xpu2/CODEC_LICENSE.txt',
            'runtime-xpu2/avcodec-63.dll', 'runtime-xpu2/xpu2_notes.txt']

    def setUp(self):
        super().setUp()
        self.put({name: text for name, text in dict(self.OLD_KIT, **self.OLD_RUNTIME).items() if name not in KIT and name not in RUNTIME})
        self.listed('kit', dict(self.OLD_KIT, **{'assets/new.txt': 'kept'}), version=BEFORE)
        self.listed('windows-runtime', self.OLD_RUNTIME, version=BEFORE)
        self.put({'assets/new.txt': 'kept'})
        self.listed('kit', dict(KIT, **{'assets/new.txt': 'kept'}))
        self.binned = []

    def trash(self, path):
        self.binned.append(path.relative_to(self.root).as_posix())
        path.unlink()
        return True

    def test_they_are_known_by_the_older_lists(self):
        found = self.audit()
        self.assertTrue(install_audit.whole(found))
        self.assertEqual(sorted(found['extra']), self.LEFT)
        self.assertEqual(set(found['from'].values()), {BEFORE})
        self.assertEqual(sorted(install_audit.leftovers(found)), self.LEFT)
        said = install_audit.told(found)
        self.assertIn('Left over from 0.9.1 (7):\n', said)
        self.assertIn('    lxserv/old_commands.py (Modo loads it as it starts)\n', said)
        self.assertIn('Remove Leftovers deletes it', said)
        self.assertEqual(install_audit.summed(found), '7 left over')

    def test_they_go_and_nothing_else_does(self):
        self.put({'lxserv/mine.py': 'my own', 'runtime-xpu2/mine.dll': 'my own', 'runtime-xpu2/xpu2_notes.txt': 'changed by me',
                  'python/moonray_modo/__pycache__/package_runner.cpython-39.pyc': 'made', 'python/moonray_modo/__pycache__/panel.cpython-39.pyc': 'made'})
        before = {path.relative_to(self.root).as_posix() for path in self.root.rglob('*') if path.is_file()}
        found, told = self.audit(), []
        gone, kept = install_audit.clear(self.root, found, self.trash, each=lambda done, of: told.append((done, of)))
        self.assertEqual((sorted(gone), kept), ([name for name in self.LEFT if name != 'runtime-xpu2/xpu2_notes.txt'], []))
        self.assertEqual(told[-1], (6, 6))
        after = {path.relative_to(self.root).as_posix() for path in self.root.rglob('*') if path.is_file()}
        # With them what Python made of one, and the older version's lists.
        self.assertEqual(before - after, set(gone) | {'python/moonray_modo/__pycache__/package_runner.cpython-39.pyc',
                                                      'MoonRayForModo-0.9.1-kit-manifest.json', 'MoonRayForModo-0.9.1-windows-runtime-manifest.json'})
        self.assertEqual(before - after, set(self.binned))
        self.assertFalse((self.root / 'assets/notes').exists(), 'a folder that is empty then')
        self.assertEqual(sorted(found['extra']), ['lxserv/mine.py', 'runtime-xpu2/mine.dll'])
        self.assertEqual(install_audit.leftovers(found), [])
        again = self.audit()
        self.assertTrue(install_audit.whole(again))
        self.assertEqual((again['extra'], again['from']), (found['extra'], {}))
        said = install_audit.cleared(gone, kept)
        self.assertIn('6 files were deleted.', said)
        self.assertIn('start it again', said)

    def test_they_are_deleted_for_good(self):
        found = self.audit()
        gone, kept = install_audit.clear(self.root, found)
        self.assertEqual((sorted(gone), kept), (self.LEFT, []))
        self.assertFalse([name for name in self.LEFT if (self.root / name).exists()])
        self.assertFalse(install_audit.deleted(self.root / 'nowhere.txt'))

    def test_one_in_use_stays_and_is_said(self):
        found = self.audit()
        gone, kept = install_audit.clear(self.root, found, lambda path: path.name != 'avcodec-63.dll' and self.trash(path))
        self.assertEqual((len(gone), kept), (6, ['runtime-xpu2/avcodec-63.dll']))
        # The older lists are still needed to know it by.
        self.assertTrue((self.root / 'MoonRayForModo-0.9.1-kit-manifest.json').is_file())
        self.assertEqual(install_audit.leftovers(self.audit()), kept)
        self.assertIn('1 file could not be deleted', install_audit.cleared(gone, kept))

    def test_a_list_that_names_what_is_not_the_kits(self):
        outside = self.here / 'mine.dll'
        outside.write_text('my own', encoding='utf-8')
        self.listed('kit', dict(self.OLD_KIT, **{'../mine.dll': 'my own', 'bin/../../mine.dll': 'my own', str(outside).replace('\\', '/'): 'my own'}), version=BEFORE)
        self.assertEqual(sorted(install_audit.leftovers(self.audit())), self.LEFT)

    def test_the_avx2_renderers_copies_are_never_left_over(self):
        self.listed('windows-runtime', dict(self.OLD_RUNTIME, **{'runtime/avx2/libOpenImageIO-3.1.dll': SHARED['libOpenImageIO-3.1.dll']}), version=BEFORE)
        self.assertTrue(cpu_isa.complete(self.root / 'runtime/avx2'))
        self.assertEqual(sorted(install_audit.leftovers(self.audit())), self.LEFT)
        # Nor where the file that names them is another version's, or cannot be read.
        for spoiled in ('{"files": {}}', 'not a list'):
            self.put({'runtime/avx2/' + cpu_isa.SHARED: spoiled, 'runtime/avx2/older.dll': 'older'})
            self.assertEqual(sorted(install_audit.leftovers(self.audit())), self.LEFT)

    def test_a_runtime_of_another_version_is_left_alone(self):
        (self.root / ('MoonRayForModo-%s-windows-runtime-manifest.json' % NOW)).unlink()
        found = self.audit()
        self.assertEqual(found['runtime'], BEFORE)
        self.assertEqual(sorted(install_audit.leftovers(found)), [name for name in self.LEFT if not name.startswith('runtime')])
        install_audit.clear(self.root, found, self.trash)
        self.assertTrue((self.root / 'MoonRayForModo-0.9.1-windows-runtime-manifest.json').is_file(), 'its list tells of which version it is')

    def test_a_runtime_elsewhere_is_left_alone(self):
        other = self.here / 'elsewhere' / 'MoonRayForModo'
        self.put(dict(RUNTIME, **{'runtime/older.dll': 'older'}), other)
        self.listed('windows-runtime', RUNTIME, root=other)
        self.listed('windows-runtime', dict(self.OLD_RUNTIME, **{'runtime/older.dll': 'older'}), version=BEFORE)
        found = self.audit(chosen=str(other / 'runtime'))
        self.assertIn('runtime/older.dll', found['extra'])
        self.assertNotIn('runtime/older.dll', install_audit.leftovers(found))
        install_audit.clear(self.root, found, self.trash)
        self.assertTrue((other / 'runtime/older.dll').is_file())


class ElsewhereTests(Installed):
    def setUp(self):
        super().setUp()
        self.other = self.here / 'elsewhere' / 'MoonRayForModo'

    def test_the_kits_own_runtime_however_it_is_named(self):
        for chosen in ('', self.root / 'runtime', self.root / 'runtime/moonray.exe', self.root / 'runtime/avx2', self.here / 'gone'):
            self.assertIsNone(install_audit.runtime_in_use(self.root, str(chosen)), chosen)

    def test_a_runtime_of_another_version_chosen_in_the_preferences(self):
        self.put({'runtime/moonray.exe': 'older'}, self.other)
        self.listed('windows-runtime', {'runtime/moonray.exe': 'older'}, version=BEFORE, root=self.other)
        found = self.audit(chosen=str(self.other / 'runtime'))
        self.assertEqual((found['runtime'], found['elsewhere']), (BEFORE, str(self.other / 'runtime')))
        said = install_audit.notice(found)
        self.assertIn('is of 0.9.1', said)
        self.assertIn("Choose the runtime folder inside the kit's own folder", said)

    def test_the_same_runtime_of_the_version_before_elsewhere(self):
        elsewhere = self.here / 'other' / 'MoonRayForModo'
        self.put(RUNTIME, elsewhere)
        self.listed('windows-runtime', RUNTIME, version=BEFORE, root=elsewhere)
        with mock.patch.dict(install_audit.SAME_RUNTIME, {NOW: BEFORE}, clear=True):
            found = self.audit(chosen=str(elsewhere / 'runtime'))
        self.assertTrue(install_audit.whole(found))
        self.assertEqual(install_audit.notice(found), '')

    def test_a_runtime_of_this_version_elsewhere_is_gone_through_there(self):
        self.put(RUNTIME, self.other)
        self.listed('windows-runtime', RUNTIME, root=self.other)
        chosen = str(self.other / 'runtime')
        self.assertTrue(install_audit.whole(self.audit(chosen=chosen)))
        (self.root / 'runtime/moonray.exe').unlink()                        # not the one in use
        self.assertTrue(install_audit.whole(self.audit(chosen=chosen)))
        self.put({'runtime/moonray.exe': 'older'}, self.other)
        self.assertEqual(self.audit(chosen=chosen)['different'], ['runtime/moonray.exe'])
        # XPU2 always comes from the kit's own folder.
        self.put({'runtime/moonray.exe': 'moonray'}, self.other)
        self.put({'runtime-xpu2/moonray_xpu2.exe': 'older'})
        found = self.audit(chosen=chosen)
        self.assertEqual(found['different'], ['runtime-xpu2/moonray_xpu2.exe'])
        self.assertIn('is not installed whole', install_audit.notice(found))

    def test_a_runtime_built_here_is_not_judged(self):
        self.put({'runtime/moonray.exe': 'built here'}, self.other)
        found = self.audit(chosen=str(self.other / 'runtime'))
        self.assertTrue(install_audit.whole(found))
        self.assertIn('the runtime in use is', install_audit.said(found))


class Avx2Tests(Installed):
    COPY = 'runtime/avx2/libOpenImageIO-3.1.dll'

    def test_copies_not_put_in_yet_are_not_missing(self):
        self.assertNotIn(self.COPY, install_audit.wanted(self.root, version=NOW)[0])

    def test_copies_are_checked_and_put_back(self):
        folder = self.root / 'runtime/avx2'
        self.assertTrue(cpu_isa.complete(folder))
        self.assertTrue(install_audit.whole(self.audit()))
        for spoil in (lambda: (self.root / self.COPY).unlink(), lambda: self.put({self.COPY: 'older'})):
            spoil()
            found = self.audit()
            self.assertEqual(install_audit.wrong(found), [self.COPY])
            # What the kit does alone would leave it: it was put in once.
            self.assertTrue(cpu_isa.complete(folder))
            self.assertEqual(install_audit.wrong(self.audit()), [self.COPY])
            self.assertTrue(install_audit.mend(self.root, '', found))
            self.assertTrue(install_audit.whole(self.audit()))
        self.assertFalse(install_audit.mend(self.root, '', self.audit()))

    def test_they_are_not_put_back_from_a_file_that_is_wrong_itself(self):
        self.assertTrue(cpu_isa.complete(self.root / 'runtime/avx2'))
        self.put({'runtime/libOpenImageIO-3.1.dll': 'older', self.COPY: 'older'})
        found = self.audit()
        self.assertFalse(install_audit.mend(self.root, '', found))
        self.assertEqual(install_audit.wrong(self.audit()), [self.COPY, 'runtime/libOpenImageIO-3.1.dll'])


class AfterInstallTests(Installed):
    def setUp(self):
        super().setUp()
        patch = mock.patch.dict('os.environ', {'LOCALAPPDATA': str(self.here / 'local')})
        patch.start()
        self.addCleanup(patch.stop)
        kept_answers._held.pop('installed files', None)
        self.addCleanup(kept_answers._held.pop, 'installed files', None)

    def after(self, busy=None):
        self.said, self.slept = [], []

        def sleep(seconds):
            if seconds >= 1:
                self.said.append(install_audit.current())
                self.slept.append(seconds)
        return install_audit.after_install(self.root, busy=busy, sleep=sleep, version=NOW)

    def test_a_whole_install_is_gone_through_once(self):
        self.assertTrue(install_audit.whole(self.after()))
        self.assertEqual(install_audit.current(), '')
        kept_answers._held.pop('installed files', None)                     # the next Modo
        with mock.patch.object(install_audit, 'audit', side_effect=AssertionError('looked again')):
            self.assertTrue(install_audit.whole(self.after()))
        # Until something is installed anew.
        self.listed('kit', KIT, build=300, root=self.root)
        self.put({'python/moonray_modo/BUILD.txt': '300 \n', 'runtime/moonray.exe': 'older'})
        self.assertIn('runtime/moonray.exe', self.after()['different'])

    def test_what_the_sizes_tell_is_said_at_once(self):
        self.put({'runtime/moonray.exe': 'of another size', 'runtime-xpu2/moonray_xpu2.exe': 'xpu1'})
        found = self.after()
        self.assertIn('1 file is of another version (runtime/moonray.exe)', self.said[0])
        self.assertIn('2 files are of another version', install_audit.current())
        self.assertEqual(len(found['different']), 2)

    def test_one_that_is_not_whole_is_gone_through_again_each_time(self):
        self.put({'runtime/moonray.exe': 'older'})
        self.assertFalse(install_audit.whole(self.after()))
        kept_answers._held.pop('installed files', None)
        self.put({'runtime/moonray.exe': RUNTIME['runtime/moonray.exe']})    # put right by hand
        self.assertTrue(install_audit.whole(self.after()))
        self.assertEqual(install_audit.current(), '')

    def test_the_line_in_the_preferences(self):
        with mock.patch.object(install_audit, 'kit_root', lambda: self.root), mock.patch.object(install_audit, 'kit_version', lambda: NOW):
            self.assertEqual(install_audit.line(), 'Not checked yet')
            self.after()
            count = len(KIT) + len(RUNTIME) - 1
            self.assertEqual(install_audit.line(), 'All %d as released in 0.9.2' % count)
            # The next Modo knows it, and looks at the disk once however often the page is drawn.
            install_audit._state.update(found=None, notice='', line=None)
            kept_answers._held.pop('installed files', None)
            self.assertEqual(install_audit.line(), 'All %d as released in 0.9.2' % count)
            with mock.patch.object(install_audit, 'kept', side_effect=AssertionError('looked again')):
                self.assertEqual(install_audit.line(), 'All %d as released in 0.9.2' % count)
            self.put({'runtime/moonray.exe': 'older', 'lxserv/old_commands.py': 'older'})
            (self.root / 'bin/MoonRayGeometry.lx').unlink()
            install_audit.tell(self.audit())
            self.assertEqual(install_audit.line(), '1 stale, 1 missing, 1 in no list')
            # Another build put in: what was found before it holds no longer.
            install_audit._state.update(found=None, notice='', line=None)
            self.put({'python/moonray_modo/BUILD.txt': '301\n'})
            self.assertEqual(install_audit.line(), 'Not a release: no list of its files')

    def test_a_check_by_hand_is_known_to_the_next_modo(self):
        self.put({'python/moonray_modo/package_runner.py': 'an older version of it'})
        with mock.patch.object(install_audit, 'kit_root', lambda: self.root), mock.patch.object(install_audit, 'kit_version', lambda: NOW):
            found = self.audit()
            install_audit.remember(found)
            self.assertEqual(install_audit.line(), '1 left over')
            install_audit.clear(self.root, found, lambda path: path.unlink() or True)
            install_audit.remember(found)
            install_audit._state.update(found=None, notice='', line=None)
            kept_answers._held.pop('installed files', None)
            self.assertEqual(install_audit.line(), 'All %d as released in 0.9.2' % found['checked'])
            # One that is not whole is looked for again at the next start.
            kept_answers._held.pop('installed files', None)
            (self.here / 'local/MoonRayForModo/answers.json').unlink()
            self.put({'runtime/moonray.exe': 'older'})
            install_audit.remember(self.audit())
            install_audit._state.update(found=None, notice='', line=None)
            self.assertEqual(install_audit.line(), 'Not checked yet')

    def test_the_contents_wait_for_a_render_but_not_for_ever(self):
        renders = iter([True, True, False])
        self.after(busy=lambda: next(renders))
        self.assertEqual(self.slept, [install_audit.SETTLED, 1.0, 1.0])
        kept_answers._held.pop('installed files', None)
        (self.here / 'local/MoonRayForModo/answers.json').unlink()
        self.after(busy=lambda: True)
        self.assertEqual(len(self.slept), 1 + int(install_audit.HELD_UP))

    def test_nothing_is_done_for_a_kit_that_is_not_a_release(self):
        self.put({'python/moonray_modo/BUILD.txt': '301\n', 'runtime/moonray.exe': 'built here'})
        self.assertIsNone(self.after())
        self.assertEqual((self.slept, install_audit.current()), ([], ''))

    def test_a_report_looks_for_itself_where_nothing_was_found_yet(self):
        self.put({'runtime/moonray.exe': 'of another size'})
        with mock.patch.object(install_audit, 'kit_root', lambda: self.root), mock.patch.object(install_audit, 'kit_version', lambda: NOW):
            told = install_audit.report()
            self.assertIn('(by their sizes)', told)
            self.assertIn('runtime/moonray.exe', told)
        with mock.patch.object(install_audit, 'audit', side_effect=AssertionError('looked again')):
            self.assertEqual(install_audit.report(), told)

    def test_a_report_says_whether_there_was_no_list_or_no_time(self):
        self.put({'python/moonray_modo/BUILD.txt': '301\n'})
        with mock.patch.object(install_audit, 'kit_root', lambda: self.root), mock.patch.object(install_audit, 'kit_version', lambda: NOW):
            self.assertIn('not installed from a release', install_audit.report())
        held = threading.Event()
        with mock.patch.object(install_audit, 'audit', side_effect=lambda **given: held.wait(5)):
            self.assertIn('not gone through', install_audit.report(seconds=0.05))
            held.set()


class PreferencesTests(unittest.TestCase):
    """The user, 2026-12-28: "a function in system prefs for moonray where the user can do a file audit to check if there's any stale
    files in the installed kit"."""
    def test_the_section_on_the_moonray_page(self):
        import xml.etree.ElementTree as ElementTree
        kit = Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo'
        sheets = {sheet.get('key'): sheet for sheet in ElementTree.parse(str(kit / 'preferences.cfg')).iter('hash') if sheet.get('type') == 'Sheet'}
        inside = lambda name: [control.get('val') for control in sheets[name].findall('list') if control.get('type') == 'Control']
        self.assertIn('sub MoonRayFiles:sheet', inside('MoonRayPreferences:sheet'))
        self.assertEqual(inside('MoonRayFiles:sheet'), ['cmd moonray.files.state ?', 'cmd moonray.files.check'])
        commands = (kit / 'lxserv/moonray_files.py').read_text(encoding='utf-8')
        for blessed in ("lx.bless(State, 'moonray.files.state')", "lx.bless(Check, 'moonray.files.check')", 'about.check_files('):
            self.assertIn(blessed, commands)
        # And as before in the About window.
        about = (kit / 'python/moonray_modo/about.py').read_text(encoding='utf-8')
        self.assertIn('check_files(dialog)', about)
        # What is taken away is deleted for good, and is asked for.
        self.assertNotIn('moveToTrash', about)
        self.assertIn('They cannot be had back', about)
        self.assertLess(about.index("QMessageBox.question(dialog,'Remove Leftovers'"), about.index('target=clear'))
        self.assertNotIn('unlink', about)


class WindowTests(unittest.TestCase):
    """The preview window's part, its two methods run by themselves (the window needs Modo)."""
    def window(self):
        source = (Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        cut = lambda name, after: textwrap.dedent(source[source.index('    def %s(' % name):source.index('    def %s(' % after)])
        held = {'notice_is_error': lambda message: 'failed' in message, 'NOTICE_STYLE': '%s %s', '__package__': 'moonray_modo', '__name__': 'moonray_modo.panel'}
        exec(cut('_watch_files', '_out_of_commands') + '\n' + cut('_set_notices', '_ipr_changed'), held)
        window = SimpleNamespace(preferences={'notices_open': False}, shown=[], style=[])
        text = {'now': ''}
        window.warnings = SimpleNamespace(toPlainText=lambda: text['now'], setPlainText=lambda said: (text.update(now=said), window.shown.append(said)))
        window.notice_toggle = SimpleNamespace(setText=lambda said: None, setStyleSheet=window.style.append, setToolTip=lambda said: None, isChecked=lambda: False)
        window._set_notices = lambda messages: held['_set_notices'](window, messages)
        window.poll = lambda: held['_watch_files'](window)
        return window

    def test_the_notice_comes_first_and_in_red_until_the_files_are_right(self):
        window = self.window()
        state = dict(install_audit._state)
        self.addCleanup(install_audit._state.update, state)
        install_audit._state.update(found=None, notice='')
        window._set_notices(['A texture was made smaller.'])
        yellow = window.style[-1]
        window.poll()
        self.assertEqual(window.shown, ['A texture was made smaller.'], 'nothing found: nothing said again')
        install_audit._state['notice'] = 'MoonRay for Modo 0.9.2 is not installed whole: ...'
        window.poll()
        window.poll()
        self.assertEqual(window.shown[1:], ['MoonRay for Modo 0.9.2 is not installed whole: ...\n\nA texture was made smaller.'])
        self.assertNotEqual(window.style[-1], yellow)
        # A render's own notices do not take it away; the files put right do.
        window._set_notices([])
        self.assertEqual(window.shown[-1], 'MoonRay for Modo 0.9.2 is not installed whole: ...')
        install_audit._state['notice'] = ''
        window.poll()
        self.assertEqual((window.shown[-1], window.style[-1]), ('', ''))


if __name__ == '__main__':
    unittest.main()

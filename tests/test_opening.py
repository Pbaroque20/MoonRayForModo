# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What a preview's start asks of a scene's file, done while Modo opens the scene (opening.py, the user, 2026-12-24); and what a
writing does of each mesh by itself, done a few at a time (ahead.each)."""
import hashlib
import json
import os
import pathlib
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import ahead, cache_folder, opening, scene_reading  # noqa: E402


class Kept(unittest.TestCase):
    """Without the geometry adapter's reader, which reads all of it in one call where it is there (tests/test_read_ahead.py)."""
    def setUp(self):
        reader = patch('moonray_modo.read_ahead._reader', return_value=None)
        reader.start()
        self.addCleanup(reader.stop)
        self.folder = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.folder.name)
        cache_folder.forget()
        cache_folder._HELD.update(root=self.root / 'cache', scene=True)
        scene_reading._DIGESTS.clear()
        self.scene = self.root / 'car.lxo'
        self.scene.write_bytes(b'FORM' * 5000)

    def tearDown(self):
        cache_folder.forget()
        scene_reading._DIGESTS.clear()
        self.folder.cleanup()

    def until(self, done):
        # (A thread's doing, on a computer that is busy with something else: half a minute at the most.)
        for _ in range(3000):
            if done():
                return True
            time.sleep(0.01)
        return False


class Digest(Kept):
    def test_it_is_the_files_own_and_taken_once(self):
        found = scene_reading.file_digest(str(self.scene))
        self.assertEqual(found, hashlib.blake2b(b'FORM' * 5000, digest_size=16).hexdigest())
        with patch('builtins.open', side_effect=AssertionError('read again')):
            self.assertEqual(scene_reading.file_digest(str(self.scene).upper() if os.name == 'nt' else str(self.scene)), found)

    def test_a_file_saved_again_is_read_again(self):
        found = scene_reading.file_digest(str(self.scene))
        self.scene.write_bytes(b'FORX' * 5000)
        os.utime(str(self.scene), ns=(1, 1))
        self.assertNotEqual(scene_reading.file_digest(str(self.scene)), found)

    def test_a_file_changed_as_it_is_read_is_not_held(self):
        stands = [(20000, 1), (20000, 2)]
        with patch.object(scene_reading, '_stands', side_effect=stands):
            scene_reading.file_digest(str(self.scene))
        self.assertEqual(scene_reading._DIGESTS, {})

    def test_a_start_waits_for_the_digest_being_taken(self):
        reads, real = [], open

        def slow(*args, **kwargs):
            reads.append(args[0])
            time.sleep(0.05)
            return real(*args, **kwargs)
        found = []
        with patch('builtins.open', side_effect=slow):
            threads = [threading.Thread(target=lambda: found.append(scene_reading.file_digest(str(self.scene)))) for _ in range(3)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(len(reads), 1)
        self.assertEqual(len(set(found)), 1)
        self.assertEqual(len(found), 3)


class Last(Kept):
    def key(self, digest='d1', moment=0.0):
        return ('scene', scene_reading.FORM, scene_reading._named(str(self.scene)), digest, moment)

    def geometry(self):
        return ('geometry', 1, scene_reading._named(str(self.scene)), False)

    def keep(self, kind, key):
        cache_folder.keep(kind, key, 'held')
        scene_reading.noted(kind, key)
        return str(cache_folder._file(kind, key))

    def test_the_whole_reading_of_the_file_as_it_is(self):
        whole = self.keep('Scenes', self.key())
        self.keep('Geometry', self.geometry())
        self.assertEqual(scene_reading.last(str(self.scene), 'd1'), whole)

    def test_its_meshes_where_the_file_was_saved_since(self):
        self.keep('Scenes', self.key())
        meshes = self.keep('Geometry', self.geometry())
        self.assertEqual(scene_reading.last(str(self.scene), 'd2'), meshes)

    def test_the_newest_of_two(self):
        self.keep('Scenes', self.key(moment=0.0))
        second = self.keep('Scenes', self.key(moment=1.0))
        self.assertEqual(scene_reading.last(str(self.scene), 'd1'), second)

    def test_none_where_none_is_kept(self):
        self.assertIsNone(scene_reading.last(str(self.scene), 'd1'))
        os.unlink(self.keep('Scenes', self.key()))
        self.assertIsNone(scene_reading.last(str(self.scene), 'd1'))

    def test_a_broken_note_says_nothing(self):
        note = scene_reading._note(str(self.scene))
        note.parent.mkdir(parents=True)
        for text in ('{', '[1]', '{"Scenes": 3, "Geometry": 4}'):
            note.write_text(text, encoding='utf-8')
            self.assertIsNone(scene_reading.last(str(self.scene), 'd1'), text)
        whole = self.keep('Scenes', self.key())
        self.assertEqual(scene_reading.last(str(self.scene), 'd1'), whole)

    def test_a_reading_kept_is_noted(self):
        with patch.object(scene_reading, 'files', return_value=[]):
            scene_reading.keep(self.key(), scene_reading.freeze({'meshes': []}), {'meshes': []})
            self.assertTrue(self.until(lambda: scene_reading.last(str(self.scene), 'd1')))
            # And one taken back, where another was the last.
            self.keep('Scenes', self.key(moment=2.0))
            self.assertEqual(scene_reading.load(self.key()), {'meshes': []})
            self.assertTrue(self.until(lambda: scene_reading.last(str(self.scene), 'd1') == str(cache_folder._file('Scenes', self.key()))))

    def test_clearing_the_caches_takes_the_notes(self):
        self.keep('Scenes', self.key())
        self.assertTrue(scene_reading._note(str(self.scene)).is_file())
        cache_folder.clear()
        self.assertFalse(scene_reading._note(str(self.scene)).exists())


class Told(unittest.TestCase):
    """opening.named: the file in the command Modo is about to run (its arguments as tools/probe_cl_open_told.py heard them)."""
    def named(self, name, arguments):
        lx = types.ModuleType('lx')

        class Attributes:
            def __init__(self, cmd): pass
            def Count(self): return len(arguments)
            def Name(self, index): return arguments[index][0]
            def GetString(self, index):
                if arguments[index][1] is None:
                    raise RuntimeError('not set')
                return arguments[index][1]
        lx.object = types.SimpleNamespace(Command=lambda cmd: types.SimpleNamespace(Name=lambda: name), Attributes=Attributes)
        with patch.dict(sys.modules, {'lx': lx}):
            return opening.named(object())

    def test_a_scene_opened(self):
        self.assertEqual(self.named('scene.open', [('filename', 'C:/car.lxo'), ('mode', '0')]), 'C:/car.lxo')
        self.assertEqual(self.named('scene.open', [('filename', 'C:/car.lxo'), ('mode', None)]), 'C:/car.lxo')
        self.assertEqual(self.named('scene.open', [('filename', 'C:/car.lxo'), ('mode', 'normal')]), 'C:/car.lxo')

    def test_nothing_else(self):
        self.assertIsNone(self.named('scene.open', [('filename', 'C:/car.lxo'), ('mode', '1')]))
        self.assertIsNone(self.named('scene.open', [('filename', None), ('mode', '0')]))
        self.assertIsNone(self.named('scene.save', [('filename', 'C:/car.lxo')]))

    def test_modo_is_listened_to_from_its_start(self):
        entities = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_entities.py').read_text(encoding='utf-8')
        self.assertIn('opening.listen()', entities)


class Ahead(Kept):
    def test_the_digest_and_the_kept_reading(self):
        read = []
        with patch.object(opening, 'read_through', side_effect=lambda path, wanted: read.append((path, wanted()))), \
                patch.object(scene_reading, 'reading_code', return_value='code') as code:
            key = ('scene', scene_reading.FORM, scene_reading._named(str(self.scene)), scene_reading.file_digest(str(self.scene)))
            cache_folder.keep('Scenes', key, 'held')
            scene_reading.noted('Scenes', key)
            scene_reading._DIGESTS.clear()
            self.assertTrue(opening.ahead(str(self.scene)))
            self.assertTrue(self.until(lambda: read))
            self.assertTrue(code.called)
        self.assertEqual(read, [(str(cache_folder._file('Scenes', key)), True)])
        self.assertIn(scene_reading._named(str(self.scene)), scene_reading._DIGESTS)

    def test_not_without_the_scene_cache_or_a_file(self):
        self.assertFalse(opening.ahead(str(self.root / 'none.lxo')))
        cache_folder._HELD['scene'] = False
        self.assertFalse(opening.ahead(str(self.scene)))

    def test_a_file_read_through(self):
        with patch.object(opening, 'BLOCK', 4096):
            self.assertEqual(opening.read_through(str(self.scene)), 20000)
            turns = iter([True, True, False])
            self.assertEqual(opening.read_through(str(self.scene), lambda: next(turns)), 8192)

    def test_not_past_a_third_of_the_memory_free(self):
        with patch('moonray_modo.fur_native.free_memory', return_value=59999):
            self.assertEqual(opening.read_through(str(self.scene)), 0)
        with patch('moonray_modo.fur_native.free_memory', return_value=60000):
            self.assertEqual(opening.read_through(str(self.scene)), 20000)


class Noted(Kept):
    """What XPU2 read from the disk as it started on a scene (its own files, kept tessellations, the lights' pictures), noted by it
    for the next time the scene is opened."""
    def note(self, *files):
        note = pathlib.Path(opening.files_note(str(self.scene)))
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_bytes('\n'.join(str(file) for file in files).encode('utf-8') + b'\n')
        return note

    def file(self, name, size):
        path = self.root / name
        path.write_bytes(b'x' * size)
        return path

    def through(self, LARGEST=opening.LARGEST, NOTED=opening.NOTED):
        read = []

        def one(path, wanted):
            read.append(pathlib.Path(path).name)
            return os.path.getsize(path)
        with patch.object(opening, 'read_through', side_effect=one), patch.multiple(opening, LARGEST=LARGEST, NOTED=NOTED):
            return opening.noted_through(str(self.scene)), read

    def test_each_scene_file_has_its_own_beside_the_readings(self):
        note = pathlib.Path(opening.files_note(str(self.scene)))
        self.assertEqual(note.parent, scene_reading._note(str(self.scene)).parent)
        self.assertEqual(note.stem, scene_reading._note(str(self.scene)).stem)
        self.assertNotEqual(note, scene_reading._note(str(self.scene)))
        self.assertNotEqual(opening.files_note(str(self.root / 'other.lxo')), str(note))

    def test_the_open_scenes_where_none_is_given(self):
        lx = types.ModuleType('lx')
        asked = []

        def eval1(query):
            asked.append(query)
            return self.open
        lx.eval1 = eval1
        with patch.dict(sys.modules, {'lx': lx}):
            self.open = str(self.scene)
            self.assertEqual(opening.files_note(), opening.files_note(str(self.scene)))
            self.open = None     # a scene never saved
            self.assertEqual(opening.files_note(), '')
        self.assertEqual(asked, ['query sceneservice scene.file ? current'] * 2)

    def test_none_with_the_scene_cache_off(self):
        self.note(self.file('a.dll', 10))
        cache_folder._HELD['scene'] = False
        self.assertEqual(opening.files_note(str(self.scene)), '')
        self.assertEqual(self.through(), (0, []))

    def test_read_through_in_the_order_noted(self):
        self.assertEqual(self.through(), (0, []))     # nothing noted yet
        self.note(self.file('moonray_xpu2.exe', 30), self.root / 'gone.x2g', '', self.file('b.x2g', 20), self.file('a.hdr', 10))
        self.assertEqual(self.through(), (60, ['moonray_xpu2.exe', 'b.x2g', 'a.hdr']))

    def test_not_a_file_too_large_nor_more_than_so_much_together(self):
        self.note(self.file('a', 30), self.file('b', 60), self.file('c', 40), self.file('d', 31), self.file('e', 10))
        self.assertEqual(self.through(LARGEST=50, NOTED=80), (80, ['a', 'c', 'e']))

    def test_no_further_once_another_scene_is_opened(self):
        self.note(self.file('a', 30), self.file('b', 30), self.file('c', 30))
        turns = iter([True, False, False])
        with patch.object(opening, 'read_through', side_effect=lambda path, wanted: 30) as read:
            self.assertEqual(opening.noted_through(str(self.scene), lambda: next(turns)), 30)
        self.assertEqual(read.call_count, 1)

    def test_read_after_the_kept_reading(self):
        self.note(self.file('a.x2g', 10))
        key = ('scene', scene_reading.FORM, scene_reading._named(str(self.scene)), scene_reading.file_digest(str(self.scene)))
        cache_folder.keep('Scenes', key, 'held')
        scene_reading.noted('Scenes', key)
        read = []
        with patch.object(opening, 'read_through', side_effect=lambda path, wanted: read.append(pathlib.Path(path).name) or 1), \
                patch.object(scene_reading, 'reading_code', return_value='code'):
            self.assertTrue(opening.ahead(str(self.scene)))
            self.assertTrue(self.until(lambda: len(read) == 2))
        self.assertEqual(read, [cache_folder._file('Scenes', key).name, 'a.x2g'])

    def test_a_start_of_xpu2_is_told_where_to_note(self):
        session = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/persistent.py').read_text(encoding='utf-8')
        launch = session[session.index('    def _launch(self'):session.index('    def _dispatch')]
        self.assertIn("env.insert('XPU2_SESSION_FILES_NOTE',opening.files_note())", launch)
        engine = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
        self.assertIn('L"XPU2_SESSION_FILES_NOTE"', engine)


class Each(unittest.TestCase):
    def test_in_the_items_order(self):
        seen = set()

        def work(item):
            seen.add(threading.get_ident())
            time.sleep(0.005)
            return item * 2
        self.assertEqual(ahead.each(work, range(40)), [item * 2 for item in range(40)])
        self.assertEqual(len(seen), ahead.HANDS)

    def test_a_failure_is_none(self):
        self.assertEqual(ahead.each(lambda item: 1 // item, [1, 0, -1]), [1, None, -1])

    def test_few_or_none(self):
        self.assertEqual(ahead.each(lambda item: item, []), [])
        self.assertEqual(ahead.each(lambda item: item, ['one']), ['one'])


if __name__ == '__main__':
    unittest.main()

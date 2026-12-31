# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A kept reading's runs of numbers beside its pickle (runs.py): the same rows back, each run read into the array that keeps it,
and nothing taken from a file cut short."""
from array import array
import copy
import ctypes
import os
import pathlib
import pickle
import random
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import cache_folder, runs  # noqa: E402
from moonray_modo.rows import Faces, Rows, Singles  # noqa: E402


def reading():
    """A small reading with every kind of rows, two meshes sharing their points."""
    points = array('f', [0.5 * n for n in range(3000)])
    return {'name': 'car', 'meshes': [
        {'vertices': Rows(points, 3, 'p'), 'faces': Faces(array('i', range(999)), array('i', [3]) * 333, 'three'), 'none': Rows(array('f'), 3, 'e')},
        {'vertices': Rows(points, 3, 'p'), 'faces': Faces(array('I', range(7)), array('i', [4, 3]), 'mixed'),
         'weights': Singles(array('f', [0.25, 0.5]), 'w'), 'large': Rows(array('d', [1e300, -0.0]), 2, 'd')}]}


COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'


@unittest.skipUnless(COMPILER.is_file(), 'the toolchain is not here')
class Packed(unittest.TestCase):
    """The same packed by the geometry adapter (native-modo/kept_runs.cpp, compiled by itself): the same values back, and nothing taken of a file
    that is not to the last byte what was kept (the user, 2026-12-31: "yes, as long as it's safe")."""
    @classmethod
    def setUpClass(cls):
        cls.built = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        made = pathlib.Path(cls.built.name) / 'kept_runs.dll'
        done = subprocess.run([str(COMPILER), '-std=c++17', '-shared', '-O2', '-static', str(ROOT / 'native-modo/kept_runs.cpp'), '-o', str(made), '-lzstd', '-ldeflate'],
                              capture_output=True, text=True, env=dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', '')))
        if done.returncode:
            raise RuntimeError(done.stderr)
        cls.library = ctypes.CDLL(str(made))

    def setUp(self):
        held = patch('moonray_modo.rows._native', lambda: self.library)
        held.start()
        self.addCleanup(held.stop)
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.path = pathlib.Path(folder.name) / 'held.bin'

    def large(self):
        draw = random.Random(5)
        points = array('f', [draw.gauss(0, 1) for _ in range(90000)])
        # A run longer than a block, one whose length is no whole number of four bytes, and empty ones.
        corners = array('I', [k // 6 * 4 + (0, 1, 2, 0, 2, 3)[k % 6] for k in range(1200000)])
        return dict(reading(), points=Rows(points, 3, 'l'), corners=Faces(corners, array('I', (3,)) * 400000, 'c'), noise=Rows(array('B', draw.randbytes(1500001)), 1, 'n'),
                    none=Rows(array('f'), 3, 'z'), one=Rows(array('d', [float('inf')]), 1, 'o'))

    def test_the_same_values_back_in_less_room(self):
        value = self.large()
        runs.write(value, str(self.path))
        self.assertEqual(self.path.read_bytes()[:8], runs.PACKED)
        plain = self.path.with_name('plain.bin')
        with plain.open('wb') as stream:
            runs.dump(value, stream)
        self.assertLess(self.path.stat().st_size, 0.6 * plain.stat().st_size)
        back = runs.load(str(self.path))
        self.assertEqual(back, value)
        for key in ('points', 'corners', 'noise', 'none', 'one'):
            self.assertEqual((back[key].data, back[key].data.typecode, back[key].digest), (value[key].data, value[key].data.typecode, value[key].digest))
        # Frozen as a scene's reading is, and thawed.
        runs.write((runs.freeze(value), 3), str(self.path))
        self.assertEqual(runs.thaw(runs.load(str(self.path))[0]), value)

    def test_a_file_that_is_not_what_was_kept_is_not_taken(self):
        runs.write(self.large(), str(self.path))
        whole = self.path.read_bytes()
        draw = random.Random(6)
        spoiled = [bytes(whole[:cut]) for cut in (0, 7, 8, 23, 24, 200, len(whole) // 2, len(whole) - 1)] + [whole + b'x']
        for k in range(60):
            at = draw.randrange(400) if k % 3 == 0 else draw.randrange(len(whole))
            spoiled.append(whole[:at] + bytes([whole[at] ^ (1 << draw.randrange(8))]) + whole[at + 1:])
        for number, held in enumerate(spoiled):
            self.path.write_bytes(held)
            with self.subTest(number), self.assertRaises(Exception):
                runs.load(str(self.path))
        self.path.write_bytes(whole)
        self.assertEqual(runs.load(str(self.path)), self.large())

    def test_small_ones_and_those_of_an_adapter_from_before_it_are_as_they_were(self):
        runs.write(reading(), str(self.path))
        self.assertEqual(self.path.read_bytes()[:8], runs.MAGIC)
        self.assertEqual(runs.load(str(self.path)), reading())
        packed = self.path.with_name('packed.bin')
        runs.write(self.large(), str(packed))
        with patch('moonray_modo.rows._native', lambda: None):
            runs.write(self.large(), str(self.path))
            self.assertEqual(self.path.read_bytes()[:8], runs.MAGIC)
            self.assertEqual(runs.load(str(self.path)), self.large())
            # And that adapter cannot read what a newer one packed: it is as good as not kept.
            self.assertRaises(EOFError, runs.load, str(packed))

    def test_one_that_cannot_be_written_leaves_nothing(self):
        there = self.path.with_name('no such folder') / 'held.bin'
        with self.assertRaises(OSError):
            runs.write(self.large(), str(there))
        self.assertFalse(there.exists())


class Runs(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self.folder.name) / 'held.bin'

    def tearDown(self):
        self.folder.cleanup()

    def written(self, value):
        with self.path.open('wb') as stream:
            runs.dump(value, stream)
        return str(self.path)

    def same(self, back, value):
        self.assertEqual(back, value)
        for made, meant in zip(back['meshes'], value['meshes']):
            for key, rows in meant.items():
                self.assertIs(type(made[key]), type(rows), key)
                self.assertEqual((made[key].data, made[key].data.typecode, made[key].width, made[key].digest),
                                 (rows.data, rows.data.typecode, rows.width, rows.digest), key)
            self.assertEqual((made['faces'].uniform, made['faces'].counts, made['faces'].counts.typecode),
                             (meant['faces'].uniform, meant['faces'].counts, meant['faces'].counts.typecode))
            self.assertEqual(made['faces'][1], meant['faces'][1])

    def test_a_reading_comes_back_as_it_was(self):
        value = reading()
        self.same(runs.load(self.written(value)), value)

    def test_read_in_pieces_by_several(self):
        value = reading()
        path = self.written(value)
        # One that is in memory, by several; one that is not yet, by one alone.
        for took, readers in ((0.0, runs.HANDS + 1), (1.0, 2)):
            opened, real = [], open

            def counted(*args, **kwargs):
                opened.append(args[0])
                return real(*args, **kwargs)
            with patch.object(runs, 'PIECE', 700), patch.object(runs, 'FIRST', 1000), patch('builtins.open', side_effect=counted), \
                    patch.object(runs.time, 'perf_counter', side_effect=iter([0.0, took]).__next__):
                self.same(runs.load(path), value)
            # (the pickle; the first pieces; then those that read the rest)
            self.assertEqual(len(opened), 1 + readers)

    def test_frozen_it_shares_its_runs_and_keeps_what_it_was(self):
        value = reading()
        frozen = runs.freeze(value)
        self.assertIs(frozen.held[0], value['meshes'][0]['vertices'].data)
        self.assertEqual(len({id(run) for run in frozen.held}), len(frozen.held))    # the shared points once
        value['meshes'][0]['vertices'] = None
        value['name'] = 'changed since'
        self.same(runs.thaw(frozen), reading())

    def test_a_frozen_reading_kept_in_a_file(self):
        frozen, standing = runs.load(self.written((runs.freeze(reading()), [('a.png', 1)])))
        self.same(runs.thaw(frozen), reading())
        self.assertEqual(standing, [('a.png', 1)])
        back = runs.thaw(frozen)
        self.assertIs(back['meshes'][0]['vertices'].data, back['meshes'][1]['vertices'].data)
        self.assertLess(self.path.stat().st_size, 3000 * 4 + 999 * 4 + 333 * 4 + 4000)    # and once in it

    def test_each_run_starts_on_a_boundary(self):
        data = pathlib.Path(self.written(reading())).read_bytes()
        points = array('f', [0.5 * n for n in range(3000)]).tobytes()
        self.assertEqual(data.index(points) % runs.ALIGN, 0)

    def test_what_has_no_runs_is_a_plain_pickle(self):
        path = self.written({'a': [1, 2.5, b'x']})
        with open(path, 'rb') as stream:
            self.assertEqual(pickle.load(stream), {'a': [1, 2.5, b'x']})
        self.assertEqual(runs.load(path), {'a': [1, 2.5, b'x']})

    def test_a_file_cut_short_or_grown_is_not_taken(self):
        whole = pathlib.Path(self.written(reading())).read_bytes()
        for size in (4, 12, 30, 200, len(whole) // 2, len(whole) - 1):
            self.path.write_bytes(whole[:size])
            with self.assertRaises((EOFError, ValueError, runs.struct.error, pickle.UnpicklingError), msg=str(size)):
                runs.load(str(self.path))
        self.path.write_bytes(whole + b'\0')
        with self.assertRaises(EOFError):
            runs.load(str(self.path))

    def test_the_cache_takes_none_of_it_then(self):
        cache_folder.forget()
        cache_folder._HELD.update(root=pathlib.Path(self.folder.name), scene=True)
        try:
            cache_folder.keep('Things', ('a',), reading())
            self.same(cache_folder.kept('Things', ('a',)), reading())
            path = cache_folder._file('Things', ('a',))
            whole = path.read_bytes()
            for size in (0, 4, 12, 30, 200, len(whole) - 1):
                path.write_bytes(whole[:size])
                self.assertIsNone(cache_folder.kept('Things', ('a',)), size)
        finally:
            cache_folder.forget()

    def test_a_reader_that_fails_is_said(self):
        path = self.written(reading())
        for good in (1, 2, 3):
            opened, real = [], open

            def failing(name, *args, **kwargs):
                opened.append(name)
                if len(opened) > good:
                    raise OSError('gone')
                return real(name, *args, **kwargs)
            with patch.object(runs, 'PIECE', 700), patch.object(runs, 'FIRST', 1000), patch('builtins.open', side_effect=failing), \
                    patch.object(runs.time, 'perf_counter', side_effect=iter([0.0, 0.0]).__next__), self.assertRaises(OSError):
                runs.load(path)

    def test_copies_and_older_pickles_as_before(self):
        value = reading()
        self.same(copy.deepcopy(value), value)
        self.assertIsNot(copy.deepcopy(value)['meshes'][0]['vertices'].data, value['meshes'][0]['vertices'].data)
        for protocol in (2, 4, 5):    # 5 with no one to take the runs: within the pickle
            self.same(pickle.loads(pickle.dumps(value, protocol=protocol)), value)


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A kept reading's runs of numbers beside its pickle (runs.py): the same rows back, each run read into the array that keeps it,
and nothing taken from a file cut short."""
from array import array
import copy
import pathlib
import pickle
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

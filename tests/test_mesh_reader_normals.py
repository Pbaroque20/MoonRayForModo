# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A mesh's normals as the geometry adapter hands them over (mesh_reader.Mesh): a face with a normal of no length, or one
that is not a number (a degenerate polygon's, until Modo's Mesh Cleanup), has none, and is smoothed as a face without a
map is. Handed on, XPU2 left the scene to MoonRay XPU ("invalid normal"; a tester's car interior, intPictoMeter_geo).
And a mesh out of the adapter's memory (MR_mesh_read, which leaves those normals out itself) as out of an older
adapter's file."""
import ctypes
import math
import pathlib
import struct
import sys
import unittest
from array import array

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import mesh_reader, rows  # noqa: E402

ADAPTER = ROOT / 'kit/MoonRayForModo/bin/MoonRayGeometry.lx'


def mesh_bytes(normals):
    """Two triangles over four points, with these corner normals (six of them)."""
    points = [0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0]
    counts, tags, subdivided, corners = [3, 3], [0, 0], [0, 0], [0, 1, 2, 0, 2, 3]
    data = b'MRM1' + struct.pack('<8i', 4, 2, 6, 0, 1, 1, 0, 0)
    data += array('f', points).tobytes() + array('i', counts).tobytes() + array('i', tags).tobytes()
    data += array('B', subdivided).tobytes() + array('i', corners).tobytes()
    data += array('B', [1, 1]).tobytes() + array('f', [v for n in normals for v in n]).tobytes()
    data += struct.pack('<i', 7) + b'Default'
    return data


class Normals(unittest.TestCase):
    def test_good_normals_are_kept(self):
        mesh = mesh_reader.Mesh(mesh_bytes([(0, 0, 1)] * 6))
        self.assertEqual(list(mesh.normal_valid), [1, 1])

    def test_a_face_with_a_normal_that_is_not_a_number_has_none(self):
        mesh = mesh_reader.Mesh(mesh_bytes([(0, 0, 1)] * 4 + [(math.nan, 0, 1), (0, 0, 1)]))
        self.assertEqual(list(mesh.normal_valid), [1, 0])
        mesh = mesh_reader.Mesh(mesh_bytes([(0, math.inf, 1)] + [(0, 0, 1)] * 5))
        self.assertEqual(list(mesh.normal_valid), [0, 1])

    def test_a_face_with_a_normal_of_no_length_has_none(self):
        mesh = mesh_reader.Mesh(mesh_bytes([(0, 0, 1)] * 3 + [(0, 0, 0)] + [(0, 0, 1)] * 2))
        self.assertEqual(list(mesh.normal_valid), [1, 0])


class Adapter:
    """An adapter that holds a mesh in memory, as mesh_reader.cpp's MR_mesh_read and MR_mesh_free have it."""

    def __init__(self, runs, counts):
        self.kept = [ctypes.create_string_buffer(run, max(len(run), 1)) for run in runs]
        self.table = (mesh_reader._Run * len(runs))(*[
            mesh_reader._Run(ctypes.addressof(held), len(run), (ctypes.c_ulonglong * 2)(hash(run) & (2 ** 64 - 1), len(run)))
            for held, run in zip(self.kept, runs)])
        self.read = mesh_reader._Read((ctypes.c_int32 * 8)(*counts), len(runs), self.table)
        self.asked, self.freed = [], 0

    def MR_mesh_read(self, address, threads):
        self.asked.append(threads)
        return ctypes.pointer(self.read)

    def free_mesh(self, held):
        self.freed += 1


class Object:
    """A mesh as Modo's Python holds it."""

    def PolygonCount(self):
        return 2

    def __peekobj__(self):
        return 1


class InMemory(unittest.TestCase):
    POINTS = array('f', [0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0]).tobytes()
    FACES = [array('i', [3, 3]).tobytes(), array('i', [0, 1]).tobytes(), bytes([0, 0]), array('i', [0, 1, 2, 0, 2, 3]).tobytes()]
    UVS = array('f', [v / 8 for v in range(12)]).tobytes()
    NORMALS = array('f', [0, 0, 1] * 6).tobytes()

    def runs(self, **other):
        held = {'points': self.POINTS, 'uvs': self.UVS, 'normals': self.NORMALS}
        held.update(other)
        return [held['points']] + self.FACES + ['Größe'.encode('utf-8'), bytes([1, 1]), held['uvs'], bytes([1, 0]), held['normals'], b'Paint', b'']

    def read(self, runs, counts=(4, 2, 6, 1, 1, 2, 3, 0)):
        from unittest import mock
        adapter = Adapter(runs, counts)
        with mock.patch.object(mesh_reader, 'bridge', lambda: adapter):
            mesh = mesh_reader.read(Object())
        self.assertEqual(adapter.freed, 1, 'its memory is let go, whatever came of it')
        self.assertEqual(adapter.asked, [0], 'every core may read')
        return mesh

    def test_the_same_mesh_as_out_of_a_file(self):
        mesh = self.read(self.runs())
        runs = self.runs()
        data = b'MRM1' + struct.pack('<8i', 4, 2, 6, 1, 1, 2, 3, 0) + b''.join(runs[:5])
        data += struct.pack('<i', len(runs[5])) + runs[5] + runs[6] + runs[7] + runs[8] + runs[9]
        data += struct.pack('<i', 5) + b'Paint' + struct.pack('<i', 0)
        older = mesh_reader.Mesh(data)
        for name in ('vertices', 'counts', 'tag_indices', 'subdivided', 'indices', 'uv_names', 'uv_valid', 'uv_values', 'normal_valid', 'normal_values',
                     'tags', 'lines', 'small'):
            self.assertEqual(getattr(mesh, name), getattr(older, name), name)
        self.assertEqual(list(mesh.faces()), list(older.faces()))
        self.assertEqual((mesh.uv_names, mesh.tags, mesh.lines), (['Größe'], ['Paint', ''], 3))
        self.assertEqual(list(mesh.normal_valid), [1, 0], 'the adapter has left the second out')

    def test_a_mesh_of_curves_alone(self):
        # Modo's Python (3.9) takes no run of no numbers: a scene with such a mesh, hair to be, could not be read at all.
        from unittest import mock

        class Older(array):
            def frombytes(self, data):
                if not len(data):
                    raise TypeError('a bytes-like object is required')
                array.frombytes(self, data)
        with mock.patch.object(mesh_reader, 'array', Older):
            mesh = self.read([self.POINTS, b'', b'', b'', b''], (4, 0, 0, 0, 0, 0, 2, 0))
        self.assertEqual((len(mesh.vertices), len(mesh.counts), mesh.lines), (4, 0, 2))

    def test_what_modo_leaves_out_of_a_render_comes_last_where_there_is_any(self):
        self.assertEqual(list(self.read(self.runs()).hidden), [])
        mesh = self.read(self.runs() + [array('i', [1, 1]).tobytes()])
        self.assertEqual(list(mesh.hidden), [1, 1])
        self.assertEqual([list(map(list, faces)) for faces in (mesh.faces(), mesh.shown(), self.read(self.runs()).shown())],
                         [[[0, 1, 2], [0, 2, 3]], [[0, 1, 2]], [[0, 1, 2], [0, 2, 3]]])

    def test_a_mark_differs_where_the_numbers_do(self):
        first, again = self.read(self.runs()), self.read(self.runs())
        moved = self.read(self.runs(points=self.POINTS[:-4] + array('f', [2]).tobytes()))
        self.assertEqual(first.vertices.digest, again.vertices.digest)
        self.assertEqual(first.faces().digest, again.faces().digest)
        self.assertNotEqual(first.vertices.digest, moved.vertices.digest)
        self.assertEqual(first.uv_values[0].digest, moved.uv_values[0].digest)
        self.assertNotEqual(first.uv_values[0].digest, first.normal_values.digest)

    @unittest.skipUnless(ADAPTER.is_file(), 'no geometry adapter built')
    def test_a_part_of_it_has_marks_of_its_own(self):
        self.addCleanup(setattr, rows, 'NATIVE', rows.NATIVE)
        rows.adapter(ctypes.CDLL(str(ADAPTER)))
        whole = self.read(self.runs())
        one, other = mesh_reader.Part(whole, [0]), mesh_reader.Part(whole, [1])
        self.assertEqual([list(f) for f in one.faces()], [[0, 1, 2]])
        self.assertEqual([list(f) for f in other.faces()], [[0, 2, 3]])
        self.assertEqual(len({whole.faces().digest, one.faces().digest, other.faces().digest}), 3)

    def test_numbers_that_do_not_add_up_are_no_mesh(self):
        self.assertIsNone(self.read(self.runs(uvs=self.UVS[:-4])))
        self.assertIsNone(self.read(self.runs()[:4]))

    def test_its_threads_are_kept_through_a_reading(self):
        from unittest import mock
        nothing = ctypes.POINTER(mesh_reader._Read)()
        adapter = mock.Mock(MR_mesh_read=mock.Mock(return_value=nothing))
        with mock.patch.object(mesh_reader, 'bridge', lambda: adapter):
            with self.assertRaises(KeyError):
                with mesh_reader.threads():
                    # Made with the first mesh read, and once.
                    self.assertEqual(adapter.MR_mesh_threads.call_args_list, [])
                    mesh_reader.read(Object())
                    mesh_reader.read(Object())
                    self.assertEqual(adapter.MR_mesh_threads.call_args_list, [mock.call(1)])
                    raise KeyError('a reading that fails')
            self.assertEqual(adapter.MR_mesh_threads.call_args_list, [mock.call(1), mock.call(0)])
            # A reading with no mesh in it (a material's edit) makes none; a mesh read outside a reading keeps none.
            with mesh_reader.threads():
                pass
            mesh_reader.read(Object())
            self.assertEqual(adapter.MR_mesh_threads.call_count, 2)
        older = mock.Mock(spec=['MR_mesh_read', 'free_mesh'], MR_mesh_read=mock.Mock(return_value=nothing))
        for none in (None, mock.Mock(spec=['MR_mesh_file'], MR_mesh_file=mock.Mock(return_value=b'none')), older):
            with mock.patch.object(mesh_reader, 'bridge', lambda: none):
                with mesh_reader.threads():
                    self.assertIsNone(mesh_reader.read(Object()))

    def test_a_mesh_it_could_not_read(self):
        from unittest import mock
        adapter = mock.Mock(MR_mesh_read=mock.Mock(return_value=ctypes.POINTER(mesh_reader._Read)()))
        with mock.patch.object(mesh_reader, 'bridge', lambda: adapter):
            self.assertIsNone(mesh_reader.read(Object()))
        adapter.free_mesh.assert_not_called()
        adapter.MR_mesh_file.assert_not_called()


if __name__ == '__main__':
    unittest.main()

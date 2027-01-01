# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A scene's meshes are looked over once, several at a time (geometry_cache.fingerprints by the adapter's MR_mesh_digests): the same
fingerprints as mesh by mesh, and with them what the meshes' polygons are, so that nothing walks them again to look for curves.
And the checks of a reading's faces that made lists of every face of a car (rows.one_size, within, flat_shaded): as Python's."""
import ctypes
import os
import pathlib
import random
import sys
import tempfile
import types
import unittest
from array import array
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
ADAPTER = ROOT / 'build/modo-bridge/MoonRayGeometry.lx'
os.environ.setdefault('MOONRAY_MODO_GEOMETRY', str(ADAPTER))
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import evaluated, geometry_cache, mesh_reader, rows, scene_reading, unfinished  # noqa: E402


class _Mesh:
    """A mesh of so many polygons of each kind (mesh_digest.cpp's six), whose digest is its word."""
    def __init__(self, address, word, *kinds):
        self.address, self.word, self.kinds = address, word, tuple(kinds) + (0,) * (6 - len(kinds))

    def __peekobj__(self):
        return self.address

    def PolygonCount(self):
        return sum(self.kinds)

    def PointCount(self):
        return 2 * sum(self.kinds)


class Together(unittest.TestCase):
    def setUp(self):
        self.meshes = {'body': _Mesh(16, b'a' * 32, 10, 20), 'wire': _Mesh(32, b'b' * 32, 4, 0, 0, 0, 0, 3),
                       'odd': _Mesh(48, None, 5), 'wheel': _Mesh(64, b'c' * 32, 0, 7, 1, 2), 'speck': _Mesh(80, b'd' * 32, 3, 0, 0, 0, 1)}
        self.asked, self.together, self.marked = [], [], []
        items = [types.SimpleNamespace(id=name) for name in self.meshes]
        by_address = {mesh.address: mesh for mesh in self.meshes.values()}

        def one(address):
            self.asked.append(address)
            return by_address[address].word or b'!Mesh accessors unavailable'

        def many(objects, count, words, kinds, threads):
            self.together.append((count, threads))
            self.marked.append(len(list(unfinished._folder().glob(unfinished.MARKS % '*'))))
            for i in range(count):
                mesh = by_address[objects[i]]
                if mesh.word:
                    words[33 * i:33 * i + 32] = mesh.word
                kinds[6 * i:6 * i + 6] = mesh.kinds
            return self.said
        self.said = 0
        self.older = types.SimpleNamespace(MR_mesh_digest=one)
        self.newer = types.SimpleNamespace(MR_mesh_digest=one, MR_mesh_digests=many)
        lx = types.ModuleType('lx')
        lx.object = types.SimpleNamespace(Scene=lambda scene: types.SimpleNamespace(Channels=lambda *a: 'read'), Item=lambda item: item)
        modo = types.ModuleType('modo')
        modo.Scene = lambda: types.SimpleNamespace(items=lambda kind, superType=False: list(items), filename='C:/scenes/car.lxo')
        modo.meshgeometry = types.SimpleNamespace(MeshProvider=types.SimpleNamespace(meshFromMeshChannel=lambda item, channel, time: self.meshes[item.id]))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for each in (mock.patch.dict(sys.modules, {'lx': lx, 'modo': modo}), mock.patch.dict(os.environ, {'LOCALAPPDATA': folder.name}),
                     mock.patch.object(scene_reading, 'adapter_mark', return_value='1:2'), mock.patch.object(geometry_cache, '_left_to_the_cache', return_value=set()),
                     mock.patch.object(geometry_cache, '_smoothing', return_value='s'),
                     mock.patch.object(geometry_cache, '_channels', side_effect=lambda digest, item, read: digest.update(item.id.encode())),
                     mock.patch.dict(mesh_reader.SURFACES_ONLY, {}, clear=True)):
            each.start()
            self.addCleanup(each.stop)

    def prints(self, adapter):
        with mock.patch.object(evaluated, '_load', return_value=adapter):
            return geometry_cache.fingerprints(0.0)

    def test_the_same_fingerprints_as_mesh_by_mesh(self):
        alone = self.prints(self.older)
        self.assertEqual((len(self.asked), self.together), (5, []))
        self.assertEqual(self.prints(self.newer), alone)
        self.assertEqual((len(self.asked), self.together), (5, [(5, 0)]))
        self.assertEqual(sorted(alone), ['body', 'speck', 'wheel', 'wire'])     # 'odd' could not be read

    def test_what_a_mesh_is_made_of_is_known_with_it(self):
        self.prints(self.newer)
        # Faces and subdivision surfaces alone: nothing to look for in them (extra_geometry.collect), by their counts. Of the one
        # that could not be read nothing is known.
        self.assertEqual(mesh_reader.SURFACES_ONLY, {'body': (30, 60), 'wheel': (10, 20), 'wire': None, 'speck': None})

    def test_a_mesh_not_known_yet_is_asked_for_at_once(self):
        """Without the Scene cache no mesh has such a fingerprint: 700,000 polygons of a car's were asked one by one in Python what they are."""
        said, asked = {16: (0, 0), 32: (3, 0), 64: (0, 2), 48: None}, []

        def lines(address, found, threads):
            asked.append((address, threads))
            if said[address] is None:
                return -1
            held = (mesh_reader.ctypes.c_int * 2).from_address(found)
            held[0], held[1] = said[address]
            return 0
        call = mock.Mock(side_effect=lines, argtypes=None)
        with mock.patch.object(mesh_reader, 'bridge', return_value=types.SimpleNamespace(MR_mesh_lines=call)):
            self.assertEqual([mesh_reader.faces_alone(_Mesh(address, b'', 1)) for address in (16, 32, 64, 48)], [True, False, False, None])
            self.assertEqual(asked, [(16, 0), (32, 0), (64, 0), (48, 0)])
        for adapter in (None, types.SimpleNamespace()):
            with mock.patch.object(mesh_reader, 'bridge', return_value=adapter):
                self.assertIsNone(mesh_reader.faces_alone(_Mesh(16, b'', 1)))
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/extra_geometry.py').read_text(encoding='utf-8')
        walked = source[source.index('def _of_mesh('):]
        self.assertLess(walked.index('alone=None if known else mesh_reader.faces_alone(mesh)'), walked.index('for i in range(0 if known else mesh.PolygonCount()):'))

    def test_an_adapter_that_cannot_is_asked_mesh_by_mesh(self):
        self.said = -1
        self.assertEqual(self.prints(self.newer), self.prints(self.older))
        self.assertEqual(len(self.asked), 10)
        self.assertEqual(mesh_reader.SURFACES_ONLY, {})

    def test_modo_did_not_finish_this_scene_before(self):
        # Then by one thread alone, as the render cache reads them, and no reading on several is said to be under way.
        self.prints(self.newer)
        self.assertEqual((self.together, self.marked), ([(5, 0)], [1]))
        unfinished.note('1:2', 'C:/scenes/car.lxo')
        self.assertEqual(self.prints(self.newer), self.prints(self.older))
        self.assertEqual((self.together, self.marked), ([(5, 0), (5, 1)], [1, 0]))

    def test_no_meshes(self):
        self.meshes.clear()
        with mock.patch.dict(sys.modules, {'modo': types.SimpleNamespace(Scene=lambda: types.SimpleNamespace(items=lambda *a, **k: [], filename=None))}):
            self.assertEqual(self.prints(self.newer), {})
        self.assertEqual(self.together, [])


def mesh(chance, flat):
    """Triangles and quads with their normals at each corner, as the render cache hands them over."""
    points, corners, counts, normals = array('f'), array('i'), array('i'), array('f')
    for _ in range(chance.randint(1, 40)):
        n = chance.choice((3, 4))
        first = len(points) // 3
        a, b, c = ([chance.uniform(-2, 2) for _ in range(3)] for _ in range(3))
        d = [a[k] + c[k] - b[k] for k in range(3)]
        for p in (a, b, c, d)[:n]:
            points.extend(p)
        corners.extend(range(first, first + n))
        counts.append(n)
        p = [points[3 * (first + k):3 * (first + k) + 3] for k in range(3)]
        e1, e2 = [p[1][k] - p[0][k] for k in range(3)], [p[2][k] - p[0][k] for k in range(3)]
        cross = (e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0])
        size = sum(v * v for v in cross) ** .5 or 1.0
        for _ in range(n):
            normals.extend(v / size for v in cross)
    if not flat:
        at = 3 * chance.randrange(len(normals) // 3)
        normals[at], normals[at + 1], normals[at + 2] = normals[at + 1] + .3, -normals[at], normals[at + 2]
    return rows.Rows(points, 3, 'p'), rows.Faces(corners, counts, 'f'), rows.Rows(normals, 3, 'n')


class Checks(unittest.TestCase):
    """With the adapter where it is built, and without."""
    def everywhere(self):
        yield 'python', mock.patch.object(rows, '_native', return_value=None)
        if ADAPTER.is_file() and rows._native() is not None:
            yield 'adapter', mock.patch.object(rows, '_native', return_value=rows._native())

    def test_one_size(self):
        for name, native in self.everywhere():
            with self.subTest(by=name), native:
                for kind in 'iI':
                    self.assertEqual([rows.one_size(array(kind, held)) for held in ([], [3], [4, 4, 4], [3, 4, 3], [4, 3], [0, 0])], [0, 3, 4, 0, 0, 0])
                self.assertEqual(rows.one_size(array('i', [-1, -1])) if name == 'adapter' else 0, 0)
                self.assertEqual(rows.one_size([3, 3]), 3)

    def test_within(self):
        for name, native in self.everywhere():
            with self.subTest(by=name), native:
                for kind in 'iI':
                    self.assertEqual([rows.within(array(kind, held), 4) for held in ([], [0, 3], [4], [1, 9])], [True, True, False, False])
                self.assertFalse(rows.within(array('i', [0, -1]), 4))
                self.assertFalse(rows.within([0, -1], 4))
                self.assertTrue(rows.within([0, 3], 4))

    def test_faces_know_whether_they_are_of_one_size(self):
        for name, native in self.everywhere():
            with self.subTest(by=name), native:
                self.assertEqual(rows.Faces(array('i', range(6)), array('i', [3, 3]), 'x').uniform, 3)
                self.assertEqual(rows.Faces(array('i', range(7)), array('i', [3, 4]), 'x').uniform, 0)

    def test_flat_normals_as_python_finds_them(self):
        chance = random.Random(5)
        for at in range(60):
            vertices, faces, normals = mesh(chance, at % 2)
            with mock.patch.object(rows, '_native', return_value=None):
                alone = evaluated.flat_normals(vertices, faces, normals)
            self.assertEqual(alone, bool(at % 2))
            for name, native in self.everywhere():
                with self.subTest(by=name, mesh=at), native:
                    held = evaluated.flat_normals(rows.Rows(vertices.data, 3, 'p'), rows.Faces(faces.data, faces.counts, 'f'), rows.Rows(normals.data, 3, 'n'))
                    self.assertEqual(held, alone)

    @unittest.skipUnless(ADAPTER.is_file(), 'the geometry adapter is not built (tools/build_modo_bridge.py)')
    def test_no_list_is_made_of_the_faces(self):
        if not hasattr(rows._native(), 'MR_flat_shaded'):
            self.skipTest('the adapter has no MR_flat_shaded')
        vertices, faces, normals = mesh(random.Random(1), True)
        self.assertTrue(evaluated.flat_normals(vertices, faces, normals))
        self.assertIsNone(faces._rows)
        # A corner of no point: Python's own walk says what it always said.
        faces.data[0] = 10 ** 6
        self.assertIsNone(rows.flat_shaded(vertices, faces, normals))
        # Fewer normals than corners, or a face of two corners: not flat.
        vertices, faces, normals = mesh(random.Random(1), True)
        self.assertIs(rows.flat_shaded(vertices, faces, rows.Rows(normals.data[:-3], 3, 'n')), False)
        self.assertIs(rows.flat_shaded(vertices, rows.Faces(faces.data[:2], array('i', [2]), 'f'), normals), False)


@unittest.skipUnless(ADAPTER.is_file(), 'the geometry adapter is not built (tools/build_modo_bridge.py)')
class Adapter(unittest.TestCase):
    def test_it_takes_several_meshes(self):
        library = ctypes.CDLL(str(ADAPTER))
        if not hasattr(library, 'MR_mesh_digests'):
            self.skipTest('the adapter has no MR_mesh_digests')
        # Outside Modo no mesh can be read: none has a digest, and nothing goes wrong.
        words, kinds = ctypes.create_string_buffer(66), (ctypes.c_int * 12)()
        self.assertEqual(library.MR_mesh_digests((ctypes.c_void_p * 2)(None, None), 2, words, kinds, 0), 0)
        self.assertEqual((words.raw, list(kinds)), (bytes(66), [0] * 12))


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
import copy
from array import array
import pathlib
import struct
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import evaluated, moonlightipr_scene, rdla, rdlb, scene_digest
from moonray_modo.rows import Rows, Faces


def rows(*lists):
    """Rows as Modo's geometry adapter hands them over: one block of bytes, and where each row is in it."""
    data, entries = b'', []
    for numbers, width, whole in lists:
        entries.append({'at': len(data), 'count': len(numbers) // width, 'width': width, 'whole': whole})
        data += struct.pack('<%d%s' % (len(numbers), 'i' if whole else 'f'), *numbers)
    return memoryview(data), entries


def plain(value):
    """Rows as the plain lists they stand for."""
    return copy.deepcopy(list(value)) if isinstance(value, Rows) else copy.deepcopy(value)


class FlatRows(unittest.TestCase):
    def mesh(self):
        held, (points, corners, sizes, normals, uvs) = rows(
            ([0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0.5], 3, False), ([0, 1, 2, 0, 2, 3], 1, True), ([3, 3], 1, True),
            ([0, 0, 1] * 6, 3, False), ([0, 0, 1, 0, 1, 1, 0, 0, 1, 1, 0, 1], 2, False))
        evaluated._new_reading()
        faces = evaluated._faces(corners, sizes, held)
        return dict(name='quad', vertices=evaluated._row(points, held), faces=faces, normals=evaluated._row(normals, held),
                    uvs=evaluated._row(uvs, held), smooth=True)

    def test_a_mesh_from_the_adapters_rows_packs_as_one_from_plain_lists(self):
        mesh = self.mesh()
        self.assertIsNotNone(scene_digest.flat(mesh['vertices']))
        self.assertIsNotNone(scene_digest.flat(mesh['faces']))
        plain_mesh = {key: plain(value) for key, value in mesh.items()}
        self.assertIsNone(scene_digest.flat(plain_mesh['vertices']))
        moonlightipr_scene._packed.clear()
        from_rows = moonlightipr_scene.mesh_payload(mesh, {'': 0}, {'': 0})
        moonlightipr_scene._packed.clear()
        self.assertEqual(moonlightipr_scene.mesh_payload(plain_mesh, {'': 0}, {'': 0}), from_rows)

    def test_a_list_from_a_row_is_known_by_its_bytes(self):
        mesh = self.mesh()
        self.assertTrue(scene_digest.content(mesh['vertices']).startswith('row:'))
        self.assertEqual(scene_digest.content(mesh['vertices']), scene_digest.content(self.mesh()['vertices']))
        self.assertFalse(scene_digest.content(plain(mesh['vertices'])).startswith('row:'))

    def test_rows_read_as_the_lists_they_stand_for(self):
        mesh = self.mesh()
        self.assertIsInstance(mesh['vertices'], Rows)
        self.assertIsInstance(mesh['faces'], Faces)
        self.assertEqual(mesh['vertices'], [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0.5]])
        self.assertEqual((len(mesh['vertices']), mesh['vertices'][1], mesh['vertices'][-1]), (4, [1, 0, 0], [0, 1, 0.5]))
        self.assertEqual(mesh['faces'], [[0, 1, 2], [0, 2, 3]])
        self.assertEqual((len(mesh['faces']), mesh['faces'][1], list(map(len, mesh['faces']))), (2, [0, 2, 3], [3, 3]))
        mixed = Faces(array('i', [0, 1, 2, 3, 0, 2, 3]), array('i', [4, 3]), 'mixed')
        self.assertEqual((mixed[0], mixed[1], mixed[-1], list(mixed)), ([0, 1, 2, 3], [0, 2, 3], [0, 2, 3], [[0, 1, 2, 3], [0, 2, 3]]))
        with self.assertRaises(IndexError):
            mixed[2]

    def test_rows_go_to_the_binary_scene_as_the_bytes_plain_lists_make(self):
        mesh = self.mesh()
        plain_mesh = {key: plain(value) for key, value in mesh.items()}
        written = []
        for held in (mesh, plain_mesh):
            with rdlb.collecting(fingerprints=False) as sink:
                for attribute, kind, value in (('vertex_list_0', 'vec3', held['vertices']), ('vertices_by_index', 'indices', held['faces']),
                                               ('face_vertex_count', 'counts', held['faces']), ('normal_list', 'vec3', held['normals']),
                                               ('uv_list', 'vec2', held['uvs'])):
                    rdla._heavy_line('/m', attribute, kind, value, lambda: '')
            written.append(sink.payload())
        self.assertEqual(written[0], written[1])


class Compared(unittest.TestCase):
    """Rows compared at C speed: the very same run at once, two runs of one type byte for byte, and as before otherwise
    (motion.apply_motion compared a car's meshes number by number at each end of the shutter, 7 s an update)."""

    def test_the_same_rows_are_the_same_without_reading_them(self):
        points = Rows(array('f', [0.0, 1.0, 2.0] * 4), 3, None)
        self.assertTrue(points == points)
        self.assertFalse(points != points)
        # Another Rows over the very same run.
        self.assertEqual(Rows(points.data, 3, None), points)

    def test_runs_of_one_type_are_compared_by_their_numbers(self):
        a = Rows(array('f', [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]), 3, None)
        self.assertEqual(a, Rows(array('f', [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]), 3, None))
        self.assertNotEqual(a, Rows(array('f', [0.0, 1.0, 2.0, 3.0, 4.0, 5.5]), 3, None))
        self.assertNotEqual(a, Rows(array('f', [0.0, 1.0, 2.0]), 3, None))
        self.assertNotEqual(a, Rows(array('f', [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]), 2, None))
        # Of other types, number by number as before; and against plain lists.
        self.assertEqual(a, Rows(array('d', [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]), 3, None))
        self.assertEqual(a, [[0.0, 1.0, 2.0], [3.0, 4.0, 5.0]])

    def test_faces_are_compared_by_their_corners_and_counts(self):
        quads = Faces(array('i', [0, 1, 2, 3, 4, 5, 6, 7]), array('i', [4, 4]), None)
        self.assertTrue(quads == quads)
        self.assertEqual(quads, Faces(array('i', [0, 1, 2, 3, 4, 5, 6, 7]), array('i', [4, 4]), None))
        self.assertNotEqual(quads, Faces(array('i', [0, 1, 2, 3, 4, 5, 7, 6]), array('i', [4, 4]), None))
        self.assertNotEqual(quads, Faces(array('i', [0, 1, 2, 3, 4, 5, 6, 7]), array('i', [3, 5]), None))


class Cage(unittest.TestCase):
    def test_a_meshs_data_is_put_together_in_one_go(self):
        """The same bytes under the same key as with each run of numbers put on behind the others, which copied all of them each time."""
        import hashlib
        runs = (struct.pack('<2I', 3, 1), array('f', [1.5, -2.0, 3.25]), array('I', [0, 1, 2]), array('f'), memoryview(array('f', [7.0])), b'end')
        whole = b''.join(run if isinstance(run, bytes) else run.tobytes() for run in runs)
        from moonray_modo.rows import mark
        self.assertEqual(moonlightipr_scene._laid(5, *runs), (hashlib.blake2b(struct.pack('<I', 5) + mark(whole).encode('ascii'), digest_size=8).digest(), whole))
        source = pathlib.Path(moonlightipr_scene.__file__).read_text(encoding='utf-8')
        self.assertNotIn('.tobytes() +', source)
        self.assertNotIn('payload +=', source)

    def test_a_cages_coordinates_go_as_they_came(self):
        """A subdivision surface for MoonLightIPR, its texture coordinates in the run that Modo's were read into or as lists of pairs: the same bytes, and the run
        is not made into lists on the way (half a second of the AC Cobra's first picture)."""
        from array import array
        from unittest import mock
        from moonray_modo import moonlightipr_scene, rows
        faces = [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]
        points = [[float(v) for v in p] for p in ((a, b, c) for a in (-1, 1) for b in (-1, 1) for c in (-1, 1))]
        uvs = [[k / 24.0, 1.0 - k / 48.0] for k in range(24)]
        held = rows.Rows(array('f', [v for pair in uvs for v in pair]), 2, 'mesh:2:uvs')
        made = []
        for values in (uvs, held):
            mesh = {'name': 'a cube', 'identity': 'cube', 'vertices': points, 'faces': faces, 'uvs': values, 'subdivision_level': 2, 'creases': [(0, 1, 5.0)]}
            with mock.patch.dict(moonlightipr_scene._packed, clear=True), mock.patch.object(rows.Rows, 'rows', side_effect=AssertionError('made lists of')):
                made.append(moonlightipr_scene.cage_payload(mesh, {'': 0}, {'': 0}, []))
        self.assertEqual(made[0], made[1])
        with mock.patch.dict(moonlightipr_scene._packed, clear=True):
            for bad in (float('nan'), float('inf')):
                with self.assertRaisesRegex(ValueError, 'invalid texture coordinates'):
                    moonlightipr_scene.cage_payload(dict(mesh, uvs=[[bad, 0.0]] + uvs[1:]), {'': 0}, {'': 0}, [])
            with self.assertRaisesRegex(ValueError, 'Invalid face'):
                moonlightipr_scene.cage_payload(dict(mesh, faces=faces[:-1] + [[1, 5, 8, 3]]), {'': 0}, {'': 0}, [])


if __name__ == '__main__':
    unittest.main()

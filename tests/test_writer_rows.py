# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What the scene writer has the geometry adapter do with a mesh's numbers, and Python where the adapter has it not: the lists put
into the renderer's memory without a copy on the way (rows.together), a mesh's normals and corners looked over (rows._all_sound,
rows.reach). The same either way."""
import gc
import math
import mmap
import sys
import threading
import unittest
import weakref
from array import array
from collections import OrderedDict
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import evaluated, face_tags, geometry, moonlightipr_detail, polygons, rdla, rdlb, rows, scene_digest, serialization, simplify  # noqa: E402


def adapted():
    """Whether there is an adapter with the writer's functions."""
    return hasattr(rows._native(), 'MR_join')


class Written(unittest.TestCase):
    def pieces(self):
        sink = rdlb.Sink()
        for name, count in (('/a', 1), ('/b', 9000), ('/c', 700000), ('/d', 0), ('/e', 40000)):
            held = sink.object('RdlMeshGeometry', name)
            held.add(rdlb.VEC3F_VECTOR, 'vertex_list_0', rdlb.float_list(array('f', [count, .5, -1] * count), 3))
            held.add(rdlb.INT_VECTOR, 'face_vertex_count', rdlb.int_list(array('i', [3] * count)))
        return sink.pieces()

    def test_into_memory(self):
        pieces = self.pieces()
        whole = b''.join(bytes(part) for part in pieces.parts)
        for native in (True, False):
            held = mmap.mmap(-1, len(pieces))
            with patch.object(rows, 'together', rows.together if native else lambda *_: False):
                pieces.write_to(held)
            self.assertTrue(held[:] == whole)
            held.close()        # nothing holds the memory still

    def test_the_adapter_puts_them_there(self):
        if not adapted():
            self.skipTest('Requires a geometry adapter with MR_join')
        pieces = self.pieces()
        held = mmap.mmap(-1, len(pieces))
        self.assertTrue(rows.together(pieces.parts, held))
        self.assertTrue(held[:] == b''.join(bytes(part) for part in pieces.parts))
        # Never past the memory given, nor short of it.
        self.assertFalse(rows.together(pieces.parts[:-1], held))

    def test_a_list_and_its_mark(self):
        run = array('f', [1, 2, 3, 4, 5, 6])
        held = rdlb.float_list(run, 3)
        self.assertEqual(bytes(held), rdlb.vl(2) + run.tobytes())
        self.assertEqual(len(held), 1 + 24)
        # Told by the adapter's mark of the numbers where the run came with it, else by the same mark made now.
        mark = rows.mark(run)
        self.assertEqual(rdlb._fingerprint(rows.Rows(run, 3, 'run:3:' + mark), held), mark[:24])
        self.assertEqual(rdlb._fingerprint(rows.Rows(run, 3, 'run:3:' + 'f' * 32), held), 'f' * 24)
        for digest in ('row:18:3:' + 'f' * 32, 'run:3:' + 'f' * 32 + ':first3', '', None):
            self.assertEqual(rdlb._fingerprint(rows.Rows(run, 3, digest), held), mark[:24])
        self.assertEqual(rdlb._fingerprint([], held), mark[:24])
        # A list put together for the file is not the run a mark was made of.
        made = rdlb.float_list([[1, 2, 3], [4, 5, 6]], 3)
        self.assertTrue(made.own and not held.own)
        self.assertEqual(rdlb._fingerprint(rows.Rows(run, 3, 'run:3:' + 'f' * 32), made), mark[:24])

    def test_what_is_kept_for_a_list_goes_with_it(self):
        # Each edit of a mesh left its numbers in memory until Modo was closed (to 0.6.5.1).
        def written(step):
            points = rows.Rows(array('f', [step, 0, 0] * 1000), 3, 'points %d' % step)
            faces = rows.Faces(array('i', range(3000)), array('i', [3]) * 1000, 'faces %d' % step)
            with serialization.revision('scene'), rdlb.collecting() as sink:
                for _ in range(2):
                    rdlb.heavy('RdlMeshGeometry', '/a', 'vertex_list_0', rdlb.VEC3F_VECTOR, points, 'vec3', lambda: rdlb.float_list(points.data, 3))
                    rdlb.heavy('RdlMeshGeometry', '/a', 'vertices_by_index', rdlb.INT_VECTOR, faces, 'indices', lambda: rdlb.int_list(faces.data))
            return points, faces, sink
        with patch.object(serialization, '_cache', OrderedDict()), patch.object(serialization, '_small', OrderedDict()), \
                patch.object(serialization, '_gone', []), patch.object(serialization, '_bytes', 0):
            points, faces, sink = written(1)
            self.assertEqual([len(entry[1]) for entry in serialization._cache.values()], [serialization._bytes])    # the corners' alone
            again, one = written(1), next(iter(serialization._cache.values()))[1]
            gone = [weakref.ref(held) for held in (points, faces, *again[:2])]
            del points, faces, sink, again
            gc.collect()
            self.assertEqual([held() for held in gone], [None] * 4)
            last = written(2)
            self.assertEqual(len(serialization._cache), 1)
            self.assertEqual(serialization._bytes, len(one))
            # The same list again: what was kept for it. Another at the place in memory of one gone: its own.
            kept = serialization.small
            with serialization.revision('scene'):
                self.assertEqual([kept('kind', last[0], lambda: 'one'), kept('kind', last[0], lambda: 'two')], ['one', 'one'])
                serialization._small[('kind', id(last[1]))] = (gone[0], 'of a list gone')
                self.assertEqual(kept('kind', last[1], lambda: 'its own'), 'its own')
                plain = [1, 2, 3]
                self.assertEqual([kept('kind', plain, lambda: 'one'), kept('kind', plain, lambda: 'two')], ['one', 'one'])


class LetGo(unittest.TestCase):
    """A mesh edited again and again: what the writer kept for its earlier lists goes with them."""

    def test_answers_go_with_their_lists(self):
        held = serialization.ByLists(3)
        one, other, plain = rows.Rows(array('f', [1]), 1, 'one'), array('i', [1]), [1, 2]
        held.put('a', (one, other, None, plain), 'answer')
        self.assertEqual(held.get('a', (one, other, None, plain)), ('answer',))
        self.assertIsNone(held.get('a', (one, other, None, [1, 2])))        # as long, not the same
        self.assertIsNone(held.get('a', (one, other, None)))
        self.assertIsNone(held.get('b', (one, other, None, plain)))
        del one
        gc.collect()
        self.assertIsNone(held.get('b', ()))
        self.assertEqual(len(held), 0)
        # Replaced under the same key, the older one's lists gone after: the newer stays.
        first, second = array('i', [1]), array('i', [2])
        held.put('a', (first,), 'first'), held.put('a', (second,), 'second')
        del first
        gc.collect()
        self.assertEqual(held.get('a', (second,)), ('second',))
        for name in 'bcd':
            held.put(name, (second,), name)
        self.assertEqual([held.get(name, (second,)) for name in 'abcd'], [None, ('b',), ('c',), ('d',)])

    def test_answers_by_what_the_lists_hold(self):
        held = serialization.ByContent(3)
        first, again = array('f', [1, 2]), array('f', [1, 2])
        self.assertIsNone(held.get('a', first))
        held.put('a', first, 'answer')
        self.assertEqual(held.get('a', first), ('answer',))
        self.assertEqual(held.get('a', again), ('answer',))     # the scene read whole again
        del first
        gc.collect()
        self.assertEqual(held.get('a', again), ('answer',))
        del again
        gc.collect()
        self.assertIsNone(held.get('b', array('f', [3])))
        self.assertEqual(len(held), 0)
        plain = [[1, 2]]        # cannot be held weakly: the newest few
        for name in 'abcd':
            held.put(name, plain, name)
        self.assertEqual([held.get(name, plain) for name in 'abcd'], [None, ('b',), ('c',), ('d',)])

    def test_smoothed_normals(self):
        def read(step):
            points = rows.Rows(array('f', [0, 0, 0, 1, 0, 0, 1, 1, step, 0, 1, 0]), 3, 'points %s' % step)
            return {'vertices': points, 'faces': [[0, 1, 2], [0, 2, 3]], 'material': 'm', 'material_smoothing': {'m': 40.0}}
        geometry._SMOOTHED.clear()
        for step in range(5):
            mesh = read(step)
            made = geometry.prepare(mesh)['normals']
            self.assertIs(geometry.prepare(dict(mesh))['normals'], made)
            again = read(step)
            self.assertIs(geometry.prepare(again)['normals'], made)
            mesh, again = again, None
            self.assertIs(geometry.prepare(mesh)['normals'], made)
            scene_digest.digest({'meshes': [mesh]})     # as the preview does with each reading
            geometry._SMOOTHED.get(None, mesh['vertices'])
            self.assertEqual(len(geometry._SMOOTHED), 1)

    @unittest.skipUnless(simplify.library() is not None, 'no geometry adapter that simplifies')
    def test_simplified_meshes(self):
        side = 40
        corners = array('i', [i for y in range(side) for x in range(side)
                              for i in (y * (side + 1) + x, y * (side + 1) + x + 1, (y + 1) * (side + 1) + x + 1, (y + 1) * (side + 1) + x)])

        def read(step):
            points = array('f', [value for y in range(side + 1) for x in range(side + 1) for value in (x, step * .1 if x == y else 0, y)])
            return {'vertices': rows.Rows(points, 3, 'points %d' % step), 'faces': rows.Faces(corners, array('i', [4]) * (side * side), 'faces')}
        for store in (simplify._KEPT, simplify._MESHES):
            store.clear()
        with patch('moonray_modo.cache_folder.kept', lambda *_: None), patch('moonray_modo.cache_folder.keep', lambda *_: None):
            for step in range(1, 6):
                mesh = read(step)
                made = simplify.polygon_mesh(mesh, 400, .05)
                self.assertLess(len(made['faces']), 2 * side * side)
                self.assertIs(simplify.polygon_mesh(read(step), 400, .05)['vertices'], made['vertices'])
                scene_digest.digest({'meshes': [mesh]})
                for store in (simplify._KEPT, simplify._MESHES):
                    store.get(None, mesh['vertices'])
                    self.assertEqual(len(store), 1)

    def test_what_is_worked_out_of_an_evaluated_reading(self):
        evaluated.forget()
        told, sizes = [], []
        still = [rows.Rows(array('f', range(9)), 3, 'still'), rows.Faces(array('i', range(3)), array('i', [3]), 'still faces')]
        for step in range(6):
            # Two surfaces, one of a mesh edited each time and one that stays as it was, read straight from themselves.
            edited = [rows.Rows(array('f', [step] * 9), 3, 'points %d' % step), rows.Faces(array('i', range(3)), array('i', [3]), 'faces %d' % step)]
            data = {'prototypes': {}, 'surfaces': []}
            for source, (points, faces) in enumerate((edited, still), 1):
                corners = rows.Rows(array('f', [source, step] * 3), 2, 'uvs %d %d' % (source, step))
                segment = {'vertices': points, 'faces': faces, 'face_varying': True, 'normals': [], 'uv_sets': [corners, corners]}
                data['prototypes'][str(source)] = {'features': [{'type': 0x54585556, 'name': name} for name in ('One', 'Two')], 'segments': [segment]}
                data['surfaces'].append({'source_id': source, 'source_item': 'mesh%d' % source, 'material': 'm', 'layers': [], 'visibility': [True] * 6,
                                         'matrix': rdla.IDENTITY, 'instance_index': 0})
            self.assertEqual(len(evaluated.meshes(data, {'m': {}}, [])), 2)
            told += [weakref.ref(each) for each in edited]
            sizes.append(len(evaluated._DERIVED_NOW) + len(evaluated._DERIVED_BEFORE))
            del edited, data, points, faces, corners, segment
        gc.collect()
        self.assertEqual([held() is None for held in told], [True] * 8 + [False] * 4)       # the last two readings
        self.assertEqual(len(set(sizes[1:])), 1, sizes)
        evaluated.forget()
        gc.collect()
        self.assertEqual([held() is None for held in told], [True] * 12)

    def test_from_several_threads(self):
        held, wrong = serialization.ByLists(5), []

        def work(seed):
            try:
                for n in range(3000):
                    key = (seed * 7 + n) % 9
                    lists = (array('i', [key]),)
                    held.put(key, lists, (key, id(lists[0])))
                    found = held.get(key, lists)        # (another thread may have put its own there meanwhile)
                    if found is not None and found[0] != (key, id(lists[0])):
                        wrong.append(found)
            except Exception as exc:
                wrong.append(repr(exc))
        threads = [threading.Thread(target=work, args=(seed,)) for seed in range(6)]
        for each in threads:
            each.start()
        for each in threads:
            each.join()
        self.assertEqual(wrong, [])
        self.assertLessEqual(len(held), 5)

    def test_a_whole_scene_written_after_each_edit(self):
        over = {'': {}, 'five': {}, 'mended': {}, 'cryptomatte': {'render_settings': {'cryptomatte': True}}, 'rounded': {}, 'materials': {},
                'smoothed': {}, 'lighter': {'_geometry_detail': 'fine'}}
        kept = [face_tags._held, scene_digest._remembered, *face_tags.BESIDE]
        for store in (*kept, geometry._SMOOTHED, simplify._KEPT, simplify._MESHES):
            store.clear()
        for kind, more in over.items():
            told, side = [], 60 if kind == 'lighter' else 12
            for step in range(4):
                faces = [[y * (side + 1) + x, y * (side + 1) + x + 1, (y + 1) * (side + 1) + x + 1, (y + 1) * (side + 1) + x] for y in range(side) for x in range(side)]
                if kind == 'five':
                    faces[0] = [0, 1, 2, side + 3, side + 1]
                corners = array('i', [i for face in faces for i in face])
                normals = array('f', [0, 0, 1] * len(corners))
                if kind == 'mended':
                    normals[2] = 0
                mark = '%s %d %%s' % (kind, step)
                mesh = {'name': 'Mesh', 'identity': 'mesh1|a|0', 'material': '', 'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
                        'vertices': rows.Rows(array('f', [c for y in range(side + 1) for x in range(side + 1) for c in (x, y, step * x)]), 3, mark % 'points'),
                        'faces': rows.Faces(corners, array('i', map(len, faces)), mark % 'faces'), 'normals': rows.Rows(normals, 3, mark % 'normals'),
                        'uvs': rows.Rows(array('f', [i % 7 for i in range(2 * len(corners))]), 2, mark % 'uvs')}
                if kind == 'rounded':
                    mesh['geometry_settings'] = {'round_width': .1}
                if kind in ('materials', 'smoothed'):
                    mesh['face_materials'] = [('a', 'b', 'c')[n % 3] for n in range(len(faces))]
                if kind == 'smoothed':
                    del mesh['normals']
                    mesh['material_smoothing'] = {'a': 20.0, 'b': 60.0}
                told += [weakref.ref(mesh[name]) for name in ('vertices', 'faces', 'normals', 'uvs') if name in mesh]
                # (_geometry_revision: a scene written again and again, as a preview's is, what is made for it kept.)
                scene = dict({'_geometry_revision': 'test', 'camera': {'matrix': mesh['matrix'][:14] + [900, 1], 'focal_mm': 50, 'film_mm': 36}, 'meshes': [mesh], 'lights': [], 'environments': [],
                              'materials': {tag: {'color': [.5, .5, .5]} for tag in ('', 'a', 'b', 'c')}, 'warnings': []}, **more)
                with patch.object(face_tags, 'FACES_KEPT', 0), patch.object(moonlightipr_detail, 'SIMPLIFY_FROM', 50):
                    scene_digest.digest({'meshes': [mesh]})         # as the preview does with each reading
                    with rdlb.collecting() as sink:
                        rdla.scene_text(scene, 64, 36, 1, 0.0, 'C:/out/main.exr')
                self.assertGreater(len(sink.payload()), 1000)
                told += [weakref.ref(entry[1]) for entry in rdla._PARTS.values() if entry[0] is mesh.get('face_materials', kept)]
                told += [weakref.ref(entry[0]) for entry in geometry._SMOOTHED.held.values()] if kind == 'smoothed' else []
                told += [weakref.ref(entry[0]['vertices']) for entry in simplify._MESHES.held.values()]
                self.assertGreater(len(serialization._cache), 0)
                del mesh, scene, sink
            self.assertEqual(len(told), 4 * {'materials': 5, 'smoothed': 5, 'lighter': 5}.get(kind, 4), kind)
            with patch.object(face_tags, 'FACES_KEPT', 0):
                scene_digest.digest({'meshes': []})
            geometry._SMOOTHED.get(None, []), simplify._KEPT.get(None, []), simplify._MESHES.get(None, []), rows._REPAIRED.get(None, ())
            gc.collect()
            self.assertEqual([held() is None for held in told], [True] * len(told), kind)
            self.assertEqual([len(store) for store in kept], [0] * len(kept), kind)


class LookedOver(unittest.TestCase):
    def ways(self):
        """With the adapter, and without its new functions."""
        yield patch.object(rows, '_REPAIRED', serialization.ByLists())
        yield patch.object(rows, '_all_sound', lambda flat: False)

    def test_normals(self):
        faces = rows.Faces(array('i', range(6)), array('i', [3, 3]), 'faces')
        points = rows.Rows(array('f', [0, 0, 0, 1, 0, 0, 0, 1, 0] * 2), 3, 'points')
        good = [0, 0, 1] * 6
        for way in self.ways():
            with way:
                rows._REPAIRED.clear()
                sound = rows.Rows(array('f', good), 3, 'good')
                self.assertIs(rows.repaired_normals(sound, faces, points), sound)
                for bad in ([0, 0, 0], [math.nan, 0, 1], [0, math.inf, 0]):
                    mended = rows.repaired_normals(rows.Rows(array('f', good[:3] + bad + good[6:]), 3, 'bad'), faces, points)
                    self.assertEqual([list(n) for n in mended], [[0, 0, 1]] * 6)

    def test_reach(self):
        for native in (rows._native(), None):
            with patch.object(rows, '_native', lambda native=native: native):
                self.assertEqual(rows.reach(array('i', [4, 0, 9, 3])), 9)
                self.assertEqual(rows.reach(array('I', [4, 0, 9, 3])), 9)
                self.assertGreaterEqual(rows.reach(array('i', [4, -1])), 1 << 31)
                self.assertEqual(rows.reach(array('i')), 0)
        self.assertIsNone(rows.reach([4, 9]))
        self.assertIsNone(rows.reach(array('q', [4])))

    def test_only_faces_of_more_than_four_corners_are_cut(self):
        square = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0.5, 2, 0)]
        for sizes in ([3, 3], [4], [3, 4]):
            corners = array('i', [i % 4 for i in range(sum(sizes))])
            mesh = {'vertices': rows.Rows(array('f', [c for p in square for c in p]), 3, 'p'), 'faces': rows.Faces(corners, array('i', sizes), 'f')}
            self.assertIs(polygons._cut_mesh(mesh, rows.counts), mesh)
            self.assertIs(polygons._cut_mesh(dict(mesh, faces=[list(f) for f in mesh['faces']]), rows.counts)['faces'].__class__, list)
        five = {'vertices': [list(p) for p in square], 'faces': [[0, 1, 2, 4, 3]]}
        self.assertEqual(len(polygons._cut_mesh(five, rows.counts)['faces']), 3)


if __name__ == '__main__':
    unittest.main()

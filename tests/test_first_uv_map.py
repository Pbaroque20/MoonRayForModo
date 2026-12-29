# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""First UV map, an image's UV map while none is chosen. A tester's DwaMetalMaterial with a picture for its anisotropy
stopped the render with "Missing UV values for" until a UV map was named (0.6.4.2): the first by name was taken even where
it had no UVs in it, and what goes on with a notice where a map is named stopped where none was. Now the material's polygons
take the map that covers them (mesh_reader.first_of), in both readings of a mesh, and nothing stops."""
import ast
import struct
import sys
import types
import unittest
from array import array
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import coordinates, evaluated, face_tags, mesh_reader, nodes, rdla, rows  # noqa: E402

HOST = ast.parse((ROOT / 'kit/MoonRayForModo/python/moonray_modo/host.py').read_text(encoding='utf-8'))
SQUARE = [(0, 0), (1, 0), (1, 1), (0, 1)]


def uvs(by):
    """A polygon's four UVs, told from another map's by how far along they are."""
    return [(u + by, v) for u, v in SQUARE]


def mesh(maps, tags=(0, 0, 0), names=('metal', 'paint')):
    """A strip of three quads as the geometry adapter hands it over. maps: {name: each quad's UVs, or None where it has
    none}; tags: each quad's material among names."""
    faces = len(tags)
    points = [c for x in range(faces + 1) for c in (x, 0, 0, x, 1, 0)]
    corners = [i for x in range(faces) for i in (2 * x, 2 * x + 2, 2 * x + 3, 2 * x + 1)]
    data = b'MRM1' + struct.pack('<8i', len(points) // 3, faces, 4 * faces, len(maps), 0, len(names), 0, 0)
    data += array('f', points).tobytes() + array('i', [4] * faces).tobytes() + array('i', tags).tobytes()
    data += array('B', [0] * faces).tobytes() + array('i', corners).tobytes()
    for name, polygons in maps.items():
        data += struct.pack('<i', len(name)) + name.encode()
        data += array('B', [polygon is not None for polygon in polygons]).tobytes()
        data += array('f', [c for polygon in polygons for uv in polygon or [(0, 0)] * 4 for c in uv]).tobytes()
    for name in names:
        data += struct.pack('<i', len(name)) + name.encode()
    return mesh_reader.Mesh(data)


def brushed(uv_map=''):
    """The tester's material: a picture on a DwaMetalMaterial's anisotropy, its UV map as the graph editor leaves it."""
    graph = nodes.new('DwaMetalMaterial')
    graph['nodes']['brushed'] = {'type': 'image', 'parameters': {'file': 'brushed.png', 'uv_map': uv_map}, 'inputs': {}, 'position': [0, 0]}
    graph['nodes']['surface']['inputs']['anisotropy'] = 'brushed'
    return {'native_shader': 'DwaMetalMaterial', 'node_graph': graph, 'node_override': True}


class Chosen(unittest.TestCase):
    def firsts(self, held):
        """Which map each polygon's UVs came from, by how far along they are; None for none."""
        values, valid = held.first_uvs()
        return [int(values[4 * face][0]) if has else None for face, has in enumerate(valid)]

    def test_the_first_by_name_where_it_covers_the_mesh(self):
        held = mesh({'Unwrap': [uvs(2)] * 3, 'Atlas': [uvs(1)] * 3})
        self.assertIs(held.first_uvs()[0], held.uv_values[1])
        self.assertEqual(self.firsts(held), [1, 1, 1])

    def test_not_a_map_without_a_uv_in_it(self):
        # Modo's own "Texture", empty, beside the map the mesh was unwrapped into.
        held = mesh({'Texture': [None] * 3, 'UVMap': [uvs(2)] * 3})
        self.assertIs(held.first_uvs()[0], held.uv_values[1])
        self.assertEqual(self.firsts(held), [2, 2, 2])

    def test_nor_one_that_covers_part_where_another_covers_all(self):
        held = mesh({'Texture': [uvs(1), None, None], 'UVMap': [uvs(2)] * 3})
        self.assertEqual(self.firsts(held), [2, 2, 2])

    def test_a_material_the_first_covers_keeps_it(self):
        # Rendered so before: the metal wears "Atlas", which covers it; the paint beside it has only "UVMap".
        held = mesh({'Atlas': [uvs(1), uvs(1), None], 'UVMap': [uvs(2)] * 3}, tags=(0, 0, 1))
        self.assertEqual(self.firsts(held), [1, 1, 2])

    def test_parts_put_together_each_with_its_own_map(self):
        held = mesh({'Body': [uvs(1), uvs(1), None], 'Wheel': [None, None, uvs(2)]})
        self.assertEqual(self.firsts(held), [1, 1, 2])

    def test_a_polygon_without_uvs_in_any(self):
        # A corner's value beside corners without any is no UV of the polygon: 0 there, all of it.
        held = mesh({'Texture': [uvs(1), None, uvs(1)]})
        held.uv_values[0].data[8:10] = array('f', [5, 5])
        for native in (True, False):
            held._first = None
            with patch.object(rows, 'mask_corners', rows.mask_corners if native else lambda *_: None):
                self.assertEqual(self.firsts(held), [1, None, 1])
                self.assertEqual([list(uv) for uv in held.first_uvs()[0]][4:8], [[0, 0]] * 4)

    def test_a_mesh_without_uvs(self):
        for maps in ({}, {'Texture': [None] * 3}):
            self.assertEqual(mesh(maps).first_uvs(), (None, None))

    def test_a_named_map_is_that_map(self):
        held = mesh({'Texture': [None] * 3, 'UVMap': [uvs(2)] * 3})
        self.assertEqual([held.uv_map(name) for name in ('Texture', 'UVMap', 'Gone', '@index:1', '@index:2')], [0, 1, None, 1, None])
        self.assertTrue(mesh_reader.unnamed('') and mesh_reader.unnamed(None) and mesh_reader.unnamed('@index:0'))
        self.assertFalse(mesh_reader.unnamed('Texture') or mesh_reader.unnamed('@index:1'))


class Read(unittest.TestCase):
    """The scene reader's own functions (host._snapshot) on a mesh: put together whole, and a polygon at a time."""

    def reading(self, held, materials):
        reader = next(n for n in HOST.body if isinstance(n, ast.FunctionDef) and n.name == '_snapshot')
        nested = {}
        for node in ast.walk(reader):
            if isinstance(node, ast.FunctionDef):
                nested.setdefault(node.name, node)
        space = {'result': {'materials': materials}, 'item': types.SimpleNamespace(name='Ring'), 'warnings': [], 'told_missing': set(),
                 'tag_descriptors': {}, 'coordinates': coordinates, 'groups': {}, 'ordinals': {}, 'vertices': held.vertices,
                 'transform': rdla.IDENTITY, 'mesh_reader': mesh_reader, 'rows_mask': rows.mask_corners, 'Rows': rows.Rows, 'array': array,
                 'face_tags': face_tags, 'WHOLE_MESH_SETS': True, 'whole': held, 'chosen': {}, 'uv_values': held.uv_values,
                 'uv_valid': held.uv_valid}

        def define(*names):
            exec(compile(ast.Module([nested[name] for name in names], []), 'host.py', 'exec'), space)
        define('missing_uvs', 'polygon', 'uv_source', 'whole_mesh_sets', 'whole_group')
        return space, define

    def whole(self, held, materials):
        space, _ = self.reading(held, materials)
        space['tag_descriptors'].update({tag: coordinates.descriptors({tag: materials.get(tag) or materials['']}) for tag in held.tags})
        made = space['whole_group'](held, '', range(len(held.counts)))
        if made is None:
            return None
        _, _, own, _, sets = made
        return [list(uv) for uv in own], {key: [list(uv) for uv in values] for key, values in sets.items()}, space['warnings']

    def by_polygon(self, held, materials):
        space, define = self.reading(held, materials)
        offset = 0
        for index, count in enumerate(held.counts):
            space.update(index=index, offset=offset, limit=offset + count)
            define('uv_of')
            space['polygon'](list(held.indices[offset:offset + count]), held.tags[held.tag_indices[index]], False, space['uv_of'], [], index)
            offset += count
        (faces, tags, own, normals, extras), = [list(zip(*group)) for group in space['groups'].values()]
        keys = sorted({key for each in extras for key in each})
        return ([list(uv) for face, values in zip(faces, own) for uv in values or [[0, 0]] * len(face)] if any(own) else [],
                {key: [list(uv) for face, each in zip(faces, extras) for uv in each.get(key, [[0, 0]] * len(face))] for key in keys}, space['warnings'])

    def both(self, held, materials, named=False):
        whole, by_polygon = self.whole(held, materials), self.by_polygon(held, materials)
        # (A named map with gaps is put together whole by the adapter alone.)
        if whole is not None or not named or rows._native() is not None:
            self.assertEqual(whole, by_polygon)
        return by_polygon

    def expected(self, *polygons):
        return [[float(c) for c in uv] for polygon in polygons for uv in polygon or [(0, 0)] * 4]

    def test_the_testers_metal_beside_an_empty_texture_map(self):
        own, sets, said = self.both(mesh({'Texture': [None] * 3, 'UVMap': [uvs(2)] * 3}), {'metal': brushed(), '': {}})
        self.assertEqual(list(sets.values()), [self.expected(uvs(2), uvs(2), uvs(2))])
        # Its brushing runs along the same UVs: the mesh's own, which MoonRay takes the direction from.
        self.assertEqual(own, sets[next(iter(sets))])
        self.assertEqual(said, [])

    def test_polygons_without_uvs_render_with_a_notice(self):
        own, sets, said = self.both(mesh({'Texture': [uvs(1), None, None]}), {'metal': brushed(), '': {}})
        self.assertEqual(list(sets.values()), [self.expected(uvs(1), None, None)])
        self.assertEqual(own, self.expected(uvs(1), None, None))
        self.assertEqual(said, ['Mesh Ring has no UVs on some polygons, which the First UV map of material metal needs: its images '
                                'are one flat colour there. Give those polygons UVs.'])

    def test_a_mesh_without_uvs_renders_with_a_notice(self):
        own, sets, said = self.both(mesh({}), {'metal': brushed(), '': {}})
        self.assertEqual((own, list(sets.values()), len(said)), ([], [self.expected(None, None, None)], 1))

    def test_a_material_that_reads_no_uvs_says_nothing(self):
        own, sets, said = self.both(mesh({'Texture': [uvs(1), None, None]}), {'metal': {}, '': {}})
        self.assertEqual((sets, said), ({}, []))

    def test_only_the_materials_that_read_them_are_told_of(self):
        # The paint has no UVs and no picture; the metal has both.
        _, sets, said = self.both(mesh({'Texture': [uvs(1), uvs(1), None]}, tags=(0, 0, 1)), {'metal': brushed(), 'paint': {}, '': {}})
        self.assertEqual((list(sets.values()), said), ([self.expected(uvs(1), uvs(1), None)], []))

    def test_a_named_map_as_before(self):
        held = mesh({'Texture': [None] * 3, 'UVMap': [uvs(2), uvs(2), None]})
        _, sets, said = self.both(held, {'metal': brushed('UVMap'), '': {}}, named=True)
        self.assertEqual(list(sets.values()), [self.expected(uvs(2), uvs(2), None)])
        self.assertEqual(len(said), 1)
        self.assertIn('Mesh Ring has no UV values in map UVMap on some polygons, which material metal reads', said[0])

    def test_a_part_of_a_mesh_chooses_the_same(self):
        if rows._native() is None:
            self.skipTest('the geometry adapter is not here')
        held = mesh({'Atlas': [uvs(1), uvs(1), None], 'UVMap': [uvs(2)] * 3}, tags=(0, 0, 1))
        for faces, by in (([0, 1], 1), ([2], 2)):
            values, valid = mesh_reader.Part(held, faces).first_uvs()
            self.assertEqual(([list(uv) for uv in values], valid), (self.expected(*[uvs(by)] * len(faces)), b'\1' * len(faces)))


class Evaluated(unittest.TestCase):
    """Surfaces: Modo evaluated geometry. A polygon without a map comes with 0 at its corners."""

    def meshes(self, names, sets, material, warnings, corner=True):
        points = [[x, y, 0] for x in range(3) for y in range(2)]
        faces = [[0, 2, 1], [2, 4, 3]]
        if not corner:
            sets = [[held[[c for face in faces for c in face].index(i)] if i in (0, 1, 2, 3, 4) else [0, 0] for i in range(6)] for held in sets]
        segment = {'vertices': points, 'faces': faces, 'face_varying': corner, 'normals': [], 'uv_sets': sets}
        data = {'prototypes': {'1': {'features': [{'type': 0x54585556, 'name': name} for name in names], 'segments': [segment]}},
                'surfaces': [{'source_id': 1, 'source_item': 'ring', 'material': 'metal', 'layers': [], 'visibility': [True] * 6,
                              'matrix': rdla.IDENTITY, 'instance_index': 0}]}
        return evaluated.meshes(data, {'metal': material}, warnings)

    NONE = [[0, 0]] * 3

    @staticmethod
    def triangle(by):
        return [[by, 0], [by + 1, 0], [by, 1]]

    def test_the_map_with_uvs(self):
        for corner in (True, False):
            warnings = []
            full = self.triangle(2) + [[3, 0], [4, 0], [3, 1]]
            held, = self.meshes(['Texture', 'UVMap'], [self.NONE * 2, full], brushed(), warnings, corner)
            self.assertEqual([list(uv) for uv in next(iter(held['uv_sets'].values()))], full)
            self.assertEqual([list(uv) for uv in held['uvs']], full)
            self.assertEqual(warnings, [])

    def test_the_first_by_name_of_two_full_ones(self):
        held, = self.meshes(['Unwrap', 'Atlas'], [self.triangle(5) * 2, self.triangle(1) * 2], brushed(), [])
        self.assertEqual(list(next(iter(held['uv_sets'].values()))[0]), [1, 0])

    def test_parts_each_with_its_own(self):
        held, = self.meshes(['Body', 'Wheel'], [self.triangle(1) + self.NONE, self.NONE + self.triangle(2)], brushed(), [])
        self.assertEqual([list(uv) for uv in next(iter(held['uv_sets'].values()))], self.triangle(1) + self.triangle(2))

    def test_the_adapter_tells_as_python_does(self):
        # Which polygons a map covers, asked of the adapter in one call for a mesh (rows.worn), else told a polygon at a time.
        faces = rows.Faces(array('i', range(11)), array('i', [3, 5, 3]), 'faces')
        middle = rows.Rows(array('f', [0] * 6 + [0] * 8 + [.5, 0] + [0] * 6), 2, 'middle')
        others = rows.Rows(array('f', [1] * 6 + [0] * 10 + [0, 0, 0, 0, -0.0, 0]), 2, 'others')
        chosen = []
        for told in (rows.worn, lambda *_: None):
            with patch.object(rows, 'worn', told), patch.object(evaluated, '_DERIVED_NOW', {}), patch.object(evaluated, '_DERIVED_BEFORE', {}):
                held = evaluated._first_uvs(['Middle', 'Others'], [middle, others], faces, list(range(11)), True)
                chosen.append([list(uv) for uv in held])
        self.assertEqual(chosen[0], chosen[1])
        self.assertEqual(chosen[0], [[1, 1]] * 3 + [[0, 0]] * 4 + [[.5, 0]] + [[0, 0]] * 3)
        if rows.worn(middle, 2, faces.counts) is None:
            self.skipTest('Requires a geometry adapter with MR_worn')
        self.assertEqual(rows.worn(middle, 2, faces.counts), b'\0\1\0')
        self.assertEqual(rows.worn(others, 2, faces.counts), b'\1\0\1')
        self.assertIsNone(rows.worn(others, 2, array('i', [3, 5, 4])))
        self.assertIsNone(rows.worn(others, 2, [3, 5, 3]))

    def test_none_at_all_goes_on_with_a_notice(self):
        for name, says in (('', 'which the First UV map of material metal needs'), ('Unwrap', 'has no UV map Unwrap, which material metal reads')):
            warnings = []
            held, = self.meshes([], [], brushed(name), warnings)
            self.assertEqual((held['uvs'], held['uv_sets']), ([], {}))
            self.assertEqual(len(warnings), 1)
            self.assertIn(says, warnings[0])


if __name__ == '__main__':
    unittest.main()

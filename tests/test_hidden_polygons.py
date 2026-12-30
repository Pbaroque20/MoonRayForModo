# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Polygons hidden in Modo (H, or Render Hide Selected) are not rendered, as in Modo's own renderer (the user, 2026-12-29). They stay
in their mesh, since Modo smooths and subdivides what stands beside them as if they were there, under a tag of their own
(face_tags.HIDDEN), and whatever goes by the faces of a mesh leaves them out."""
import struct
import sys
import types
import unittest
from array import array
from pathlib import Path
from unittest import mock

for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'kit/MoonRayForModo/python')]
import check_moonlightipr_session as fixture  # noqa: E402
from moonray_modo import (cryptomatte, dielectrics, extra_geometry, face_tags, facts, focus, moonlightipr_materials, moonlightipr_scene, options, rdla,  # noqa: E402
                          rows, selection_outline)

OUT = face_tags.HIDDEN
I = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
CAMERA = {'matrix': I[:12] + [0, 0, 6, 1], 'film_mm': 36.0, 'focal_mm': 50.0}


def strip(tags, **more):
    """A row of squares facing the camera, one unit each, the row's middle before it."""
    count = len(tags)
    points = [(x - count / 2, y, 0.0) for x in range(count + 1) for y in (-.5, .5)]
    return dict({'name': 'strip', 'identity': 'strip', 'matrix': I, 'material': '', 'face_materials': list(tags),
                 'vertices': rows.Rows(array('f', [v for p in points for v in p]), 3, None),
                 'faces': rows.Faces(array('i', [i for n in range(count) for i in (2 * n, 2 * n + 2, 2 * n + 3, 2 * n + 1)]), array('i', [4] * count), None)}, **more)


class Tags(unittest.TestCase):
    def test_rows_of_faces_are_put_behind_a_tag(self):
        tags = ['a', 'a', 'b', 'b', 'c']
        self.assertEqual(face_tags.hide(tags, array('i', [1, 2])), ['a', OUT + 'a', OUT + 'b', 'b', 'c'])
        self.assertIs(face_tags.hide(tags, array('i')), tags)
        self.assertIsNone(face_tags.hide(tags, array('i', [0, 5])))

    def test_among_faces_of_which_the_mesh_holds_some(self):
        # (Its subdivision surfaces are a mesh of their own: the rows count all of an item's faces.)
        self.assertEqual(face_tags.hide(['a', 'b', 'c'], array('i', [3, 2]), [0, 3, 7]), ['a', OUT + 'b', 'c'])
        tags = ['a', 'b', 'c']
        self.assertIs(face_tags.hide(tags, array('i', [4, 2]), [0, 3, 7]), tags)
        self.assertIsNone(face_tags.hide(['b'], array('i', [3, 2]), [3]))

    def test_they_are_worn_by_nothing(self):
        mesh = strip(['a', OUT + 'b', 'c'])
        self.assertEqual(face_tags.worn(mesh), {'a', 'c'})
        self.assertEqual(face_tags.gone(mesh), b'\0\1\0')
        self.assertIsNone(face_tags.gone(strip(['a', 'b'])))
        self.assertIsNone(face_tags.gone({'material': 'a'}))
        self.assertEqual((face_tags.shown(mesh), face_tags.shown(strip(['a', 'b']))), (2, 2))
        self.assertEqual((face_tags.own(OUT + 'b'), face_tags.own('a'), face_tags.own('')), ('b', 'a', ''))
        self.assertEqual(face_tags.first(strip([OUT + 'a', '', 'c'])), 'c')
        self.assertIsNone(face_tags.first(strip([OUT + 'a'])))

    def test_a_mesh_given_one_material_keeps_them_out(self):
        mesh = strip(['a', OUT + 'b', 'c'])
        face_tags.dress(mesh, 'plate')
        self.assertEqual((mesh['material'], mesh['face_materials']), ('plate', ['plate', OUT + 'plate', 'plate']))
        mesh = strip(['a', 'b'])
        face_tags.dress(mesh, 'plate')
        self.assertEqual((mesh['material'], 'face_materials' in mesh), ('plate', False))

    def test_the_faces_of_each_material(self):
        for native in (True, False):
            with mock.patch.object(face_tags, 'parts', face_tags.parts if native else lambda *asked: None):
                found = rdla._parts_of(['a', OUT + 'a', OUT + 'b', 'x', 'a'], {'a': {}, 'b': {}})
                self.assertEqual({tag: list(faces) for tag, faces in found.items()}, {'a': [0, 4], OUT: [1, 2], '': [3]})


class Written(unittest.TestCase):
    def scene(self):
        scene = fixture.snapshot()
        cube = next(mesh for mesh in scene['meshes'] if mesh['identity'] == 'cube')
        cube['face_materials'] = face_tags.hide(list(cube['face_materials']), array('i', [1, 2]))
        return scene

    def test_a_renderer_is_told_of_no_material_for_them(self):
        scene = self.scene()
        text = rdla.scene_text(scene, 64, 36, 1, 0.15, None)
        # The part of theirs is listed, in the mesh with all its faces, and given to nothing.
        self.assertIn('["part_face_count_list"] = {3, 2, 1}', text)
        self.assertIn('["part_face_indices"] = {0, 4, 5, 1, 2, 3}', text)
        given = [line.strip() for line in text.splitlines() if line.strip().startswith('assign(geometry, "part')]
        self.assertEqual(given, ['assign(geometry, "part0", "blue", "cube")', 'assign(geometry, "part2", "red", "cube")'])
        self.assertNotIn(OUT, text)

    def test_a_volumes_part_goes_alone_where_the_rest_is_hidden(self):
        mesh = strip(['fog', OUT + 'body', 'fog'])
        cut = rdla.apart([mesh], {'fog'})
        self.assertEqual([(piece['material'], len(piece['faces']), piece.get('face_materials')) for piece in cut], [('fog', 2, None)])
        cut = rdla.apart([strip(['fog', OUT + 'body', 'body'])], {'fog'})
        self.assertEqual([len(piece['faces']) for piece in cut], [2, 1])
        self.assertEqual(cut[0]['face_materials'], [OUT + 'body', 'body'])

    def test_their_mattes_are_named_and_not_listed(self):
        mesh = strip(['a', OUT + 'b', 'c'])
        self.assertEqual(cryptomatte.labels(mesh, 'material', {}), ['a', 'b', 'c'])
        shown = strip(['a', 'b', 'c'])
        self.assertEqual(cryptomatte.ids(mesh, 'material', {}), cryptomatte.ids(shown, 'material', {}))
        self.assertEqual([entry[2] for entry in cryptomatte.distinct(mesh, 'material', {}, False)], ['a', 'c'])


class Priority(unittest.TestCase):
    def mesh(self, tags):
        return strip(tags, material_smoothing={tag: angle for tag, angle in zip(dict.fromkeys(tags), (10.0, 20.0))},
                     geometry_settings=options.object_values({'dielectric_priority': 2}))

    def test_each_material_keeps_its_smoothing_angle(self):
        scene = {'meshes': [self.mesh(['glass', 'body', 'glass'])], 'materials': {'glass': {}, 'body': {}}}
        dielectrics.apply(scene, [])
        mesh = scene['meshes'][0]
        self.assertEqual(mesh['face_materials'], ['glass|priority2', 'body|priority2', 'glass|priority2'])
        self.assertEqual(mesh['material_smoothing'], {'glass|priority2': 10.0, 'body|priority2': 20.0})

    def test_what_is_hidden_stays_so(self):
        scene = {'meshes': [self.mesh(['glass', OUT + 'body'])], 'materials': {'glass': {}, 'body': {}}}
        dielectrics.apply(scene, [])
        mesh = scene['meshes'][0]
        self.assertEqual(mesh['face_materials'], ['glass|priority2', OUT + 'body'])
        self.assertEqual(mesh['material_smoothing'], {'glass|priority2': 10.0, OUT + 'body': 20.0})


class Curves(unittest.TestCase):
    """Modo draws no hidden curve, and no fur follows a hidden guide."""
    LINES = [('LINE', 0), ('FACE', 0), ('LINE', 1), ('LINE', 0)]      # each polygon's kind, and whether it is hidden

    def read(self, call):
        lines = self.LINES

        class Polygons:
            at = None
            def SelectByIndex(self, index): self.at = index
            def Type(self): return lines[self.at][0]
            def VertexCount(self): return 2
            def VertexByIndex(self, corner): return 2 * self.at + corner
            def TestMarks(self, marks): return lines[self.at][1]

        class Points:
            def Select(self, point): self.point = point
            def Pos(self): return (float(self.point), 0.0, 0.0)
        mesh = types.SimpleNamespace(PolygonCount=lambda: len(lines))
        service = types.SimpleNamespace(ModeCompose=lambda on, off: 1)
        lx = types.SimpleNamespace(object=types.SimpleNamespace(StringTag=lambda polygons: types.SimpleNamespace(Get=lambda code: None)),
                                   service=types.SimpleNamespace(Mesh=lambda: service), symbol=types.SimpleNamespace(i_POLYTAG_MATERIAL=1))
        utils = types.SimpleNamespace(decodeID4=lambda kind: kind, lxID4=lambda name: name)
        with mock.patch.dict(sys.modules, {'lx': lx, 'lxu': types.SimpleNamespace(utils=utils), 'lxu.utils': utils}):
            return call(mesh, Polygons(), Points())

    def test_a_hidden_line_is_no_strand(self):
        found = self.read(lambda mesh, polygons, points: extra_geometry.polylines(mesh, polygons, points, None, None))
        self.assertEqual([strand[0][0] for strand, _, _ in found], [0.0, 6.0])


class Told(unittest.TestCase):
    def test_diagnostics_count_what_is_rendered(self):
        render = options.render_values({})
        told = [facts._geometry({'meshes': [strip(tags)]}, {}, render) for tags in (['a', 'a', 'a'], ['a', OUT + 'a', 'a'])]
        self.assertEqual([(each['polygons'], each['triangles']) for each in told], [(3, 6), (2, 4)])

    def test_a_click_goes_through_them(self):
        far = strip(['wall'] * 9, name='wall', identity='wall', matrix=I[:12] + [0, 0, -1, 1])
        scene = {'camera': CAMERA, 'width': 640, 'height': 360, 'meshes': [strip(['a', OUT + 'b', 'c']), far]}
        for native in (True, False):
            with mock.patch.object(focus, '_by_adapter', focus._by_adapter if native else lambda *asked: None):
                self.assertEqual(focus.hit(scene, .5, .5)[1]['name'], 'wall')
                self.assertEqual(focus.hit(scene, .33, .5)[1]['name'], 'strip')

    def test_the_outline_borders_what_is_rendered(self):
        near = dict(CAMERA, focal_mm=60.0)
        view = lambda tags: {'camera': near, 'width': 160, 'height': 90, 'meshes': [strip(tags)]}
        spread = []
        for tags in (['a', 'a', 'a'], [OUT + 'a', 'a', 'a']):
            scene = view(tags)
            seen = selection_outline.screen_mesh(scene, scene['meshes'][0], 0, (160, 90))
            spread.append(len(seen[1]) if isinstance(seen, tuple) else len(seen))
            drawn = selection_outline.pixels(scene, scene['meshes'][0], 0, (160, 90))
            if drawn is None:
                continue
            held = memoryview(bytes(drawn)).cast('I')
            spread.append(min(x for x in range(160) if any(held[y * 160 + x] for y in range(90))))
        self.assertEqual((spread[0], spread[len(spread) // 2]), (3, 2))
        if len(spread) == 4:
            self.assertGreater(spread[3], spread[1] + 20)


class MoonLightIPR(unittest.TestCase):
    """The faces go with their mesh, in a material that every ray passes by (MATERIAL_ABSENT)."""
    def flags(self, materials, tag):
        compiler = moonlightipr_materials.Compiler(None, 0, None)
        record = compiler.material(materials[tag], tag)
        return struct.unpack_from('<I', record, 46 * 4)[0], len(compiler.layers)

    def test_their_materials_once_more_and_marked(self):
        materials = {'': {'color': [.5] * 3}, 'a': {'color': [1, 0, 0]}, 'b': {'color': [0, 1, 0]}}
        made = moonlightipr_scene.absent([strip(['a', OUT + 'a', OUT + 'x']), {'material': 'b'}], materials)
        self.assertEqual(set(made), {'', 'a', 'b', OUT + 'a', OUT + 'x'})
        self.assertTrue(self.flags(made, OUT + 'a')[0] & moonlightipr_materials.MATERIAL_ABSENT)
        self.assertFalse(self.flags(made, 'a')[0] & moonlightipr_materials.MATERIAL_ABSENT)
        self.assertIs(moonlightipr_scene.absent([strip(['a', 'b'])], materials), materials)

    def test_none_of_their_pictures_is_read(self):
        row = {'kind': 'constant', 'value': [.2] * 3, 'effect': 'diffCol', 'blend': 'normal', 'opacity': 1.0, 'identity': 'r'}
        held = {'color': [1, 0, 0], 'layers': [row, dict(row, blend='multiply', kind='image', path='nowhere.png', identity='i')]}
        with mock.patch.object(moonlightipr_materials.Compiler, 'texture', side_effect=AssertionError('a picture read'), create=True):
            self.assertEqual(self.flags({OUT + 'a': dict(held, _absent=True)}, OUT + 'a')[1], 0)

    def test_the_scene_gives_each_face_its_own(self):
        scene = fixture.snapshot()
        cube = next(mesh for mesh in scene['meshes'] if mesh['identity'] == 'cube')
        moonlightipr_scene.pack(scene, 64, 36)
        before = dict(moonlightipr_scene._packed)
        cube['face_materials'] = face_tags.hide(list(cube['face_materials']), array('i', [1, 2]))
        moonlightipr_scene.pack(scene, 64, 36)
        made = [held for key, held in moonlightipr_scene._packed.items() if key not in before]
        # Its twelve triangles all go, those of the two hidden faces in materials of their own.
        self.assertEqual(sorted(struct.unpack_from('<2I', held[2])[1] for held in made)[0], 12)
        names = sorted(['', 'red', 'gold', 'blue', OUT + 'blue', OUT + 'red'])
        cube_made = next(held for held in made if struct.unpack_from('<2I', held[2]) == (8, 12))
        ids = struct.unpack_from('<12I', cube_made[2], 8 + 8 * 12 + 12 * 12)
        self.assertEqual([names[i] for i in ids[::2]], ['blue', OUT + 'blue', OUT + 'red', 'red', 'blue', 'blue'])

    def test_a_mesh_light_shines_without_them(self):
        plain = lambda mesh: dict(mesh, vertices=list(map(list, mesh['vertices'])), faces=list(map(list, mesh['faces'])))
        lit = moonlightipr_scene.emitter(plain(strip(['a', 'a', 'a'])), {}, [])
        less = moonlightipr_scene.emitter(plain(strip(['a', OUT + 'a', 'a'])), {}, [])
        self.assertEqual(len(lit) - len(less), 2 * 9 * 4)

    def test_links_go_by_what_is_rendered(self):
        self.assertEqual(face_tags.rendered(strip([OUT + 'a', 'c', 'b'])), ('c', 'b'))
        self.assertEqual(face_tags.rendered({'material': 'a'}), ('a',))


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Render booleans (render_booleans.py, booleans/sdf_booleans.h): what the kit places and describes, that every
engine is wired to the same description, and a primitive's exact cut faces (sdf_bake.exe cap, where it is built)."""
import math
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import render_booleans  # noqa: E402

BAKER = ROOT / 'build/native-avx/bin/sdf_bake.exe'


def no_baker():
    raise ValueError('no sdf_bake.exe here')


def setUpModule():
    # The cases below as a runtime without sdf_bake.exe's cap has them (the whole surface, kept by the field), unless
    # one says otherwise.
    global _patch
    _patch = mock.patch.object(render_booleans, 'baker', no_baker)
    _patch.start()


def tearDownModule():
    _patch.stop()


def cube_mesh(identity='cube', at=(0.0, 0.0, 0.0)):
    v = [(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    f = [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]
    return {'name': identity, 'identity': identity, 'vertices': v, 'faces': f, 'material': 'blue',
            'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, at[0], at[1], at[2], 1]}


def cutter(at, hollow=False, shape=0):
    return {'identity': 'b', 'name': 'Boolean', 'shape': shape, 'radius': 0.5, 'height': 1.0, 'local_shader': False,
            'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, at[0], at[1], at[2], 1], 'hollow': hollow}


class Placing(unittest.TestCase):
    def setUp(self):
        render_booleans._SLOTS.clear()

    def test_a_cutter_cuts_what_it_overlaps_and_adds_its_face(self):
        scene = {'meshes': [cube_mesh(), cube_mesh('far', (10, 0, 0))], 'render_booleans': [cutter((1, 1, 1))]}
        render_booleans.place(scene, [])
        c = scene['render_booleans'][0]
        self.assertEqual(c['cuts'], ['cube'])
        self.assertEqual([f[1] for f in c['faces']], ['cube'])
        face = [m for m in scene['meshes'] if m.get('boolean_face')]
        self.assertEqual(len(face), 1)
        self.assertEqual(face[0]['material'], 'blue')

    def test_surface_clipping_off_leaves_a_mesh_whole(self):
        # The user, 2026-12-10: "enable surface clipping" support. Modo's material Clipping section, on by default:
        # off, Render Booleans leave what wears it whole; the topmost stacked material decides.
        def scene_with(materials):
            return {'meshes': [cube_mesh(), dict(cube_mesh('kept', (0.5, 0, 0)), material='red')], 'materials': materials,
                    'render_booleans': [cutter((1, 1, 1))]}
        scene = scene_with({'blue': {}, 'red': {'surface_clipping': False}})
        render_booleans.place(scene, [])
        self.assertEqual(scene['render_booleans'][0]['cuts'], ['cube'])
        self.assertEqual(len([m for m in scene['meshes'] if m.get('boolean_face')]), 1)
        stacked = scene_with({'blue': {}, 'red': {'material_stack': [{'surface_clipping': True}, {'surface_clipping': False}]}})
        render_booleans.place(stacked, [])
        self.assertEqual(stacked['render_booleans'][0]['cuts'], ['cube'])
        # A mesh wearing both: cut whole (per mesh), and said.
        mixed = scene_with({'blue': {}, 'red': {'surface_clipping': False}})
        mixed['meshes'][1]['face_materials'] = ['red', 'blue', 'red', 'red', 'red', 'red']
        warnings = []
        render_booleans.place(mixed, warnings)
        self.assertEqual(mixed['render_booleans'][0]['cuts'], ['cube', 'kept'])
        self.assertTrue(any('Enable Surface Clipping' in w for w in warnings))
        # No materials known (older scenes): cut, as before.
        plain = scene_with({})
        render_booleans.place(plain, [])
        self.assertEqual(plain['render_booleans'][0]['cuts'], ['cube', 'kept'])

    def test_local_shader_faces_wear_the_booleans_own_material(self):
        # Local Shader: the material of the group masked to the Render Boolean item (capture's local_material).
        held = dict(cutter((1, 1, 1)), local_shader=True, face_material='renderbool|b')
        scene = {'meshes': [cube_mesh()], 'render_booleans': [held]}
        render_booleans.place(scene, [])
        face = [m for m in scene['meshes'] if m.get('boolean_face')]
        self.assertEqual(face[0]['material'], 'renderbool|b')
        self.assertEqual(set(face[0]['face_materials']), {'renderbool|b'})

    def test_use_surface_is_found_where_modo_links_it(self):
        # Measured in Modo (tools/probe_cl_render_boolean_surface.py): volume.surf links the boolean to its mesh through
        # the graph 'volumeSurf'.
        self.assertEqual(render_booleans.SURFACE_GRAPHS, ('volumeSurf',))
        # With Local Shader, a Use Surface cut wears the surface mesh's own material (Modo's help).
        held = dict(cutter((1, 1, 1)), local_shader=True, shape=render_booleans.MESH_GRID, surface='blade')
        scene = {'meshes': [cube_mesh(), dict(cube_mesh('blade'), material='steel')]}
        self.assertEqual(render_booleans.surface_material(scene, held), 'steel')
        self.assertIsNone(render_booleans.surface_material(scene, dict(held, local_shader=False)))

    def test_a_use_surface_cutter_is_found_by_its_item_whatever_its_parts_are_called(self):
        # Read from Modo a mesh's identity is item|...: mesh039|False|, or one part a material (mesh039|evaluated_...).
        # Looked up by the whole identity the cutter found no surface: it cut nothing, its own mesh stayed in the render,
        # and a pick in its hole selected it (tools/probe_cl_boolean_pick.py; the user, 2026-12-18).
        blade_a = dict(cube_mesh('blade|evaluated_material_0|0', (1, 1, 1)), name='Blade', vertices=[(x * 0.4, y * 0.4, z * 0.4)
                       for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)])
        blade_b = dict(blade_a, identity='blade|evaluated_material_1|0')
        held = dict(cutter((0, 0, 0)), shape=render_booleans.MESH_GRID, surface='blade', remove_surface=True)
        scene = {'meshes': [cube_mesh('cube|False|'), blade_a, blade_b], 'render_booleans': [held]}
        warnings = []
        render_booleans.place(scene, warnings)
        self.assertEqual(warnings, [])
        self.assertEqual(held['cuts'], ['cube|False|'])
        # Both parts are the cutter's surface (their points together), and both are taken out of the render.
        self.assertEqual(len(held['surface_mesh'][0]), 16)
        self.assertEqual(len(held['surface_mesh'][1]), 12)
        names = [m['identity'] for m in scene['meshes']]
        self.assertNotIn('blade|evaluated_material_0|0', names)
        self.assertNotIn('blade|evaluated_material_1|0', names)
        self.assertIn('cube|False|', names)

    def test_hollow_cuts_with_no_face(self):
        scene = {'meshes': [cube_mesh()], 'render_booleans': [cutter((1, 1, 1), hollow=True)]}
        render_booleans.place(scene, [])
        self.assertEqual(scene['render_booleans'][0]['cuts'], ['cube'])
        self.assertFalse([m for m in scene['meshes'] if m.get('boolean_face')])

    def test_description_lists_cutters_before_what_names_them(self):
        scene = {'meshes': [cube_mesh()], 'render_booleans': [cutter((1, 1, 1), hollow=True)]}
        render_booleans.place(scene, [])
        text = render_booleans.description(scene, {'cube': ['/modo/mesh/0']})
        lines = [line.split('\t') for line in text.splitlines()]
        self.assertEqual(lines[0][0], 'cutter')
        self.assertEqual(len(lines[0]), 17)
        self.assertEqual(lines[1], ['cut', 'c0', '/modo/mesh/0'])
        # World to cutter space: the sphere at (1, 1, 1) is the origin of its own.
        rows = [float(v) for v in lines[0][5:17]]
        self.assertEqual([rows[3], rows[7], rows[11]], [-1.0, -1.0, -1.0])

    def test_nothing_to_cut_writes_nothing(self):
        scene = {'meshes': [cube_mesh()], 'render_booleans': [cutter((9, 9, 9))]}
        render_booleans.place(scene, [])
        self.assertIsNone(render_booleans.description(scene, {'cube': ['/modo/mesh/0']}))


def I_AT(x, y, z):
    return [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, z, 1]


def box_mesh(identity, lo, hi):
    v = [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
    return dict(cube_mesh(identity), vertices=v, matrix=[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])


def tube_mesh(identity='tube', outer=1.0, wall=0.02, half=1.0):
    """A closed square tube along Z: its walls wall thick."""
    inner = outer - wall
    corners = [(1, 1), (-1, 1), (-1, -1), (1, -1)]
    v = [(s * x, s * y, z) for z in (-half, half) for s in (outer, inner) for x, y in corners]
    o0, i0, o1, i1 = 0, 4, 8, 12  # outer and inner squares at either end
    f = []
    for k in range(4):
        n = (k + 1) % 4
        f += [[o0 + k, o0 + n, o1 + n, o1 + k], [i0 + k, i1 + k, i1 + n, i0 + n],
              [o0 + k, i0 + k, i0 + n, o0 + n], [o1 + k, o1 + n, i1 + n, i1 + k]]
    return dict(cube_mesh(identity), vertices=v, faces=f, matrix=[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])


def area_and_normals(mesh):
    total, normals = 0.0, []
    for t in mesh['faces']:
        a, b, c = (mesh['vertices'][i] for i in t)
        e, f = [b[k] - a[k] for k in range(3)], [c[k] - a[k] for k in range(3)]
        n = (e[1] * f[2] - e[2] * f[1], e[2] * f[0] - e[0] * f[2], e[0] * f[1] - e[1] * f[0])
        total += 0.5 * math.sqrt(sum(x * x for x in n))
        normals.append((n, tuple(sum(p[k] for p in (a, b, c)) / 3 for k in range(3))))
    return total, normals


@unittest.skipUnless(BAKER.is_file(), 'sdf_bake.exe is not built (tools/build_sdf_bake.py)')
class ExactCap(unittest.TestCase):
    """A user, 2026-12-13: "when using RenderBooleans, it looks like the cutted surfaces were SubDed". A primitive's
    cut face is the exact part of its surface inside the mesh, not its whole surface kept by a grid of the mesh's
    field (whose cells rounded corners and thin walls)."""

    def setUp(self):
        render_booleans._KEPT.clear()
        render_booleans._SLOTS.clear()
        self.folder = Path(tempfile.mkdtemp())
        for name, value in (('baker', lambda: BAKER), ('cache', lambda: self.folder)):
            patch = mock.patch.object(render_booleans, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.addCleanup(render_booleans.stop_server)

    def face(self, meshes, *cutters):
        scene = {'meshes': meshes, 'render_booleans': list(cutters)}
        render_booleans.place(scene, [])
        return scene, [m for m in scene['meshes'] if m.get('boolean_face')]

    def test_a_cube_at_a_corner_leaves_three_squares_facing_into_it(self):
        _, faces = self.face([cube_mesh()], dict(cutter((1, 1, 1), shape=1), radius=1.0))
        self.assertEqual(len(faces), 1)
        self.assertTrue(faces[0]['boolean_exact'])
        self.assertEqual((faces[0]['normals'], faces[0]['smooth']), ([], False))
        total, normals = area_and_normals(faces[0])
        self.assertAlmostEqual(total, 3.0, places=5)
        for n, at in normals:
            self.assertGreater(sum(n[k] * (1 - at[k]) for k in range(3)), 0)

    def test_a_thin_wall_is_cut_to_its_own_thickness(self):
        # A cutter ten times the part: the grid's cells were three times the wall's thickness.
        _, faces = self.face([tube_mesh()], dict(cutter((5, 0, 0), shape=1), radius=5.0))
        total, _ = area_and_normals(faces[0])
        self.assertAlmostEqual(total, 2 * 0.02 * 2.0, places=6)
        self.assertTrue(all(abs(abs(p[1]) - 0.99) <= 0.01 + 1e-6 and abs(p[0]) < 1e-6 for p in faces[0]['vertices']))

    def test_a_cylinder_drills_a_slab_with_round_normals(self):
        slab = box_mesh('slab', (-2, -0.05, -2), (2, 0.05, 2))
        _, faces = self.face([slab], dict(cutter((0, 0, 0), shape=2), radius=0.5, height=4.0))
        total, _ = area_and_normals(faces[0])
        self.assertAlmostEqual(total, 96 * 2 * 0.5 * math.sin(math.pi / 96) * 0.1, places=6)
        self.assertTrue(faces[0]['smooth'])
        corners = [faces[0]['vertices'][i] for t in faces[0]['faces'] for i in t]
        self.assertEqual(len(faces[0]['normals']), len(corners))
        for n, p in zip(faces[0]['normals'], corners):
            rho = math.hypot(p[0], p[2])
            self.assertGreater(-(n[0] * p[0] + n[2] * p[2]) / rho, 0.9999)

    def test_a_sphere_at_a_corner_leaves_an_eighth_of_itself(self):
        _, faces = self.face([cube_mesh()], dict(cutter((1, 1, 1), shape=0), radius=1.0))
        total, _ = area_and_normals(faces[0])
        self.assertAlmostEqual(total / (math.pi / 2), 1.0, delta=0.002)

    def test_a_mesh_inside_the_cutter_has_no_face(self):
        scene, faces = self.face([cube_mesh()], dict(cutter((0, 0, 0)), radius=5.0))
        self.assertEqual(scene['render_booleans'][0]['cuts'], ['cube'])
        self.assertEqual(faces, [])

    def test_an_exact_face_has_no_field_and_is_cut_by_the_others(self):
        first, second = dict(cutter((1, 1, 1), shape=1), radius=1.0), dict(cutter((-1, -1, -1)), identity='b2')
        scene, faces = self.face([cube_mesh()], first, second)
        names = {'cube': ['/modo/mesh/0']}
        names.update({f['identity']: ['/modo/face/%d' % k] for k, f in enumerate(faces)})
        lines = [line.split('\t') for line in render_booleans.description(scene, names).splitlines()]
        self.assertFalse([line for line in lines if line[0] == 'face'])
        self.assertIn(['cut', 'c1', '/modo/face/0'], lines)
        self.assertNotIn(['cut', 'c0', '/modo/face/0'], lines)
        self.assertEqual(list(self.folder.glob('*.msdf')), [])

    def test_a_mesh_cutters_field_covers_only_where_it_and_the_mesh_both_are(self):
        # A mesh cutter keeps the field; baked over the cutter's reach alone, a cutter ten times the part made its
        # cells ten times coarser on it.
        blade = box_mesh('blade', (0, -5, -5), (10, 5, 5))
        held = dict(cutter((0, 0, 0)), shape=render_booleans.MESH_GRID, surface='blade', remove_surface=True)
        scene, faces = self.face([cube_mesh(), blade], held)
        self.assertNotIn('boolean_exact', faces[0])
        render_booleans.description(scene, {'cube': ['/modo/mesh/0'], faces[0]['identity']: ['/modo/face/0']})
        import struct
        sizes = []
        for path in self.folder.glob('*.msdf'):
            data = path.read_bytes()
            n = struct.unpack_from('<3I', data, 5)
            to_grid = struct.unpack_from('<12f', data, 17)
            sizes.append([(n[k] - 1) / to_grid[k * 5] for k in range(3)])
        face_grid = min(sizes, key=lambda s: s[0])
        self.assertLess(max(face_grid), 2.2)

    def test_an_update_works_out_nothing_again_for_the_meshes_it_kept(self):
        # A tester, 2026-12-13: hiding a part took 40 s with Render Booleans, more or less instant without. An update
        # keeps the meshes it does not read again (the same lists): their bounds and cut faces are kept with them.
        kept, other = cube_mesh(), cube_mesh('other', (0.5, 0, 0))
        corner = dict(cutter((1, 1, 1), shape=1), radius=1.0)
        self.face([dict(kept), dict(other)], dict(corner))
        cuts, real = [], render_booleans.cut_face
        with mock.patch.object(render_booleans, 'cut_face', side_effect=lambda m, *a, **k: cuts.append(m['identity']) or real(m, *a, **k)), \
                mock.patch.object(render_booleans, 'world_mesh', side_effect=AssertionError('a mesh taken into world space')):
            _, faces = self.face([dict(kept)], dict(corner))  # 'other' hidden
            self.assertEqual((cuts, len(faces), len(faces[0]['faces']) > 0), ([], 1, True))
            # Read again (its own new lists), or cut by a cutter that moved: worked out again.
            again = dict(kept, vertices=list(kept['vertices']))
            self.face([again], dict(corner))
            self.assertEqual(cuts, ['cube'])
            moved = dict(corner, matrix=corner['matrix'][:12] + [0.9, 1, 1, 1])
            self.face([dict(again)], moved)
        self.assertEqual(cuts, ['cube', 'cube'])

    def test_a_moved_turned_and_mirrored_mesh_is_cut_where_it_stands(self):
        # The user, 2026-12-13: "cut in the mesh's own space". The running sdf_bake.exe holds the mesh in its own space
        # and reads it through its matrix (turned, scaled unevenly, mirrored, moved): the face as the mesh taken into
        # world space gives it.
        c, s = math.cos(0.7), math.sin(0.7)
        matrix = [c * 1.5, 0, -s * 1.5, 0, 0, 0.8, 0, 0, -s * 1.2, 0, -c * 1.2, 0, 0.3, -0.2, 0.4, 1]  # det < 0
        mesh = dict(tube_mesh(), matrix=matrix)
        knife = dict(cutter((0.9, 0.1, 0.2), shape=0), radius=0.9)
        _, faces = self.face([mesh], dict(knife))
        world = render_booleans.exact_cap(render_booleans.world_mesh(mesh)[0], mesh['faces'], dict(knife))
        self.assertTrue(faces[0]['boolean_exact'])
        served = area_and_normals(faces[0])[0]
        alone = area_and_normals({'vertices': world[0], 'faces': world[1]})[0]
        self.assertGreater(served, 0.1)
        self.assertAlmostEqual(served, alone, places=5)
        lo, hi = render_booleans.bounds(faces[0]['vertices'])
        wlo, whi = render_booleans.bounds(world[0])
        for k in range(3):
            self.assertAlmostEqual(lo[k], wlo[k], places=5)
            self.assertAlmostEqual(hi[k], whi[k], places=5)
        # Facing into the cutter, mirrored or not.
        centre = (0.9, 0.1, 0.2)
        for n, at in area_and_normals(faces[0])[1]:
            self.assertLess(sum(n[k] * (at[k] - centre[k]) for k in range(3)), 1e-9)

    def test_a_part_moved_is_cut_again_alone_and_never_sent_again(self):
        # A drag: the part's lists are the same, its matrix another. Only it is cut again, and the running sdf_bake.exe
        # is not sent it again (it holds it in its own space); a cutter moved cuts each mesh again, sending none.
        a, b = box_mesh('a', (-1, -1, -1), (0.1, 1, 1)), box_mesh('b', (0.3, -1, -1), (1.3, 1, 1))
        knife = dict(cutter((0.5, 1, 0), shape=1), radius=0.5)
        self.face([dict(a), dict(b)], dict(knife))
        cuts, sent = [], []
        real_cut, real_ask = render_booleans.cut_face, render_booleans._ask
        with mock.patch.object(render_booleans, 'cut_face', side_effect=lambda m, *x, **k: cuts.append(m['identity']) or real_cut(m, *x, **k)), \
                mock.patch.object(render_booleans, '_ask', side_effect=lambda code, p: sent.append(code) or real_ask(code, p)):
            _, faces = self.face([dict(a), dict(b, matrix=I_AT(0.1, 0, 0))], dict(knife))
            self.assertEqual((cuts, sent), (['b'], [b'CAP ']))
            self.assertAlmostEqual(max(p[0] for f in faces if f['boolean_owner'] == 'b' for p in f['vertices']), 1.0, places=6)
            self.face([dict(a), dict(b, matrix=I_AT(0.1, 0, 0))], dict(knife, matrix=I_AT(0.4, 1, 0)))
            # Both at once (test_cut_steps); by a sdf_bake.exe that cuts one at a time, one after another.
            self.assertIn((cuts, sent), ((['b'], [b'CAP ', b'CAPS']), (['b', 'a', 'b'], [b'CAP ', b'CAPS', b'CAP ', b'CAP '])))

    def test_what_a_drag_needs_is_made_ready_ahead(self):
        # A scene taken back from the Scene cache has lists of its own and its cut faces with it, and the running sdf_bake.exe none of its
        # parts: a drag's first step held Modo for 1.1 s (2026-12-31). Made ready on a thread, and nothing of the scene's places touched.
        a, b = box_mesh('a', (-1, -1, -1), (0.1, 1, 1)), box_mesh('b', (0.3, -1, -1), (1.3, 1, 1))
        knife = dict(cutter((0.5, 1, 0), shape=1), radius=0.5)
        result, _ = self.face([dict(a), dict(b)], dict(knife))
        scene = dict(result, meshes=[dict(mesh, vertices=list(mesh['vertices']), faces=list(mesh['faces'])) for mesh in result['meshes']])
        self.assertTrue(render_booleans.unready(scene))
        held, places = [dict(mesh) for mesh in scene['meshes']], list(render_booleans._SLOTS.items())
        render_booleans.make_ready(scene).join(60)
        self.assertEqual((scene['meshes'], list(render_booleans._SLOTS.items())), (held, places))
        self.assertFalse(render_booleans.unready(scene))
        self.assertIsNone(render_booleans.make_ready(scene))
        sent, real = [], render_booleans._ask
        with mock.patch.object(render_booleans, '_ask', side_effect=lambda code, p: sent.append(code) or real(code, p)):
            step = dict(scene)
            self.assertTrue(render_booleans.followed(step, {knife['identity']: I_AT(0.45, 1, 0)}))
        self.assertTrue(sent and set(sent) <= {b'CAPS', b'CAP '}, sent)      # (no part sent: LOAD)
        # One without a Render Boolean, or with a surface for one, asks for nothing.
        self.assertIsNone(render_booleans.make_ready(dict(scene, render_booleans=[])))
        self.assertIsNone(render_booleans.make_ready(dict(scene, render_booleans=[dict(scene['render_booleans'][0], shape=render_booleans.MESH_GRID)])))

    def test_the_running_cutters_normals_are_the_kits(self):
        # Worked out in sdf_bake.exe (the kit took 16 of a cutter move's 18 s doing it a corner at a time): the same as
        # the kit's own (exact_cap's, from a run of its own), a cone's tip included.
        slab = box_mesh('slab', (-2, -0.3, -2), (2, 0.3, 2))
        for shape, at, height in ((0, (0.3, 0.2, 0.1), 1.0), (2, (0.1, 0, 0.2), 4.0), (3, (0.2, 0.1, -0.1), 0.9)):
            knife = dict(cutter(at, shape=shape), radius=0.6, height=height)
            served = render_booleans.cut_face(dict(slab), dict(knife))
            alone = render_booleans.exact_cap(slab['vertices'], slab['faces'], dict(knife))
            self.assertEqual((served[0], served[1]), (alone[0], alone[1]), shape)
            self.assertEqual(len(served[2]), len(alone[2]))
            self.assertGreater(len(served[2]), 0)
            for a, b in zip(served[2], alone[2]):
                self.assertLess(max(abs(x - y) for x, y in zip(a, b)), 1e-5, (shape, a, b))

    def test_an_emptied_cut_face_keeps_its_place_seen_by_nothing(self):
        # The user, 2026-12-13: "do the incremental update for render booleans". A cut face that empties as its cutter
        # moves keeps its place in the scene (a placeholder seen by nothing, written with the same lines), so that the
        # move is a change to the scene a session takes, not a new scene (scene_delta).
        a, b = box_mesh('a', (-1, -1, -1), (0, 1, 1)), box_mesh('b', (0.5, -1, -1), (1.5, 1, 1))
        knife = dict(cutter((0.25, 1, 0), shape=0), radius=0.6)
        scene, faces = self.face([dict(a), dict(b)], dict(knife))
        self.assertEqual(sorted(f['boolean_owner'] for f in faces), ['a', 'b'])
        order = [m['identity'] for m in scene['meshes']]
        # Moved onto a alone: b's face empties.
        scene, faces = self.face([dict(a), dict(b)], dict(knife, matrix=I_AT(-0.5, 1, 0)))
        self.assertEqual([m['identity'] for m in scene['meshes']], order)
        empty = [f for f in faces if f.get('boolean_empty')]
        self.assertEqual([f['boolean_owner'] for f in empty], ['b'])
        self.assertEqual((empty[0]['visibility'], len(empty[0]['faces'])), ([False] * 6, 1))
        full = [f for f in faces if not f.get('boolean_empty')][0]
        self.assertEqual(full['visibility'], [True] * 6)
        # The same lines: its normals and smoothness as the face's (a sphere's: normals at each corner).
        self.assertEqual((bool(empty[0]['normals']), empty[0]['smooth']), (True, True))
        # Its part gone, its place goes with it.
        scene, faces = self.face([dict(a)], dict(knife, matrix=I_AT(-0.5, 1, 0)))
        self.assertEqual([f['boolean_owner'] for f in faces], ['a'])

    def test_the_scene_stays_what_the_preview_can_write_as_text(self):
        # The user, 2026-12-14: "Render unavailable: Object of type bytes is not JSON serializable", in MoonLightIPR and
        # XPU2: the cutter's shape for sdf_bake.exe was kept in its record, which the preview writes as text.
        # (Runs of numbers, as the meshes read from Modo have them, are told by their mark: scene_digest.)
        from moonray_modo import scene_digest
        for shape in (0, 1, 2):
            scene, faces = self.face([cube_mesh()], dict(cutter((1, 1, 1), shape=shape), radius=1.0))
            self.assertTrue(faces)
            scene_digest.digest(scene)
        with self.assertRaises(TypeError):
            scene_digest.digest(dict(scene, render_booleans=[{'shape': b'MPOL1'}]))

    def test_a_cutter_that_only_grazes_a_part_leaves_no_face(self):
        # A part whose side lies on the cutter's: slivers of no area alone, which sent XPU2's scene to MoonRay ("no
        # triangle of any area"). sdf_bake.exe leaves out every triangle of no area.
        _, faces = self.face([cube_mesh()], dict(cutter((2, 0, 0), shape=1), radius=1.0))
        self.assertFalse([f for f in faces if not f.get('boolean_empty')])

    def test_a_move_is_a_change_a_session_that_reads_booleans_again_takes(self):
        # The scene's text before and after a Render Boolean moved: a delta with booleans let through (marked LIVE, for
        # XPU2's session), the whole scene without (MoonRay's).
        from moonray_modo import rdla, scene_delta
        a, b = box_mesh('a', (-1, -1, -1), (0, 1, 1)), box_mesh('b', (0.5, -1, -1), (1.5, 1, 1))
        knife = dict(cutter((0.25, 1, 0), shape=0), radius=0.6)
        texts = []
        for at in (I_AT(0.25, 1, 0), I_AT(0.3, 1, 0), I_AT(-0.5, 1, 0)):
            scene, _ = self.face([dict(a), dict(b)], dict(knife, matrix=at))
            scene.update(camera={'matrix': I_AT(0, 0, 8), 'focal_mm': 50.0, 'film_mm': 36.0}, materials={'blue': {'color': [0, 0, 1]}},
                         lights=[], environments=[])
            with mock.patch.object(render_booleans, 'on', lambda: True):
                texts.append(rdla.scene_text(scene, 64, 64, 1, 0.0))
        for before, after in ((texts[0], texts[1]), (texts[1], texts[2])):
            why = []
            self.assertIsNone(scene_delta.difference(before, after, why=why))
            delta = scene_delta.difference(before, after, booleans=True)
            self.assertTrue(scene_delta.live(delta), why)
            self.assertIn('UserData("/modo/render_booleans")', delta)
        # The session gives such a change to XPU2 alone.
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/persistent.py').read_text(encoding='utf-8')
        self.assertIn("if delta is not None and not absolute and live(delta) and not getattr(self,'xpu2_active',False):", source)

    def test_without_a_running_cutter_each_face_is_cut_by_a_run_of_its_own(self):
        # A runtime whose sdf_bake.exe cannot serve (or one that stopped): the same faces, by a run each.
        with mock.patch.object(render_booleans, '_ask', return_value=None):
            _, faces = self.face([cube_mesh()], dict(cutter((1, 1, 1), shape=1), radius=1.0))
        self.assertTrue(faces[0]['boolean_exact'])
        self.assertAlmostEqual(area_and_normals(faces[0])[0], 3.0, places=5)

    def test_where_parts_overlap_the_smaller_cut_face_wins(self):
        # The user, 2026-12-13: a cable modelled through its seal, both cut: "there shouldn't be a sampling race between
        # the meshes". A rod through a box, both cut by one cube: the rod's cut face (the smaller) whole, the box's
        # with the rod's section left out, no part of the plane held by both.
        box = box_mesh('box', (-1, -1, -1), (1, 1, 1))
        rod = box_mesh('rod', (-0.2, -0.2, -1.5), (0.2, 0.2, 1.5))
        _, faces = self.face([box, rod], dict(cutter((2, 0, 0), shape=1), radius=2.0))
        by = {f['boolean_owner']: f for f in faces}
        self.assertAlmostEqual(area_and_normals(by['rod'])[0], 0.4 * 3.0, places=6)
        self.assertAlmostEqual(area_and_normals(by['box'])[0], 4.0 - 0.4 * 2.0, places=6)
        for _, (x, y, z) in area_and_normals(by['box'])[1]:
            self.assertFalse(abs(y) < 0.2 and abs(z) < 1.0, (x, y, z))
        # Again, with nothing changed: what was worked out is kept.
        calls = []
        real = render_booleans.cut_face
        with mock.patch.object(render_booleans, 'cut_face', side_effect=lambda *a, **k: calls.append(1) or real(*a, **k)):
            scene = {'meshes': [dict(box), dict(rod)], 'render_booleans': [dict(cutter((2, 0, 0), shape=1), radius=2.0)]}
            render_booleans.place(scene, [])
        self.assertEqual(calls, [])

    def test_reverse_mesh_priority_gives_the_overlap_to_the_larger(self):
        # The user, 2026-12-13: "we should have a checkbox in render booleans to reverse mesh priority".
        box = box_mesh('box', (-1, -1, -1), (1, 1, 1))
        rod = box_mesh('rod', (-0.2, -0.2, -1.5), (0.2, 0.2, 1.5))
        _, faces = self.face([box, rod], dict(cutter((2, 0, 0), shape=1), radius=2.0, larger_wins=True))
        by = {f['boolean_owner']: f for f in faces}
        self.assertAlmostEqual(area_and_normals(by['box'])[0], 4.0, places=6)
        self.assertAlmostEqual(area_and_normals(by['rod'])[0], 0.4 * 3.0 - 0.4 * 2.0, places=6)
        commands = self.read_kit('lxserv/moonray_commands.py')
        self.assertIn("lx.bless(BooleanLargerWins, 'moonray.boolean.larger_wins')", commands)
        self.assertIn("KEY = 'boolean_larger_wins'", commands)
        self.assertIn('cmd moonray.boolean.larger_wins ?', self.read_kit('render_booleans.cfg'))
        self.assertIn("'larger_wins': bool(properties.read(item).get('boolean_larger_wins'))", self.read_kit('python/moonray_modo/render_booleans.py'))

    def read_kit(self, path):
        return (ROOT / 'kit/MoonRayForModo' / path).read_text(encoding='utf-8')

    def test_cut_faces_follow_a_mesh_moved_after_the_reading(self):
        # A move followed (incremental.refresh_transforms) places the meshes after the reading placed their cut faces:
        # again() places these anew where the meshes now stand.
        mesh = cube_mesh()
        scene, faces = self.face([mesh], dict(cutter((1, 1, 1), shape=1), radius=1.0))
        self.assertEqual(max(p[0] for p in faces[0]['vertices']), 1.0)
        scene['meshes'][0] = dict(scene['meshes'][0], matrix=I_AT(0.5, 0, 0))
        scene['render_booleans'][0].update(cuts=[], faces=[])
        render_booleans.again(scene, [])
        moved = [m for m in scene['meshes'] if m.get('boolean_face')]
        self.assertEqual(len(moved), 1)
        self.assertEqual(max(p[0] for p in moved[0]['vertices']), 1.5)
        self.assertEqual(len([m for m in scene['meshes'] if not m.get('boolean_face')]), 1)

    def test_without_the_cap_the_whole_surface_is_kept_by_the_field(self):
        with mock.patch.object(render_booleans, 'baker', no_baker):
            _, faces = self.face([cube_mesh()], dict(cutter((1, 1, 1), shape=1), radius=1.0))
        self.assertNotIn('boolean_exact', faces[0])
        self.assertEqual(len(faces[0]['faces']), 6)


class Engines(unittest.TestCase):
    def read(self, path):
        return (ROOT / path).read_text(encoding='utf-8')

    def test_every_engine_reads_the_one_description(self):
        self.assertIn('sdf_booleans.h', self.read('booleans/../tools/port_booleans.py'))
        self.assertIn('/modo/render_booleans', self.read('xpu2/interactive/cpu_scene.h'))
        self.assertIn('booleanFilter', self.read('xpu2/interactive/async_cpu.h'))
        # The card judges each candidate in an any-hit program (coincident cut faces each by their own role).
        self.assertIn('__anyhit__boolean', self.read('xpu2/interactive/async_gpu.cu'))
        self.assertIn('__anyhit__boolean', self.read('xpu2/interactive/async_gpu.h'))
        self.assertIn('OPTIX_RAY_FLAG_ENFORCE_ANYHIT', self.read('xpu2/interactive/async_gpu_device.h'))
        self.assertIn("'../../booleans/sdf_booleans.h'", self.read('xpu2/interactive/build_async.py'))
        self.assertIn('renderer.setInstances(instances.data(), instances.size(), booleans);', self.read('moonlightipr/session/scene_loader.cpp'))
        self.assertIn('sdfb::kept', self.read('moonlightipr/src/device/kernel.cu'))
        self.assertIn("boolean_names", self.read('kit/MoonRayForModo/python/moonray_modo/moonlightipr_scene.py'))

    def test_xpu2_takes_a_move_as_a_change(self):
        # A Render Boolean or a part it cuts moved: XPU2's session takes the change (scene_delta's booleans) and prepares
        # again, the rounded edges' description read once while its text is the same (1.3 s of 1.9 s on a tester's scene);
        # its CPU lane judges an instance's hit (a part moved: placed anew) in world space, where the cutters are.
        scene = self.read('xpu2/interactive/cpu_scene.h')
        self.assertIn('if(kept&&keptText==v[0]){r=kept;fields=keptFields;fieldsRead=keptFieldsRead;}', scene)
        cpu = self.read('xpu2/interactive/async_cpu.h')
        self.assertIn('if (inst < plan.meshes.size() && plan.meshes[inst].instance) {', cpu)
        self.assertIn('p = {p.x * o[0] + p.y * o[3] + p.z * o[6] + o[9]', cpu)

    def test_the_switch_is_a_source_override(self):
        native = self.read('kit/MoonRayForModo/python/moonray_modo/native.py')
        self.assertIn("env['MOONRAY_MODO_BOOLEANS']", native)
        self.assertIn('moonray.pref.booleans', self.read('kit/MoonRayForModo/preferences.cfg'))
        self.assertIn('moonray.boolean.hollow', self.read('kit/MoonRayForModo/render_booleans.cfg'))


if __name__ == '__main__':
    unittest.main()

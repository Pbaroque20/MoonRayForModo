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
        self.folder = Path(tempfile.mkdtemp())
        for name, value in (('baker', lambda: BAKER), ('cache', lambda: self.folder)):
            patch = mock.patch.object(render_booleans, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(shutil.rmtree, self.folder, True)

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
        real = render_booleans.world_mesh
        calls = []
        with mock.patch.object(render_booleans, 'world_mesh', side_effect=lambda m: calls.append(m['identity']) or real(m)):
            _, faces = self.face([dict(kept)], dict(corner))  # 'other' hidden
            self.assertEqual((calls, len(faces), len(faces[0]['faces']) > 0), ([], 1, True))
            # Read again (its own new lists), or cut by a cutter that moved: worked out again.
            self.face([dict(kept, vertices=list(kept['vertices']))], dict(corner))
            self.assertEqual(calls, ['cube'])
            moved = dict(corner, matrix=corner['matrix'][:12] + [0.9, 1, 1, 1])
            self.face([dict(kept, vertices=list(kept['vertices']))], moved)
        self.assertEqual(calls, ['cube', 'cube'])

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
        real = render_booleans.exact_cap
        with mock.patch.object(render_booleans, 'exact_cap', side_effect=lambda *a, **k: calls.append(1) or real(*a, **k)):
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
        self.assertIn('setBooleans', self.read('moonlightipr/session/scene_loader.cpp'))
        self.assertIn('sdfb::kept', self.read('moonlightipr/src/device/kernel.cu'))
        self.assertIn("boolean_names", self.read('kit/MoonRayForModo/python/moonray_modo/moonlightipr_scene.py'))

    def test_the_switch_is_a_source_override(self):
        native = self.read('kit/MoonRayForModo/python/moonray_modo/native.py')
        self.assertIn("env['MOONRAY_MODO_BOOLEANS']", native)
        self.assertIn('moonray.pref.booleans', self.read('kit/MoonRayForModo/preferences.cfg'))
        self.assertIn('moonray.boolean.hollow', self.read('kit/MoonRayForModo/render_booleans.cfg'))


if __name__ == '__main__':
    unittest.main()

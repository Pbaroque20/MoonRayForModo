# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Render booleans (render_booleans.py, booleans/sdf_booleans.h): what the kit places and describes, and that every
engine is wired to the same description."""
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import render_booleans  # noqa: E402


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

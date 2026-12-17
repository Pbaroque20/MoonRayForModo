# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's material Double Sided (the user, 2026-12-16: follow Modo exactly; tools/probe_cl_double_sided.py): off, Modo's
default, a face whose back is toward the camera is not seen by it, its shadow cast all the same. The kit reads dblSided
(host: double_sided); a mesh none of whose materials is Double Sided is written single-sided (side_type 1, which
tools/port_sidedness.py makes camera-only in MoonRay; XPU2 culls it for camera rays alone); a mesh of both kinds is split
so that each piece is one kind; MoonLightIPR gets a material flag (MATERIAL_SINGLE_SIDED). All of it only with Render
Settings' Double Sided Always off (the user, 2026-12-17: on by default, every face seen from both sides as before). A material that does not say is
Double Sided: scenes not read from Modo's materials render as before."""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import rdla  # noqa: E402


def scene(materials, face_materials, always=0):
    # Double Sided Always off unless asked: the materials' Double Sided decides.
    return {'camera': {'matrix': rdla.IDENTITY, 'film_mm': 36, 'focal_mm': 50}, 'lights': [], 'materials': materials,
            'render_settings': {'double_sided_always': always},
            'meshes': [{'identity': 'mesh1', 'name': 'Faces', 'material': face_materials[0], 'face_materials': face_materials,
                        'vertices': [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], 'faces': [[0, 1, 2], [1, 3, 2]],
                        'matrix': rdla.IDENTITY}]}


class DoubleSided(unittest.TestCase):
    def test_reading_a_material(self):
        self.assertTrue(rdla.double_sided({}))
        self.assertTrue(rdla.double_sided(None))
        self.assertFalse(rdla.double_sided({'double_sided': False}))
        self.assertTrue(rdla.double_sided({'double_sided': False, 'material_stack': [{'double_sided': False}, {'double_sided': True}]}))

    def test_a_mesh_is_single_sided_only_where_none_of_its_materials_is_double_sided(self):
        one, two = {'double_sided': False}, {'double_sided': True}
        mesh = {'material': 'a', 'face_materials': ['a', 'a']}
        self.assertTrue(rdla.single_sided(mesh, {'a': one}))
        self.assertFalse(rdla.single_sided(mesh, {'a': two}))
        self.assertFalse(rdla.single_sided({'material': 'a', 'face_materials': ['a', 'b']}, {'a': one, 'b': two}))
        self.assertFalse(rdla.single_sided(mesh, {'a': dict(one, volume_only=True)}))
        self.assertFalse(rdla.single_sided(mesh, {}))

    def test_written_single_sided(self):
        text = rdla.scene_text(scene({'a': {'name': 'A', 'color': [1, 0, 0], 'double_sided': False}}, ['a', 'a']), 16, 16, 1, 0.0, 'test.exr')
        self.assertEqual(text.count('["side_type"] = 1'), 1)
        text = rdla.scene_text(scene({'a': {'name': 'A', 'color': [1, 0, 0], 'double_sided': True}}, ['a', 'a']), 16, 16, 1, 0.0, 'test.exr')
        self.assertNotIn('side_type', text)

    def test_double_sided_always_on_by_default(self):
        from moonray_modo import options
        self.assertEqual(options.RENDER['double_sided_always'][0], 1)
        self.assertIn('double_sided_always', options.OWN)
        made = scene({'a': {'name': 'A', 'color': [1, 0, 0], 'double_sided': False}, 'b': {'name': 'B', 'color': [0, 0, 1], 'double_sided': True}}, ['a', 'b'], always=1)
        text = rdla.scene_text(made, 16, 16, 1, 0.0, 'test.exr')
        self.assertNotIn('side_type', text)
        self.assertEqual(text.count('RdlMeshGeometry("/modo/mesh/'), 1)
        made.pop('render_settings')
        self.assertFalse(rdla.sidedness_followed(made))

    def test_materials_that_do_not_say_render_as_before(self):
        text = rdla.scene_text(scene({'a': {'name': 'A', 'color': [1, 0, 0]}, 'b': {'name': 'B', 'color': [0, 0, 1]}}, ['a', 'b']), 16, 16, 1, 0.0, 'test.exr')
        self.assertNotIn('side_type', text)
        self.assertEqual(text.count('RdlMeshGeometry("/modo/mesh/'), 1)

    def test_a_mesh_of_both_kinds_is_split(self):
        text = rdla.scene_text(scene({'a': {'name': 'A', 'color': [1, 0, 0], 'double_sided': False}, 'b': {'name': 'B', 'color': [0, 0, 1], 'double_sided': True}}, ['a', 'b']),
                               16, 16, 1, 0.0, 'test.exr')
        self.assertEqual(text.count('RdlMeshGeometry("/modo/mesh/'), 2)
        self.assertEqual(text.count('["side_type"] = 1'), 1)

    def test_all_double_sided_is_not_split(self):
        text = rdla.scene_text(scene({'a': {'name': 'A', 'color': [1, 0, 0], 'double_sided': True}, 'b': {'name': 'B', 'color': [0, 0, 1], 'double_sided': True}}, ['a', 'b']),
                               16, 16, 1, 0.0, 'test.exr')
        self.assertEqual(text.count('RdlMeshGeometry("/modo/mesh/'), 1)

    def test_host_reads_dbl_sided(self):
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/host.py').read_text(encoding='utf-8')
        self.assertIn("'double_sided': bool(int(channel(material, 'dblSided', 0) or 0)),", source)

    def test_moonlightipr_flag(self):
        from moonray_modo import moonlightipr_materials
        self.assertEqual(moonlightipr_materials.MATERIAL_SINGLE_SIDED, 1 << 26)
        loader = (ROOT / 'moonlightipr/session/scene_loader.cpp').read_text(encoding='utf-8')
        self.assertIn('material.singleSided = (materialFlags & (1u << 26)) != 0;', loader)

    def test_engines_cull_for_the_camera_alone(self):
        port = (ROOT / 'tools/port_sidedness.py').read_text(encoding='utf-8')
        self.assertIn('RTCRayN_mask(rays, N, index) != scene_rdl2::rdl2::CAMERA', port)
        cpu = (ROOT / 'xpu2/interactive/async_cpu.h').read_text(encoding='utf-8')
        self.assertNotIn('rtcSetGeometryOccludedFilterFunction(g, backFaceCullingFilter)', cpu)
        gpu = (ROOT / 'xpu2/interactive/async_gpu_device.h').read_text(encoding='utf-8')
        self.assertIn('(ray.mask & 0xffu) == 1u ? OPTIX_RAY_FLAG_CULL_BACK_FACING_TRIANGLES', gpu)


if __name__ == '__main__':
    unittest.main()

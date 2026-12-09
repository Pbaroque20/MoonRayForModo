# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""OpenPBR and glTF surfaces of a MaterialX file are read as the Standard Surface they come closest to."""
import sys
import tempfile
import types
import unittest
from pathlib import Path

for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import materialx

OPENPBR = """<?xml version="1.0"?>
<materialx version="1.39">
  <image name="grain" type="color3"><input name="file" type="filename" value="grain.png" /></image>
  <open_pbr_surface name="S" type="surfaceshader">
    <input name="base_color" type="color3" nodename="grain" />
    <input name="base_metalness" type="float" value="0.25" />
    <input name="specular_roughness" type="float" value="0.4" />
    <input name="specular_ior" type="float" value="1.6" />
    <input name="coat_weight" type="float" value="0.5" />
    <input name="coat_roughness" type="float" value="0.05" />
    <input name="fuzz_weight" type="float" value="0.3" />
    <input name="fuzz_color" type="color3" value="0.9, 0.8, 0.7" />
    <input name="transmission_weight" type="float" value="0.2" />
    <input name="emission_luminance" type="float" value="2.0" />
    <input name="emission_color" type="color3" value="1, 0.5, 0.25" />
    <input name="geometry_opacity" type="float" value="0.75" />
    <input name="coat_darkening" type="float" value="0.5" />
    <input name="thin_film_thickness" type="float" value="0.5" />
  </open_pbr_surface>
  <surfacematerial name="M" type="material"><input name="surfaceshader" type="surfaceshader" nodename="S" /></surfacematerial>
</materialx>
"""
GLTF = """<?xml version="1.0"?>
<materialx version="1.38">
  <gltf_pbr name="S" type="surfaceshader">
    <input name="base_color" type="color3" value="0.2, 0.4, 0.8" />
    <input name="metallic" type="float" value="0" />
    <input name="roughness" type="float" value="0.35" />
    <input name="ior" type="float" value="1.45" />
    <input name="emissive" type="color3" value="0.1, 0.2, 0.3" />
    <input name="clearcoat" type="float" value="1" />
    <input name="clearcoat_roughness" type="float" value="0.1" />
    <input name="alpha" type="float" value="1" />
    <input name="occlusion" type="float" value="0.5" />
  </gltf_pbr>
  <surfacematerial name="M" type="material"><input name="surfaceshader" type="surfaceshader" nodename="S" /></surfacematerial>
</materialx>
"""
PLAIN_GLTF = """<?xml version="1.0"?>
<materialx version="1.38">
  <gltf_pbr name="S" type="surfaceshader" />
  <surfacematerial name="M" type="material"><input name="surfaceshader" type="surfaceshader" nodename="S" /></surfacematerial>
</materialx>
"""


CLOSURES = """<?xml version="1.0"?>
<materialx version="1.38">
  <image name="albedo" type="color3" nodedef="ND_image_color3"><input name="file" type="filename" value="albedo.<UDIM>.png" /></image>
  <image name="mask" type="float" nodedef="ND_image_float"><input name="file" type="filename" value="mask.<UDIM>.png" /></image>
  <image name="n1" type="vector3"><input name="file" type="filename" value="n1.png" /></image>
  <tiledimage name="n2" type="vector3"><input name="file" type="filename" value="n2.png" /><input name="uvtiling" type="vector2" value="5.5, 5.5" /></tiledimage>
  <normalmap name="nm1" type="vector3"><input name="in" type="vector3" nodename="n1" /></normalmap>
  <normalmap name="nm2" type="vector3"><input name="in" type="vector3" nodename="n2" /><input name="scale" type="float" nodename="mask" /></normalmap>
  <add name="nsum" type="vector3"><input name="in1" type="vector3" nodename="nm1" /><input name="in2" type="vector3" nodename="nm2" /></add>
  <normalize name="nrm" type="vector3"><input name="in" type="vector3" nodename="nsum" /></normalize>
  <constant name="T" type="vector3"><input name="value" type="vector3" value="0.5, 0.25, 0.125" /></constant>
  <ln name="absorb" type="vector3"><input name="in" type="vector3" nodename="T" /></ln>
  <convert name="tint" type="color3"><input name="in" type="vector3" nodename="absorb" /></convert>
  <viewdirection name="view" type="vector3" />
  <oren_nayar_diffuse_bsdf name="ceramic" type="BSDF" nodedef="ND_oren_nayar_diffuse_bsdf">
    <input name="color" type="color3" nodename="albedo" /><input name="normal" type="vector3" nodename="nrm" />
  </oren_nayar_diffuse_bsdf>
  <artistic_ior name="gold" type="multioutput"><input name="reflectivity" type="color3" value="0.9, 0.6, 0.2" /><input name="edge_color" type="color3" nodename="tint" /></artistic_ior>
  <conductor_bsdf name="metal" type="BSDF">
    <input name="ior" type="color3" nodename="gold" output="ior" /><input name="extinction" type="color3" nodename="gold" output="extinction" />
    <input name="roughness" type="vector2" value="0.04, 0.04" />
  </conductor_bsdf>
  <mix name="body" type="BSDF"><input name="bg" type="BSDF" nodename="ceramic" /><input name="fg" type="BSDF" nodename="metal" /><input name="mix" type="float" nodename="mask" /></mix>
  <constant name="ior" type="float"><input name="value" type="float" value="1.45" /></constant>
  <dielectric_bsdf name="glaze" type="BSDF"><input name="ior" type="float" nodename="ior" /><input name="roughness" type="vector2" value="0.01, 0.01" /></dielectric_bsdf>
  <layer name="glazed" type="BSDF"><input name="top" type="BSDF" nodename="glaze" /><input name="base" type="BSDF" nodename="body" /></layer>
  <oren_nayar_diffuse_bsdf name="dust" type="BSDF"><input name="color" type="color3" value="0.26, 0.25, 0.23" /></oren_nayar_diffuse_bsdf>
  <dielectric_bsdf name="nothing" type="BSDF"><input name="weight" type="float" value="0" /></dielectric_bsdf>
  <mix name="dusting" type="BSDF"><input name="bg" type="BSDF" nodename="nothing" /><input name="fg" type="BSDF" nodename="dust" /><input name="mix" type="float" value="0.25" /></mix>
  <sheen_bsdf name="fuzz" type="BSDF"><input name="color" type="color3" value="0.8, 0.8, 0.8" /></sheen_bsdf>
  <layer name="fuzzy" type="BSDF"><input name="top" type="BSDF" nodename="fuzz" /><input name="base" type="BSDF" nodename="dusting" /></layer>
  <layer name="all" type="BSDF"><input name="top" type="BSDF" nodename="fuzzy" /><input name="base" type="BSDF" nodename="glazed" /></layer>
  <surface name="S" type="surfaceshader" nodedef="ND_surface"><input name="bsdf" type="BSDF" nodename="all" /></surface>
  <surfacematerial name="M" type="material"><input name="surfaceshader" type="surfaceshader" nodename="S" /></surfacematerial>
</materialx>
"""


class Surfaces(unittest.TestCase):
    def read(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'm.mtlx'
            path.write_text(text)
            graph = materialx.read(path)
        return graph, graph['nodes'][graph['root']]

    def test_an_openpbr_surface_becomes_a_moonray_material(self):
        graph, root = self.read(OPENPBR)
        self.assertEqual(root['type'], 'DwaBaseMaterial')
        held = root['parameters']
        self.assertEqual((held['metallic'], held['roughness'], held['refractive_index']), (0.25, 0.4, 1.6))
        self.assertEqual((held['clearcoat'], held['clearcoat_roughness'], held['fuzz'], held['transmission']), (0.5, 0.05, 0.3, 0.2))
        self.assertEqual(held['fuzz_albedo'], [0.9, 0.8, 0.7])
        self.assertEqual(held['presence'], 0.75)
        # The colour comes from the file's image, and the light it gives off is its colour times its strength.
        self.assertEqual(graph['nodes'][root['inputs']['albedo']]['type'], 'image')
        glow = graph['nodes'][root['inputs']['emission']]
        self.assertEqual((glow['type'], glow['parameters']['in1'], glow['parameters']['in2']), ('multiply', [1.0, 0.5, 0.25], [2.0] * 3))

    def test_what_has_no_counterpart_is_left_out_and_named(self):
        graph, _ = self.read(OPENPBR)
        self.assertEqual(sorted(graph['materialx_left_out']), ['S: coat_darkening', 'S: thin_film_thickness'])
        graph, _ = self.read(GLTF)
        self.assertEqual(graph['materialx_left_out'], ['S: occlusion'])

    def test_a_gltf_surface_becomes_a_moonray_material(self):
        graph, root = self.read(GLTF)
        held = root['parameters']
        self.assertEqual(held['albedo'], [0.2, 0.4, 0.8])
        self.assertEqual((held['metallic'], held['roughness'], held['refractive_index'], held['clearcoat'], held['clearcoat_roughness']), (0.0, 0.35, 1.45, 1.0, 0.1))
        # glTF has a colour of light given off and no strength for it: the colour is the light.
        self.assertEqual(held['emission'], [0.1, 0.2, 0.3])

    def test_a_gltf_surface_with_nothing_set_starts_as_gltf_does(self):
        _, root = self.read(PLAIN_GLTF)
        self.assertEqual((root['parameters']['metallic'], root['parameters']['roughness'], root['parameters']['albedo']), (1.0, 1.0, [1.0, 1.0, 1.0]))
        self.assertEqual(root['parameters']['emission'], [0, 0, 0])


    def test_a_surface_of_closures_becomes_a_moonray_material(self):
        # The user's lion (2026-12-09): a glaze over ceramic and gold, dust over it, written with MaterialX's own
        # closures, unescaped <UDIM> paths and the standard library's NodeDef names.
        graph, root = self.read(CLOSURES)
        p, nodes = root['parameters'], graph['nodes']
        self.assertEqual(root['type'], 'DwaBaseMaterial')
        # The glaze is the coat, its IOR the constant's; the quarter of dust blends over the coat.
        self.assertAlmostEqual(p['clearcoat_refractive_index'], 1.45)
        self.assertAlmostEqual(p['clearcoat'], 0.75)
        self.assertAlmostEqual(p['clearcoat_roughness'], 0.1)
        # The metal comes in by the mask, its edge from artistic_ior; the sheen is on.
        self.assertIn('metallic', root['inputs'])
        self.assertIn('metallic_edge_color', root['inputs'])
        self.assertIn('fuzz', root['parameters'].keys() | root['inputs'].keys())
        # Two normal maps added and normalized are combined; the second's strength from a texture moves to its dial.
        combined = nodes[root['inputs']['input_normal']]
        self.assertEqual(combined['type'], 'CombineNormalMap')
        self.assertIn('normal_map_2_dial', combined['inputs'])
        # ln of constants is worked out; tiledimage is an image with a UV scale; viewdirection is said.
        self.assertTrue(any(n['type'] == 'image' and n['parameters'].get('scale') == [5.5, 5.5] for n in nodes.values()))
        self.assertTrue(any(n['type'] == 'image' and n['parameters']['file'].endswith('albedo.<UDIM>.png') for n in nodes.values()))
        self.assertIn("viewdirection: read as the camera's forward direction", graph['materialx_left_out'])


if __name__ == '__main__':
    unittest.main()

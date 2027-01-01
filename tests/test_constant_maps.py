# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The maps of a Shader Tree material that come to one colour everywhere give way to it as the scene is written (constant_maps): MoonRay ran
2,122 of them at every hit of a car. What each attribute of a material comes to is the same with and without them, by the kit's own reading of
MoonRay's maps (shader_tree_transfer.constant_parameters)."""
import os
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import constant_maps, moonshine, shader_tree_transfer  # noqa: E402

GROUPS = [{'id': 'g1', 'blend': 'normal', 'opacity': 1.0}, {'id': 'g2', 'blend': 'normal', 'opacity': 1.0}]
PLAIN = {'color': [.8, .1, .05], 'raw_color': [.8, .1, .05], 'roughness': .3, 'metallic': 0, 'specular': [.04] * 3, 'raw_specular': [1, 1, 1],
         'standard_material': True, 'specular_amount': .04}
MATERIALS = {
    'paint': PLAIN,
    'metal': dict(PLAIN, metallic=1.0, roughness=.12),
    'coated': dict(PLAIN, clearcoat=.7, clearcoat_roughness=.05),
    'glass': dict(PLAIN, transmission=.9, transmission_color=[.7, .9, .8], refraction_roughness=.2, ior=1.45),
    'dissolved': dict(PLAIN, presence=.35),
    'glowing': dict(PLAIN, emission=[2, 1, .5], raw_emission=[2, 1, .5]),
    'principled': dict(PLAIN, principled=True, specular=[.5] * 3, specular_amount=.5, sheen=.4),
}


def emitted(rows):
    """The lines a stack of materials is written as, its maps all there, and those the scene now gets."""
    lines = []
    moonshine.emit_stack([dict(row, base_layer_id='base%d' % n, layers=row.get('layers', []), material_groups=row.get('material_groups', GROUPS))
                          for n, row in enumerate(rows)], 'paint', 3, lines, {}, [1000000000])
    return lines, constant_maps.folded(list(lines))


def maps(lines):
    return len(re.findall(r'(?m)^(?:ModoTextureMap|RampMap|ColorCorrectGammaMap)\(', '\n'.join(lines)))


class ConstantMaps(unittest.TestCase):
    def same(self, before, after):
        was, _ = shader_tree_transfer.constant_parameters(before, '/modo/material/3')
        now, _ = shader_tree_transfer.constant_parameters(after, '/modo/material/3')
        self.assertEqual(set(was), set(now))
        for key, value in was.items():
            for a, b in zip(value if isinstance(value, list) else [value], now[key] if isinstance(now[key], list) else [now[key]]):
                self.assertAlmostEqual(float(a), float(b), 6, key)

    def test_a_material_of_plain_values_has_no_maps_and_the_same_values(self):
        for name, material in MATERIALS.items():
            with self.subTest(name):
                before, after = emitted([material])
                self.assertGreater(maps(before), 15)
                self.assertEqual(maps(after), 0, [line for line in after if 'Map(' in line][:4])
                self.assertNotIn('bind(', '\n'.join(after))
                self.same(before, after)

    def test_rows_over_one_another(self):
        for over in (dict(MATERIALS['metal'], layer_opacity=.4), dict(MATERIALS['coated'], layer_blend='multiply'), dict(MATERIALS['paint'], layer_invert=True),
                     dict(MATERIALS['glass'], material_groups=[dict(GROUPS[0], opacity=.25)])):
            before, after = emitted([MATERIALS['glowing'], over])
            self.assertEqual(maps(after), 0)
            self.same(before, after)

    def test_what_changes_over_the_surface_stays_and_reads_plain_values(self):
        text = '\n'.join(emitted([dict(PLAIN, layers=[{'kind': 'constant', 'effect': 'diffCol', 'value': [.2, .3, .4], 'opacity': .5, 'groups': GROUPS}])])[1])
        self.assertIn('["albedo"] = Rgb(0.5, 0.2, 0.225)', text)
        # An image, and a colour laid over another beneath it.
        lines = ['ModoTextureMap("/modo/graph/3/0") {', '  ["background"] = Rgb(0.5, 0.5, 0.5),', '  ["foreground"] = Rgb(0.2, 0.4, 0.6),', '  ["blend"] = 0,', '  ["opacity"] = 1,', '}',
                 'ImageMap("/modo/graph/3/1") {', '  ["texture"] = "wood.tx",', '}',
                 'ModoTextureMap("/modo/graph/3/2") {', '  ["background"] = bind(ModoTextureMap("/modo/graph/3/0"), Rgb(1, 1, 1)),',
                 '  ["foreground"] = bind(ImageMap("/modo/graph/3/1"), Rgb(1, 1, 1)),', '  ["blend"] = 1,', '  ["opacity"] = 0.5,', '}',
                 'materials["wood"] = DwaBaseMaterial("/modo/material/3") {', '  ["albedo"] = bind(ModoTextureMap("/modo/graph/3/2"), Rgb(1, 1, 1)),',
                 '  ["roughness"] = bind(ModoTextureMap("/modo/graph/3/0"), 1),', '}']
        made = constant_maps.folded(lines)
        self.assertEqual(made, lines[6:9] + [lines[9], '  ["background"] = Rgb(0.2, 0.4, 0.6),'] + lines[11:17] + ['  ["roughness"] = 0.4,', '}'])

    def test_a_map_asked_for_from_outside_stays(self):
        lines = ['ModoTextureMap("/modo/graph/3/0") {', '  ["background"] = Rgb(0, 0, 0),', '  ["foreground"] = Rgb(0, 0, 0),', '  ["blend"] = 0,', '  ["opacity"] = 1,', '}']
        self.assertEqual(constant_maps.folded(lines), [])
        self.assertEqual(constant_maps.folded(lines, ['bind(ModoTextureMap("/modo/graph/3/0"), 1)']), lines)

    def test_a_flat_normal_map_stays_a_map(self):
        # MoonRay bends a normal that comes of a map where what it mirrors would lie below the surface, and not a surface's own.
        lines = ['ModoTextureMap("/modo/graph/3/9") {', '  ["mode"] = 1,', '  ["normal"] = Rgb(0.5, 0.5, 1),', '  ["height"] = 0,', '  ["bump_strength"] = 0,', '}',
                 'ModoNormalMap("/modo/normal/3/normal") { ["input"] = bind(ModoTextureMap("/modo/graph/3/9")) }',
                 'materials["paint"] = DwaBaseMaterial("/modo/material/3") {', '  ["input_normal"] = ModoNormalMap("/modo/normal/3/normal"),', '}']
        self.assertEqual(constant_maps.folded(lines), ['ModoNormalMap("/modo/normal/3/normal") { ["input"] = Vec3(0, 0, 1) }'] + lines[7:])
        # One that leans, or whose height an image makes, is read as it was.
        for change in (('Rgb(0.5, 0.5, 1)', 'Rgb(0.6, 0.5, 1)'), ('["height"] = 0', '["height"] = bind(ImageMap("/modo/graph/3/8"), 1)')):
            leaning = [line.replace(*change) for line in lines]
            self.assertEqual(constant_maps.folded(leaning), leaning)

    def test_the_users_own_graphs_stay_as_they_are(self):
        lines = ['ModoTextureMap("/modo/native/7/mix") {', '  ["background"] = Rgb(0, 0, 0),', '  ["foreground"] = Rgb(1, 0, 0),', '  ["blend"] = 0,', '}',
                 'materials["mine"] = DwaBaseMaterial("/modo/native/7") {', '  ["albedo"] = bind(ModoTextureMap("/modo/native/7/mix"), Rgb(1, 1, 1)),', '}']
        self.assertEqual(constant_maps.folded(lines), lines)

    def test_a_solid_that_stops_light_alike(self):
        lines = ['ModoTextureMap("/modo/graph/900000003/1") {', '  ["mode"] = 11,', '  ["foreground"] = Rgb(1, 0.5, 0.25),', '  ["background"] = Rgb(2, 2, 2),', '}',
                 'volumes["red"] = BaseVolume("/modo/absorption/3") {', '  ["attenuation_color"] = bind(ModoTextureMap("/modo/graph/900000003/1"), Rgb(1,1,1)),', '}']
        self.assertEqual(constant_maps.folded(lines), [lines[5], '  ["attenuation_color"] = Rgb(0, 1.38629436112, 2.77258872224),', '}'])

    def test_the_switch(self):
        before, after = emitted([PLAIN])
        with patch.dict(os.environ, {'MOONRAY_MODO_CONSTANT_MAPS': '0'}):
            self.assertEqual(constant_maps.folded(before), before)
        self.assertLess(len(after), len(before))

    def test_a_material_written_again_is_not_worked_out_again(self):
        """A scene is written whole for whatever is edited in it: the AC Cobra's materials took a third of a second of each time."""
        worked, work = [], constant_maps._worked_out
        # (By Python's own way, whose steps can be counted: the adapter has the same store before it.)
        with patch.dict(constant_maps._FOLDED, clear=True), patch.object(constant_maps, '_natively', lambda *a: None), patch.object(
                constant_maps, '_worked_out', lambda *a: worked.append(1) or work(*a)):
            before, after = emitted([PLAIN])
            first = len(worked)
            self.assertGreater(first, 15)
            again = constant_maps.folded(list(before))
            self.assertEqual((again, len(worked)), (after, first))
            again.append('of the caller')           # (each its own list)
            self.assertEqual(constant_maps.folded(before), after)
            # Another colour, or something outside that asks for one of its maps, is another.
            changed = [line.replace('0.5', '0.25') for line in before]
            self.assertNotEqual(changed, before)
            constant_maps.folded(changed)
            named = constant_maps._NAMED.search('\n'.join(line for line in before if 'ModoTextureMap("' in line)).group(0)
            constant_maps.folded(before, ['bind(%s)' % named])
            self.assertEqual(len(worked), 3 * first)
            # And no more of them are kept than so many.
            with patch.object(constant_maps, '_FOLDED_MOST', 2):
                constant_maps.folded(changed, ['another'])
            self.assertEqual(len(constant_maps._FOLDED), 1)

    def test_the_scene_gets_them_so(self):
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/material_text.py').read_text(encoding='utf-8')
        self.assertEqual(source.count('moonshine.emit_stack(stack'), 1)
        self.assertIn('lines[began:] = constant_maps.folded(', source)


if __name__ == '__main__':
    unittest.main()

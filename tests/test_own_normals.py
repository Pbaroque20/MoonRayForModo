# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's normals worked out without asking it (native-modo/smoothing.h) and which scenes and materials they are for
(scene_meshes.smoothing). That they are Modo's is checked in Modo (tools/probe_cl_own_normals.py)."""
import math
import os
import pathlib
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import scene_meshes  # noqa: E402

COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
# How many points and the materials' angles, then a line for each polygon: its material, its own normal, its corners.
ASKED = r'''
#include <iostream>
#include <sstream>
#include "smoothing.h"
int main() {
    smoothing::Normals n;
    int points;
    std::string line;
    std::getline(std::cin, line);
    std::istringstream first(line);
    first >> points;
    for (double angle; first >> angle;) n.least.push_back(std::cos(angle));
    n.begins.push_back(0);
    while (std::getline(std::cin, line)) {
        std::istringstream row(line);
        std::int32_t material;
        double v[3];
        if (!(row >> material >> v[0] >> v[1] >> v[2])) continue;
        n.material.push_back(material);
        n.flat.insert(n.flat.end(), v, v + 3);
        for (int corner; row >> corner;) n.corners.push_back(corner);
        n.begins.push_back(std::int64_t(n.corners.size()));
    }
    n.gather(std::size_t(points));
    n.points(0, points);
    std::cout.precision(17);
    for (std::size_t f = 0; f + 1 < n.begins.size(); ++f)
        for (std::int64_t c = n.begins[f]; c < n.begins[f + 1]; ++c) {
            double out[3];
            n.at(int(f), n.corners[std::size_t(c)], out);
            std::cout << out[0] << ' ' << out[1] << ' ' << out[2] << '\n';
        }
}
'''


def turned(degrees):
    return (math.sin(math.radians(degrees)), math.cos(math.radians(degrees)), 0.0)


def mean(*normals):
    total = [sum(one[c] for one in normals) for c in range(3)]
    length = math.sqrt(sum(v * v for v in total))
    return tuple(v / length for v in total)


@unittest.skipUnless(COMPILER.is_file(), 'needs the toolchain')
class Rule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        source = pathlib.Path(cls.folder.name) / 'asked.cpp'
        source.write_text(ASKED, encoding='utf-8')
        cls.program = source.with_suffix('.exe')
        cls.environment = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
        subprocess.run([str(COMPILER), '-std=c++20', '-O1', '-static', '-I', str(ROOT / 'native-modo'), str(source), '-o', str(cls.program)],
                       check=True, env=cls.environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def at_the_point(self, *polygons, angles=(40, 40)):
        """The normal each polygon has at point 0, which all of them share: polygons as (its normal, its material)."""
        rows = [' '.join(['%d' % (1 + 2 * len(polygons))] + ['%r' % math.radians(angle) for angle in angles])]
        rows += ['%d %r %r %r 0 %d %d' % ((material,) + tuple(normal) + (1 + 2 * n, 2 + 2 * n)) for n, (normal, material) in enumerate(polygons)]
        said = subprocess.run([str(self.program)], input='\n'.join(rows).encode(), stdout=subprocess.PIPE, check=True, env=self.environment).stdout
        return [tuple(float(word) for word in line.split()) for line in said.decode().splitlines()][::3]

    def alike(self, found, wanted):
        for one, other in zip(found, wanted):
            for a, b in zip(one, other):
                self.assertAlmostEqual(a, b, places=12)
        self.assertEqual(len(found), len(wanted))

    def test_all_within_the_angle_of_the_first_are_one(self):
        # The second and the third are 70 degrees apart, and are smoothed all the same.
        a, b, c = turned(0), turned(-35), turned(35)
        self.alike(self.at_the_point((a, 0), (b, 0), (c, 0)), [mean(a, b, c)] * 3)

    def test_which_is_first_matters(self):
        a, b, c = turned(-35), turned(0), turned(35)
        self.alike(self.at_the_point((a, 0), (b, 0), (c, 0)), [mean(a, b), mean(a, b, c), mean(b, c)])

    def test_two_materials_are_smoothed_by_each_polygons_own_angle(self):
        a, b, c = turned(0), turned(-35), turned(35)
        self.alike(self.at_the_point((a, 0), (b, 0), (c, 1)), [mean(a, b, c), mean(a, b), mean(a, c)])

    def test_a_polygon_without_an_area(self):
        a, none = turned(20), (0.0, 0.0, 0.0)
        self.alike(self.at_the_point((a, 0), (none, 0)), [a, (0.0, 1.0, 0.0)])

    def test_each_material_has_its_own_angle(self):
        a, b = turned(0), turned(30)
        self.alike(self.at_the_point((a, 0), (b, 0), angles=(10, 40)), [a, b])
        self.alike(self.at_the_point((a, 1), (b, 1), angles=(10, 40)), [mean(a, b)] * 2)
        # Between two of them each polygon goes by its own.
        self.alike(self.at_the_point((a, 0), (b, 1), angles=(10, 40)), [a, mean(a, b)])

    def test_a_sharp_edge(self):
        a, b = turned(0), turned(41)
        self.alike(self.at_the_point((a, 0), (b, 0)), [a, b])


PLAIN = {'enable': 1, 'smooth': 1.0, 'smAngle': math.radians(40), 'smoothWeight': 0, 'normalMethod': 0, 'smoothCrease': 11}


class Mask:
    type = 'mask'

    def __init__(self, *children, tag='', kind='Material', items=(), enable=1):
        self.held, self.parent, self.items, self.below = {'ptag': tag, 'ptyp': kind, 'enable': enable}, None, list(items), children
        for child in children:
            child.parent = self

    def channel(self, name):
        return types.SimpleNamespace(get=lambda: self.held[name])

    def itemGraph(self, name):
        return types.SimpleNamespace(forward=lambda: self.items)

    def children(self):
        return list(reversed(self.below))       # as Modo lists them: bottom first


def material(**held):
    return types.SimpleNamespace(type='advancedMaterial', parent=None, held=dict(PLAIN, **held), children=lambda: [])


class Materials(unittest.TestCase):
    """The lines that say which polygons' normals are worked out here, and by which angle."""
    def ask(self, *tree, environment=None):
        """The lines for a Shader Tree given from the top down."""
        lx = types.ModuleType('lx')

        class Raw:
            def __init__(self, layer):
                self.held = getattr(layer, 'held', {})

            def ChannelLookup(self, name):
                if name not in self.held:
                    raise LookupError(name)
                return name
        lx.object = types.SimpleNamespace(Item=Raw)
        read = types.SimpleNamespace(Double=lambda raw, name: raw.held[name], Integer=lambda raw, name: raw.held[name])
        render = types.SimpleNamespace(id='render', type='polyRender', children=lambda: list(reversed(tree)))
        with mock.patch.dict(sys.modules, lx=lx), mock.patch.dict(os.environ, environment or {}):
            found = sorted(line.decode() for line in scene_meshes.smoothing(types.SimpleNamespace(renderItem=render), read))
        self.assertTrue(all(line.startswith('N') for line in found))
        return [(round(math.degrees(float(line.split('\t')[0].split(' ')[1])), 3), line.split('\t')[1:]) for line in found]

    LEFT = round(math.degrees(-1.0), 3)     # what is left to Modo

    def test_from_the_top_down(self):
        picture = types.SimpleNamespace(type='imageMap', parent=None, held={}, children=lambda: [])
        found = self.ask(picture, Mask(material(smAngle=math.radians(10)), tag='Red'), Mask(material(), tag='door', kind='Part'),
                         Mask(material(), tag='lamp', kind='Selection Set'), material())
        self.assertEqual(found, [(10.0, ['MRed']), (40.0, ['Pdoor']), (40.0, ['Slamp']), (40.0, [])])

    def test_a_mask_in_a_mask_asks_for_both(self):
        self.assertEqual(self.ask(Mask(Mask(material(), tag='door', kind='Part'), tag='Red')), [(40.0, ['Pdoor', 'MRed'])])

    def test_what_is_beneath_one_for_everything_is_not_gone_by(self):
        self.assertEqual(self.ask(Mask(material(), tag='(all)'), Mask(material(), tag='Red')), [(40.0, [])])

    def test_one_that_smooths_otherwise_leaves_its_polygons_to_modo(self):
        for other in ({'smooth': 0.0}, {'smooth': 0.5}, {'smoothWeight': 1}, {'normalMethod': 1}, {'smoothCrease': 2}, {'smAngle': -0.1}):
            with self.subTest(other=other):
                self.assertEqual(self.ask(Mask(material(**other), tag='Blue'), material()), [(self.LEFT, ['MBlue']), (40.0, [])])

    def test_one_for_some_items_alone_leaves_all_it_could_be_for_to_modo(self):
        mesh = types.SimpleNamespace(type='mesh', id='mesh1')
        self.assertEqual(self.ask(Mask(material(), tag='Blue', items=[mesh]), material()), [(self.LEFT, ['MBlue']), (40.0, [])])
        self.assertEqual(self.ask(Mask(material(), items=[mesh]), material()), [(self.LEFT, [])])

    def test_a_tag_of_another_kind_is_left_to_modo(self):
        self.assertEqual(self.ask(Mask(material(), tag='x', kind='Something'), material()), [(self.LEFT, [])])

    def test_one_that_is_off_is_not_gone_by(self):
        self.assertEqual(self.ask(material(enable=0), Mask(material(), tag='Red')), [(40.0, ['MRed'])])
        # Nor one in a group that is, however deep.
        self.assertEqual(self.ask(Mask(Mask(material(smAngle=1.0), tag='Blue'), enable=0), material()), [(40.0, [])])
        self.assertEqual(self.ask(Mask(Mask(material(smAngle=1.0), enable=0), material(), tag='Blue')), [(40.0, ['MBlue'])])

    def test_none_where_another_layer_may_smooth_or_when_switched_off(self):
        other = types.SimpleNamespace(type='unityShader', parent=None, held={}, children=lambda: [])
        self.assertEqual(self.ask(other, material()), [])
        self.assertEqual(self.ask(material(), environment={'MOONRAY_MODO_OWN_NORMALS': '0'}), [])


if __name__ == '__main__':
    unittest.main()

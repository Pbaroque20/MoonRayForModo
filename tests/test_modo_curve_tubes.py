# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Render Curve as Polygons as Modo makes it: the kit's tube (extra_geometry.tube) against Modo's own, taken from its
render cache by tools/probe_cl_curve_tube_shape.py (tests/fixtures/modo_curve_tubes.json): its points, faces, normals and
UVs, for lines along each axis, a diagonal and a slanted one, a bend, 3, 4 and 8 sides, a Twist Gradient and a larger
radius with points spaced unevenly. The user, 2026-12-22: "for curves, render curves as polygons doesn't do anything",
"have everything in the curves panel read". Also the Curve Refinement Angle's reduction of a spline (refined)."""
import json
import math
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import extra_geometry as eg

CASES = json.loads((ROOT / 'tests/fixtures/modo_curve_tubes.json').read_text(encoding='utf-8'))


def made(case):
    twist = case['twist']
    twist_at = (lambda along: twist[0] + (twist[1] - twist[0]) * along) if twist else (lambda along: 0.0)
    return eg.tube(case['points'], case['sides'], lambda point, along: case['radius'], twist_at, case['radius'])


def per_vertex(faces, values):
    held, corner = {}, 0
    for face in faces:
        for vertex in face:
            held.setdefault(vertex, values[corner])
            corner += 1
    return held


class LikeModo(unittest.TestCase):
    def check(self, name):
        case = CASES[name]
        modo = case['modo']
        vertices, faces, normals, uvs = made(case)
        self.assertEqual(len(vertices), len(modo['vertices']), name)
        for mine, theirs in zip(vertices, modo['vertices']):
            for a, b in zip(mine, theirs):
                self.assertAlmostEqual(a, b, delta=2e-4, msg=name)
        self.assertEqual(sorted(map(tuple, faces)), sorted(map(tuple, modo['faces'])), name)
        their_normals = per_vertex(modo['faces'], modo['normals'])
        their_uvs = per_vertex(modo['faces'], modo['uvs'])
        for vertex, normal in their_normals.items():
            for a, b in zip(normals[vertex], normal):
                self.assertAlmostEqual(a, b, delta=2e-3, msg='%s normal of %d' % (name, vertex))
        for vertex, uv in their_uvs.items():
            for a, b in zip(uvs[vertex], uv):
                self.assertAlmostEqual(a, b, delta=2e-3, msg='%s uv of %d' % (name, vertex))

    def test_three_sides(self):
        self.check('straight_3')

    def test_eight_sides(self):
        self.check('along_x_8')

    def test_along_each_axis(self):
        for name in ('along_y', 'along_z', 'along_minus_x'):
            self.check(name)

    def test_diagonal_and_slanted(self):
        self.check('diagonal')
        self.check('slanted')

    def test_a_bend_is_mitred(self):
        self.check('bent_4')

    def test_twist_in_radians(self):
        self.check('straight_4_twist_quarter')

    def test_radius_and_length_in_the_uvs(self):
        self.check('uneven_r03')


class Refinement(unittest.TestCase):
    def test_pieces_a_span_as_modo_cuts_them(self):
        # tools/probe_cl_curve_refinement.py: a zigzag, an arch and a gentle wave alike.
        for degrees, pieces in ((2, 90), (5, 36), (7, 25), (10, 18), (15, 12), (20, 9), (25, 7), (30, 6), (40, 4), (45, 4),
                                (50, 3), (60, 3), (89, 3), (4.99999985, 36)):
            self.assertEqual(eg.refine_pieces(degrees), pieces, degrees)

    def test_an_angle_never_set_cuts_29(self):
        self.assertEqual(eg.refine_pieces(eg.UNSET_ANGLE), 29)
        self.assertEqual(eg.refine_pieces(eg.REFINE_DEGREES), 29)
        self.assertEqual(eg.refine_pieces(None), 29)

    def test_each_span_cut_evenly(self):
        class Curve:
            def __init__(self):
                self.t = 0.0

            def SplineCount(self):
                return 2

            def BendCount(self):
                return 4

            def SetParam(self, t):
                self.t = t

            def Position(self):
                return (self.t, 0.0, 0.0)
        made = eg.spans_refined(Curve(), 45.0)
        self.assertEqual(len(made), 2 * 4 + 1)
        self.assertEqual([round(p[0], 6) for p in made], [round(k / 8.0, 6) for k in range(9)])


class Settings(unittest.TestCase):
    def test_curve_shape_carries_the_polygons(self):
        from unittest.mock import patch
        own = dict(render=True, radius=0.1, pixels=False, start=0.0, end=1.0, gradient=None, polygons=True, sides=6,
                   twist=[0.0, 0.5], refine=7.5)
        properties = types.ModuleType('moonray_modo.properties')
        properties.read = lambda item: {}
        import moonray_modo
        with patch.dict(sys.modules, {'moonray_modo.properties': properties}), \
                patch.object(moonray_modo, 'properties', properties, create=True), patch.object(eg, 'modo_curves', lambda item: own):
            shape = eg.curve_shape(object(), {})
        self.assertEqual((shape['polygons'], shape['twist'], shape['u'], shape['refine']), (6, [0.0, 0.5], 0.1, 7.5))

    def test_tubes_are_meshes_of_the_kits(self):
        item = types.SimpleNamespace(id='wires', name='Wires')
        shape = dict(polygons=4, root=0.1, tip=0.1, u=0.1, twist=None)
        strands = [([(0, 0, 0), (1, 0, 0)], 'Gold', None), ([(0, 1, 0), (1, 1, 0)], 'Gold', None), ([(0, 2, 0), (1, 2, 0)], 'Red', None)]
        meshes = eg.tube_meshes(item, strands, shape, [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0])
        self.assertEqual(sorted(m['material'] for m in meshes), ['Gold', 'Red'])
        gold = next(m for m in meshes if m['material'] == 'Gold')
        self.assertEqual(len(gold['vertices']), 2 * 12)
        corners = sum(len(face) for face in gold['faces'])
        self.assertEqual((len(gold['normals']), len(gold['uvs'])), (corners, corners))
        self.assertEqual(gold['identity'], 'wires|tube|Gold')
        self.assertTrue(all(max(face) < len(gold['vertices']) for face in gold['faces']))


if __name__ == '__main__':
    unittest.main()

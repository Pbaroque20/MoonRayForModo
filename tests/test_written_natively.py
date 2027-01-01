# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What the geometry adapter does of a scene's writing in Python's place, held against Python's own, to the letter and to the byte: a material's maps that come
to one colour (constant_maps, native-modo/constant_maps.cpp) and a polygon mesh as MoonLightIPR is handed it (moonlightipr_scene.mesh_payload, MR_pack_mesh in
native-modo/triangulate.cpp). On made-up materials and meshes, as many as there are ways for them to be awkward."""
import math
import random
import sys
import unittest
from array import array
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import constant_maps, moonlightipr_scene, rows  # noqa: E402


def has(name):
    return hasattr(rows._native(), name)


def number(chance):
    return chance.choice(('0', '1', '0.5', '-0.25', '1e-05', '+2', '.75', '3.', '%.12g' % chance.random(), '%.12g' % (chance.random() * 4 - 1), '-0', '1.5E+2'))


def colour(chance, kind='Rgb'):
    return '%s(%s)' % (kind, ', '.join(number(chance) for _ in range(chance.choice((1, 3, 3, 3)))))


def material(chance, most):
    """Lines as a Shader Tree material's are written: maps over maps, some of them images, on one line or several, and what reads them."""
    lines, names = [], []

    def value(plain=None):
        if names and chance.random() < .6:
            name = chance.choice(names)
            unit = chance.choice(('', ', 1', ', Rgb(1, 1, 1)', ',Rgb(1, 1, 1)', ', ' + colour(chance), ', ' + number(chance), ', Vec3(1, 1, 1)', ', Rgb(2)'))
            return 'bind(%s%s)' % (name, unit)
        return plain or colour(chance)

    def put(kind, name, held):
        whole = '%s("%s")' % (kind, name)
        if chance.random() < .3:
            lines.append('%s { %s }' % (whole, ', '.join('["%s"] = %s' % entry for entry in held)))
        else:
            lines.extend([whole + ' {'] + ['  ["%s"] = %s,' % entry for entry in held] + ['}'])
        names.append(whole)
    for k in range(most):
        own, way = chance.choice(constant_maps.OWN) + '%d/%d' % (most, k), chance.random()
        if way < .5:
            held = [('background', value()), ('foreground', value()), ('blend', str(chance.randrange(-1, 17))), ('opacity', value(number(chance)))]
            if chance.random() < .4:
                held.append(('mask', value(number(chance))))
            if chance.random() < .15:
                held = held[chance.randrange(3):] + [('mode', '0')]
            if chance.random() < .1:
                held += [chance.choice(held)[:1] + (value(),), ('other', '1')][:chance.choice((1, 2))]
            put('ModoTextureMap', own, held)
        elif way < .58:
            put('ModoTextureMap', own, [('mode', '10'), ('foreground', value()), ('background', colour(chance)), ('normal', colour(chance, 'Vec3')), ('coordinates', colour(chance))])
        elif way < .64:
            put('ModoTextureMap', own, chance.choice(([('mode', '11'), ('foreground', value()), ('background', value(number(chance)))],
                                                      [('mode', '4'), ('foreground', value()), ('distance', number(chance))])))
        elif way < .72:
            places = sorted(chance.random() for _ in range(chance.choice((1, 2, 4))))
            if chance.random() < .1:
                places.reverse()
            put('RampMap', own, [('ramp_type', '8'), ('input', value()), ('positions', '{%s}' % ', '.join('%.12g' % v for v in places)),
                                 ('colors', '{%s}' % ', '.join(colour(chance) for _ in places)), ('interpolations', '{%s}' % ', '.join(chance.choice(('1', '1', '1', '2')) for _ in places))])
        elif way < .78:
            put('ColorCorrectGammaMap', own, [('input', value()), ('gamma', value(chance.choice(('2.2', '0.45', '0', '1'))))])
        elif way < .86:
            put('ModoTextureMap', own, [('mode', '1')] + chance.choice(([], [('height', value(number(chance)))], [('normal', 'Rgb(0.5, 0.5, 1)'), ('height', '0')], [('normal', value())])))
            if chance.random() < .6:
                put('ModoNormalMap', own + '/way', [('input', chance.choice(('bind(%s)', 'bind(%s, Rgb(1, 1, 1))')) % names[-1])])
        elif way < .94:
            put('ImageMap', chance.choice((own, '/user/%d' % k)), [('texture', '"C:/pictures/a (%d), b.tx"' % k), ('gain', value())])
        else:
            lines.extend(chance.choice((['-- a word about "it"'], ['local held = %s' % names[-1]] if names else [], ['ModoTextureMap("%s") {' % own], ['  ["lone"] = 1,', '}'], [''])))
    for k in range(3):
        lines.append('DwaBaseMaterial("/modo/surface/%d") { ["albedo"] = %s, ["roughness"] = %s }' % (k, value(), value(number(chance))))
    return lines, ['bind(%s)' % chance.choice(names)] if names and chance.random() < .3 else []


@unittest.skipUnless(has('MR_folded'), 'needs the plug-in in the kit')
class Materials(unittest.TestCase):
    def test_the_same_lines_to_the_letter(self):
        chance, by_it, shorter = random.Random(2027), 0, 0
        for most in list(range(0, 40)) * 40:
            lines, asked = material(chance, most)
            made = constant_maps._natively(tuple(lines), tuple(asked))
            try:
                wanted = constant_maps._given_way(tuple(lines), tuple(asked))
            except (ValueError, OverflowError):
                # (A number that is not finite, or grew too large: left to Python, which says so.)
                self.assertIsNone(made)
                continue
            if made is not None:
                self.assertEqual(made, wanted)
                by_it += 1
                shorter += len(made) < len(lines)
        self.assertGreater(by_it, 1300)
        self.assertGreater(shorter, 900)

    def test_what_it_does_not_read_is_left_to_python(self):
        line = 'ModoTextureMap("/modo/graph/1/1") { ["background"] = %s, ["foreground"] = Rgb(1, 1, 1), ["blend"] = 2, ["opacity"] = 1 }'
        self.assertIsNotNone(constant_maps._natively((line % 'Rgb(0, 0, 0)', 'Held("x") { ["a"] = bind(ModoTextureMap("/modo/graph/1/1"), 1) }'), ()))
        for odd in ('Rgb(1_0, 0, 0)', 'Rgb(inf, 0, 0)', 'Rgb()', 'Rgb(é, 0, 0)', 'Rgb(1,\n0, 0)'):
            self.assertIsNone(constant_maps._natively((line % odd,), ()), odd)
        self.assertIsNone(constant_maps._natively(('a\0b',), ()))

    def test_it_is_what_a_writing_asks_first(self):
        lines = ('ModoTextureMap("/modo/graph/1/1") { ["background"] = Rgb(0, 0, 0), ["foreground"] = Rgb(1, 1, 1), ["blend"] = 0, ["opacity"] = 0.5 }',
                 'Held("x") { ["a"] = bind(ModoTextureMap("/modo/graph/1/1"), Rgb(1, 1, 1)) }')
        with mock.patch.dict(constant_maps._FOLDED, clear=True), mock.patch.object(constant_maps, '_given_way', side_effect=AssertionError('asked Python')):
            self.assertEqual(constant_maps.folded(list(lines)), ['Held("x") { ["a"] = Rgb(0.5, 0.5, 0.5) }'])


def polygon_mesh(chance, faces, shapes):
    """A mesh as the adapter hands one over, its faces of so many corners (shapes), each flat or nearly, some turned in on themselves."""
    points, corners, counts = [], [], []
    for _ in range(faces):
        size, at, wide = chance.choice(shapes), [chance.uniform(-5, 5) for _ in range(3)], chance.choice((1.0, 1e-3, 40.0))
        bent, start = chance.choice((0.0, 0.0, 1e-6, .05)), len(points) // 3
        for k in range(size):
            reach = wide * (chance.uniform(.2, 1) if size > 4 else 1)
            points.extend((at[0] + reach * math.cos(2 * math.pi * k / size), at[1] + reach * math.sin(2 * math.pi * k / size), at[2] + bent * wide * chance.random()))
            corners.append(start + k)
        if chance.random() < .3 and start:
            corners[-1] = chance.randrange(start + size)
        counts.append(size)
    total = len(corners)
    run = lambda width, count: rows.Rows(array('f', [chance.uniform(-1, 1) for _ in range(width * count)]), width, 'run:%d' % chance.getrandbits(60))
    mesh = {'name': 'a mesh', 'identity': 'mesh', 'vertices': rows.Rows(array('f', points), 3, 'points:%d' % chance.getrandbits(60)),
            'faces': rows.Faces(array('i', corners), array('i', counts), 'faces:%d' % chance.getrandbits(60)), 'smooth': chance.random() < .8}
    for key, width, count in (('normals', 3, total), ('hard_keys', 3, total), ('vertices_close', 3, len(points) // 3), ('uvs', 2, total)):
        if chance.random() < .5:
            mesh[key] = run(width, count)
    if chance.random() < .4:
        mesh['uv_sets'] = {'second': run(2, total)}
    if chance.random() < .5:
        mesh['face_materials'] = [chance.choice(('Steel', 'Glass', 'Unknown')) for _ in counts]
    return mesh


@unittest.skipUnless(has('MR_pack_mesh'), 'needs the plug-in in the kit')
class Meshes(unittest.TestCase):
    INDEX, SLOTS = {'': 0, 'Steel': 1, 'Glass': 2}, {'': 0, 'second': 2}

    def packed(self, mesh, natively, rest=False):
        asked = []

        def packing(*given, **more):
            asked.append(real(*given, **more) if natively else None)
            return asked[-1]
        real = rows.packed_mesh
        with mock.patch.dict(moonlightipr_scene._packed, clear=True), mock.patch.object(rows, 'packed_mesh', packing), mock.patch.object(
                moonlightipr_scene, 'rest_points', lambda held: held['vertices']), mock.patch.object(moonlightipr_scene, 'LASTING_FACES', 1 << 40):
            return moonlightipr_scene.mesh_payload(mesh, self.INDEX, self.SLOTS, rest=rest), asked == [None]

    def test_the_same_bytes_under_the_same_key(self):
        chance, by_it = random.Random(7), 0
        for turn in range(400):
            mesh = polygon_mesh(chance, chance.choice((1, 3, 40)), chance.choice(((3,), (4,), (3, 4), (3, 4, 5, 9), (6, 12))))
            rest = chance.random() < .3
            wanted, _ = self.packed(mesh, False, rest)
            made, left = self.packed(mesh, True, rest)
            self.assertEqual(made, wanted, turn)
            by_it += not left
        self.assertEqual(by_it, 400)

    def test_a_large_one_by_several_threads(self):
        chance = random.Random(11)
        for shapes in ((3,), (4,), (3, 4, 7)):
            mesh = polygon_mesh(chance, 30000, shapes)
            self.assertEqual(self.packed(mesh, True)[0], self.packed(mesh, False)[0])

    def test_what_is_wrong_with_one_is_said_as_before(self):
        mesh = {'name': 'a mesh', 'vertices': rows.Rows(array('f', [0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0]), 3, 'p'), 'faces': rows.Faces(array('i', [0, 1, 2, 3]), array('i', [4]), 'f')}
        self.assertFalse(self.packed(mesh, True)[1])
        bad = array('f', mesh['vertices'].data)
        bad[4] = float('nan')
        for other, said in ((dict(mesh, vertices=rows.Rows(bad, 3, 'q')), 'non-finite'), (dict(mesh, faces=rows.Faces(array('i', [0, 1, 2, 4]), array('i', [4]), 'g')), 'Invalid face'),
                            (dict(mesh, faces=rows.Faces(array('i', [0, 1, 2, 3]), array('i', [2, 2]), 'h')), 'Invalid face'),
                            (dict(mesh, uvs=rows.Rows(array('f', [float('inf')] * 8), 2, 'u')), 'invalid texture coordinates'),
                            (dict(mesh, uvs=rows.Rows(array('f', [0.0] * 6), 2, 'v')), 'must match its polygon corners')):
            for natively in (True, False):
                with self.subTest(said, natively=natively), self.assertRaisesRegex(ValueError, said):
                    self.packed(other, natively)


if __name__ == '__main__':
    unittest.main()

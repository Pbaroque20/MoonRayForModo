# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Texture Locator projections worked out at each point MoonRay shades (native-port/maps/ModoProjection, the MoonRay
Source Override "Texture Locator projections at each point", native.surface_projections): the map's settings
(coordinates.per_point) give, by the map's own arithmetic (written here as ModoProjectionMap.cc and XPU2's
sampleModoProjection have it), the very coordinates the corners are baked with (coordinates.face), for each projection
and axis, a turned and unevenly sized locator, and a layer's UV matrix, rotation and wraps."""
import math
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
for _m in ('lx', 'lxu', 'lxifc', 'modo'):
    sys.modules.setdefault(_m, types.ModuleType(_m))
from moonray_modo import coordinates  # noqa: E402


def by_axis(p, axis):
    return (p[1], p[2], p[0]) if axis == 0 else (p[0], p[2], p[1]) if axis == 1 else tuple(p)


def map_at(values, p, ng):
    """ModoProjectionMap::sample at a point of the world p with the polygon's facing normal ng."""
    projection, axis = values['projection'], values['axis']
    u = v = 0.0
    if projection == 5:
        x, y, z = [sum(values['camera%d' % i][j] * p[j] for j in range(3)) + values['camera%d' % i][3] for i in range(3)]
        focal, film, film_h, ortho = values['lens']
        sx, sy, width = values['shift']
        if ortho > 0.5:
            u, v = x / width + .5, y / (width * film_h / film) + .5
        elif z < -1e-6:
            u, v = (x / -z * focal - sx) / film + .5, (y / -z * focal - sy) / film_h + .5
    else:
        q = by_axis([sum(values['row%d' % i][j] * p[j] for j in range(3)) + values['row%d' % i][3] for i in range(3)], axis)
        if projection == 1:
            u, v = q[0] + .5, q[1] + .5
        elif projection == 2:
            u, v = .5 + math.atan2(q[0], q[2]) / (2 * math.pi), q[1] + .5
        elif projection == 3:
            length = max(1e-12, math.sqrt(sum(c * c for c in q)))
            u, v = .5 + math.atan2(q[0], q[2]) / (2 * math.pi), .5 + math.asin(max(-1, min(1, q[1] / length))) / math.pi
        elif projection == 4:
            n = [c * (-1 if axis == 1 else 1) for c in by_axis([sum(values['normal%d' % i][j] * ng[j] for j in range(3)) for i in range(3)], axis)]
            dominant = 0
            if abs(n[1]) > abs(n[0]):
                dominant = 1
            if abs(n[2]) > abs(n[dominant]):
                dominant = 2
            sign = 1 if n[dominant] >= 0 else -1
            u, v = ((-sign * q[2] + .5, q[1] + .5) if dominant == 0 else (q[0] + .5, -sign * q[2] + .5) if dominant == 1
                    else (sign * q[0] + .5, q[1] + .5))
    tu, tv = values['uv_u'], values['uv_v']
    return (tu[0] * u + tu[1] * v + tu[2], tv[0] * u + tv[1] * v + tv[2])


def locator(turn_deg=(20.0, 35.0, -10.0), size=(1.5, 0.7, 2.2), at=(0.3, -0.2, 0.5)):
    """A row-major world matrix (rows its axes), turned about X, Y, Z in turn and sized unevenly."""
    rx, ry, rz = [math.radians(a) for a in turn_deg]
    X = [[1, 0, 0], [0, math.cos(rx), math.sin(rx)], [0, -math.sin(rx), math.cos(rx)]]
    Y = [[math.cos(ry), 0, -math.sin(ry)], [0, 1, 0], [math.sin(ry), 0, math.cos(ry)]]
    Z = [[math.cos(rz), math.sin(rz), 0], [-math.sin(rz), math.cos(rz), 0], [0, 0, 1]]
    mul = lambda a, b: [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]  # noqa: E731
    r = mul(mul(X, Y), Z)
    rows = [[r[i][j] * size[i] for j in range(3)] for i in range(3)]
    return rows[0] + [0] + rows[1] + [0] + rows[2] + [0] + list(at) + [1]


def faces():
    """Small faces facing every which way, about the locator, none astride a spherical seam."""
    out = []
    for k in range(24):
        a, b = 2 * math.pi * (k + .3) / 24, math.pi * ((k * 7) % 11 + .5) / 12
        centre = [math.sin(b) * math.cos(a) * 1.3, math.cos(b) * 1.1, math.sin(b) * math.sin(a) * 1.2]
        t1 = [-math.sin(a), 0.0, math.cos(a)]
        t2 = [math.cos(b) * math.cos(a), -math.sin(b), math.cos(b) * math.sin(a)]
        e = 0.02
        out.append([[centre[i] + e * (s * t1[i] + r * t2[i]) for i in range(3)] for s, r in ((0, 0), (1, 0), (1, 1), (0, 1))])
    return out


def facing(polygon):
    n = [0.0, 0.0, 0.0]
    for p, q in zip(polygon, polygon[1:] + polygon[:1]):
        n[0] += (p[1] - q[1]) * (p[2] + q[2])
        n[1] += (p[2] - q[2]) * (p[0] + q[0])
        n[2] += (p[0] - q[0]) * (p[1] + q[1])
    return n


class PerPoint(unittest.TestCase):
    def layer(self, projection, axis, **extra):
        return dict({'projection': projection, 'axis': axis, 'locator_matrix': locator(), 'coordinate_key': 'modo_uv_x',
                     'uv_matrix': [1.1, 0.2, 0.05, -0.1, 0.9, 0.3], 'rotation': 0.4, 'scale': [2.0, 3.0]}, **extra)

    def agree(self, layer):
        values = coordinates.per_point(layer)
        identity = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
        for polygon in faces():
            baked = coordinates.face(layer, polygon, [], identity)
            for corner, want in zip(polygon, baked):
                got = map_at(values, corner, facing(polygon))
                # Spherical and cylindrical u may differ by a whole repeat where a face lies across the seam (the bake
                # mends it by adding one to u, which the layer's UV transform then carries): a repeat of the texture,
                # the same picture. Per point there is no seam to mend.
                step = (values['uv_u'][0], values['uv_v'][0])
                for k in (0, 1, -1):
                    if all(abs(g + k * s - w) < 1e-5 for g, w, s in zip(got, want, step)):
                        break
                else:
                    self.fail('%s axis %s: %s against %s' % (layer['projection'], layer['axis'], got, want))

    def test_each_projection_and_axis_as_baked(self):
        for projection in ('planar', 'cylindrical', 'spherical', 'cubic'):
            for axis in ('x', 'y', 'z'):
                self.agree(self.layer(projection, axis))

    def test_front_as_baked(self):
        coordinates.FRONT['camera'] = {'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0.2, 0.1, 6.0, 1], 'focal_mm': 40.0,
                                       'film_mm': 36.0, 'film_offset': [1.5, -2.0]}
        coordinates.FRONT['aspect'] = 1.6
        try:
            self.agree(self.layer('front', 'z'))
        finally:
            coordinates.FRONT['camera'] = None

    def test_uv_maps_and_others_stay_baked(self):
        self.assertIsNone(coordinates.per_point({'projection': 'uv'}))
        self.assertIsNone(coordinates.per_point({'projection': 'box'}))

    def test_the_baked_set_is_named_for_engines_that_read_it(self):
        self.assertEqual(coordinates.per_point(self.layer('planar', 'z'))['baked_name'], 'modo_uv_x')


if __name__ == '__main__':
    unittest.main()

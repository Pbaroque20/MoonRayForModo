# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay's CurvatureMap for MoonLightIPR, worked out at each vertex of a mesh and drawn as a vertex map.

MoonRay's CurvatureMap (moonshine CurvatureMap.ispc) compares a small patch round the shaded point with the same patch
pushed one unit along its normals: the area grows by 1 + 2H + K (H the mean curvature, K the Gaussian, in render space),
and ratio - 1 = 2H + K is its curvature, times the map's Scale, held to 0..1 and raised to its Power, convex where it
grows and concave where it shrinks (Invert takes each from 1; Composite is (concave - convex) / 2 + .5; All gives the
three as red, green and blue). Here H comes from the cotangent weights about each vertex and K from its angle defect,
over the mesh as it stands in the world: per vertex, where MoonRay works it out at each point. The wiring audit,
2026-12-07: a CurvatureMap was left out of MoonLightIPR."""
import math

PREFIX = '~curvature/'
# CurvatureMap's mode: 0 convex, 1 concave, 2 composite, 3 all (red concave, green convex, blue composite).
MODES = (0, 1, 2, 3)


def name(values):
    """The vertex map name a CurvatureMap's settings are drawn under: its scale, power, invert and mode."""
    def number(key, default):
        try:
            found = float(str(values.get(key, default)).rstrip('f'))
        except (TypeError, ValueError):
            return default
        return found if math.isfinite(found) else default
    invert = values.get('invert', False)
    invert = invert.strip().lower() in ('1', 'true') if isinstance(invert, str) else bool(invert)
    mode = int(number('mode', 3))
    return '%s%.9g/%.9g/%d/%d' % (PREFIX, number('scale', 1.0), number('power', 0.5), 1 if invert else 0, mode if mode in MODES else 3)


def parse(text):
    """(scale, power, invert, mode) from a name(); None for any other name."""
    if not text.startswith(PREFIX):
        return None
    try:
        scale, power, invert, mode = text[len(PREFIX):].split('/')
        return float(scale), float(power), invert == '1', int(mode)
    except ValueError:
        return None


def _transform(point, matrix):
    return [sum(point[j] * matrix[j * 4 + i] for j in range(3)) + matrix[12 + i] for i in range(3)]


def bends(vertices, faces, matrix=None):
    """2H + K at each vertex (MoonRay's ratio - 1), with the mesh placed by matrix (column-major, as a locator's)."""
    points = [_transform([float(v) for v in p[:3]], matrix) if matrix else [float(v) for v in p[:3]] for p in vertices]
    count = len(points)
    area = [0.0] * count
    angles = [0.0] * count
    laplace = [[0.0, 0.0, 0.0] for _ in range(count)]
    normal = [[0.0, 0.0, 0.0] for _ in range(count)]
    edges = {}
    sub = lambda a, b: (a[0] - b[0], a[1] - b[1], a[2] - b[2])  # noqa: E731
    dot = lambda a, b: a[0] * b[0] + a[1] * b[1] + a[2] * b[2]  # noqa: E731
    cross = lambda a, b: (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])  # noqa: E731
    for face in faces:
        face = [int(i) for i in face]
        for k in range(1, len(face) - 1):
            tri = (face[0], face[k], face[k + 1])
            a, b, c = (points[i] for i in tri)
            n = cross(sub(b, a), sub(c, a))
            twice = math.sqrt(dot(n, n))
            if twice < 1e-20:
                continue
            for corner in range(3):
                i, j, l = tri[corner], tri[(corner + 1) % 3], tri[(corner + 2) % 3]
                u, w = sub(points[j], points[i]), sub(points[l], points[i])
                # The angle at i, and the cotangent of it, which weighs the edge across from it (j, l).
                cosine, sine = dot(u, w), math.sqrt(dot(cross(u, w), cross(u, w)))
                angles[i] += math.atan2(sine, cosine)
                cot = cosine / max(sine, 1e-20)
                for x, y in ((j, l), (l, j)):
                    d = sub(points[x], points[y])
                    held = laplace[x]
                    held[0] += cot * d[0]
                    held[1] += cot * d[1]
                    held[2] += cot * d[2]
                area[i] += twice / 6.0
                normal[i] = [normal[i][m] + n[m] for m in range(3)]
                key = (min(j, l), max(j, l))
                edges[key] = edges.get(key, 0) + 1
    # A vertex on an open edge has no whole fan round it: its Gaussian curvature is left at 0 there.
    open_points = set()
    for (j, l), seen in edges.items():
        if seen == 1:
            open_points.update((j, l))
    out = []
    for i in range(count):
        if area[i] <= 0:
            out.append(0.0)
            continue
        n = normal[i]
        length = math.sqrt(dot(n, n)) or 1.0
        mean = 0.25 * dot(laplace[i], n) / (area[i] * length)   # (1 / 2A) sum cot (p_i - p_j) = 2H n
        gauss = 0.0 if i in open_points else (2.0 * math.pi - angles[i]) / area[i]
        out.append(2.0 * mean + gauss)
    return out


def values(bent, scale, power, invert, mode):
    """CurvatureMap's colour at a point whose 2H + K is bent: (red, green, blue)."""
    convex = min(1.0, max(0.0, bent * scale))
    concave = min(1.0, max(0.0, -bent * scale))
    if power != 1:
        convex, concave = convex ** power, concave ** power
    if invert:
        convex, concave = 1.0 - convex, 1.0 - concave
    composite = (concave - convex) * 0.5 + 0.5
    return {0: (convex,) * 3, 1: (concave,) * 3, 2: (composite,) * 3}.get(mode, (concave, convex, composite))


def weights(mesh, text, channel=0):
    """A CurvatureMap vertex map's numbers at each corner of each polygon (one channel of its colour), or None where text
    is not one."""
    found = parse(text)
    if found is None:
        return None
    vertices, faces, matrix = mesh['vertices'], mesh['faces'], mesh.get('matrix')
    key = (id(vertices), id(faces), tuple(float(v) for v in matrix) if matrix else None)
    held = _RECENT.get(key)
    if held is None or held[0] is not vertices or held[1] is not faces:
        held = (vertices, faces, bends(vertices, faces, matrix))
        # The last few meshes' (each channel of an All map asks once).
        while len(_RECENT) >= 4:
            _RECENT.pop(next(iter(_RECENT)))
        _RECENT[key] = held
    bent = held[2]
    return [values(bent[int(point)], *found)[channel] for face in faces for point in face]


_RECENT = {}

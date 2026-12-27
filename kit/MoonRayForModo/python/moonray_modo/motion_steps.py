# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Motion sub-samples: where a moving part stands at moments between the shutter's two ends, as Modo has it there, for XPU2
and MoonLightIPR (the user, 2026-12-17: "subsamples takes in the actual rotation, but rotation keys does a chain of a -> b").

The engines are given each part where the shutter opens and where it closes, and turn it from one to the other the shorter way
round. A propeller three quarters of a turn on by then was blurred a quarter of a turn the other way, one that turns faster as
it goes evenly, and what flies along a curve along its chord. A part is asked for at one more moment, and where the way between
its ends does not lead there (and to where it stands at the frame), at as many moments as the camera has Rotation Motion Keys,
or more where it turns further. What the ends do tell is left as it was. MoonRay itself takes two ends and no more."""
import math

# How far off, as a share of the part's size or of its way, whichever is more, the way between the ends may lead.
SEEN = 0.01
# The one more moment, as a share of the shutter: a part that has turned any whole number of times by the end has not here.
PROBE = 0.29
# How far a part turns from one moment to the next at most, in degrees: as far as sixteen keys over half a turn, between which
# XPU2 moves its points along straight lines.
APART = 12.0
# The most points of one part at all its moments together that a part is given more moments than the camera's keys for (XPU2
# keeps the part's points, as they are subdivided, at each).
ROOM = 4000000
# What the scene's text calls a geometry's steps: this and the geometry's own name (lines).
NAMED = '/modo/xpu2/motion'


def _rows(m):
    return [[float(m[4 * r + c]) for c in range(3)] for r in range(3)]


def _turn(m):
    """A transform's turn, as a quaternion (x, y, z, w), its rows, and whether it mirrors; None for one that is flat."""
    rows = _rows(m)
    size = [math.sqrt(sum(v * v for v in row)) for row in rows]
    if min(size) <= 0.0 or not all(map(math.isfinite, size)):
        return None
    a, b, c = rows
    mirrored = (a[1] * b[2] - a[2] * b[1]) * c[0] + (a[2] * b[0] - a[0] * b[2]) * c[1] + (a[0] * b[1] - a[1] * b[0]) * c[2] < 0.0
    if mirrored:
        size = [-v for v in size]
    r = [[v / size[k] for v in rows[k]] for k in range(3)]
    trace = r[0][0] + r[1][1] + r[2][2]
    if trace > 0.0:
        s = 2.0 * math.sqrt(trace + 1.0)
        q = [(r[1][2] - r[2][1]) / s, (r[2][0] - r[0][2]) / s, (r[0][1] - r[1][0]) / s, .25 * s]
    else:
        i = max(range(3), key=lambda k: r[k][k])
        j, k = (i + 1) % 3, (i + 2) % 3
        s = 2.0 * math.sqrt(max(1e-30, 1.0 + r[i][i] - r[j][j] - r[k][k]))
        q = [0.0, 0.0, 0.0, (r[j][k] - r[k][j]) / s]
        q[i], q[j], q[k] = .25 * s, (r[i][j] + r[j][i]) / s, (r[i][k] + r[k][i]) / s
    length = math.sqrt(sum(v * v for v in q)) or 1.0
    return [v / length for v in q], rows, mirrored


def _parts(m):
    """A transform's turn (_turn), what it does before that turn (its scale and its shear, 3 x 3), and whether it mirrors; None
    for one that is flat."""
    found = _turn(m)
    if found is None:
        return None
    q, rows, mirrored = found
    turned = _turned(q)
    return q, [[sum(rows[i][k] * turned[j][k] for k in range(3)) for j in range(3)] for i in range(3)], mirrored


def _turned(q):
    x, y, z, w = q
    return [[1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w)],
            [2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w)],
            [2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)]]


def _angle(a, b):
    """The angle (radians, at most half a turn) between two turns (_turn)."""
    if a is None or b is None:
        return 0.0
    return 2.0 * math.acos(min(1.0, abs(sum(p * q for p, q in zip(a[0], b[0])))))


def turn(first, last):
    """The angle (radians, at most half a turn) between two transforms."""
    return _angle(_turn(first), _turn(last))


def _solve(a, b):
    """x of the 3 x 3 a x = b, or None."""
    def det(m):
        return (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
                + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))
    whole = det(a)
    if not whole or not math.isfinite(whole):
        return None
    return [det([[b[r] if k == c else a[r][k] for k in range(3)] for r in range(3)]) / whole for c in range(3)]


def between(first, last, share, pivot=None):
    """Where the engines put a part between two transforms: turned the shorter way round about a point that slides along a
    straight line, the one of it that moves least (XPU2's turnedAt) or the one given (MoonLightIPR's blendTransform)."""
    a, b = _parts(first), _parts(last)
    if a is None or b is None or a[2] != b[2]:
        return [p + (q - p) * share for p, q in zip(first, last)]
    qa, qb = a[0], b[0]
    cosine = sum(p * q for p, q in zip(qa, qb))
    if cosine < 0.0:
        qb, cosine = [-v for v in qb], -cosine
    if cosine < 0.9999999:
        angle = math.acos(min(1.0, cosine))
        wa, wb = math.sin((1.0 - share) * angle) / math.sin(angle), math.sin(share * angle) / math.sin(angle)
    else:
        wa, wb = 1.0 - share, share
    q = [wa * p + wb * r for p, r in zip(qa, qb)]
    length = math.sqrt(sum(v * v for v in q)) or 1.0
    turned = _turned([v / length for v in q])
    shape = [[p + (r - p) * share for p, r in zip(one, other)] for one, other in zip(a[1], b[1])]
    rows = [[sum(shape[i][j] * turned[j][c] for j in range(3)) for c in range(3)] for i in range(3)]
    l0, l1, p0, p1 = _rows(first), _rows(last), list(first[12:15]), list(last[12:15])
    if pivot is None:
        d = [[l1[r][c] - l0[r][c] for c in range(3)] for r in range(3)]
        square = [[sum(d[r][k] * d[c][k] for k in range(3)) for c in range(3)] for r in range(3)]
        trace = square[0][0] + square[1][1] + square[2][2]
        if trace > 1e-10 * max(max(abs(v) for row in l0 for v in row) ** 2, 1e-30):
            for k in range(3):
                square[k][k] += 1e-7 * trace
            pivot = _solve(square, [-sum(d[r][k] * (p1[k] - p0[k]) for k in range(3)) for r in range(3)])
        pivot = pivot or [0.0, 0.0, 0.0]
    at = lambda l, p: [sum(pivot[r] * l[r][c] for r in range(3)) + p[c] for c in range(3)]
    w0, w1 = at(l0, p0), at(l1, p1)
    place = [w0[c] + (w1[c] - w0[c]) * share - sum(pivot[r] * rows[r][c] for r in range(3)) for c in range(3)]
    return [rows[0][0], rows[0][1], rows[0][2], 0.0, rows[1][0], rows[1][1], rows[1][2], 0.0,
            rows[2][0], rows[2][1], rows[2][2], 0.0, place[0], place[1], place[2], 1.0]


def corners(mesh):
    """The corners of a mesh's bounds, in its own space."""
    from .rows import bounds
    points = mesh.get('vertices') or ()
    held = bounds(points)
    if held is None:
        if not len(points):
            return []
        held = [min(p[k] for p in points) for k in range(3)], [max(p[k] for p in points) for k in range(3)]
    low, high = held
    return [[(low, high)[(n >> k) & 1][k] for k in range(3)] for n in range(8)]


def _placed(points, m):
    return [[p[0] * m[c] + p[1] * m[4 + c] + p[2] * m[8 + c] + m[12 + c] for c in range(3)] for p in points]


def _apart(one, other):
    return max(math.sqrt(sum((a - b) ** 2 for a, b in zip(p, q))) for p, q in zip(one, other))


def told(points, first, last, probe, middle=None, frame=.5):
    """Whether the engines find a part's way over the shutter from what they are given without its moments. XPU2 has its two
    ends; MoonLightIPR goes by way of middle, where it stands at the frame (that share of the shutter), its middle along
    straight lines. probe: where it stood PROBE of the way through. points: its corners (corners), which must be nowhere
    further off than can be seen."""
    if not points:
        return True
    opening, ending = _placed(points, first), _placed(points, last)
    limit = SEEN * max(_apart(opening[:1], opening[7:]), _apart(opening, ending))

    def near(way, where):
        return _apart(_placed(points, way), _placed(points, where)) <= limit
    if not near(between(first, last, PROBE), probe):
        return False
    centre = [(a + b) / 2 for a, b in zip(points[0], points[7])]
    if middle is None or not 0.0 < frame < 1.0:
        return near(between(first, last, PROBE, centre), probe)
    if not near(between(first, last, frame), middle):
        return False
    return near(between(first, middle, PROBE / frame, centre) if PROBE < frame
                else between(middle, last, (PROBE - frame) / (1.0 - frame), centre), probe)


def moments(read, count, most):
    """A part's transforms at even moments, read(how many) giving them: count of them, or as many as a part that turns more
    than APART from one to the next needs where it turns fastest, at most most. Read twice at most: a part that turned more than
    half a turn from one moment to the next was read as turning the other way, and says so the second time."""
    held = read(count)
    turns = [_turn(m) for m in held]
    widest = math.degrees(max(_angle(a, b) for a, b in zip(turns, turns[1:])))
    wanted = min(most, int(math.ceil(widest * (count - 1) / APART - 1e-6)) + 1)
    return read(wanted) if wanted > count else held


def _most(mesh, count):
    from .camera_motion import MOST_KEYS
    points = len(mesh.get('vertices') or ())
    if mesh.get('subdivision'):
        points *= 4 ** min(6, int(mesh.get('subdivision_level') or 0))
    return max(count, min(MOST_KEYS, ROOM // max(1, points)))


def lines(owner, copies, held):
    """The scene's own words for XPU2 (cpu_scene.h, motionSteps): a UserData named after the geometry it is of, MoonRay
    reading none that no geometry names. copies: which of an instancer's copies the steps are of, in the order held has
    them, all with as many moments; none for a mesh placed alone."""
    from .rdla import array, number, string
    if not held:
        return []
    return ['UserData(%s) {' % string(NAMED + owner),
            '  ["int_key"] = "copies",', '  ["int_values"] = %s,' % array(str(int(copy)) for copy in copies),
            '  ["float_key"] = "steps",',
            # Three numbers a row, the fourth being 0, 0, 0 and 1.
            '  ["float_values_0"] = %s,' % array(number(m[4 * r + c]) for steps in held for m in steps for r in range(4) for c in range(3)), '}']


def of_copies(steps, places=None):
    """(copies, their steps) for lines, of an instancer's instances_steps: those that have them, all brought to the most
    moments any has (every engine takes one count an instancer). places: which of them the instancer places, all by default."""
    chosen = [(k, steps[place]) for k, place in enumerate(range(len(steps)) if places is None else places) if steps[place]]
    most = max((len(held) for _, held in chosen), default=0)
    return [k for k, _ in chosen], [held if len(held) == most else at_moments(held, most) for _, held in chosen]


def at_moments(held, count):
    """Transforms at even moments as count of them, between the two about each (between)."""
    out = []
    for k in range(count):
        place = k * (len(held) - 1) / (count - 1)
        index = min(int(place), len(held) - 2)
        out.append(list(held[-1]) if k == count - 1 else between(held[index], held[index + 1], place - index) if place > index else list(held[index]))
    return out


def read(document, snapshot, time, endpoints, fps):
    """follow, asked of Modo: the scene (modo.Scene) at time (seconds), its shutter's ends (frames from it)."""
    span = float(endpoints[1]) - float(endpoints[0])
    items, held = {}, {}

    def asked(identity, share):
        if identity not in items:
            try:
                items[identity] = document.item(identity)
            except LookupError:
                items[identity] = None
        if items[identity] is None:
            return None
        try:
            if share not in held:       # one reader a moment, for all parts
                from .host import places
                held[share] = places(document, time + (endpoints[0] + share * span) / fps)
            return held[share](items[identity])
        except (LookupError, RuntimeError, TypeError, AttributeError):
            return None
    return follow(snapshot, asked, -float(endpoints[0]) / span)


def follow(snapshot, asked, frame):
    """Puts the sub-samples into a scene read with its motion (motion.apply_motion): a mesh's matrix_steps, its transforms at
    even moments from the shutter's opening to its closing, or its copies' instances_steps, one list a copy, None where the
    ends tell the way. asked(item's identity, share of the shutter): where Modo has an item then, None for one that has no
    place of its own. frame: the frame's own share of the shutter. How many parts were given them."""
    from .camera_motion import KEYS, ROTATION, values
    from .motion import alike
    camera = snapshot.get('camera') or {}
    chosen = values({key: camera[key] for key in (ROTATION, KEYS) if key in camera})
    count = chosen[KEYS]
    if not chosen[ROTATION] or count < 3:
        return 0
    found = {}

    def steps(item, points, first, last, middle, most):
        if first == last and (middle is None or middle == first):
            return None
        if item not in found:
            # The part's own item stands where the part does as the shutter opens, or the part is not placed by it (a copy of
            # Modo's replicators, a mesh evaluated where it stands).
            opening = asked(item, 0.0)
            found[item] = None if opening is None or not alike(opening, first) else {}
        held = found[item]
        if held is None:
            return None
        if 'probe' not in held:
            held['probe'] = asked(item, PROBE)
        if held['probe'] is None:
            return None
        if told(points, first, last, held['probe'], middle, frame):
            return None
        if most not in held:
            held[most] = moments(lambda n: [list(first)] + [asked(item, k / (n - 1)) or list(first) for k in range(1, n - 1)] + [list(last)], count, most)
        return held[most]

    given = 0
    for mesh in snapshot.get('meshes') or ():
        mesh.pop('matrix_steps', None)
        mesh.pop('instances_steps', None)
        if mesh.get('volumetric') or mesh.get('_ocean_plane'):
            continue
        if mesh.get('instances') and mesh.get('instances_close'):
            names = mesh.get('instance_ids') or []
            if len(names) != len(mesh['instances']):
                continue
            points = corners(mesh)
            middles = mesh.get('instances_frame') or [None] * len(names)
            most = _most(mesh, count)
            all_steps = [steps(str(name).split('|')[0], points, first, last, middle, most)
                         for name, first, last, middle in zip(names, mesh['instances'], mesh['instances_close'], middles)]
            if any(all_steps):
                mesh['instances_steps'] = all_steps
                given += sum(1 for held in all_steps if held)
        elif 'matrix_close' in mesh and 'instances' not in mesh:
            item = str(mesh.get('source_item') or str(mesh.get('identity', '')).split('|')[0])
            first, last = mesh.get('matrix'), mesh['matrix_close']
            if first is None or (first == last and mesh.get('matrix_frame') in (None, first)):
                continue
            held = steps(item, corners(mesh), first, last, mesh.get('matrix_frame'), _most(mesh, count))
            if held:
                mesh['matrix_steps'] = held
                given += 1
    return given

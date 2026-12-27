# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Navigating the render camera from the preview window with RT on (the user, 2026-12-17: camera navigation in the
preview), as Modo's viewports navigate: Alt and the left button tumbles about a point ahead of the camera, with Shift it
pans, with Ctrl it dollies; the wheel dollies. Each step places the camera (place) as a viewport's navigation through it
would, and RT follows it as it follows a viewport's drag.

Matrices are the kit's: 16 numbers, row by row, a point times the matrix (the rows are the camera's X, Y and Z axes and
its position; it looks down -Z), as host.world_matrix reads them."""
import math

UP = (0.0, 1.0, 0.0)
# Degrees of tumble for each pixel the mouse moves; of the view's height, the share a pan or dolly moves.
TUMBLE_DEGREES = 0.3
PAN_SHARE = 1.0
DOLLY_SHARE = 2.0
# The nearest the point tumbled about comes, in scene units, where the camera says nothing nearer.
NEAREST_PIVOT = 0.01


def _rows(m):
    return [list(m[0:3]), list(m[4:7]), list(m[8:11]), list(m[12:15])]


def _matrix(x, y, z, p):
    return [x[0], x[1], x[2], 0.0, y[0], y[1], y[2], 0.0, z[0], z[1], z[2], 0.0, p[0], p[1], p[2], 1.0]


def _turn(v, axis, degrees):
    """v turned about a unit axis through the origin (Rodrigues)."""
    a = math.radians(degrees)
    c, s = math.cos(a), math.sin(a)
    k = axis
    d = k[0] * v[0] + k[1] * v[1] + k[2] * v[2]
    cross = (k[1] * v[2] - k[2] * v[1], k[2] * v[0] - k[0] * v[2], k[0] * v[1] - k[1] * v[0])
    return [v[i] * c + cross[i] * s + k[i] * d * (1.0 - c) for i in range(3)]


def _unit(v):
    n = math.sqrt(sum(c * c for c in v))
    return [c / n for c in v] if n > 0 else list(v)


def tumbled(m, yaw, pitch, distance):
    """The camera turned yaw degrees about the world's up and pitch degrees about its own X, both through the point
    distance ahead of it (down its -Z), as Modo's viewport tumbles."""
    _, _, z, p = _rows(m)
    distance = max(NEAREST_PIVOT, float(distance))
    forward = _unit([-c for c in z])
    return tumbled_about(m, yaw, pitch, [p[i] + forward[i] * distance for i in range(3)])


def tumbled_about(m, yaw, pitch, pivot):
    """The camera turned yaw degrees about the world's up and pitch degrees about its own X, both through pivot (a point
    in the world: the selection's centre, wherever it now is in the view, as Modo's viewport orbits the selection)."""
    x, y, z, p = _rows(m)
    sx, sy, sz = (math.sqrt(sum(c * c for c in r)) for r in (x, y, z))
    pivot = [float(v) for v in pivot]
    offset = [p[i] - pivot[i] for i in range(3)]
    # About the world's up.
    x, y, z, offset = (_turn(v, UP, yaw) for v in (x, y, z, offset))
    # About the camera's own X as it now stands.
    axis = _unit(x)
    y, z, offset = (_turn(v, axis, pitch) for v in (y, z, offset))
    x, y, z = ([c * s / (math.sqrt(sum(c * c for c in v)) or 1.0) for c in v] for v, s in ((x, sx), (y, sy), (z, sz)))
    return _matrix(x, y, z, [pivot[i] + offset[i] for i in range(3)])


def panned(m, right, up):
    """The camera moved along its own X by right and its Y by up (scene units)."""
    x, y, z, p = _rows(m)
    ux, uy = _unit(x), _unit(y)
    return _matrix(x, y, z, [p[i] + ux[i] * right + uy[i] * up for i in range(3)])


def dollied(m, forward):
    """The camera moved forward (down its -Z) by forward scene units; back where it is negative."""
    x, y, z, p = _rows(m)
    uz = _unit(z)
    return _matrix(x, y, z, [p[i] - uz[i] * forward for i in range(3)])


def distance_to(m, point):
    """How far a point is from the camera's position."""
    p = _rows(m)[3]
    return math.sqrt(sum((float(point[i]) - p[i]) ** 2 for i in range(3)))


def step(m, kind, dx, dy, height, distance, fov, pivot=None):
    """The camera after a mouse move of dx, dy pixels (y down the window) in a preview height pixels tall: kind 'tumble',
    'pan' or 'dolly'. distance is how far ahead the camera's point of interest is; fov its vertical angle (radians). pivot:
    a point the tumble turns about (the selection's centre), and the pan and dolly go by its distance; None, the point
    distance ahead."""
    if pivot is not None:
        distance = max(NEAREST_PIVOT, distance_to(m, pivot))
    if kind == 'tumble':
        if pivot is not None:
            return tumbled_about(m, -dx * TUMBLE_DEGREES, -dy * TUMBLE_DEGREES, pivot)
        return tumbled(m, -dx * TUMBLE_DEGREES, -dy * TUMBLE_DEGREES, distance)
    across = 2.0 * max(NEAREST_PIVOT, distance) * math.tan(max(1e-3, fov) / 2.0)  # the view's height at that distance
    per = across / max(1.0, float(height))
    if kind == 'pan':
        return panned(m, -dx * per * PAN_SHARE, dy * per * PAN_SHARE)
    if kind == 'dolly':
        return dollied(m, (dx - dy) * per * DOLLY_SHARE)
    return list(m)


def selection_centre(scene):
    """The middle of the selected items in the world (each mesh by its bounding box, any other item by its place), or
    None where nothing is selected but cameras and lights. In Modo."""
    from .host import world_matrix
    points = []
    for item in scene.selected:
        try:
            if item.type in ('camera',) or 'light' in item.type.lower():
                continue
            world = world_matrix(item)
            centre = [0.0, 0.0, 0.0]
            if item.type == 'mesh':
                try:
                    low, high = item.geometry.boundingBox
                    centre = [(float(low[i]) + float(high[i])) / 2.0 for i in range(3)]
                except Exception:
                    pass
            points.append([sum(centre[k] * world[4 * k + j] for k in range(3)) + world[12 + j] for j in range(3)])
        except Exception:
            continue
    if not points:
        return None
    return [sum(p[i] for p in points) / len(points) for i in range(3)]


def selection_bounds(scene):
    """The box the selected items take up in the world (each mesh by its bounding box's corners carried into the world,
    any other item by its place): (low, high), or None where nothing is selected but cameras and lights. In Modo."""
    from .host import world_matrix
    points = []
    for item in scene.selected:
        try:
            if item.type in ('camera',) or 'light' in item.type.lower():
                continue
            world = world_matrix(item)
            corners = [[0.0, 0.0, 0.0]]
            if item.type == 'mesh':
                try:
                    low, high = item.geometry.boundingBox
                    corners = [[float((low, high)[(corner >> k) & 1][k]) for k in range(3)] for corner in range(8)]
                except Exception:
                    pass
            for p in corners:
                points.append([sum(p[k] * world[4 * k + j] for k in range(3)) + world[12 + j] for j in range(3)])
        except Exception:
            continue
    if not points:
        return None
    return [min(p[i] for p in points) for i in range(3)], [max(p[i] for p in points) for i in range(3)]


def framed(m, low, high, fov, aspect=1.0, margin=1.1):
    """The camera fitted to a box, as Fit Selected does in a Modo viewport (Shift+A; the user, 2026-12-18): its turn kept,
    moved so that the box's middle is straight ahead and a sphere about the box fills the narrower of the picture's two
    angles, with margin to spare. fov: the vertical angle in radians; aspect: the film's width over its height. Returns
    (the matrix, the distance to the box's middle)."""
    x, y, z, _ = _rows(m)
    centre = [(float(low[i]) + float(high[i])) / 2.0 for i in range(3)]
    radius = max(1e-6, 0.5 * math.sqrt(sum((float(high[i]) - float(low[i])) ** 2 for i in range(3))))
    half = 0.5 * min(fov, 2.0 * math.atan(math.tan(fov / 2.0) * max(1e-6, aspect)))
    distance = margin * radius / max(1e-6, math.sin(half))
    back = _unit(z)  # the camera looks down -Z
    return _matrix(x, y, z, [centre[i] + back[i] * distance for i in range(3)]), distance


def _inverse(m):
    from .render_booleans import inverse
    return inverse([float(v) for v in m])


def _times(a, b):
    return [sum(a[4 * i + k] * b[4 * k + j] for k in range(4)) for i in range(4) for j in range(4)]


def local_of(world, parent_world):
    """The matrix that, under a parent at parent_world, stands at world (a point times local times parent)."""
    return list(world) if parent_world is None else _times(world, _inverse(parent_world))


def keys_everything():
    """Whether Modo's Auto Key is set to All: a value then makes a key on a channel without one too. (Animated, its default, and Off
    key what has keys: transform.channel does so in both, tools/probe_cl_camera_place.py.)"""
    import lx
    try:
        return str(lx.eval('anim.autoKey ?')).lower() == 'all'
    except Exception:
        return False


def keyed(channel):
    """Whether a channel has a key. (Its isAnimated says no of a single one.)"""
    import lx
    reader = channel.item.scene.chanRead
    reader.set(lx.symbol.s_ACTIONLAYER_EDIT)
    try:
        return reader.Envelope(channel.item, channel.index) is not None
    except (LookupError, RuntimeError):
        return False


def write(channels, values, everything):
    """Channels given values as Modo's own tools give them: a key at the current time where a channel has keys, and where
    everything is keyed. (modo's Channel.set leaves the keys of a channel and hides them under one value for all times: an
    animated camera navigated in the preview stood still in the animation, up to 2026-12-27.)"""
    for channel, value in zip(channels, values):
        writer = channel.item.scene.chanWrite
        writer.set()  # the edit layer, at the current time
        writer.DoubleKey(channel.item, channel.index, float(value), everything)


def nearest_angles(angles, now, middle):
    """The same turn in the angles nearest to those there now (radians, about X, Y and Z): a key of 10 degrees between keys of 370
    would have the camera spin on its way from one to the next. middle: the one turned second, by which the turn's other set of
    angles goes the rest of the half turn."""
    def near(values):
        return [value + 2.0 * math.pi * round((there - value) / (2.0 * math.pi)) for value, there in zip(values, now)]
    other = [math.pi - value if i == middle else value + math.pi for i, value in enumerate(angles)]
    return min((near(values) for values in (angles, other)), key=lambda values: sum(abs(a - b) for a, b in zip(values, now)))


def command(name, matrix, camera):
    return '!moonray.preview.%s {%s} {%s}' % (name, ' '.join('%.9g' % value for value in matrix), camera)


class Drag:
    """A camera moved step by step, so that one Undo takes all of it back, as after a drag in a viewport (a step every 50 ms with
    an undo each filled Modo's list of them, up to 2026-12-27). The steps are run by moonray.preview.moveCamera, which leaves no
    undo; at the end the camera is put back so where it began, and placed once by moonray.preview.placeCamera, which does.
    run: runs a command (lx.eval). makes: placing the camera makes something new (makes_new), which is then done first, where it
    stands, with an undo of its own."""

    def __init__(self, run, camera, start, makes=False):
        self.run, self.camera, self.start, self.makes, self.last = run, camera, list(start), makes, None

    def to(self, matrix):
        if self.last is None and self.makes:
            self.run(command('placeCamera', self.start, self.camera))
        self.last = list(matrix)
        self.run(command('moveCamera', self.last, self.camera))

    def end(self):
        last, self.last = self.last, None
        if last is not None:
            self.run(command('moveCamera', self.start, self.camera))
            self.run(command('placeCamera', last, self.camera))


def makes_new(item):
    """Whether placing an item makes something it had not: a position or a rotation of its own, or a key (write)."""
    if keys_everything():
        return True
    kinds = {'translation': False, 'rotation': False}
    for held in item.itemGraph('xfrmCore').reverse():
        if held.type in kinds:
            kinds[held.type] = True
            if any(keyed(channel) for channel in held.channels() if channel.name[:4] in ('pos.', 'rot.')):
                return True
    return not all(kinds.values())


def place(item, world):
    """The item put at a world matrix through its parent, in its own rotation order, its scale kept, with keys where Modo's own
    tools make them (write). In Modo (a command's body: the channels are written as the command's edits)."""
    import modo
    from .host import world_matrix
    parent = item.parent
    local = local_of(world, world_matrix(parent) if parent is not None else None)
    x, y, z, p = _rows(local)
    rows = [_unit(x), _unit(y), _unit(z)]
    try:
        order = str(item.rotation.channel('order').get()) if item.rotation is not None else 'xyz'
    except Exception:
        order = 'xyz'
    order = order.lower() if len(order) == 3 and set(order.lower()) == set('xyz') else 'xyz'
    turned = modo.Matrix4([row + [0.0] for row in rows] + [[0.0, 0.0, 0.0, 1.0]])
    everything = keys_everything()
    position, rotation = ([held.channel(name + axis) for axis in 'XYZ'] for held, name in ((item.position, 'pos.'), (item.rotation, 'rot.')))
    write(position, p, everything)
    write(rotation, nearest_angles(turned.asEuler(order=order), [channel.get() for channel in rotation], 'xyz'.index(order[1])), everything)

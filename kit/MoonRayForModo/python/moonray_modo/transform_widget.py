# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's transform tools in the preview's picture (the user, 2026-12-30: "let's add support for transform widget by using the
users hotkeys for those commands, with the drop tool as well", "in preview window").

Which handles are shown is what Modo's own tool is: Move, Rotate, Scale, or Transform with all of them, begun and dropped by
whatever keys the user has given those commands (transform_tool). They stand where Modo's action center puts them
(action_center), as large on screen whatever the distance. A pull on one is told in the world (Pull.to: a move, a turn, a scale),
and what the items' channels become from what they were as it began, never from the step before (Held.values).

Nothing here knows of Modo or Qt: a Frame is where the widget lies in the picture, from the camera that was made with."""
import math

from .selection_outline import projector

MOVE, ROTATE, SCALE = 'move', 'rotate', 'scale'
# Modo's tools and the handles each shows.
TOOLS = {'TransformMove': (MOVE,), 'TransformRotate': (ROTATE,), 'TransformScale': (SCALE,), 'Transform': (MOVE, ROTATE, SCALE)}
# On screen, in pixels: how far the arrows reach, the rings and the scale's cubes, how near a pointer takes hold.
REACH, RING, CUBE, NEAR = 92.0, 70.0, 48.0, 8.0
# The squares that move along two axes: from here to here along both, as a part of the arrows' reach.
SQUARE = (0.28, 0.46)
AXES = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
# With Ctrl held: whole tenths of a unit's digit, whole steps of so many degrees, whole tenths.
TURN_STEP, SCALE_STEP = 15.0, 0.1
# The places round a ring: each the cosine and the sine of its angle.
ROUND = tuple((math.cos(2.0 * math.pi * k / 96.0), math.sin(2.0 * math.pi * k / 96.0)) for k in range(97))


def add(a, b, by=1.0):
    return [a[i] + b[i] * by for i in range(3)]


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def unit(v):
    length = math.sqrt(dot(v, v))
    return [c / length for c in v] if length > 1e-30 else [0.0, 0.0, 0.0]


def turned(v, axis, degrees):
    """v turned about a unit axis through the origin."""
    angle = math.radians(degrees)
    c, s, along = math.cos(angle), math.sin(angle), dot(axis, v)
    across = cross(axis, v)
    return [v[i] * c + across[i] * s + axis[i] * along * (1.0 - c) for i in range(3)]


class Frame:
    """The widget as it lies in the picture: centre and axes in the world, the picture's camera (a scene's record) and size in
    pixels, and where that picture is shown (x, y, width, height on screen)."""

    def __init__(self, camera, width, height, shown, centre, axes=AXES, rings=None):
        self.camera, self.width, self.height, self.shown = camera, int(width), int(height), tuple(float(v) for v in shown)
        self.centre, self.axes = [float(v) for v in centre], [unit(a) for a in axes]
        # What its rings go round, where that is not the axes: an item's rotation channels turn about ways of their own.
        self.rings = [unit(a) for a in rings] if rings else self.axes
        self._project = projector(camera, width, height)
        self.middle = self.at(self.centre)
        # What a pixel is there: across the view, both ways.
        matrix = camera['matrix']
        self.right, self.up, self.back = unit(matrix[0:3]), unit(matrix[4:7]), unit(matrix[8:11])
        self.unit_pixels = 0.0
        if self.middle is not None:
            step = 1e-3 * max(1e-6, math.sqrt(sum((self.centre[i] - matrix[12 + i]) ** 2 for i in range(3))))
            side = self.at(add(self.centre, self.right, step))
            if side is not None:
                self.unit_pixels = math.hypot(side[0] - self.middle[0], side[1] - self.middle[1]) / step

    def at(self, point):
        """Where a point of the world is on screen, or None behind the camera."""
        seen = self._project(point)
        if seen is None:
            return None
        left, top, width, height = self.shown
        return left + seen[0] * width, top + seen[1] * height

    def ray(self, x, y):
        from .focus import ray
        left, top, width, height = self.shown
        return ray(self.camera, self.width, self.height, (x - left) / max(1e-9, width), (y - top) / max(1e-9, height))

    def length(self, pixels):
        """So many pixels at the centre, in the world."""
        return pixels / self.unit_pixels if self.unit_pixels > 0 else 0.0

    def seen(self):
        return self.middle is not None and self.unit_pixels > 0

    def toward(self):
        """The way from the centre to the eye."""
        if self.camera.get('projection', 'persp') == 'ortho':
            return self.back
        return unit([self.camera['matrix'][12 + i] - self.centre[i] for i in range(3)])

    # What the pointer's ray says of a place on the widget.
    def along(self, axis, x, y):
        """How far along an axis through the centre the pointer is: where its ray passes nearest. None: the axis is seen end on."""
        origin, way = self.ray(x, y)
        way = unit(way)
        c = dot(axis, way)
        if 1.0 - c * c < 1e-4:
            return None
        away = add(self.centre, origin, -1.0)
        return (c * dot(way, away) - dot(axis, away)) / (1.0 - c * c)

    def on(self, normal, x, y):
        """Where on the plane through the centre the pointer is, or None: seen along itself, or behind the eye."""
        origin, way = self.ray(x, y)
        down = dot(normal, way)
        if abs(down) < 1e-3 * math.sqrt(dot(way, way)):
            return None
        t = dot(normal, add(self.centre, origin, -1.0)) / down
        if t <= 0 and self.camera.get('projection', 'persp') != 'ortho':
            return None
        return add(origin, way, t)


class Handle:
    """One thing to take hold of: kind (MOVE, ROTATE, SCALE), axes (the numbers of those it goes by; none: all alike, across the
    view or about the way it is seen), and its shape on screen: line (points in a row), or square (four corners)."""

    def __init__(self, kind, axes, line=(), square=(), tip=None):
        self.kind, self.axes, self.line, self.square, self.tip = kind, tuple(axes), list(line), list(square), tip

    def __eq__(self, other):
        return isinstance(other, Handle) and (self.kind, self.axes, bool(self.square)) == (other.kind, other.axes, bool(other.square))

    def __hash__(self):
        return hash((self.kind, self.axes, bool(self.square)))


def handles(frame, kinds):
    """What a tool shows in a frame, the nearest to hand first (hit goes through them in turn)."""
    if not frame.seen():
        return []
    out = []
    several = len(kinds) > 1
    toward = frame.toward()
    middle = frame.middle

    def tip(axis, pixels):
        return frame.at(add(frame.centre, frame.axes[axis], frame.length(pixels)))
    if MOVE in kinds or kinds == (SCALE,):
        half = 7.0
        out.append(Handle(MOVE if MOVE in kinds else SCALE, (), square=[(middle[0] + a * half, middle[1] + b * half) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]))
    if SCALE in kinds:
        for axis in range(3):
            end = tip(axis, CUBE if several else REACH)
            if end and math.hypot(end[0] - middle[0], end[1] - middle[1]) > 12.0:
                out.append(Handle(SCALE, (axis,), line=[middle, end], tip=end))
    if MOVE in kinds:
        for axis in range(3):
            end = tip(axis, REACH)
            if end and math.hypot(end[0] - middle[0], end[1] - middle[1]) > 12.0:
                start = tip(axis, CUBE + 10.0) if several else middle
                out.append(Handle(MOVE, (axis,), line=[start or middle, end], tip=end))
        for axis in range(3):
            a, b = (axis + 1) % 3, (axis + 2) % 3
            if abs(dot(frame.axes[axis], toward)) < 0.2:
                continue  # (seen along itself)
            low, high = (frame.length(REACH * share) for share in SQUARE)
            corners = [frame.at(add(add(frame.centre, frame.axes[a], i), frame.axes[b], j)) for i, j in ((low, low), (high, low), (high, high), (low, high))]
            if all(corners):
                out.append(Handle(MOVE, (a, b), square=corners))
    if ROTATE in kinds:
        radius = frame.length(RING if several else REACH)
        # What of a ball of that size the eye sees: a ring ends there, not a little past its edge.
        eye = [frame.camera['matrix'][12 + i] - frame.centre[i] for i in range(3)]
        edge = 0.0 if frame.camera.get('projection', 'persp') == 'ortho' else min(0.9, radius / max(1e-9, math.sqrt(dot(eye, eye))))
        for axis in range(3):
            about = frame.rings[axis]
            a = unit(cross(about, min(AXES, key=lambda e: abs(dot(e, about)))))
            b = cross(about, a)
            line, runs, whole = [], [], abs(dot(about, toward)) > 0.98
            (ax, ay, az), (bx, by, bz), (mx, my, mz), (tx, ty, tz), at = a, b, frame.centre, toward, frame.at
            for cos, sin in ROUND:
                x, y, z = ax * cos + bx * sin, ay * cos + by * sin, az * cos + bz * sin
                # (The half of it that faces the eye; all of one seen from its front.)
                place = at((mx + x * radius, my + y * radius, mz + z * radius)) if whole or x * tx + y * ty + z * tz >= edge else None
                if place:
                    line.append(place)
                elif line:
                    runs.append(line)
                    line = []
            if line:
                runs.append(line)
            if len(runs) > 1 and runs[0] and runs[-1] and math.dist(runs[0][0], runs[-1][-1]) < 2.0:
                runs[0] = runs.pop() + runs[0]
            for run in runs:
                if len(run) > 3:
                    out.append(Handle(ROTATE, (axis,), line=run))
        wide = (RING if several else REACH) + 12.0
        out.append(Handle(ROTATE, (), line=[(middle[0] + wide * cos, middle[1] + wide * sin) for cos, sin in ROUND]))
    return out


def _off_line(x, y, line):
    best = 1e30
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        dx, dy = bx - ax, by - ay
        long = dx * dx + dy * dy
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / long)) if long > 0 else 0.0
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def _within(x, y, corners):
    inside = False
    for (ax, ay), (bx, by) in zip(corners, corners[1:] + corners[:1]):
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            inside = not inside
    return inside


def hit(found, x, y, near=NEAR):
    """The handle under the pointer: a square it is in, else the line nearest to it."""
    for handle in found:
        if handle.square and _within(x, y, handle.square):
            return handle
    best, distance = None, near
    for handle in found:
        if handle.line:
            off = _off_line(x, y, handle.line)
            if handle.tip:
                off = min(off, math.hypot(x - handle.tip[0], y - handle.tip[1]) - 3.0)
            if off < distance:
                best, distance = handle, off
    return best


class Change:
    """What a pull has done since it began: move (a way in the world), turn (degrees about axis, through the widget's centre), or
    scale (a factor for each of an item's own axes). which: the numbers of the axes it went by (none: across the view, about the
    way it is seen, or all three); axes: the widget's own; ground: those are Modo's work plane's, which all items go by."""

    ground = False

    def __init__(self, kind, centre, move=(0.0, 0.0, 0.0), axis=(0.0, 1.0, 0.0), turn=0.0, scale=(1.0, 1.0, 1.0), which=(), axes=AXES):
        self.kind, self.centre, self.move, self.axis, self.turn, self.scale = kind, list(centre), list(move), list(axis), float(turn), list(scale)
        self.which, self.axes = tuple(which), [list(a) for a in axes]

    def along(self, axis):
        """How far a move goes along one of the widget's axes."""
        return dot(self.move, self.axes[axis])

    def nothing(self):
        return not any(self.move) and not self.turn and tuple(self.scale) == (1.0, 1.0, 1.0)

    def said(self):
        """In a few words, for the note by the pointer."""
        names, which = 'XYZ', self.which
        if self.kind == MOVE:
            return '   '.join('%s %s' % (names[a], _length(self.along(a))) for a in (which or range(3)))
        if self.kind == ROTATE:
            return '%s%.1f°' % ((names[which[0]] + ' ') if which else '', self.turn)
        return '%s%.1f %%' % ((names[which[0]] + ' ') if len(which) == 1 else '', 100.0 * self.scale[which[0] if which else 0])


def _length(metres):
    size = abs(metres)
    if size < 0.0995:
        return '%.1f mm' % (1000.0 * metres)
    return '%.1f cm' % (100.0 * metres) if size < 0.9995 else '%.3f m' % metres


def _stepped(value, step, on):
    return round(value / step) * step if on else value


class Pull:
    """A handle taken hold of at a place on screen. to: what moving the pointer has made of it since."""

    def __init__(self, frame, handle, x, y):
        self.frame, self.handle, self.start = frame, handle, (float(x), float(y))
        self.axes = [frame.axes[a] for a in handle.axes]
        self.turn, self.last = 0.0, None
        if handle.kind == ROTATE:
            self.about = frame.rings[handle.axes[0]] if handle.axes else frame.toward()
            self.flat = abs(dot(self.about, frame.toward())) > 0.15
            self.last = self._angle(x, y)
            if self.last is None:
                self.flat = False
            if not self.flat:  # the ring is seen along itself: by how far the pointer goes along it on screen
                across = cross(self.about, frame.toward())
                far = frame.at(add(frame.centre, unit(across), frame.length(REACH)))
                self.slide = unit([far[0] - frame.middle[0], far[1] - frame.middle[1], 0.0]) if far else [1.0, 0.0, 0.0]
        elif len(self.axes) == 1:
            self.held = frame.along(self.axes[0], x, y)
        else:
            self.normal = cross(*self.axes) if len(self.axes) == 2 else frame.back
            self.held = frame.on(self.normal, x, y)

    def _angle(self, x, y):
        place = self.frame.on(self.about, x, y)
        if place is None:
            return None
        way = add(place, self.frame.centre, -1.0)
        a = unit(cross(self.about, (0.0, 1.0, 0.0) if abs(self.about[1]) < 0.9 else (1.0, 0.0, 0.0)))
        return math.degrees(math.atan2(dot(cross(self.about, a), way), dot(a, way)))

    def to(self, x, y, steps=False):
        frame, kind, axes = self.frame, self.handle.kind, self.handle.axes
        if kind == ROTATE:
            if self.flat:
                now = self._angle(x, y)
                if now is not None:
                    # (From place to place the short way round, so that a turn can go on past half of it.)
                    self.turn += (now - self.last + 180.0) % 360.0 - 180.0
                    self.last = now
            else:
                self.turn = math.degrees(((x - self.start[0]) * self.slide[0] + (y - self.start[1]) * self.slide[1]) / REACH)
            return Change(ROTATE, frame.centre, axis=self.about, turn=_stepped(self.turn, TURN_STEP, steps), which=axes, axes=frame.axes)
        if kind == SCALE:
            if len(axes) == 1:
                now = frame.along(self.axes[0], x, y)
                factor = now / self.held if now is not None and self.held and abs(self.held) > 1e-12 else 1.0
            else:
                factor = math.exp((x - self.start[0] - (y - self.start[1])) / 150.0)
            factor = max(1e-3, _stepped(factor, SCALE_STEP, steps))
            return Change(SCALE, frame.centre, scale=[factor if not axes or k in axes else 1.0 for k in range(3)], which=axes, axes=frame.axes)
        if len(axes) == 1:
            now = frame.along(self.axes[0], x, y)
            far = now - self.held if now is not None and self.held is not None else 0.0
            return Change(MOVE, frame.centre, move=[c * _stepped(far, self._step(), steps) for c in self.axes[0]], which=axes, axes=frame.axes)
        now = frame.on(self.normal, x, y)
        way = add(now, self.held, -1.0) if now is not None and self.held is not None else [0.0, 0.0, 0.0]
        if steps:
            parts = self.axes or [frame.right, frame.up]
            whole = [_stepped(dot(way, part), self._step(), True) for part in parts]
            way = [sum(size * part[i] for size, part in zip(whole, parts)) for i in range(3)]
        return Change(MOVE, frame.centre, move=way, which=axes, axes=frame.axes)

    def _step(self):
        """A round length some ten pixels long."""
        size = self.frame.length(10.0)
        whole = 10.0 ** math.floor(math.log10(size)) if size > 0 else 1.0
        return next(whole * k for k in (1.0, 2.0, 5.0, 10.0) if whole * k >= size * 0.999)


# --- The items a pull moves -----------------------------------------------------------------------------------------------------
# Matrices are the kit's: 16 numbers, row by row, a point times the matrix (host.world_matrix); three by three where they only turn.
def three(m):
    return [list(m[0:3]), list(m[4:7]), list(m[8:11])] if len(m) == 16 else [list(row) for row in m]


def times(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def inverted(m):
    """The inverse of a three by three, or None of a flat one."""
    (a, b, c), (d, e, f), (g, h, i) = m
    whole = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(whole) < 1e-30:
        return None
    return [[(e * i - f * h) / whole, (c * h - b * i) / whole, (b * f - c * e) / whole],
            [(f * g - d * i) / whole, (a * i - c * g) / whole, (c * d - a * f) / whole],
            [(d * h - e * g) / whole, (b * g - a * h) / whole, (a * e - b * d) / whole]]


def through(v, m):
    return [sum(v[k] * m[k][j] for k in range(3)) for j in range(3)]


def turning(axis, degrees):
    """The turn about an axis as a matrix (a way times it)."""
    return [turned(e, axis, degrees) for e in AXES]


def squared(m):
    """Its rows one long and at right angles, as near as may be: a turn alone."""
    x = unit(m[0])
    y = unit(add(m[1], x, -dot(m[1], x)))
    z = cross(x, y)
    return [x, y, z if dot(z, m[2]) >= 0 else [-c for c in z]]


def matrix_of(angles, order):
    """Modo's turn by three angles (radians, about X, Y and Z), in an item's rotation order: 'zxy' turns about Z first."""
    out = [list(row) for row in AXES]
    for name in order:
        k = 'xyz'.index(name)
        out = times(out, turning(AXES[k], math.degrees(angles[k])))
    return out


def angles_of(m, order):
    """The three angles (radians) that make a turn in a rotation order."""
    i, j, k = ('xyz'.index(name) for name in order)
    sign = 1.0 if (j - i) % 3 == 1 else -1.0
    out = [0.0, 0.0, 0.0]
    s = max(-1.0, min(1.0, -sign * m[i][k]))
    out[j] = math.asin(s)
    if abs(s) < 0.9999999:
        out[i] = math.atan2(sign * m[j][k], m[k][k])
        out[k] = math.atan2(sign * m[i][j], m[i][i])
    else:  # (the first and the last turn about one line: all of it given to the first)
        out[i] = math.atan2(-sign * m[k][j], m[j][j])
    return out


class Held:
    """An item as a pull found it: its channels (position, rotation in radians and its order, scale), where its pivot stands in the
    world, the turn and scale its rotation is seen through from there (after), and what its position goes through (parent)."""

    def __init__(self, identity, position, rotation, order, scale, world, parent=None, pivot=None):
        self.identity, self.position, self.rotation, self.order, self.scale = identity, list(position), list(rotation), order, list(scale)
        self.world, self.parent = three(world), three(parent) if parent is not None else [list(row) for row in AXES]
        self.zero = list(world[12:15])
        self.place = list(pivot) if pivot is not None else list(self.zero)
        self.root = list(parent[12:15]) if parent is not None and len(parent) == 16 else [0.0, 0.0, 0.0]
        own = matrix_of(rotation, order)
        sized = inverted([[scale[i] * v for v in own[i]] for i in range(3)])
        self.after = times(sized, self.world) if sized else self.parent
        self.axes, self.above = [unit(row) for row in self.world], [unit(row) for row in self.parent]
        # The ways its rotation channels turn it about: the one turned last goes about its parent's axis.
        self.gimbal, on = [None] * 3, [list(row) for row in self.parent]
        for name in reversed(order):
            k = 'xyz'.index(name)
            self.gimbal[k] = unit(on[k])
            on = times(turning(AXES[k], math.degrees(rotation[k])), on)

    def values(self, change, how='group'):
        """What its channels become: position, rotation, scale, each None where it stays. how: as one with the others about the
        widget's centre ('group'), by its own channels ('each') or its own axes ('own') (action_center)."""
        from .camera_navigation import nearest_angles
        position = rotation = scale = None
        way = [0.0, 0.0, 0.0]
        off = add(self.place, change.centre, -1.0) if how == 'group' else [0.0, 0.0, 0.0]
        if change.kind == MOVE:
            way = change.move
            by = self.axes if how == 'own' else self.above if how == 'each' and not change.ground else None
            if by and change.which:
                way = [sum(change.along(a) * by[a][i] for a in change.which) for i in range(3)]
        elif change.kind == ROTATE and how == 'each' and change.which:
            rotation = [angle + (math.radians(change.turn) if k in change.which else 0.0) for k, angle in enumerate(self.rotation)]
        elif change.kind == ROTATE:
            turn = turning(self.axes[change.which[0]] if how == 'own' and change.which else change.axis, change.turn)
            way = add(through(off, turn), off, -1.0)
            back = inverted(self.after)
            if back:
                own = squared(times(matrix_of(self.rotation, self.order), times(times(self.after, turn), back)))
                rotation = nearest_angles(angles_of(own, self.order), self.rotation, 'xyz'.index(self.order[1]))
        else:
            scale = [self.scale[k] * change.scale[k] for k in range(3)]
            way = [sum((change.scale[k] - 1.0) * dot(off, change.axes[k]) * change.axes[k][i] for k in range(3)) for i in range(3)]
        if any(abs(c) > 1e-12 for c in way):
            back = inverted(self.parent)
            if back:
                position = add(self.position, through(way, back))
        return position, rotation, scale


# What the commands are given: an item a time, its number and what of it is another: id;p:x,y,z;r:x,y,z;s:x,y,z
def written(rows):
    return '|'.join(';'.join([identity] + ['%s:%s' % (letter, ','.join('%.12g' % v for v in values)) for letter, values in zip('prs', parts) if values is not None])
                    for identity, parts in rows)


def read(text):
    rows = []
    for one in text.split('|'):
        identity, *parts = one.split(';')
        found = {part[0]: [float(v) for v in part[2:].split(',')] for part in parts if part}
        for values in found.values():
            if len(values) != 3 or not all(v == v and abs(v) < 1e12 for v in values):
                raise ValueError('An item goes by three numbers each for its position, rotation and scale')
        rows.append((identity, tuple(found.get(letter) for letter in 'prs')))
    return rows


class Drag:
    """Items moved step by step so that one Undo takes all of it back (as camera_navigation.Drag moves the camera)."""

    def __init__(self, run, start, makes=False):
        self.run, self.start, self.makes, self.last = run, start, makes, None

    def to(self, rows):
        if self.last is None and self.makes:
            self.run('!moonray.preview.placeItems {%s}' % written(self.start))
        self.last = rows
        self.run('!moonray.preview.moveItems {%s}' % written(rows))

    def end(self, kept=True):
        last, self.last = self.last, None
        if last is not None:
            self.run('!moonray.preview.moveItems {%s}' % written(self.start))
            if kept:
                self.run('!moonray.preview.placeItems {%s}' % written(last))

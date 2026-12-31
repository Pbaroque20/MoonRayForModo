# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A drag's picture as it is seen from where the camera is now, while the renderer draws the next one.

A renderer takes 25 to 200 ms for a picture of a drag, and what it shows is of where the camera was when it began: eight to twenty pictures
a second, each a step behind the hand. In between the preview moves the last one on itself. With its picture a renderer hands over how
deep what each pixel shows lies (native-port/picture_depths.h); from that, the camera it was made with and the camera as it stands now, the
graphics card works out what each pixel of the window sees: it follows the pixel's ray through the depths, from the nearest on, to the first
surface it meets, and takes that one's colour. 0.2 to 0.4 ms for a picture. What comes into view at an edge, or from behind something, runs
out softly from what is seen beside it until the next picture has it; what a surface mirrors goes with the surface until then.

Only where it is switched on (Preview Preferences, Move the picture with the camera; native.moved_pictures): in a fast drag what the last picture did
not show is missing for a moment, which the user found uncomfortable, smooth as it is (2026-12-31).

Drawn in the preview's own OpenGL (viewer.Preview.paintGL), by Windows' OpenGL library alone. Where that has not what it takes, the pictures
are shown as they come."""
import ctypes
import math
import time
from ctypes import POINTER, WINFUNCTYPE, c_char_p, c_float, c_int, c_ubyte, c_uint, c_void_p

VERTEX = b'''#version 130
out vec2 at;
void main() { at = vec2(gl_VertexID & 1, gl_VertexID >> 1); gl_Position = vec4(at * 2.0 - 1.0, 0.0, 1.0); }
'''
FRAGMENT = b'''#version 130
uniform sampler2D colours, depths;  // the picture, and one over the depth of what each pixel shows, a share of nearest; their first rows are on top
uniform float nearest, before;      // (before: how far before the camera's place, from where depths are told, the lens stands that it sees through)
uniform mat3 turn;                  // a direction of the camera as it is now, by the axes of the one the picture was made with
uniform vec3 shift;                 // where the one now stands, by those
uniform vec4 now, then;             // a place in the picture (0 to 1, from its top left corner) to a slope: place * xy + zw; of either camera
uniform vec2 size;                  // the picture's pixels
in vec2 at;
out vec4 made;

vec2 place(vec3 h) { return (h.xy / -h.z - then.zw) / then.xy; }
float seen(float inverse) { return inverse / (1.0 - inverse * before); }
float there(vec2 p) { return seen(texture(depths, p).r * nearest); }

// What the picture does not show, way pixels from the nearest of it, at p: the mean of what lies along the edge there, of the more the further it is,
// so that it runs out softly. (That pixel itself drew streaks across the window in a quick turn.) inwards: from the edge into what is shown;
// behind: one over the depth of what comes out there, and nothing nearer has a share in it; less than none: all has.
vec3 beyond(vec2 p, vec2 inwards, float way, float behind) {
    float wide = min(0.5 * way, 48.0), level = log2(1.0 + 0.35 * wide), all = 0.0;
    vec2 along = vec2(-inwards.y, inwards.x), start = inwards * (0.5 * wide);
    vec3 sum = vec3(0.0);
    for (int k = -3; k <= 3; ++k) {
        vec2 q = p + (start + along * (0.4 * wide * float(k))) / size;
        if (behind >= 0.0 && k != 0 && there(q) > 1.1 * behind + 0.01 * seen(nearest)) continue;
        float share = exp(-0.2 * float(k * k));
        sum += share * textureLod(colours, q, level).rgb;
        all += share;
    }
    return sum / all;
}

void main() {
    // What lies on this pixel's ray at one over a depth of w is, by the axes of the picture's camera, (w * shift + d) / w: a line across the
    // picture, from what is nearest to what is without end.
    vec3 d = turn * vec3(now.xy * vec2(at.x, 1.0 - at.y) + now.zw, -1.0);
    float most = seen(nearest);
    vec2 last = place(d), first = place(most * shift + d);
    int looks = clamp(int(ceil(length((first - last) * size) * 0.5)), 1, 32);
    vec2 found = last, open = last, inwards = vec2(0.0);
    float front = most * 1.02, way = 0.0, far = 0.0;
    bool behind = false, hidden = false;
    for (int i = 0; i <= looks; ++i) {
        float w = most * (1.0 - float(i) / float(looks));
        vec3 h = w * shift + d;
        vec2 p = place(h);
        float surface = there(p), ray = w / -h.z;
        if (surface < ray) { behind = false; front = w; continue; }
        vec2 beside = p;
        if (!behind) {
            // It passed a surface between the last look and this one: where.
            float a = front, b = w;
            for (int k = 0; k < 6; ++k) {
                float c = 0.5 * (a + b);
                vec3 g = c * shift + d;
                if (there(place(g)) >= c / -g.z) b = c; else a = c;
            }
            vec3 g = b * shift + d;
            p = place(g);
            surface = there(p);
            ray = b / -g.z;
            beside = place(a * shift + d);
        }
        if (surface - ray <= 0.04 * surface + most * 5e-5) { found = p; hidden = false; break; }
        if (!behind) {
            // The edge of something nearer: the ray goes on behind it. Where it meets nothing there that the picture shows, what is seen
            // beside that edge stands for it, from a little way off, where nothing of the edge is mixed into it. How far behind the edge it
            // is: where the ray is as deep as what is seen there.
            vec2 off = (beside - p) * size;
            inwards = dot(off, off) > 0.0 ? normalize(off) : vec2(0.0);
            open = beside + inwards * 2.5 / size;
            far = there(open);
            float c = -far * d.z / max(1.0 + far * shift.z, 1e-3);
            way = max(dot((open - place(c * shift + d)) * size, inwards), 0.0);
            hidden = true;
        }
        behind = true;
        front = w;
    }
    vec2 inside = clamp(found, 0.5 / size, 1.0 - 0.5 / size), past = (found - inside) * size;
    if (hidden) made = vec4(beyond(open, inwards, way, far), 1.0);
    else if (dot(past, past) > 0.0) made = vec4(beyond(inside, -normalize(past), length(past), -1.0), 1.0);
    else made = vec4(textureLod(colours, found, 0.0).rgb, 1.0);
}
'''
TEXTURE, LINEAR, NEAREST, CLAMP, SMALLER = 0x0DE1, 0x2601, 0x2600, 0x812F, 0x2703


class Depths:
    """How deep a picture lies: width x height numbers of two bytes (numbers: a buffer that holds them), one over the depth as a share of
    nearest."""
    __slots__ = ('width', 'height', 'nearest', 'numbers')

    def __init__(self, width, height, nearest, numbers):
        self.width, self.height, self.nearest, self.numbers = width, height, nearest, numbers


def lens(scene, matrix=None):
    """The camera a scene's picture is a plain one's of (seen), where it stands or at matrix: of a dwVintageCamera's lens that one that stands at its
    glass (focus.through_glass)."""
    camera = scene.get('camera')
    if not camera:
        return None
    if matrix is not None:
        camera = dict(camera, matrix=list(matrix))
    if not camera.get('vintage') and not any(entity.get('class') == 'VintageCamera' for entity in scene.get('entities') or ()):
        return camera
    from .focus import through_glass
    try:
        return through_glass(dict(scene, camera=camera))['camera']
    except (KeyError, TypeError, ValueError, StopIteration):
        return camera


def noted(renderer, serial, scene):
    """The camera of a scene handed to a renderer (render.Renderer) under this number, for its picture, and when that was; of the last few."""
    held = renderer.__dict__.setdefault('step_cameras', {})
    held[serial] = lens(scene)
    renderer.__dict__.setdefault('step_times', {})[serial] = time.perf_counter()
    for old in sorted(held)[:-16]:
        del held[old]
        renderer.step_times.pop(old, None)


def told(renderer, picture, serial):
    """A drag's picture told which camera it was made with, where it says how deep it lies: the preview moves it on with the camera
    (viewer.seen_from). How long it took to come, and how long after the one before it, is kept for the next steps (lead)."""
    if getattr(picture, 'depths', None) is None:
        return
    picture.camera = renderer.__dict__.get('step_cameras', {}).get(serial)
    now, began = time.perf_counter(), renderer.__dict__.get('step_times', {}).get(serial)
    last, renderer.__dict__['step_came'] = renderer.__dict__.get('step_came'), now
    if began is None:
        return
    for name, took in (('step_takes', now - began), ('step_apart', now - last if last else None)):
        if took is not None and took < 0.5:
            held = renderer.__dict__.setdefault(name, [])
            held.append(took)
            del held[:-5]


def lead(renderer):
    """How long after a step of a drag is handed over its picture is on screen, the middle of the while it stays there: seconds. (Of the last few
    the one in the middle: one that Modo was busy for takes far longer. A guess before there are any.)"""
    takes, apart = (sorted(renderer.__dict__.get(name) or [0.0]) for name in ('step_takes', 'step_apart'))
    return min(takes[len(takes) // 2] + 0.5 * apart[len(apart) // 2], AHEAD_MOST) if takes[-1] else AHEAD_FIRST


# How far a camera is led ahead of the hand, at first and at most, how far back its way is looked at for that, and for how long it has not
# moved where it rests (seconds).
AHEAD_FIRST, AHEAD_MOST, WAY_BACK, RESTS = 0.1, 0.25, 0.11, 0.06


def went(way, matrix, now=None):
    """Where a camera that a drag moves has come to, as soon as that is known: noted in its way, [(seconds, its world matrix), ...], the latest last."""
    if not way or list(way[-1][1]) != list(matrix):
        way.append((time.perf_counter() if now is None else now, list(matrix)))
        del way[:-24]


def rests(way, now=None):
    """Whether it has not moved for a while (and not merely between two looks at it, Modo busy)."""
    return not way or (time.perf_counter() if now is None else now) - way[-1][0] > RESTS


def ahead(way, lead, now=None):
    """Where a camera that a drag moves will be, lead seconds from now, for the renderer to make its next picture from: seen from there, little of
    what the hand turns to is missing in it. way: when it was where (went). None where it rests, or its way is not known yet: the picture is
    then made from where it is.

    A guess that is wrong costs nothing but that: the preview shows the picture from where the camera really is (viewer.seen_from)."""
    now = time.perf_counter() if now is None else now
    if lead <= 0.0 or rests(way, now):
        return None
    came, matrix = way[-1]
    then = next(entry for entry in way if came - entry[0] <= WAY_BACK)
    since = came - then[0]
    if since < 0.025:           # (two moves right after each other say nothing)
        return None
    share = (now + lead - came) / since
    was, axes = [then[1][k:k + 3] for k in (0, 4, 8)], [list(matrix[k:k + 3]) for k in (0, 4, 8)]
    lengths = [math.sqrt(sum(v * v for v in axis)) or 1.0 for axis in axes]
    before = [math.sqrt(sum(v * v for v in axis)) or 1.0 for axis in was]
    one, two = [[v / l for v in axis] for axis, l in zip(was, before)], [[v / l for v in axis] for axis, l in zip(axes, lengths)]
    # The turn since then (a row of the one times it is the row of the other), and the same again for lead: about its axis.
    turn = [[sum(one[k][i] * two[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    spin = [turn[1][2] - turn[2][1], turn[2][0] - turn[0][2], turn[0][1] - turn[1][0]]
    sine = 0.5 * math.sqrt(sum(v * v for v in spin))
    angle = math.atan2(sine, 0.5 * (turn[0][0] + turn[1][1] + turn[2][2] - 1.0))
    if sine > 1e-7:
        x, y, z = (v / (2.0 * sine) for v in spin)
        s, c = math.sin(angle * share), math.cos(angle * share)
        on = [[c + x * x * (1 - c), x * y * (1 - c) + z * s, x * z * (1 - c) - y * s], [y * x * (1 - c) - z * s, c + y * y * (1 - c), y * z * (1 - c) + x * s],
              [z * x * (1 - c) + y * s, z * y * (1 - c) - x * s, c + z * z * (1 - c)]]
        two = [[sum(row[k] * on[k][j] for k in range(3)) for j in range(3)] for row in two]
    made = list(matrix)
    for k in range(3):
        made[4 * k:4 * k + 3] = [v * lengths[k] for v in two[k]]
        made[12 + k] = matrix[12 + k] + share * (matrix[12 + k] - then[1][12 + k])
    return made


def seen(camera, width, height):
    """(where a camera stands and its axes, how a place in its picture is a slope, how far before the place depths are told from it stands) for a
    picture of this size; None for a camera whose picture cannot be moved so: all but a perspective one's."""
    if not camera or camera.get('projection', 'persp') != 'persp' or camera.get('stereo'):
        return None
    try:
        matrix = [float(value) for value in camera['matrix']]
        focal, film = float(camera['focal_mm']), float(camera['film_mm'])
        aspect, offset = float(camera.get('pixel_aspect') or 1.0), [float(value) for value in camera.get('film_offset') or (0.0, 0.0)]
        axes = []
        for axis in range(3):
            one = matrix[4 * axis:4 * axis + 3]
            long = math.sqrt(sum(value * value for value in one))
            axes.append([value / long for value in one])
        # (As the picture is laid out: selection_outline._view.)
        half = film / 2.0
        tall = half * height / max(1, width)
        lay = (2.0 * half / focal, -2.0 * tall / (focal * aspect), (offset[0] - half) / focal, (offset[1] + tall) / (focal * aspect))
    except (KeyError, IndexError, TypeError, ValueError, ZeroDivisionError):
        return None
    return (matrix[12:15], axes, lay, float(camera.get('film_behind') or 0.0)) if len(matrix) == 16 and all(math.isfinite(value) for value in matrix + list(lay)) else None


def between(then, now):
    """What moves a picture of one camera to another (each as seen has it): (the turn, nine numbers, column by column; the shift)."""
    def dot(one, other):
        return sum(a * b for a, b in zip(one, other))
    way = [a - b for a, b in zip(now[0], then[0])]
    return [dot(now[1][column], then[1][row]) for column in range(3) for row in range(3)], [dot(way, axis) for axis in then[1]]


class Drawing:
    """The graphics card's part, in the OpenGL context that is current where it is made. RuntimeError where that does not do it."""

    def __init__(self):
        self.gl = gl = ctypes.WinDLL('opengl32')
        gl.wglGetProcAddress.restype, gl.wglGetProcAddress.argtypes = c_void_p, [c_char_p]
        image = [c_uint, c_int, c_int, c_int, c_int, c_int, c_uint, c_uint, c_void_p]
        gl.glTexImage2D.argtypes = gl.glTexSubImage2D.argtypes = image
        gl.glGetIntegerv.argtypes = [c_uint, c_void_p]

        def call(name, result, *takes):
            place = gl.wglGetProcAddress(name)
            if not place:
                raise RuntimeError('OpenGL has no ' + name.decode('ascii'))
            return WINFUNCTYPE(result, *takes)(place)
        self.use = call(b'glUseProgram', None, c_uint)
        self.unit, self.smaller = call(b'glActiveTexture', None, c_uint), call(b'glGenerateMipmap', None, c_uint)
        self.one, self.whole = call(b'glUniform1f', None, c_int, c_float), call(b'glUniform1i', None, c_int, c_int)
        self.two, self.three = call(b'glUniform2f', None, c_int, *[c_float] * 2), call(b'glUniform3f', None, c_int, *[c_float] * 3)
        self.four, self.nine = call(b'glUniform4f', None, c_int, *[c_float] * 4), call(b'glUniformMatrix3fv', None, c_int, c_int, c_ubyte, c_void_p)
        make, source, build = call(b'glCreateShader', c_uint, c_uint), call(b'glShaderSource', None, c_uint, c_int, POINTER(c_char_p), c_void_p), call(b'glCompileShader', None, c_uint)
        built, linked = (call(name, None, c_uint, c_uint, POINTER(c_int)) for name in (b'glGetShaderiv', b'glGetProgramiv'))
        told, attach = call(b'glGetShaderInfoLog', None, c_uint, c_int, c_void_p, c_char_p), call(b'glAttachShader', None, c_uint, c_uint)
        link, place = call(b'glLinkProgram', None, c_uint), call(b'glGetUniformLocation', c_int, c_uint, c_char_p)
        self.program, good = call(b'glCreateProgram', c_uint)(), c_int()
        for kind, text in ((0x8B31, VERTEX), (0x8B30, FRAGMENT)):
            shader = make(kind)
            source(shader, 1, ctypes.byref(c_char_p(text)), None)
            build(shader)
            built(shader, 0x8B81, ctypes.byref(good))
            if not good.value:
                said = ctypes.create_string_buffer(1000)
                told(shader, len(said), None, said)
                raise RuntimeError('OpenGL did not take the program: ' + said.value.decode('utf-8', 'replace').strip())
            attach(self.program, shader)
        link(self.program)
        linked(self.program, 0x8B82, ctypes.byref(good))
        if not good.value:
            raise RuntimeError('OpenGL did not link the program')
        self.at = {name: place(self.program, name.encode('ascii')) for name in ('colours', 'depths', 'nearest', 'before', 'turn', 'shift', 'now', 'then', 'size')}
        names = (c_uint * 2)()
        gl.glGenTextures(2, names)
        self.textures, self.sizes, self.held = list(names), [None, None], None

    def _lay(self, which, width, height, inside, layout, numbers, data, smooth):
        gl = self.gl
        gl.glBindTexture(TEXTURE, self.textures[which])
        if self.sizes[which] == (width, height):
            gl.glTexSubImage2D(TEXTURE, 0, 0, 0, width, height, layout, numbers, data)
            return
        for name, value in ((0x2801, SMALLER if smooth == LINEAR else smooth), (0x2800, smooth), (0x2802, CLAMP), (0x2803, CLAMP)):
            gl.glTexParameteri(TEXTURE, name, value)
        gl.glTexImage2D(TEXTURE, 0, inside, width, height, 0, layout, numbers, data)
        self.sizes[which] = (width, height)

    def give(self, key, colours, width, height, depths, red_first=True):
        """The picture to draw from now on (key: which it is), its bytes at colours: red, green, blue and one more a pixel, or blue, green, red."""
        if key == self.held:
            return
        self.unit(0x84C0)
        self.gl.glPixelStorei(0x0CF5, 1)
        self._lay(0, width, height, 0x8058, 0x1908 if red_first else 0x80E1, 0x1401, colours, LINEAR)
        self.smaller(TEXTURE)       # (halved again and again, for what lies beyond it: the shader's beyond)
        self._lay(1, depths.width, depths.height, 0x822A, 0x1903, 0x1403, ctypes.addressof(depths.numbers), NEAREST)
        self.gl.glPixelStorei(0x0CF5, 4)
        self.gl.glBindTexture(TEXTURE, 0)
        self.held = key

    def draw(self, window, then, now, nearest):
        """It, as seen from now, over a part of the window (x, y from its bottom, width and height, in pixels)."""
        gl, at, was = self.gl, self.at, (c_int * 4)()
        gl.glGetIntegerv(0x0BA2, was)
        turn, shift = between(then, now)
        gl.glViewport(*(int(value) for value in window))
        self.use(self.program)
        for unit in (1, 0):
            self.unit(0x84C0 + unit)
            gl.glBindTexture(TEXTURE, self.textures[unit])
        self.whole(at['colours'], 0), self.whole(at['depths'], 1), self.one(at['nearest'], nearest), self.one(at['before'], min(then[3], 0.9 / max(nearest, 1e-9)))
        self.nine(at['turn'], 1, 0, (c_float * 9)(*turn)), self.three(at['shift'], *shift)
        self.four(at['now'], *now[2]), self.four(at['then'], *then[2]), self.two(at['size'], *(float(side) for side in self.sizes[0]))
        gl.glDrawArrays(5, 0, 4)
        self.use(0)
        for unit in (1, 0):
            self.unit(0x84C0 + unit)
            gl.glBindTexture(TEXTURE, 0)
        gl.glViewport(*was)

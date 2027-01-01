# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Rows of numbers as Modo hands them over, kept as they came.

A heavy scene's meshes come from the geometry adapter as long runs of 32-bit numbers (evaluated._row). Made into a
Python list for every point, corner and face, they were most of the time a reading took, and gigabytes of Modo's
memory (a car scene: 47 s of a 190 s preview start). Rows and Faces keep the run itself and read as the lists they
stand for: what only passes them on (the binary scene file, the scene digest, MoonLightIPR's packing) takes the run
as it is; the lists are made only where something walks them one by one, and then once."""
from array import array
from hashlib import blake2b
from itertools import accumulate
import ctypes
import pickle
from .serialization import ByLists

# The geometry adapter (bin/MoonRayGeometry.lx), where it has the arithmetic below (MR_uv_transform, MR_zigzag4):
# set by evaluated once it has loaded it. Without it, the plugin's own Python does the same.
NATIVE = None


def adapter(library):
    """Use the adapter's arithmetic on rows, where it has it."""
    global NATIVE
    try:
        library.MR_uv_transform.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_longlong, ctypes.c_void_p]
        library.MR_uv_transform.restype = ctypes.c_int
        library.MR_zigzag4.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_longlong]
        library.MR_zigzag4.restype = ctypes.c_int
    except AttributeError:
        return
    # Gathering and the finite check (MR_gather, MR_finite), where the adapter has them: done there, Python's lock is
    # let go meanwhile, and Modo's thread goes on.
    try:
        library.MR_gather.argtypes = [ctypes.c_void_p, ctypes.c_longlong, ctypes.c_longlong, ctypes.c_void_p, ctypes.c_longlong, ctypes.c_void_p]
        library.MR_gather.restype = ctypes.c_int
        library.MR_finite.argtypes = [ctypes.c_void_p, ctypes.c_longlong]
        library.MR_finite.restype = ctypes.c_int
        library.MR_most.argtypes = [ctypes.c_void_p, ctypes.c_longlong]
        library.MR_most.restype = ctypes.c_longlong
        library.MR_iota.argtypes = [ctypes.c_void_p, ctypes.c_longlong]
        library.MR_iota.restype = ctypes.c_int
    except AttributeError:
        pass
    # The least of an array (MR_least), in newer adapters; least() does Python's min without it.
    try:
        library.MR_least.argtypes = [ctypes.c_void_p, ctypes.c_longlong]
        library.MR_least.restype = ctypes.c_longlong
    except AttributeError:
        pass
    # A mesh's bounds, and its faces by material (MR_bounds, MR_kinds), in newer adapters still: Python's walks without.
    try:
        library.MR_bounds.argtypes = [ctypes.c_void_p, ctypes.c_longlong, ctypes.c_longlong, ctypes.c_void_p]
        library.MR_bounds.restype = ctypes.c_int
        library.MR_kinds.argtypes = [ctypes.c_void_p, ctypes.c_longlong, ctypes.c_void_p, ctypes.c_longlong] + [ctypes.c_void_p] * 4
        library.MR_kinds.restype = ctypes.c_longlong
        library.MR_mark.argtypes = [ctypes.c_void_p, ctypes.c_longlong, ctypes.c_void_p]
        library.MR_mark.restype = None
    except AttributeError:
        pass
    # The edges' lengths of some of its faces (MR_edges), in newer ones again.
    try:
        library.MR_edges.argtypes = [ctypes.c_void_p, ctypes.c_longlong, ctypes.c_void_p, ctypes.c_longlong, ctypes.c_void_p, ctypes.c_longlong,
                                     ctypes.c_longlong, ctypes.c_void_p]
        library.MR_edges.restype = ctypes.c_longlong
    except AttributeError:
        pass
    NATIVE = library


def _native():
    """The adapter where it can be had: the one evaluated loaded, else the kit's own, as simplify loads it (the same
    file as Modo's plugin)."""
    if NATIVE is None:
        try:
            from .simplify import library
            held = library()
            if held is not None:
                adapter(held)
        except Exception:
            pass
    return NATIVE if NATIVE is not None and hasattr(NATIVE, 'MR_gather') and hasattr(NATIVE, 'MR_iota') else None


def world_area(vertices, faces, matrix):
    """The area of faces read by the adapter (Rows and Faces) where matrix puts them, worked by the adapter
    (MR_world_area) as host.world_area works it: each face fanned from its first corner, summed in doubles. None where it
    cannot (lists, no adapter or an older one, a corner out of range). The Christmas Tree's light string (306,176
    polygons) took 5.5 s in Python at every whole reading (2026-12-14)."""
    native = _native()
    function = getattr(native, 'MR_world_area', None) if native is not None else None
    points, run, sizes = numbers(vertices, 3), corners(faces), counts(faces)
    if function is None or points is None or run is None or sizes is None or run.itemsize != 4 or sizes.itemsize != 4:
        return None
    if function.argtypes is None:
        function.argtypes = [ctypes.c_void_p, ctypes.c_longlong, ctypes.c_void_p, ctypes.c_longlong, ctypes.c_void_p,
                             ctypes.c_longlong, ctypes.c_void_p, ctypes.c_void_p]
        function.restype = ctypes.c_int
    if not len(sizes):
        return 0.0
    m = (ctypes.c_double * 16)(*[float(v) for v in matrix])
    out = ctypes.c_double()
    if function(_address(points), len(points) // 3, _address(run), len(run), _address(sizes), len(sizes), ctypes.addressof(m), ctypes.byref(out)):
        return None
    return out.value


def world_triangles(vertices, faces, matrix):
    """A mesh light's triangles where matrix puts them, as MoonLightIPR takes them (moonlightipr_scene.emitter): each face
    read by the adapter (Rows and Faces) fanned from its first corner, its corners' world places as 32-bit floats, nine to
    a triangle, by the adapter (MR_world_triangles): (those floats, the triangles' summed area, their number). None where
    it cannot (lists, no adapter or an older one, a corner out of range)."""
    native = _native()
    function = getattr(native, 'MR_world_triangles', None) if native is not None else None
    points, run, sizes = numbers(vertices, 3), corners(faces), counts(faces)
    if function is None or points is None or run is None or sizes is None or run.itemsize != 4 or sizes.itemsize != 4:
        return None
    if function.argtypes is None:
        function.argtypes = [ctypes.c_void_p, ctypes.c_longlong, ctypes.c_void_p, ctypes.c_longlong, ctypes.c_void_p, ctypes.c_longlong,
                             ctypes.c_void_p, ctypes.c_void_p, ctypes.c_longlong, ctypes.c_void_p, ctypes.c_void_p]
        function.restype = ctypes.c_int
    # A face of n corners is n - 2 triangles.
    room = 9 * max(0, len(run) - 2 * len(sizes))
    out = array('f', bytes(4 * max(room, 1)))
    m = (ctypes.c_double * 16)(*[float(v) for v in matrix])
    made, area = ctypes.c_longlong(), ctypes.c_double()
    if function(_address(points), len(points) // 3, _address(run), len(run), _address(sizes), len(sizes), ctypes.addressof(m),
                _address(out), room, ctypes.byref(made), ctypes.byref(area)):
        return None
    return out[:9 * made.value], area.value, made.value


def gather(values, width, places):
    """The items of values (an array, width bytes each) at places (whole numbers), one after another, as an array of
    the same kind, by the adapter, away from Python's lock; None where it cannot (no adapter, a place beyond them)."""
    native = _native()
    if native is None or not isinstance(values, array) or width <= 0 or len(values) * values.itemsize % width:
        return None
    places = places if isinstance(places, array) and places.typecode in ('I', 'L') and places.itemsize == 4 else array('I', places)
    rows = len(values) * values.itemsize // width
    out = array(values.typecode, bytes(width * len(places)))
    if len(places) and native.MR_gather(_address(values), rows, width, _address(places), len(places), _address(out)):
        return None
    return out


def most(values):
    """The largest of an array of 32-bit whole numbers (0 where empty), by the adapter where it can, else Python's."""
    native = _native()
    if native is None or not isinstance(values, array) or values.itemsize != 4 or values.typecode not in ('I', 'L'):
        return max(values) if len(values) else 0
    return int(native.MR_most(_address(values), len(values))) if len(values) else 0


# Runs of bytes under this are put together in Python before the adapter is told of them (together).
_SMALL_PART = 1 << 14


def together(parts, into):
    """Runs of bytes (bytes, or the memory of arrays) put one after another into a writable buffer (a mapping) by the adapter: by
    several threads, Python's lock let go. False where it cannot, with nothing done."""
    native = _native()
    if not hasattr(native, 'MR_join'):
        return False
    held, small = [], []
    for part in parts:
        if len(part) < _SMALL_PART:
            small.append(part)
            continue
        if small:
            held.append(b''.join(small))
            small = []
        held.append(part)
    if small:
        held.append(b''.join(small))
    if sum(map(len, held)) != len(into):
        return False
    if native.MR_join.argtypes is None:
        native.MR_join.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_longlong, ctypes.c_void_p]
        native.MR_join.restype = ctypes.c_int
    places, sizes = (ctypes.c_void_p * len(held))(), (ctypes.c_longlong * len(held))()
    for i, part in enumerate(held):
        places[i] = ctypes.cast(ctypes.c_char_p(part), ctypes.c_void_p).value if isinstance(part, bytes) else _address(part)
        sizes[i] = len(part)
    return native.MR_join(ctypes.addressof(places), ctypes.addressof(sizes), len(held), _address(into)) == 0


def reach(values):
    """The largest of an array of 32-bit whole numbers read as unsigned, signed or not (a negative one reads as 2^31 or more), so
    that one look tells both ends of a range from 0; 0 where empty, None where it is no such array."""
    if not isinstance(values, array) or values.itemsize != 4 or values.typecode not in ('i', 'l', 'I', 'L'):
        return None
    native = _native()
    if native is None:
        return most(unsigned(values))
    return int(native.MR_most(_address(values), len(values))) if len(values) else 0


def least(values):
    """The least of an array of 32-bit whole numbers (0 where empty), by the adapter where it has MR_least, else
    Python's. Signed arrays are read as signed; so are unsigned ones where none of their numbers would read as negative."""
    native = _native()
    if native is None or not hasattr(native, 'MR_least') or not isinstance(values, array) or values.itemsize != 4 \
            or values.typecode not in ('i', 'l', 'I', 'L') or (values.typecode in ('I', 'L') and most(values) >= 1 << 31):
        return min(values) if len(values) else 0
    return int(native.MR_least(_address(values), len(values))) if len(values) else 0


def one_size(values):
    """The number every one of an array of 32-bit whole numbers is, or 0 where they differ, are below 0 or there are none:
    the corner count of a mesh of triangles or of quads, asked of the adapter (Python's min and max over a car's meshes
    took a second of each reading, its lock held)."""
    if not len(values):
        return 0
    first, native = values[0], _native()
    if native is None or not hasattr(native, 'MR_least') or not isinstance(values, array) or values.itemsize != 4 \
            or values.typecode not in ('i', 'l', 'I', 'L'):
        return first if min(values) == max(values) else 0
    # Read as signed for the least, as unsigned for the most: a number below 0 is then more than any other.
    place = _address(values)
    return first if first >= 0 and int(native.MR_least(place, len(values))) == first and int(native.MR_most(place, len(values))) == first else 0


def within(places, count):
    """Whether each of places (whole numbers) is one of count things, 0 to count - 1; so are none at all."""
    if not len(places):
        return True
    native = _native()
    if native is not None and isinstance(places, array) and places.itemsize == 4 and places.typecode in ('i', 'l', 'I', 'L'):
        # Read as unsigned, so that a place below 0 is beyond them too.
        return int(native.MR_most(_address(places), len(places))) < min(count, 1 << 31)
    return min(places) >= 0 and max(places) < count


def flat_shaded(vertices, faces, normals):
    """Whether a mesh's corner normals are only its faces' own (evaluated.flat_normals, the same arithmetic), by the adapter
    over the runs they came in, with no list made of any face. None where it cannot (lists, an older adapter)."""
    native = _native()
    function = getattr(native, 'MR_flat_shaded', None) if native is not None else None
    points, run, sizes, held = numbers(vertices, 3), corners(faces), counts(faces), numbers(normals, 3)
    if function is None or points is None or run is None or sizes is None or held is None or run.itemsize != 4 or sizes.itemsize != 4:
        return None
    if function.argtypes is None:
        function.argtypes = [ctypes.c_void_p, ctypes.c_longlong, ctypes.c_void_p, ctypes.c_longlong, ctypes.c_void_p, ctypes.c_longlong,
                             ctypes.c_void_p, ctypes.c_longlong]
        function.restype = ctypes.c_int
    if not len(sizes) or not len(points) or not len(held):
        return None
    said = function(_address(points), len(points) // 3, _address(run), len(run), _address(sizes), len(sizes), _address(held), len(held) // 3)
    return None if said < 0 else bool(said)


def unsigned(values):
    """A 32-bit signed array's bits as unsigned (a negative value reads as 2^31 or more), so that most() is one check
    of both ends of a range from 0; the array itself where it is unsigned, None where it is not a 32-bit array."""
    if not isinstance(values, array) or values.itemsize != 4:
        return None
    if values.typecode in ('I', 'L'):
        return values
    if values.typecode not in ('i', 'l'):
        return None
    held = array('I')
    held.frombytes(values.tobytes())
    return held


def iota(count):
    """0, 1, 2 ... count - 1 as an array of 32-bit whole numbers, by the adapter where it can."""
    native = _native()
    if native is None or count <= 0:
        return array('I', range(max(0, count)))
    out = array('I', bytes(4 * count))
    native.MR_iota(_address(out), count)
    return out


def mark(held):
    """What a run of bytes or numbers holds, in 32 characters, equal for equal runs: the adapter's mark (run_mark.h), as
    its mesh reader gives its own, else BLAKE2b's, ten times as long to make."""
    native = _native()
    if not hasattr(native, 'MR_mark') or not len(held):
        return blake2b(memoryview(held), digest_size=16).hexdigest()
    out = (ctypes.c_ulonglong * 2)()
    native.MR_mark(held if isinstance(held, bytes) else _address(held), len(held) * getattr(held, 'itemsize', 1), ctypes.addressof(out))
    return '%016x%016x' % (out[0], out[1])


def bounds(value, width=3):
    """The least and the most of each of the rows' numbers, over the run they came in, by the adapter: (lows, highs), as
    Python's min and max give them. None where it cannot (a list, no rows, an older adapter)."""
    held, native = numbers(value, width), _native()
    if held is None or not len(held) or not hasattr(native, 'MR_bounds'):
        return None
    out = (ctypes.c_double * (2 * width))()
    if native.MR_bounds(_address(held), len(held) // width, width, ctypes.addressof(out)):
        return None
    return list(out[:width]), list(out[width:])


def edges(vertices, faces, step):
    """The lengths of the edges of one face of every step, added up, and how many those are, over the runs they came in, by the adapter. None
    where it cannot (lists, an older adapter, a corner of no point)."""
    native, points, run, sizes = _native(), numbers(vertices, 3), corners(faces), counts(faces)
    if points is None or run is None or sizes is None or run.itemsize != 4 or sizes.itemsize != 4 or not hasattr(native, 'MR_edges'):
        return None
    total = ctypes.c_double()
    found = native.MR_edges(_address(points), len(points) // 3, _address(run), len(run), _address(sizes), len(sizes), step, ctypes.byref(total))
    return None if found < 0 else (total.value, found)


def kinds(values, count, table=None, sort=False):
    """Faces by kind (values: each face's, an array of 32-bit whole numbers under count; table: what each kind counts as),
    by the adapter: (the kinds that occur, in the order they first come, each face's place in that order as an array, and
    with sort where each kind's faces start in the last, an array of all the faces, one kind's after another). None where
    it cannot."""
    native = _native()
    if not hasattr(native, 'MR_kinds') or not isinstance(values, array) or values.itemsize != 4 or not len(values):
        return None
    held = array('I', table) if table is not None else None
    if held is not None and len(held) != count:
        return None
    out, order = array('I', bytes(4 * len(values))), array('I', bytes(4 * count))
    starts = array('I', bytes(4 * (count + 1))) if sort else None
    faces = array('I', bytes(4 * len(values))) if sort else None
    found = native.MR_kinds(_address(values), len(values), _address(held) if held is not None else None, count, _address(out),
                            _address(order), _address(starts) if sort else None, _address(faces) if sort else None)
    if found < 0:
        return None
    return order[:found], out, starts[:found + 1] if sort else None, faces


def packed_mesh(vertices, faces, clean, normals=None, closing=None, resting=None, hard=None, materials=None, uvs=()):
    """A polygon mesh cut into triangles and laid out as MoonLightIPR is handed it (moonlightipr_scene.mesh_payload), by the adapter on several threads
    (MR_pack_mesh). None where it cannot (lists, no adapter or an older one) and where something is not as it should be: Python's to do, or to say."""
    native = _native()
    if not hasattr(native, 'MR_pack_mesh'):
        return None
    points, run, sizes = numbers(vertices, 3), corners(faces), counts(faces)
    others, maps = [(value, numbers(value, 3)) for value in (normals, closing, resting, hard)], [numbers(value, 2) for value in uvs]
    if points is None or run is None or sizes is None or run.itemsize != 4 or sizes.itemsize != 4 or any(
            value is not None and held is None for value, held in others) or any(held is None for held in maps):
        return None
    corner_total, total, triangles = len(run), len(sizes), len(run) - 2 * len(sizes)
    normals, closing, resting, hard = (held for _, held in others)
    if total < 1 or triangles < total or any(held is not None and len(held) != wanted for held, wanted in (
            (normals, 3 * corner_total), (closing, len(points)), (resting, len(points)), (hard, 3 * corner_total), (materials, total))) or any(
            len(held) != 2 * corner_total for held in maps) or (materials is not None and materials.itemsize != 4):
        return None
    made = corner_total if normals is not None else len(points) // 3
    size = (8 + 12 * made * (1 + sum(held is not None for held in (normals, closing, resting))) + triangles * (12 + (4 if materials is not None else 0)
            + (36 if hard is not None else 0) + 24 * len(maps)) + (4 if maps else 0))
    given = [None if held is None else _address(held) for held in [points, run, sizes, normals, closing, resting, hard, materials] + maps]
    out = bytes(size)       # (Windows gives the pages as they are written to, by each thread its own.)
    call = native.MR_pack_mesh
    call.argtypes, call.restype = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_longlong], ctypes.c_int
    return None if call((ctypes.c_void_p * len(given))(*given), (ctypes.c_longlong * 4)(len(points) // 3, corner_total, total, len(maps)), 1 if clean else 0,
                        out, size) else out


def finite(values):
    """Whether every number of a 32-bit float array is finite, by the adapter; None where it cannot be asked."""
    native = _native()
    if native is None or not isinstance(values, array) or values.typecode != 'f':
        return None
    return not len(values) or bool(native.MR_finite(_address(values), len(values)))


def _address(held):
    return held.buffer_info()[0] if isinstance(held, array) else ctypes.addressof(ctypes.c_char.from_buffer(held))


def same_numbers(a, b):
    """Whether two runs of numbers hold the same numbers: the very same run, or two arrays of one type the same byte for
    byte (compared at C speed). Compared number by number, a car's points took 7 s of every update of a scene that moves,
    motion.apply_motion comparing each mesh at the shutter's ends with the frame's (most of them the same run)."""
    if a is b:
        return True
    if isinstance(a, array) and isinstance(b, array) and a.typecode == b.typecode:
        return len(a) == len(b) and a.tobytes() == b.tobytes()
    return a == b


class Rows:
    """Rows of `width` numbers each, read as the list of lists they stand for (of numbers, for a width of 1)."""
    __slots__ = ('data', 'width', 'digest', '_rows', '__weakref__')

    def __init__(self, data, width, digest):
        self.data, self.width, self.digest, self._rows = data, width, digest, None

    def rows(self):
        """The rows as lists, made once."""
        if self._rows is None:
            numbers = self.data.tolist()
            # zip takes width numbers at a time: about three times as fast as slicing.
            self._rows = numbers if self.width == 1 else list(map(list, zip(*[iter(numbers)] * self.width)))
        return self._rows

    def __len__(self):
        return len(self.data) // self.width

    def __bool__(self):
        return len(self.data) > 0

    def __iter__(self):
        return iter(self.rows())

    def __reversed__(self):
        return reversed(self.rows())

    def __contains__(self, value):
        return value in self.rows()

    def __getitem__(self, index):
        if self._rows is not None or isinstance(index, slice):
            return self.rows()[index]
        width = self.width
        if width == 1:
            return self.data[index]
        count = len(self.data) // width
        if index < 0:
            index += count
        if not 0 <= index < count:
            raise IndexError('row index out of range')
        return self.data[index * width:(index + 1) * width].tolist()

    def __eq__(self, other):
        if self is other:
            return True
        if isinstance(other, Rows):
            return self.width == other.width and same_numbers(self.data, other.data)
        return self.rows() == other

    def __ne__(self, other):
        return not self == other

    __hash__ = None

    def __add__(self, other):
        return self.rows() + list(other)

    def __radd__(self, other):
        return list(other) + self.rows()

    def index(self, value, *where):
        return self.rows().index(value, *where)

    def count(self, value):
        return self.rows().count(value)

    def copy(self):
        return list(self.rows())

    def __repr__(self):
        return 'Rows(%d of %d)' % (len(self), self.width)

    def __reduce__(self):
        return (Rows, (self.data, self.width, self.digest))

    def __reduce_ex__(self, protocol):
        # Its run beside the pickle where the pickler takes it (runs.py).
        if protocol < 5 or not isinstance(self.data, array):
            return self.__reduce__()
        return _rows, (type(self), pickle.PickleBuffer(self.data), self.data.typecode, self.width, self.digest)


class Faces(Rows):
    """Faces, read as the list of each face's corners: a run of corners cut by a run of corner counts."""
    __slots__ = ('counts', 'uniform', '_starts')

    def __init__(self, corners, counts, digest):
        # Faces all of one size (a mesh of triangles, or of quads) are cut without the counts.
        self.uniform = one_size(counts)
        Rows.__init__(self, corners, self.uniform or 1, digest)
        self.counts, self._starts = counts, None

    def rows(self):
        if self._rows is None:
            if self.uniform:
                numbers = self.data.tolist()
                self._rows = list(map(list, zip(*[iter(numbers)] * self.uniform)))
            else:
                from itertools import islice
                run = iter(self.data.tolist())
                self._rows = [list(islice(run, n)) for n in self.counts]
        return self._rows

    def __len__(self):
        return len(self.counts)

    def __bool__(self):
        return len(self.counts) > 0

    def __getitem__(self, index):
        if self._rows is not None or isinstance(index, slice):
            return self.rows()[index]
        count = len(self.counts)
        if index < 0:
            index += count
        if not 0 <= index < count:
            raise IndexError('face index out of range')
        if self.uniform:
            return self.data[index * self.uniform:(index + 1) * self.uniform].tolist()
        if self._starts is None:
            self._starts = array('q', accumulate(self.counts, initial=0))
        return self.data[self._starts[index]:self._starts[index + 1]].tolist()

    def __eq__(self, other):
        if self is other:
            return True
        if isinstance(other, Faces):
            return same_numbers(self.counts, other.counts) and same_numbers(self.data, other.data)
        return self.rows() == other

    def __repr__(self):
        return 'Faces(%d)' % len(self)

    def __reduce__(self):
        return (Faces, (self.data, self.counts, self.digest))

    def __reduce_ex__(self, protocol):
        if protocol < 5 or not isinstance(self.data, array) or not isinstance(self.counts, array):
            return self.__reduce__()
        return _faces, (pickle.PickleBuffer(self.data), self.data.typecode, pickle.PickleBuffer(self.counts), self.counts.typecode,
                        self.uniform, self.digest)


class Singles(Rows):
    """Numbers one to a row, read as the one-number lists a weight map's values were ([v] for each point or corner,
    vertex_maps), kept as the run they came in."""
    __slots__ = ()

    def __init__(self, data, digest):
        Rows.__init__(self, data, 1, digest)

    def rows(self):
        if self._rows is None:
            self._rows = [[v] for v in self.data.tolist()]
        return self._rows

    def __getitem__(self, index):
        if self._rows is not None or isinstance(index, slice):
            return self.rows()[index]
        return [self.data[index]]

    def __eq__(self, other):
        if isinstance(other, Singles):
            return self.data == other.data
        return self.rows() == other

    __hash__ = None

    def __repr__(self):
        return 'Singles(%d)' % len(self)

    def __reduce__(self):
        return (Singles, (self.data, self.digest))


def taken(held, kind):
    """A run of numbers taken back from a pickle: the array it was read into (runs.load), else one of its bytes."""
    if isinstance(held, array):
        return held
    made = array(kind)
    made.frombytes(held)
    return made


def _rows(cls, held, kind, width, digest):
    made = cls.__new__(cls)
    Rows.__init__(made, taken(held, kind), width, digest)
    return made


def _faces(held, kind, sizes, sizes_kind, uniform, digest):
    """Faces as they were kept: whether they are all of one size is known (asked again of a car's, 0.3 s)."""
    made = Faces.__new__(Faces)
    Rows.__init__(made, taken(held, kind), uniform or 1, digest)
    made.uniform, made.counts, made._starts = uniform, taken(sizes, sizes_kind), None
    return made


def run(data, width, digest):
    """A run of numbers as rows of width: Singles for one to a row."""
    return Singles(data, digest) if width == 1 else Rows(data, width, digest)


def numbers(value, width, typecode='f'):
    """A list of rows' numbers flat, as the run they came in, where they did (of this width and kind); else None."""
    if isinstance(value, Rows) and not isinstance(value, Faces) and value.width == width and value.data.typecode == typecode:
        return value.data
    return None


def corners(faces):
    """Faces' corners flat, as the run they came in, where they did; else None."""
    return faces.data if isinstance(faces, Faces) else None


def counts(faces):
    """Each face's number of corners, as the run it came in, where it did; else None."""
    return faces.counts if isinstance(faces, Faces) else None


def uv_transform(values, matrix):
    """UVs as Modo handed them over through a layer's matrix (coordinates.transform_uv's a..f, cos and sin of its
    rotation, its scale x and y), by the adapter: the same numbers as 32-bit floats, as Rows. None where it cannot."""
    held = numbers(values, 2)
    if NATIVE is None or held is None or not len(held):
        return None
    out = array('f', bytes(4 * len(held)))
    numbers_in = (ctypes.c_double * 10)(*matrix)
    if NATIVE.MR_uv_transform(_address(held), _address(out), len(held) // 2, ctypes.addressof(numbers_in)):
        return None
    return Rows(out, 2, 'uv:' + mark(out))


def zigzag4(held):
    """Whole numbers (0 to 2^27) in scene_rdl2's fixed four-byte zigzag form, by the adapter; None where it cannot."""
    # Any 32-bit array: unsigned values past 2^31 read as negative there, and are refused as out of range.
    native = NATIVE if NATIVE is not None else _native()
    if native is None or not isinstance(held, array) or held.itemsize != 4 or held.typecode not in ('i', 'l', 'I', 'L') or not len(held):
        return None
    out = bytearray(4 * len(held))
    return bytes(out) if native.MR_zigzag4(_address(held), _address(out), len(held)) == 0 else None


def corner_count(faces):
    """How many corners the faces have in all (counted once for as long as they are the same list: serialization.small)."""
    if isinstance(faces, Faces):
        return len(faces.data)
    from .serialization import small
    return small('corners', faces, lambda: sum(map(len, faces)))


def _smoothing(library):
    """The adapter's MR_smooth_normals, made ready to be called; None where this adapter has it not."""
    try:
        held = library.MR_smooth_normals
    except AttributeError:
        return None
    if held.argtypes is None:
        held.argtypes = [ctypes.c_void_p, ctypes.c_longlong, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_longlong, ctypes.c_void_p,
                         ctypes.c_double, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
        held.restype = ctypes.c_int
    return held


def smooth_normals(vertices, faces, limits=None, threshold=-1.0):
    """geometry.prepare's smoothed normals, a normal for each corner, by the adapter over all of the machine's threads:
    (Rows of 3, the most two neighbouring polygons bend in degrees). limits: each polygon's limit as the cosine of its
    smoothing angle, or None for threshold throughout. None where the adapter cannot be asked, for Python to do it."""
    native = _native()
    smoothing = _smoothing(native) if native is not None else None
    if smoothing is None:
        return None
    points = numbers(vertices, 3)
    if points is None:
        points = array('f', [float(v) for point in vertices for v in point[:3]])
    flat = corners(faces)
    sizes = counts(faces)
    if flat is None or sizes is None:
        flat = array('i', [int(v) for face in faces for v in face])
        sizes = array('i', [len(face) for face in faces])
    flat = flat if flat.typecode in ('i', 'l') and flat.itemsize == 4 else array('i', flat)
    sizes = sizes if sizes.typecode in ('i', 'l') and sizes.itemsize == 4 else array('i', sizes)
    held = None
    if limits is not None:
        held = limits if isinstance(limits, array) and limits.typecode == 'f' else array('f', limits)
        if len(held) != len(sizes):
            return None
    out = array('f', bytes(12 * len(flat)))
    bend = ctypes.c_double(0.0)
    if len(flat) and smoothing(_address(points), len(points) // 3, _address(flat), _address(sizes), len(sizes),
                               _address(held) if held is not None and len(held) else None, float(threshold),
                               _address(out), ctypes.addressof(bend), 0):
        return None
    return Rows(out, 3, 'smooth:' + mark(out)), bend.value


def joined_normals(vertices, faces):
    """Smooth normals for each corner (smooth_normals, joined across every edge), the points that lie at one place taken
    as one: a surface Modo has diced and displaced comes with its points apart along its seams, which would show as
    creases. Rows of 3, or None where the adapter cannot be asked."""
    points = numbers(vertices, 3)
    flat = points.tolist() if points is not None else [float(v) for point in vertices for v in point[:3]]
    places = {}
    joined = [places.setdefault(place, len(places)) for place in zip(flat[0::3], flat[1::3], flat[2::3])]
    # A dict keeps its keys in the order they came: the joined points in the order of their numbers.
    unique = array('f', [v for place in places for v in place])
    flat_corners, sizes = corners(faces), counts(faces)
    if flat_corners is None or sizes is None:
        flat_corners = [int(v) for face in faces for v in face]
        sizes = array('i', [len(face) for face in faces])
    found = smooth_normals(Rows(unique, 3, None), Faces(array('i', [joined[i] for i in flat_corners]), array('i', sizes), None), None, -1.0)
    return found[0] if found else None


def smoothing_available():
    """Whether the geometry adapter can smooth normals (smooth_normals)."""
    native = _native()
    return native is not None and _smoothing(native) is not None


def mask_corners(values, width, counts, keep):
    """A whole mesh's per-corner values (Rows of width, or lists) with the corners of the polygons keep marks 0 (keep:
    a byte for each polygon, 0 to clear its corners) set to 0, by the adapter: Rows. None where it cannot."""
    native = _native()
    held = numbers(values, width)
    if native is None or held is None or not hasattr(native, 'MR_mask_corners'):
        return None
    function = native.MR_mask_corners
    if function.argtypes is None:
        function.argtypes = [ctypes.c_void_p, ctypes.c_longlong, ctypes.c_void_p, ctypes.c_longlong, ctypes.c_char_p,
                             ctypes.c_void_p, ctypes.c_longlong]
        function.restype = ctypes.c_int
    sizes = counts if isinstance(counts, array) and counts.itemsize == 4 and counts.typecode in ('i', 'l') else array('i', counts)
    keep = bytes(keep)
    if len(keep) != len(sizes):
        return None
    out = array('f', bytes(len(held) * 4))
    if function(_address(held), width, _address(sizes), len(sizes), keep, _address(out), len(held) // width):
        return None
    return Rows(out, width, 'masked:' + mark(out))


def worn(values, width, counts):
    """For each polygon whether any of its corners has a value (values: Rows of width, a row for each corner, 0 where there is none;
    counts: each polygon's corners), a byte each, by the adapter. None where it cannot."""
    native, held = _native(), numbers(values, width)
    if native is None or held is None or not hasattr(native, 'MR_worn') or not isinstance(counts, array) \
            or counts.itemsize != 4 or counts.typecode not in ('i', 'l'):
        return None
    function = native.MR_worn
    if function.argtypes is None:
        function.argtypes = [ctypes.c_void_p, ctypes.c_longlong, ctypes.c_void_p] + [ctypes.c_longlong] * 2 + [ctypes.c_void_p]
        function.restype = ctypes.c_longlong
    out = bytearray(len(counts))
    if not len(counts) or function(_address(held), width, _address(counts), len(counts), len(held) // width, _address(out)) < 0:
        return None
    return bytes(out)


# repaired_normals' answers, by the very lists they were made from (serialization.ByLists; None: as they are): a mesh kept from
# one reading to the next comes back as the same lists, and its normals were looked over again at every write, 0.33 s of a
# realtime camera move in a tester's jellies (2026-12-08).
_REPAIRED = ByLists()


def repaired_normals(values, faces, vertices):
    key, lists = (id(values), id(faces), id(vertices)), (values, faces, vertices)
    held = _REPAIRED.get(key, lists)
    if held is not None:
        return values if held[0] is None else held[0]
    made = _repaired_normals(values, faces, vertices)
    _REPAIRED.put(key, lists, None if made is values else made)
    return made


def _all_sound(flat):
    """Whether the adapter finds each of a run's normals to be numbers and of some length. False where it cannot be asked."""
    native = _native()
    if not hasattr(native, 'MR_sound_normals') or not len(flat):
        return False
    if native.MR_sound_normals.argtypes is None:
        native.MR_sound_normals.argtypes = [ctypes.c_void_p, ctypes.c_longlong]
        native.MR_sound_normals.restype = ctypes.c_int
    return bool(native.MR_sound_normals(_address(flat), len(flat) // 3))


def _repaired_normals(values, faces, vertices):
    """A mesh's corner normals with none of no length and none not a number: each such corner's normal taken from a
    good corner of its own polygon, else the polygon's own normal, else straight up (a polygon of no area, which is never
    seen). Smoothing a mesh with polygons of no area made normals of no length at them (a tester's Enterprise, 24 of
    its 14 million corners); XPU2 refused the mesh ("invalid normal") or its programs failed on the graphics card
    (CUDA error 719), and the scene went to MoonRay XPU. The normals as given where all are good (the usual case,
    found by a search of the bytes and the adapter's finite check, no loop); else new Rows."""
    flat = numbers(values, 3)
    if flat is None:
        if not values:
            return values
        flat = array('f', [float(v) for n in values for v in n[:3]])
    if _all_sound(flat):
        return values
    held = flat.tobytes()
    empty = bytes(12)
    bad = set()
    at = held.find(empty)
    while at >= 0:
        if at % 12 == 0:
            bad.add(at // 12)
            at = held.find(empty, at + 12)
        else:
            at = held.find(empty, at + 1)
    ok = finite(flat)
    if ok is not True:
        import math
        for k in range(len(flat) // 3):
            x, y, z = flat[3 * k], flat[3 * k + 1], flat[3 * k + 2]
            if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)) or (x == 0 and y == 0 and z == 0):
                bad.add(k)
    if not bad:
        return values
    fixed = array('f', flat)
    sizes = counts(faces)
    if sizes is None:
        sizes = array('i', [len(face) for face in faces])
    starts, total = [], 0
    for size in sizes:
        starts.append(total)
        total += size
    from bisect import bisect_right
    point = numbers(vertices, 3)
    corner = corners(faces)
    if corner is None:
        corner = array('i', [int(v) for face in faces for v in face])

    def position(index):
        if point is not None:
            return point[3 * index], point[3 * index + 1], point[3 * index + 2]
        return tuple(float(v) for v in vertices[index][:3])

    for k in sorted(bad):
        face = bisect_right(starts, k) - 1
        first, size = starts[face], sizes[face]
        normal = next(((fixed[3 * c], fixed[3 * c + 1], fixed[3 * c + 2]) for c in range(first, first + size) if c not in bad), None)
        if normal is None:
            # Newell's normal of the polygon.
            nx = ny = nz = 0.0
            for j in range(size):
                ax, ay, az = position(corner[first + j])
                bx, by, bz = position(corner[first + (j + 1) % size])
                nx += (ay - by) * (az + bz)
                ny += (az - bz) * (ax + bx)
                nz += (ax - bx) * (ay + by)
            length = (nx * nx + ny * ny + nz * nz) ** 0.5
            normal = (nx / length, ny / length, nz / length) if length > 0 and length == length else (0.0, 1.0, 0.0)
        fixed[3 * k], fixed[3 * k + 1], fixed[3 * k + 2] = normal
    return Rows(fixed, 3, 'repaired:' + mark(fixed))

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A heavy mesh read out of Modo in one call.

Asking Modo for a mesh a polygon at a time from Python costs tens of microseconds for each polygon, which is minutes
for a scene of millions. The plugin's native geometry adapter (bin/MoonRayGeometry.lx) reads the whole mesh at once, a
heavy one with every core, and hands its numbers over in memory (MR_mesh_read; an older adapter in a file, MR_mesh_file);
this module asks it to and lays the numbers out as the scene reader wants them. Where the adapter is missing or older
than this, read() returns None and the mesh is read the slow way."""
import ctypes
import os
import struct
import tempfile
from array import array
from collections import Counter
from contextlib import contextmanager
from itertools import accumulate, groupby
from pathlib import Path

# Below this many polygons a mesh is read a polygon at a time, through Modo's own accessors. Every mesh is read by the
# adapter since 0.5.3.1: the small meshes of a car (22,000 polygons in all) were a second of each reading the slow way.
THRESHOLD = 1
_bridge = False


class _Run(ctypes.Structure):
    """One run of numbers in the adapter's memory (mesh_reader.cpp MeshRun)."""
    _fields_ = [('data', ctypes.c_void_p), ('bytes', ctypes.c_longlong), ('mark', ctypes.c_ulonglong * 2)]


class _Read(ctypes.Structure):
    """A mesh in the adapter's memory (mesh_reader.cpp MeshRead)."""
    _fields_ = [('counts', ctypes.c_int32 * 8), ('run_count', ctypes.c_int32), ('runs', ctypes.POINTER(_Run))]


def bridge():
    global _bridge
    if _bridge is False:
        _bridge = None
        from .plugin_folder import held as where
        path = Path(os.environ.get('MOONRAY_MODO_GEOMETRY', '') or where('MoonRayGeometry.lx'))
        try:
            library = ctypes.CDLL(str(path))
            library.MR_mesh_file.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
            library.MR_mesh_file.restype = ctypes.c_char_p
            if hasattr(library, 'MR_mesh_read'):
                library.MR_mesh_read.argtypes = [ctypes.c_void_p, ctypes.c_int]
                library.MR_mesh_read.restype = ctypes.POINTER(_Read)
                # (A free takes no time: Python's lock is kept through it. Let go, Modo's thread waited for it up to 5 ms at
                # every mesh, for whichever thread had taken it.)
                library.free_mesh = ctypes.PYFUNCTYPE(None, ctypes.POINTER(_Read))(('MR_mesh_free', library))
            _bridge = library
        except (OSError, AttributeError):
            pass
    return _bridge


class _Memory:
    """A mesh the adapter holds in memory: its runs of numbers, taken in turn, each with the mark the adapter gave it."""
    checked = True      # the adapter has left out the normals Mesh would

    def __init__(self, read):
        self.counts, self.runs, self.at = tuple(read.counts), read.runs[:read.run_count], 0

    def _next(self):
        run = self.runs[self.at]
        self.at += 1
        return (ctypes.c_char * run.bytes).from_address(run.data), run

    def numbers(self, kind, count):
        values = array(kind)
        data, run = self._next()
        if run.bytes != values.itemsize * count:
            raise ValueError('The geometry adapter gave other numbers than it said')
        # (None, for a mesh of curves alone: Modo's Python takes no run of no numbers, and the scene could not be read.)
        if count:
            values.frombytes(data)
        return values, '%016x%016x' % tuple(run.mark)

    def text(self):
        return self._next()[0].raw.decode('utf-8', errors='replace')

    def hidden(self):
        """The polygons Modo leaves out of a render, after everything else where there are any (mesh_reader.cpp MeshRead)."""
        values = array('i')
        if self.at < len(self.runs):
            values.frombytes(self._next()[0])
        return values


class _File:
    """The same out of an older adapter's file."""
    checked = False

    def __init__(self, data):
        if data[:4] != b'MRM1':
            raise ValueError('Not a mesh from the geometry adapter')
        self.counts, self.data, self.at = struct.unpack_from('<8i', data, 4), data, 36

    def numbers(self, kind, count):
        values = array(kind)
        size = values.itemsize * count
        values.frombytes(self.data[self.at:self.at + size])
        if len(values) != count:
            raise ValueError('The geometry adapter wrote less than it said')
        self.at += size
        return values, None

    def text(self):
        size, = struct.unpack_from('<i', self.data, self.at)
        self.at += 4 + size
        return self.data[self.at - size:self.at].decode('utf-8', errors='replace')

    def hidden(self):
        return array('i')


class Mesh:
    """What the adapter read: points, and for each surface polygon its corners, material tag and kind, with the UV
    and normal values of every corner."""

    def __init__(self, held):
        held = held if isinstance(held, _Memory) else _File(held)
        points, faces, corners, uv_count, has_normal, tag_count, self.lines, self.small = held.counts
        # Points, UVs and normals kept as the runs of numbers they came in, read as lists only where something walks
        # them (rows.Rows): made into lists here, a car's 1.5 million polygons took 5 s of every reading.
        self.vertices = self.rows(*held.numbers('f', points * 3), size=3)
        self.counts, counted = held.numbers('i', faces)
        self.tag_indices, _ = held.numbers('i', faces)
        self.subdivided, _ = held.numbers('B', faces)
        self.indices, cornered = held.numbers('i', corners)
        self.face_mark = cornered + counted if counted else None
        self.uv_names, self.uv_valid, self.uv_values, self._first = [], [], [], None
        for _ in range(uv_count):
            self.uv_names.append(held.text())
            self.uv_valid.append(held.numbers('B', faces)[0])
            self.uv_values.append(self.rows(*held.numbers('f', corners * 2), size=2))
        self.normal_valid, self.normal_values = None, None
        if has_normal:
            self.normal_valid, _ = held.numbers('B', faces)
            flat, mark = held.numbers('f', corners * 3)
            self.normal_values = self.rows(flat, mark, size=3)
        if has_normal and not held.checked:
            # (An older adapter's normals; a newer one leaves these out itself.)
            # A normal of no length is no normal: a vertex normal map left all zero (a tester's screw had two) is no map,
            # and a face with any zero normal has none; it is smoothed as any mesh without a map is. Handed on, MoonRay
            # passed over them and XPU2 left the scene to MoonRay XPU ("invalid normal").
            raw = flat.tobytes()
            if not raw.strip(b'\x00'):
                self.normal_valid, self.normal_values = None, None
            else:
                empty = bytes(12)
                at = raw.find(empty)
                if at >= 0:
                    from bisect import bisect_right
                    from itertools import accumulate
                    starts = list(accumulate(self.counts, initial=0))
                    while at >= 0:
                        if at % 12 == 0:
                            self.normal_valid[bisect_right(starts, at // 12) - 1] = 0
                            at = raw.find(empty, at + 12)
                        else:
                            at = raw.find(empty, at + 1)
            # Nor is a normal that is not a number: a degenerate polygon's (a tester's car interior, intPictoMeter_geo,
            # until Modo's Mesh Cleanup) sent XPU2 to MoonRay XPU ("invalid normal"). Its face is smoothed as one
            # without a map. Asked of the adapter all at once; looked for only where it says there is one.
            if self.normal_valid is not None:
                from .rows import finite
                if finite(flat) is not True:
                    from bisect import bisect_right
                    from itertools import accumulate
                    import math
                    starts = list(accumulate(self.counts, initial=0))
                    for corner in range(corners):
                        x, y, z = flat[3 * corner], flat[3 * corner + 1], flat[3 * corner + 2]
                        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
                            self.normal_valid[bisect_right(starts, corner) - 1] = 0
        self.tags = [held.text() for _ in range(tag_count)]
        # Which of the polygons Modo leaves out of a render: the first of each row of them, and how many (face_tags.hide).
        self.hidden = held.hidden()

    @staticmethod
    def rows(flat, mark=None, size=3):
        """A run of numbers as rows of size, kept as the run (rows.Rows). mark: the adapter's own for it, or worked out."""
        from .rows import Rows
        if mark is None:
            from hashlib import blake2b
            mark = blake2b(memoryview(flat), digest_size=16).hexdigest()
        return Rows(flat, size, 'mesh:%d:%s' % (size, mark))

    @staticmethod
    def grouped(flat, size):
        """A run of numbers as a list of points, size numbers to each, without a step of Python for each one."""
        return list(map(list, zip(*[iter(flat)] * size)))

    def faces(self):
        """Every polygon as the list of its corners' points."""
        counts, indices = self.counts, self.indices
        if not len(counts):
            return []
        # The corners and the counts kept as they came (rows.Faces), cut into lists only where something walks them.
        from .rows import Faces
        if self.face_mark is None:
            from hashlib import blake2b
            mark = blake2b(memoryview(indices), digest_size=16)
            mark.update(memoryview(counts))
            self.face_mark = mark.hexdigest()
        return Faces(indices, counts, 'mesh-faces:' + self.face_mark)

    def shown(self):
        """The polygons Modo renders: those of faces() that are not hidden."""
        faces = self.faces()
        if not len(self.hidden):
            return faces
        gone = {place for first, count in zip(self.hidden[::2], self.hidden[1::2]) for place in range(first, first + count)}
        return [face for place, face in enumerate(faces) if place not in gone]

    def uv_map(self, name):
        """Which of the mesh's UV maps a name means, as the slow reader chooses: @index:N is the Nth by name; None if there
        is no such map. (None named, the mesh's first, may be several: first_uvs.)"""
        if str(name).startswith('@index:'):
            order = sorted(range(len(self.uv_names)), key=lambda i: self.uv_names[i])
            index = int(str(name).split(':', 1)[1])
            return order[index] if index < len(order) else None
        return self.uv_names.index(name) if name in self.uv_names else None

    def first_uvs(self):
        """The UVs of an image that names no UV map (First UV map), first_of the mesh's: (a UV for every corner, a byte for
        each polygon, whether it has any), or (None, None) where the mesh has no UVs. Worked out once."""
        if self._first is None:
            self._first = first_of(self.uv_names, [bytes(valid) for valid in self.uv_valid], self.uv_values, self.counts, self.tag_indices)
        return self._first


def first_of(names, valid, values, counts, tags):
    """The UVs an image that names no UV map reads, out of a mesh's maps: names, valid (for each, a byte for each polygon,
    whether it has UVs there) and values (rows.Rows, a UV for every corner). counts and tags: each polygon's number of
    corners and its material. (a UV for every corner, a byte for each polygon), or (None, None) where there are none.

    Each material's polygons take the map that covers the most of them, the first by name among equals, and those it leaves
    out the next that has them (first_maps). So the first by name wherever that covers them, but not one without a UV in it
    (a mesh's own "Texture", beside the map it was unwrapped into) nor another part's, in a mesh put together of several:
    taken all the same, the image had no UVs, and a render stopped over it."""
    faces = len(counts)
    # Those with a UV in them, by name.
    maps = [which for which in sorted(range(len(names)), key=lambda i: names[i]) if valid[which].count(1)]
    if not maps:
        return None, None
    if valid[maps[0]].count(1) == faces:
        return values[maps[0]], valid[maps[0]]
    if len(maps) == 1:
        from .rows import mask_corners
        masked = mask_corners(values[maps[0]], 2, counts, valid[maps[0]])
        if masked is not None:
            return masked, valid[maps[0]]
    orders = first_maps(maps, names, valid, tags)
    chosen = {order[0] for order in orders.values()}
    if len(chosen) == 1 and valid[min(chosen)].count(1) == faces:
        return values[min(chosen)], valid[min(chosen)]
    # Each polygon's map: of its material's, in their order, the first that has it.
    found = [next((which for which in orders[tag] if valid[which][face]), None) for face, tag in enumerate(tags)]
    # The corners of polygons side by side that take the same map, copied at once; the others stay 0.
    starts = array('q', accumulate(counts, initial=0))
    flat = array('f', bytes(8 * starts[-1]))
    face = 0
    for which, run in groupby(found):
        upto = face + sum(1 for _ in run)
        if which is not None:
            first, last = 2 * starts[face], 2 * starts[upto]
            flat[first:last] = values[which].data[first:last]
        face = upto
    return Mesh.rows(flat, size=2), bytes(which is not None for which in found)


def unnamed(name):
    """Whether a texture's UV map is the mesh's first (First UV map): none named, or the first UV set of a MaterialX graph."""
    return not name or name == '@index:0'


def first_maps(maps, names, valid, tags):
    """For each material of a mesh (tags: each polygon's), the UV maps (maps: their places among names) in the order an image
    that names none tries them: by how many of the material's polygons they cover, the first by name among equals. valid:
    for each map, a byte for each polygon, whether it has UVs there."""
    covered = {which: Counter(zip(tags, valid[which])) for which in maps}
    return {tag: sorted(maps, key=lambda which: (-covered[which][(tag, 1)], names[which])) for tag in set(tags)}


# In a reading of the scene (threads): whether the adapter was asked to keep its threads. None outside one.
_KEPT = [None]


def _keep(on):
    """The adapter asked to keep the threads it reads meshes with, or to let them go, where it has any."""
    keep = getattr(bridge(), 'MR_mesh_threads', None)
    if keep is not None:
        keep.argtypes, keep.restype = [ctypes.c_int], None
        keep(int(on))


@contextmanager
def threads():
    """Around a reading of the scene: the adapter keeps the threads it reads meshes with from the first mesh (read) to the
    end of it. A reading with no mesh to read, as at a material's edit, makes none."""
    before, _KEPT[0] = _KEPT[0], False
    try:
        yield
    finally:
        kept, _KEPT[0] = _KEPT[0], before
        if kept:
            _keep(0)


# Meshes the adapter read whole and found to hold nothing but surface polygons, by item: the search for curves and
# loose points in them, a second walk over every polygon, can then be left out.
SURFACES_ONLY = {}


def faces_alone(mesh):
    """Whether a mesh has surface polygons alone, none of them of fewer than three corners: no curve, line or loose point to look for among them. None where
    the adapter does not say (one built before it did). Asked of each polygon by Python, 700,000 of a car's took 2 s of every reading."""
    library = bridge()
    call = getattr(library, 'MR_mesh_lines', None) if library is not None else None
    if call is None:
        return None
    if call.argtypes is None:
        call.argtypes, call.restype = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int], ctypes.c_int
    found = (ctypes.c_int * 2)()
    try:
        if call(mesh.__peekobj__(), ctypes.addressof(found), 0):
            return None
    except AttributeError:
        return None
    return not any(found)


def points(mesh, count):
    """The points of a mesh as Modo's deformers now have them (rows.Rows, in the mesh's own order), and nothing else of it; None where it has another
    number of them than count, or the adapter cannot."""
    function = getattr(bridge(), 'MR_mesh_points', None)
    if function is None or count < 1:
        return None
    if function.argtypes is None:
        function.argtypes, function.restype = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_longlong, ctypes.c_int], ctypes.c_longlong
    from array import array
    held = array('f', bytes(12 * count))
    if function(mesh.__peekobj__(), held.buffer_info()[0], count, 0) != count:
        return None
    from .rows import mark
    return Mesh.rows(held, mark(held))


def read(mesh):
    """The mesh as the adapter reads it, or None where it should be read the slow way."""
    library = bridge()
    if library is None or mesh.PolygonCount() < THRESHOLD:
        return None
    try:
        address = mesh.__peekobj__()
    except AttributeError:
        return None
    if hasattr(library, 'MR_mesh_read'):
        if _KEPT[0] is False:
            _KEPT[0] = True
            _keep(1)
        held = library.MR_mesh_read(ctypes.c_void_p(address), 0)
        if not held:
            return None
        try:
            return Mesh(_Memory(held.contents))
        except (ValueError, IndexError):
            return None
        finally:
            library.free_mesh(held)
    handle, name = tempfile.mkstemp(prefix='MoonRay-mesh-', suffix='.bin')
    os.close(handle)
    try:
        error = library.MR_mesh_file(ctypes.c_void_p(address), name.encode('utf-8'))
        if error:
            return None
        with open(name, 'rb') as stream:
            return Mesh(stream.read())
    except (OSError, ValueError, struct.error):
        return None
    finally:
        try:
            os.unlink(name)
        except OSError:
            pass


class Part:
    """Some of a Mesh's polygons (faces: their places, in order), with all the mesh's points: their corners, counts,
    material tags, UVs and normals gathered out of the mesh's runs by the adapter (rows.gather). Read as a Mesh is."""

    def __init__(self, mesh, faces):
        from array import array
        from itertools import accumulate, chain
        from hashlib import blake2b
        from .rows import gather, Rows
        starts = array('q', accumulate(mesh.counts, initial=0))
        places = array('I', chain.from_iterable(range(starts[f], starts[f + 1]) for f in faces))
        picked = array('I', faces)

        def pick(values, width, places=places):
            held = gather(values, width, places)
            if held is None:
                raise ValueError('The geometry adapter could not gather a part of the mesh')
            return held
        self.vertices, self.tags, self.lines, self.small = mesh.vertices, mesh.tags, mesh.lines, mesh.small
        self.indices = pick(mesh.indices, 4)
        self.counts = pick(mesh.counts, 4, picked)
        self.tag_indices = pick(mesh.tag_indices, 4, picked)
        self.subdivided = pick(mesh.subdivided, 1, picked)
        self.uv_names, self._first = mesh.uv_names, None
        self.uv_valid = [pick(valid, 1, picked) for valid in mesh.uv_valid]
        self.uv_values = [self._rows(pick(values.data, 8), size=2) for values in mesh.uv_values]
        self.normal_valid = pick(mesh.normal_valid, 1, picked) if mesh.normal_valid is not None else None
        self.normal_values = self._rows(pick(mesh.normal_values.data, 12), size=3) if mesh.normal_values is not None else None
        self.faces_of, self.face_mark = picked, None

    _rows = staticmethod(Mesh.rows)
    faces = Mesh.faces
    uv_map, first_uvs = Mesh.uv_map, Mesh.first_uvs

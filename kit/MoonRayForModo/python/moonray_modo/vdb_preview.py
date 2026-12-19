# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A VDB shape in Modo's viewport: the box its grid fills and a cloud of points where the grid is thick, so that how big a
volume is (an explosion), and where, shows before it is rendered (a tester's report: the shape was a locator, with no
clue to its size).

All of it is native. The runtime's modo_vdb_grid (as moonlightipr_volumes uses it) reads the grid at a coarse fineness,
POINT_CELLS along its longest edge, once for a file as it stands; the geometry adapter keeps its box and points
(MR_vdb_preview_load, native-modo/vdb_viewport.cpp) and draws them on the viewport's stroke object (MR_vdb_preview_draw).
The reading runs on a thread of its own; the viewport draws what is ready and nothing until it is, so that drawing never
waits on a file. A sequence draws the frame's own file as the timeline moves.
"""
import ctypes
import hashlib
import subprocess
import threading
from pathlib import Path

POINT_CELLS = 40
# A cell is drawn as a point where the grid there is at least this share of its thickest; at most MOST_POINTS of them.
THICK = 0.05
MOST_POINTS = 6000

_ready = {}     # (file, grid) -> the name the adapter keeps it under, or None where it cannot be read
_busy = set()
_lock = threading.Lock()


def _adapter():
    from .evaluated import _adapter as loaded
    bridge = loaded()
    if bridge is None or not hasattr(bridge, 'MR_vdb_preview_draw'):
        return None
    bridge.MR_vdb_preview_load.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double, ctypes.c_int]
    bridge.MR_vdb_preview_load.restype = ctypes.c_int
    bridge.MR_vdb_preview_draw.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double]
    bridge.MR_vdb_preview_draw.restype = ctypes.c_int
    return bridge


def ready(path, grid):
    """The name the adapter keeps a VDB file's grid under, where it is ready to draw; None while it is being read, or
    where it cannot be (an adapter older than the kit draws none)."""
    key = (str(path), str(grid or ''))
    with _lock:
        if key in _ready:
            return _ready[key]
        if key in _busy:
            return None
        _busy.add(key)
    threading.Thread(target=_make, args=(key,), daemon=True).start()
    return None


def draw(stroke, name, colour):
    """Draws what the adapter keeps under name on a viewport's stroke object (lx.object.StrokeDraw)."""
    bridge = _adapter()
    if bridge is None or not name:
        return False
    red, green, blue = (float(c) for c in tuple(colour)[:3])
    return bool(bridge.MR_vdb_preview_draw(ctypes.c_void_p(stroke.__peekobj__()), name.encode('utf-8'), red, green, blue))


def _make(key):
    try:
        found = _read(*key)
    except Exception:
        found = None
    with _lock:
        _ready[key] = found
        _busy.discard(key)


def _target(path, grid, cells=POINT_CELLS):
    """(the name the coarse copy of a file's grid is kept under, its file in the cache), cells along its longest edge."""
    from .moonlightipr_materials import cache_folder
    source = Path(path)
    stat = source.stat()
    digest = hashlib.sha256(repr((str(source.resolve()), stat.st_size, stat.st_mtime_ns, grid, cells, 'viewport-vdb-v1')).encode()).hexdigest()
    return digest, cache_folder() / (digest + '.mlv')


def coarse_file(path, grid):
    """The coarse copy of a VDB file's grid the viewport draws (Select Volume Here marches through it too), where it
    has been read; None while it is being read (it is asked for then)."""
    _, target = _target(path, grid or '')
    if target.is_file() and target.stat().st_size:
        return target
    with _lock:
        key = (str(path), str(grid or ''))
        if key in _busy:
            return None
        _busy.add(key)
    threading.Thread(target=_coarse_only, args=(key,), daemon=True).start()
    return None


def _coarse_only(key):
    """The coarse copy made without the viewport's adapter (Select Volume Here in a session that has not drawn it)."""
    try:
        _made(*key)
    except Exception:
        pass
    with _lock:
        _busy.discard(key)


def _made(path, grid, cells=POINT_CELLS):
    """The coarse copy of a file's grid in the cache (cells along its longest edge), read by the runtime's modo_vdb_grid
    where it is not there yet: (its name, its file), or None where it cannot be read."""
    from . import native
    source = Path(path)
    runtime = native.default_runtime()
    digest, target = _target(source, grid, cells)
    if not target.is_file() or not target.stat().st_size:
        tool = Path(runtime) / 'modo_vdb_grid.exe'
        if not tool.is_file():
            return None
        target.parent.mkdir(parents=True, exist_ok=True)
        staged = target.with_suffix('.part')
        done = subprocess.run([str(tool), str(source), grid or '', str(cells), str(staged)], env=native.environment(runtime),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), timeout=300)
        if done.returncode or not staged.is_file():
            return None
        staged.replace(target)
    return digest, target


def extent(path, grid):
    """How large a file's grid is in its own units (its active voxels' box, along X, Y and Z), from the coarse copy's
    header (_made: the rows that take the unit cube into the grid's space); None where it cannot be read."""
    import struct
    made = _made(path, grid)
    if made is None:
        return None
    with open(made[1], 'rb') as stream:
        head = stream.read(84)
    if len(head) < 84 or head[:3] != b'MLV':
        return None
    rows = struct.unpack('<16f', head[20:84])
    return tuple(sum(v * v for v in rows[4 * r:4 * r + 3]) ** 0.5 for r in range(3))


# Where an iridescent cloud is outside itself: its density, blurred over CLOUD_BLUR cells either way (a noisy cloud's
# thin pockets inside it are not its edge), below this share of its thickest (depth_block).
CLOUD_EDGE = 0.1
# A rim block's cells along its longest edge (rim_block): the droplets' size follows it closely enough that, read
# between cells some 110 m apart (40 along a 5 km pileus), the bends at the cells drew lines across its colours.
RIM_CELLS = 128
CLOUD_BLUR = 2


def rim_block(path, grid, scale=(1.0, 1.0, 1.0)):
    """A built-in shape's own depth (cloud_patches.RIM_GRID: metres in from the cloud's edge along it, which the pileus
    bakes) as depth_block's block: its coarse copy (_made) times the item's scale, the mean of its three. (its file, the
    rows) or None where the file has no such grid."""
    import struct
    from array import array
    made = _made(path, grid, RIM_CELLS)
    if made is None:
        return None
    source = made[1]
    factor = sum(abs(float(v)) or 1.0 for v in scale) / 3.0
    key = hashlib.sha256(repr((made[0], round(factor, 9), 'cloud-rim-v1')).encode()).hexdigest()
    target = source.with_name(key + '.depth.mlv')
    with open(source, 'rb') as stream:
        head = stream.read(84)
        if len(head) < 84 or head[:4] != b'MLV1':
            return None
        nx, ny, nz = struct.unpack('<3I', head[4:16])
        rows = struct.unpack('<16f', head[20:84])
        if target.is_file() and target.stat().st_size:
            return target, rows
        values = array('f')
        values.frombytes(stream.read(4 * nx * ny * nz))
    if len(values) != nx * ny * nz:
        return None
    depth = array('f', (v * factor for v in values))
    staged = target.with_suffix('.part')
    with open(staged, 'wb') as out:
        out.write(b'MLV1' + struct.pack('<3I', nx, ny, nz) + struct.pack('<f', max(depth) if depth else 0.0) + head[20:84])
        out.write(depth.tobytes())
    staged.replace(target)
    return target, rows


def depth_block(path, grid, scale=(1.0, 1.0, 1.0)):
    """An iridescent cloud's depth (rainbow/cloud_depth.h; the user, 2026-12-16): the coarse copy of its VDB's grid
    (_made) as each cell's distance in from the cloud's outside, in the scene's units (the grid's times scale, the
    item's along X, Y and Z), as an MLV1 block in the cache beside it with the same rows: (its file, the rows) or None
    where the grid cannot be read. Outside is where the density is under CLOUD_EDGE of its thickest, and beyond the
    block. Two sweeps of a chamfer distance (its 26 neighbours, by their real distances), a second or two at 40 cells."""
    import math
    import struct
    from array import array
    made = _made(path, grid)
    if made is None:
        return None
    source = made[1]
    scale = tuple(abs(float(v)) or 1.0 for v in scale)
    key = hashlib.sha256(repr((made[0], scale, CLOUD_EDGE, CLOUD_BLUR, 'cloud-depth-v2')).encode()).hexdigest()
    target = source.with_name(key + '.depth.mlv')
    with open(source, 'rb') as stream:
        head = stream.read(84)
        if len(head) < 84 or head[:4] != b'MLV1':
            return None
        nx, ny, nz = struct.unpack('<3I', head[4:16])
        rows = struct.unpack('<16f', head[20:84])
        if target.is_file() and target.stat().st_size:
            return target, rows
        values = array('f')
        values.frombytes(stream.read(4 * nx * ny * nz))
    if len(values) != nx * ny * nz:
        return None
    # Blurred along each axis in turn (a box of 2 CLOUD_BLUR + 1 cells, the block's outside as nothing).
    for axis, (stride, count) in enumerate(((1, nx), (nx, ny), (nx * ny, nz))):
        blurred = array('f', bytes(4 * len(values)))
        for i in range(len(values)):
            at = (i // stride) % count
            total = 0.0
            for k in range(max(0, at - CLOUD_BLUR), min(count, at + CLOUD_BLUR + 1)):
                total += values[i + (k - at) * stride]
            blurred[i] = total / (2 * CLOUD_BLUR + 1)
        values = blurred
    thickest = max(values) if values else 0.0
    # A cell's size in the scene's units along each axis: its row's length over its count, times the scale.
    cell = [math.sqrt(sum(v * v for v in rows[4 * r:4 * r + 3])) / n * s for r, (n, s) in enumerate(zip((nx, ny, nz), scale))]
    far = 1e30
    edge = thickest * CLOUD_EDGE
    depth = array('f', (far if v > edge else 0.0 for v in values))
    steps = [(dx, dy, dz, math.sqrt((dx * cell[0]) ** 2 + (dy * cell[1]) ** 2 + (dz * cell[2]) ** 2))
             for dz in (-1, 0, 1) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dz, dy, dx) < (0, 0, 0)]
    def sweep(order, sign):
        for z in order[2]:
            for y in order[1]:
                row = (z * ny + y) * nx
                for x in order[0]:
                    i = row + x
                    d = depth[i]
                    if d == 0.0:
                        continue
                    for dx, dy, dz, w in steps:
                        X, Y, Z = x + sign * dx, y + sign * dy, z + sign * dz
                        # Beyond the block is outside: half a cell's step to it.
                        n = depth[(Z * ny + Y) * nx + X] if 0 <= X < nx and 0 <= Y < ny and 0 <= Z < nz else -w * 0.5
                        if n + w < d:
                            d = n + w
                    depth[i] = d
    sweep((range(nx), range(ny), range(nz)), 1)
    sweep((range(nx - 1, -1, -1), range(ny - 1, -1, -1), range(nz - 1, -1, -1)), -1)
    staged = target.with_suffix('.part')
    with open(staged, 'wb') as out:
        out.write(b'MLV1' + struct.pack('<3I', nx, ny, nz) + struct.pack('<f', max(depth) if depth else 0.0) + head[20:84])
        out.write(depth.tobytes())
    staged.replace(target)
    return target, rows


def _read(path, grid):
    bridge = _adapter()
    if bridge is None:
        return None
    made = _made(path, grid)
    if made is None:
        return None
    digest, target = made
    # ctypes lets go of Python's lock for the call: the adapter reads it with Modo going on.
    if not bridge.MR_vdb_preview_load(str(target).encode('utf-8'), digest.encode('utf-8'), THICK, MOST_POINTS):
        return None
    return digest

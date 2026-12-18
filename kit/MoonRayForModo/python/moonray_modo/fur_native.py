# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's fur grown by the runtime's own program, into files MoonRay reads for itself.

fur.py grows fur a fibre at a time in Python and hands MoonRay every point of it as text, which is why it stops at
sixty thousand fibres and makes them wider to cover the surface. The runtime's modo_fur_grow takes the same steps in
the same order, with Python's own random numbers, many times faster, and writes the fibres to a file of plain numbers
that the runtime's ModoFurGeometry reads: no fibre passes through Python or through the scene's text, so as many are
grown as Modo would grow, each as wide as the Fur material says. Where the program is not to be had, or fails, grow()
returns None and the fur is grown in Python as before.
"""
from .cache_folder import root as cache_root
import hashlib
import os
import struct
import subprocess
import tempfile
from array import array
from itertools import chain
from pathlib import Path

PROGRAM = 'modo_fur_grow.exe'
# The Fur material's numbers in the order the program takes them.
NUMBERS = ('dist', 'length', 'width', 'widthAbs', 'taper', 'flex', 'growthJitter', 'sclJitter', 'nrmJitter', 'density', 'rootBend', 'curls',
           'curlRadius', 'clumps', 'clumpSize', 'kinkAmp', 'kinkAmpTip', 'kinkScl', 'kinkOff', 'frizAmp', 'frizAmpTip', 'strays', 'straysAmp')
MAPS = ('density', 'length', 'clump', 'curl', 'bend')
# Fur files are kept by what they were grown from, here, and the oldest cleared out past this many.
KEPT = 24
# What fur costs in memory where it is rendered, measured with MoonRay (tools/check_fur_memory.py): about 75 bytes a
# point above a fixed 6.5 GB, and the grower 16 bytes a point. Fur is grown to fit in a share of the memory free, past
# what the renderer needs whatever it renders; and at the least a hundred thousand fibres' worth, of 13 points each.
POINT_BYTES = 100
MEMORY_SHARE = .6
MEMORY_KEPT = 8 << 30
LEAST_POINTS = 1300000


def free_memory():
    """The memory free on this machine, in bytes, or None where it cannot be told."""
    try:
        if os.name == 'nt':
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [('length', ctypes.c_uint32), ('load', ctypes.c_uint32)] + [(name, ctypes.c_uint64) for name in (
                    'total', 'free', 'total_paged', 'free_paged', 'total_virtual', 'free_virtual', 'free_extended')]
            status = Status()
            status.length = ctypes.sizeof(Status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return int(status.free)
            return None
        return int(os.sysconf('SC_AVPHYS_PAGES') * os.sysconf('SC_PAGE_SIZE'))
    except (AttributeError, OSError, ValueError):
        return None


def budget(free=None, spent=0):
    """The most points of fur to grow with this much memory free (free_memory() where it is not given), less those
    already grown for the same render (spent), or 0 where the memory free cannot be told (no limit). Rounded down to
    1, 2 or 5 of a power of ten, so that a little more or less memory free grows the same fur again."""
    free = free_memory() if free is None else free
    if not free:
        return 0
    points = max(LEAST_POINTS, int((free * MEMORY_SHARE - MEMORY_KEPT) / POINT_BYTES) - int(spent))
    scale = 10 ** (len(str(points)) - 1)
    return max(step * scale for step in (1, 2, 5) if step * scale <= points)


def program(runtime=None):
    """Where the program is, or None."""
    try:
        from . import native
        found = Path(runtime) if runtime else Path(native.default_runtime())
    except Exception:
        return None
    path = found / PROGRAM
    return path if path.is_file() else None


def reads(runtime=None):
    """Whether this runtime's MoonRay can read a fur file (its ModoFurGeometry)."""
    try:
        from . import native
        found = Path(runtime) if runtime else Path(native.default_runtime())
        return (found / 'ModoFurGeometry.dll').is_file() or (found / 'ModoFurGeometry.so').is_file()
    except Exception:
        return False


def folder():
    path = cache_root() / 'Fur'
    path.mkdir(parents=True, exist_ok=True)
    return path


# The guide modes by the program's numbers.
GUIDE_MODES = {'none': 0, 'clump': 1, 'normal': 2, 'dirlen': 3, 'shape': 4, 'range': 5}


def _doubles(values, depth):
    """Nested numbers (depth levels of lists inside the list) as the bytes of their doubles, one after another; a run
    the geometry adapter wrote (fur_reader.Flat) as it is."""
    if hasattr(values, 'flat'):
        return values.flat.tobytes()
    flat = values
    for _ in range(depth):
        flat = chain.from_iterable(flat)
    return array('d', flat).tobytes()


def request(triangles, held, maps, groups, most=0, guides=None):
    """What the program is asked: the triangles with the group each one's fibres go in, the Fur material's settings
    (fur.settings) and the weight maps there are."""
    from . import fur
    held = dict(fur.CHANNELS, **held)
    # Fur that follows guides, or a width or vector map, is asked for in the third form (MFG3), which a program from
    # before them refuses: the fur is then grown in Python (grow returns None).
    mode = GUIDE_MODES.get(str(held.get('guides') or 'none'), 0)
    guided = bool(guides) and mode != 0
    width, vector = (maps or {}).get('width'), (maps or {}).get('vector')
    third = guided or bool(width) or bool(vector)
    parts = [b'MFG3' if third else b'MFG1', struct.pack('<2q4i', int(held['seed']), int(most), int(held['maxSegment']), 1 if held['widthMode'] == 'absolute' else 0,
                                  1 if held['bendDirection'] == 'up' else 0, 0 if held['curlMode'] == 'curls' else 1),
             struct.pack('<%dd' % len(NUMBERS), *[float(held[name]) for name in NUMBERS]),
             struct.pack('<i', len(triangles)),
             _doubles(triangles, 2),
             array('i', [int(group) for group in groups]).tobytes(),
             struct.pack('<5i', *[1 if (maps or {}).get(name) else 0 for name in MAPS])]
    for name in MAPS:
        if (maps or {}).get(name):
            parts.append(_doubles(maps[name], 1))
    if third:
        parts.append(struct.pack('<i', 1 if width else 0))
        if width:
            parts.append(_doubles(width, 1))
        parts.append(struct.pack('<i', 1 if vector else 0))
        if vector:
            parts.append(_doubles(vector, 2))
        parts.append(struct.pack('<i2di', mode if guided else 0, float(held['guideRange']), float(held['guideLength']), len(guides) if guided else 0))
        for strand in (guides if guided else ()):
            parts.append(struct.pack('<i', len(strand)))
            parts.append(array('d', chain.from_iterable(p[:3] for p in strand)).tobytes())
    return b''.join(parts)


def grow(triangles, held, maps, groups, most=0, runtime=None, guides=None, points=0):
    """Grow the fur into files. Returns {'wanted', 'grown', 'root', 'tip', 'files': {group: (path, fibres, points)},
    'points', 'capped'}, or None where the program cannot be used. The same request gives the same files, which are
    kept. points is the most points to grow (budget()), 0 for no limit: past it fewer fibres are grown, and capped says
    so. Fur grown whole is kept as the request without the limit, and used again while it fits."""
    tool = program(runtime)
    if tool is None:
        return None
    try:
        whole = request(triangles, held, maps, groups, most, guides)
        home = folder()
        key = hashlib.sha1(whole).hexdigest()
        if points > 0 and not most:
            found = _found(home / key)
            if found is not None and found['points'] <= points:
                return found
            asked = request(triangles, held, maps, groups, -int(points), guides)
            limited = hashlib.sha1(asked).hexdigest()
        else:
            asked, limited = whole, key
        prefix = home / limited
        info = Path(str(prefix) + '.info')
        if not info.is_file():
            source = home / (limited + '.in')
            source.write_bytes(asked)
            try:
                from . import native
                done = subprocess.run([str(tool), str(source), str(prefix)], env=native.environment(tool.parent), stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), timeout=1800)
            finally:
                try:
                    source.unlink()
                except OSError:
                    pass
            if done.returncode or not info.is_file():
                return None
            found = _found(prefix)
            if found is not None and limited != key and not found['capped']:
                # All of it fitted: kept as the fur grown whole, for whatever memory there is next time.
                for path in home.glob(limited + '.*'):
                    os.replace(str(path), str(home / (key + path.name[len(limited):])))
                prefix = home / key
            clear(home, keep=prefix.name)
        return _found(prefix)
    except (OSError, ValueError, struct.error, subprocess.SubprocessError):
        return None


def _found(prefix):
    """The fur grown into files under prefix, as grow() returns it, or None where there is none."""
    info = Path(str(prefix) + '.info')
    if not info.is_file():
        return None
    data = info.read_bytes()
    wanted, grown, count = struct.unpack_from('<3q', data, 0)
    files, total = {}, 0
    for index in range(count):
        group, fibres, points = struct.unpack_from('<3q', data, 24 + 24 * index)
        path = Path('%s.%d.mfc' % (prefix, group))
        if not path.is_file():
            return None
        files[int(group)] = (path, int(fibres), int(points))
        total += int(points)
    root, tip = struct.unpack_from('<2d', data, 24 + 24 * count)
    # A grower from before the memory limit ends there; one since says whether the limit held the fur back.
    at = 24 + 24 * count + 16
    capped = len(data) >= at + 8 and bool(struct.unpack_from('<q', data, at)[0])
    os.utime(str(info), None)
    return {'wanted': int(wanted), 'grown': int(grown), 'root': root, 'tip': tip, 'files': files, 'points': total, 'capped': capped}


def clear(home, keep=None):
    """Leave the fur most lately grown and clear out the rest, a whole growth at a time."""
    try:
        growths = sorted(home.glob('*.info'), key=lambda path: path.stat().st_mtime, reverse=True)
        for info in growths[KEPT:]:
            stem = info.name[:-len('.info')]
            if stem == keep:
                continue
            for path in home.glob(stem + '.*'):
                try:
                    path.unlink()
                except OSError:
                    pass
    except OSError:
        pass


def read(path, most=0):
    """A fur file as lists: (points, the number of points of each fibre, the radius at each point, each point's place
    as [across, along], how many fibres the file holds). most takes that many fibres at most, evenly through the
    file: for whatever cannot take them all."""
    with open(str(path), 'rb') as source:
        head = source.read(24)
        if len(head) < 24 or head[:4] != b'MFC1':
            raise ValueError('not a fur file')
        fibres, points = struct.unpack_from('<IQ', head, 4)
        counts = array('I')
        counts.fromfile(source, fibres)
        placed = array('f')
        placed.fromfile(source, 4 * points)
        across = array('f')
        across.fromfile(source, 2 * points)
    every = 1 if not most or fibres <= most else -(-fibres // most)
    vertices, kept, radii, places = [], [], [], []
    start = 0
    for index, count in enumerate(counts):
        if index % every == 0:
            kept.append(count)
            for at in range(start, start + count):
                vertices.append([placed[4 * at], placed[4 * at + 1], placed[4 * at + 2]])
                radii.append(placed[4 * at + 3])
                places.append([across[2 * at], across[2 * at + 1]])
        start += count
    return vertices, kept, radii, places, fibres

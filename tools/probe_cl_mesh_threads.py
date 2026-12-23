# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: the geometry adapter's mesh reading (MR_mesh_read, by one thread and by all) against an older adapter's
(MR_mesh_file), number for number, on every mesh of real scenes, and what each takes.

The adapter tested is the test kit's own (Modo gives its services to no other), or the one MOONRAY_PROBE_ADAPTER names,
read by one thread only. MOONRAY_PROBE_OLD names the older one, MOONRAY_PROBE_SCENES the scenes (one
after another, ';' between), MOONRAY_PROBE_ROUNDS how many times all threads read each mesh (every one compared).
Writes test-results/mesh-threads/report.json, scene by scene."""
import ctypes
import json
import os
import pathlib
import struct
import tempfile
import time
import traceback
import lx
import modo

out = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\mesh-threads')
out.mkdir(parents=True, exist_ok=True)
result = {'scenes': {}}


class Run(ctypes.Structure):
    _fields_ = [('data', ctypes.c_void_p), ('bytes', ctypes.c_longlong), ('mark', ctypes.c_ulonglong * 2)]


class Read(ctypes.Structure):
    _fields_ = [('counts', ctypes.c_int32 * 8), ('run_count', ctypes.c_int32), ('runs', ctypes.POINTER(Run))]


def note(text):
    """Where the probe is, for a run that ends without a report."""
    with open(out / 'log.txt', 'a', encoding='utf-8') as stream:
        stream.write(text + '\n')


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def old(library, address):
    """The older adapter's file, cut into the runs the new one gives."""
    handle, name = tempfile.mkstemp(prefix='MoonRay-mesh-', suffix='.bin')
    os.close(handle)
    began = time.perf_counter()
    error = library.MR_mesh_file(ctypes.c_void_p(address), name.encode('utf-8'))
    took = time.perf_counter() - began
    data = pathlib.Path(name).read_bytes()
    os.unlink(name)
    if error:
        return None, took
    counts = struct.unpack_from('<8i', data, 4)
    points, faces, corners, uvs, normals, tags = counts[:6]
    at, runs = 36, []

    def take(size):
        nonlocal at
        runs.append(data[at:at + size])
        at += size

    def text():
        nonlocal at
        size, = struct.unpack_from('<i', data, at)
        at += 4
        take(size)
    for size in (points * 12, faces * 4, faces * 4, faces, corners * 4):
        take(size)
    for _ in range(uvs):
        text()
        take(faces)
        take(corners * 8)
    if normals:
        take(faces)
        take(corners * 12)
    for _ in range(tags):
        text()
    return (list(counts), runs), took


def new(library, address, threads):
    began = time.perf_counter()
    held = library.MR_mesh_read(ctypes.c_void_p(address), threads)
    took = time.perf_counter() - began
    if not held:
        return None, took, []
    read = held.contents
    runs = [ctypes.string_at(read.runs[i].data, read.runs[i].bytes) for i in range(read.run_count)]
    marks = [tuple(read.runs[i].mark) for i in range(read.run_count)]
    counts = list(read.counts)
    library.MR_mesh_free(held)
    return (counts, runs), took, marks


def normals_of(counts, runs):
    """The normals as mesh_reader.Mesh takes the older file's: none where all are zero, a polygon with a zero normal or
    one that is not a number without any."""
    from array import array
    import math
    at = 5 + 3 * counts[3]
    if not counts[4] or not runs[at + 1].strip(b'\x00'):
        return None
    valid, values, face_counts = bytearray(runs[at]), array('f', runs[at + 1]), array('i', runs[1])
    corner = 0
    for face, count in enumerate(face_counts):
        own = values[3 * corner:3 * (corner + count)]
        corner += count
        if any(not math.isfinite(v) for v in own) or any(own[3 * k:3 * k + 3].tobytes() == bytes(12) for k in range(count)):
            valid[face] = 0
    return bytes(valid), runs[at + 1]


try:
    (out / 'log.txt').write_text('')
    note('adapters')
    from moonray_modo import mesh_reader
    tested = ctypes.CDLL(os.environ.get('MOONRAY_PROBE_ADAPTER') or str(pathlib.Path(mesh_reader.__file__).resolve().parents[2] / 'bin/MoonRayGeometry.lx'))
    older = ctypes.CDLL(os.environ['MOONRAY_PROBE_OLD'])
    older.MR_mesh_file.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    older.MR_mesh_file.restype = ctypes.c_char_p
    tested.MR_mesh_read.argtypes = [ctypes.c_void_p, ctypes.c_int]
    tested.MR_mesh_read.restype = ctypes.POINTER(Read)
    tested.MR_mesh_free.argtypes = [ctypes.POINTER(Read)]
    tested.MR_mesh_free.restype = None
    rounds = int(os.environ.get('MOONRAY_PROBE_ROUNDS', '4'))
    for path in os.environ['MOONRAY_PROBE_SCENES'].split(';'):
        entry = result['scenes'][os.path.basename(path)] = {'meshes': 0, 'polygons': 0, 'corners': 0, 'old': 0.0, 'one': 0.0, 'all': 0.0, 'differ': [], 'slowest': []}
        began = time.perf_counter()
        note('opening ' + path)
        lx.eval('scene.open {%s} normal' % path)
        entry['opened'] = round(time.perf_counter() - began, 1)
        for item in modo.Scene().iterItems('mesh'):
            try:
                mesh = modo.meshgeometry.MeshProvider.meshFromMeshChannel(item._item, 'deformed')
                address = mesh.__peekobj__()
            except Exception:
                continue
            note('%s: the older reader' % item.name)
            first, a = old(older, address)
            note('  one thread')
            one, b, marks = new(tested, address, 1)
            note('  all threads')
            entry['meshes'] += 1
            entry['old'] += a
            entry['one'] += b
            if first is None or one is None:
                entry['differ'].append([item.name, 'old none' if first is None else 'old read', 'new none' if one is None else 'new read'])
                continue
            entry['polygons'] += first[0][1]
            entry['corners'] += first[0][2]
            # The same but for the normals, whose polygons without a usable one the new reader itself leaves out.
            wrong = []
            count = 5 + 3 * first[0][3]
            names = first[0][5]
            if first[0][:4] != one[0][:4] or first[0][5:] != one[0][5:]:
                wrong.append(['counts', first[0], one[0]])
            for i in range(count):
                if first[1][i] != one[1][i]:
                    wrong.append('run %d' % i)
            if names and first[1][-names:] != one[1][-names:]:
                wrong.append('tags')
            normals = normals_of(*first)
            given = (one[1][count], one[1][count + 1]) if one[0][4] else None
            if normals != given:
                wrong.append('normals')
            times = []
            for _ in range(rounds):
                again, c, marked = new(tested, address, 0)
                times.append(c)
                if again != one or marked != marks:
                    wrong.append('all threads: another answer')
            entry['all'] += min(times)
            entry['slowest'].append([round(max(times), 4), round(min(times), 4), round(b, 4), round(a, 4), item.name, first[0][:6]])
            if wrong:
                entry['differ'].append([item.name, wrong[:6]])
        entry['slowest'] = sorted(entry['slowest'], reverse=True)[:6]
        save()
        lx.eval('!scene.close')
except Exception:
    result['error'] = traceback.format_exc()
result['done'] = True
save()

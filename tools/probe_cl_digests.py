# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: the fingerprints of a scene's meshes taken several at a time (the adapter's MR_mesh_digests) against each taken by
itself (MR_mesh_digest): the same words, over repeated runs, and how long each takes. PROBE_SCENE (several with |), PROBE_THREADS
(numbers of threads to try, in turn; the first is the scene's first touch). PROBE_OUT/digests.json."""
import ctypes
import json
import os
import pathlib
import time
import traceback
import lx
import modo

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\direct-rule'))
out.mkdir(parents=True, exist_ok=True)
report = {'scenes': []}


def save():
    (out / 'digests.json').write_text(json.dumps(report, indent=0, default=str), encoding='utf-8')


def look(path):
    from moonray_modo import evaluated, geometry_cache
    entry = {'scene': pathlib.Path(path).name, 'runs': []}
    report['scenes'].append(entry)
    began = time.perf_counter()
    lx.eval('!scene.open {%s} normal' % path)
    entry['opened'] = round(time.perf_counter() - began, 1)
    moment = float(lx.service.Selection().GetTime())
    bridge = evaluated._load()
    one = geometry_cache._bridge()
    many = bridge.MR_mesh_digests
    many.argtypes, many.restype = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_int, ctypes.c_char_p, ctypes.POINTER(ctypes.c_int), ctypes.c_int], ctypes.c_int
    items = list(modo.Scene().items('mesh', superType=False))
    entry['meshes'] = len(items)

    def meshes():
        found = []
        for item in items:
            try:
                found.append(modo.meshgeometry.MeshProvider.meshFromMeshChannel(lx.object.Item(item), 'deformed', moment))
            except (LookupError, RuntimeError, TypeError, ValueError, AttributeError):
                found.append(None)
        return found

    def together(threads):
        held = meshes()
        began, busy = time.perf_counter(), time.process_time()
        places = (ctypes.c_void_p * len(held))(*[m.__peekobj__() if m is not None else None for m in held])
        words, kinds = ctypes.create_string_buffer(33 * len(held)), (ctypes.c_int * (6 * len(held)))()
        said = many(places, len(held), words, kinds, threads)
        spent = time.perf_counter() - began
        entry['runs'].append({'threads': threads, 'seconds': round(spent, 3), 'processors': round((time.process_time() - busy) / max(spent, 1e-6), 2), 'said': said})
        raw = words.raw
        return [raw[33 * i:33 * i + 32] if raw[33 * i] else None for i in range(len(held))], [list(kinds[6 * i:6 * i + 6]) for i in range(len(held))]

    asked = [int(v) for v in os.environ.get('PROBE_THREADS', '0 1 2 4 6 8 12 0 0 0').split()]
    results = [together(asked[0])]
    began = time.perf_counter()
    alone = []
    for mesh in meshes():
        said = one(mesh.__peekobj__()) if mesh is not None else None
        alone.append(said if said and not said.startswith(b'!') else None)
    entry['alone_seconds'] = round(time.perf_counter() - began, 3)
    save()
    for threads in asked[1:]:
        results.append(together(threads))
        save()
    entry['words'] = sum(1 for v in alone if v)
    entry['others'] = [sum(1 for a, b in zip(alone, words) if a != b) for words, _ in results]
    entry['kinds_others'] = [sum(1 for a, b in zip(results[0][1], kinds) if a != b) for _, kinds in results]
    entry['kinds'] = [sum(k[i] for k in results[0][1]) for i in range(6)]
    # What the counts say, against the mesh's own accessors.
    wrong = 0
    for item, held in zip(items, results[0][1]):
        try:
            if item.geometry.numPolygons != sum(held):
                wrong += 1
        except Exception:
            wrong += 1
    entry['counts_wrong'] = wrong


try:
    for path in os.environ['PROBE_SCENE'].split('|'):
        look(path)
        save()
except Exception:
    report['error'] = traceback.format_exc()
save()

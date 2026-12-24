# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What a scene's writing works out of each mesh by itself, worked out while Modo is still being read.

Modo's thread reads a scene's meshes one after another; only then was the scene written, where each mesh's normals were
smoothed, its size measured, its faces sorted by material and its materials' list hashed: a car's 73 meshes took 3.3 s
to read and then 1.6 s of the writing for those alone (2026-12-23). The reading hands each mesh here as it completes it,
and a few workers do the same work meanwhile (nearly all of it in the geometry adapter, Python's lock let go), into the
places the writing looks first: each result is kept by what it was made from (geometry's normals, moonlightipr_detail's
sizes, rdla's faces by material, scene_digest's hashes), so nothing here can change what is written, only when it is made.

The writing waits (wait()) for the meshes still in hand rather than make them a second time."""
import os
import queue
import threading

HANDS = max(1, min(4, (os.cpu_count() or 2) // 2))
# A worker out of meshes stays this long for the next: starting one costs Modo's thread some 4 ms, a quarter of a second
# of a car's reading where a single worker was started anew each time it had run out.
IDLE = 1.0

_meshes = queue.SimpleQueue()
_changed = threading.Condition()
_hands = 0          # workers there are
_pending = 0        # meshes taken and not done


def take(mesh, materials=()):
    """A mesh the reading has completed (materials: the scene's, by tag). Costs the reading a copy of the mesh's entries,
    not of its lists."""
    global _hands, _pending
    with _changed:
        _pending += 1
        _meshes.put((dict(mesh), materials))
        another = _hands < min(HANDS, _pending)
        if another:
            _hands += 1
    if another:
        threading.Thread(target=_work, name='MoonRay meshes ahead', daemon=True).start()


def wait():
    """Until every mesh taken so far is done."""
    with _changed:
        while _pending:
            _changed.wait()


def _work():
    global _hands, _pending
    while True:
        try:
            mesh, materials = _meshes.get(timeout=IDLE)
        except queue.Empty:
            with _changed:
                if _meshes.empty():
                    _hands -= 1
                    return
            continue
        try:
            prepare(mesh, materials)
        except Exception:
            pass    # the writing meets the same mesh, and says what is wrong with it
        finally:
            with _changed:
                _pending -= 1
                if not _pending:
                    _changed.notify_all()


def each(work, items):
    """work(item) for every item, a few at once, for what the writing does of each mesh by itself and in no order, nearly all of
    it in the geometry adapter: the results in the items' order, None where it failed (the writing meets the same item again,
    and says what is wrong with it)."""
    items = list(items)
    found, turns = [None] * len(items), iter(range(len(items)))

    def go():
        for index in turns:
            try:
                found[index] = work(items[index])
            except Exception:
                pass
    others = [threading.Thread(target=go, name='MoonRay meshes ahead', daemon=True) for _ in range(min(HANDS, len(items)) - 1)]
    for thread in others:
        thread.start()
    go()
    for thread in others:
        thread.join()
    return found


def prepare(mesh, materials=()):
    """One mesh's work, each part kept where the writing looks for it."""
    from . import geometry, moonlightipr_detail, options, rdla, scene_digest
    if not mesh.get('faces') or not mesh.get('vertices'):
        return
    tags = mesh.get('face_materials')
    if tags:
        rdla._parts_of(tags, materials)
        scene_digest.content(tags)
    # An object with its own smoothing is not kept (geometry.prepare): worked out here it would only be made twice.
    if not options.object_values(mesh.get('geometry_settings', {}))['override']:
        geometry.prepare(mesh)
    moonlightipr_detail.extent(mesh)

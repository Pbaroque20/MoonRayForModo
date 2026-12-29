# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The material tags a mesh's faces wear: as a set, and as a run of numbers, made once for each list of tags.

A mesh read again for a move keeps its lists (incremental reuse): its face_materials is the same list from one reading
to the next. Making a set of it at every reading walked every face of the scene, ~70 ms a reading of a heavy car, on
Modo's thread while something was dragged. The set is remembered by the list itself, as scene_digest remembers hashes.

So is the run: the few tags the list names, in the order they first come, and each face's place among them (32-bit whole
numbers). The geometry adapter reads the tags so (listed), and what a scene's writing makes of them, a face at a time (the
faces of each material, their Cryptomatte IDs, their smoothing limits, the list's hash), it makes of the run instead: the
names of a car's 1.5 million faces took half a second of each writing. The list stays, for whatever reads it as one."""
import threading
from array import array
from hashlib import blake2b

_held = {}      # by the list's id: [the list, its set, its names, each face's place among them, its hash]
_lock = threading.Lock()
KEPT = 8192
FACES_KEPT = 1 << 21    # past this many faces in lists it has not, a new snapshot leaves those behind (prune)
# What others keep by a mesh's lists of names (its faces' tags, its instances' IDs), each {(the list's id, ...): (the list, ...)}:
# left behind the same way.
BESIDE = []


def _entry(tags):
    entry = _held.get(id(tags))
    if entry is None or entry[0] is not tags:
        entry = [tags, None, None, None, None]
        with _lock:
            if len(_held) > KEPT:
                _held.clear()
            _held[id(tags)] = entry
    return entry


def worn(mesh):
    """The tags a mesh's faces wear (its one material where they carry none), as a frozenset."""
    faces = mesh.get('face_materials')
    if not faces:
        return frozenset((mesh.get('material', ''),))
    entry = _entry(faces)
    if entry[1] is None:
        entry[1] = frozenset(faces if entry[2] is None else entry[2])
    return entry[1]


def prune(used):
    """Leave behind the lists whose ids are not among used (the latest snapshot's), once they hold many faces, here and where
    others keep things by them (BESIDE). (Plain lists cannot be held weakly. Held whether a scene still had them or not, they
    stayed with every edit of a mesh until there were thousands.)"""
    def leave(store, owner):
        stale = [(key, entry[0]) for key, entry in store.copy().items() if owner(key) not in used]
        if sum(len(tags) for _, tags in stale) > FACES_KEPT:
            for key, _ in stale:
                store.pop(key, None)
    with _lock:
        leave(_held, lambda key: key)
    for store in BESIDE:
        leave(store, lambda key: key[0])


def listed(names, places):
    """The list of each face's tag, from a mesh's tags and each face's place among them, as the geometry adapter reads
    them: known by that run from then on."""
    from .rows import kinds
    tags = list(map(names.__getitem__, places))
    made = kinds(places, len(names)) if len(set(names)) == len(names) else None
    if made is not None:
        entry = _entry(tags)
        entry[3], entry[2] = made[1], tuple(names[k] for k in made[0])
    return tags


def run(tags):
    """(names, places): the tags a list names, in the order they first come, and each face's place among them, as an array
    of 32-bit whole numbers. Equal lists give equal runs."""
    entry = _entry(tags)
    if entry[2] is None:
        names = tuple(dict.fromkeys(tags))
        place = {name: at for at, name in enumerate(names)}
        entry[3] = array('I', map(place.__getitem__, tags))
        entry[2] = names    # last: another thread that finds it finds the places too
    return entry[2], entry[3]


def digest(tags):
    """A hash of a list of names by its run, equal lists' the same; None for a list of nearly as many names as it is long
    (a replicator's instances), or of anything a name cannot be. It depends on the list's own values alone: were it on
    whether the run is known, one scene read twice could seem changed."""
    entry = _entry(tags)
    if entry[4] is None:
        try:
            count = len(entry[2] if entry[2] is not None else dict.fromkeys(tags))
        except TypeError:
            return None
        if count > 1024 and 4 * count > len(tags):
            return None
        run(tags)
        made = blake2b(repr(entry[2]).encode('utf-8', 'surrogatepass'), digest_size=16)
        made.update(memoryview(entry[3]))
        entry[4] = 'tags:' + made.hexdigest()
    return entry[4]


def each(tags, of, typecode='f'):
    """of(tag) for each face's tag, as an array of that type (32 bits to a number): asked once for each tag."""
    from .rows import gather
    names, places = run(tags)
    table = array(typecode, [of(name) for name in names])
    made = gather(table, table.itemsize, places)
    return made if made is not None else array(typecode, map(table.__getitem__, places))


class Parts(dict):
    """{material tag: the run of its faces}, and all the faces as one run, one material's after another (run). (What the writer
    keeps for it holds it weakly: serialization.)"""
    __slots__ = ('run', '__weakref__')


def parts(tags, known):
    """A mesh's faces by material: those of each tag in known, any other face under '', the materials in the order they
    first come; None where the geometry adapter cannot sort them."""
    from .rows import kinds
    names, places = run(tags)
    # Every tag that names no material counts as one of them, the '' of the result.
    other = next((at for at, name in enumerate(names) if name not in known or not name), None)
    made = kinds(places, len(names), [at if name in known and name else other for at, name in enumerate(names)], sort=True)
    if made is None:
        return None
    order, _, starts, faces = made
    held = Parts((names[kind] if names[kind] in known else '', faces[starts[k]:starts[k + 1]]) for k, kind in enumerate(order))
    held.run = faces
    return held

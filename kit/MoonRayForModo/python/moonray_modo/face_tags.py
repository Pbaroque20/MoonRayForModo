# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The material tags a mesh's faces wear: as a set, and as a run of numbers, made once for each list of tags.

A mesh read again for a move keeps its lists (incremental reuse): its face_materials is the same list from one reading
to the next. Making a set of it at every reading walked every face of the scene, ~70 ms a reading of a heavy car, on
Modo's thread while something was dragged. The set is remembered by the list itself, as scene_digest remembers hashes.

So is the run: the few tags the list names, in the order they first come, and each face's place among them (32-bit whole
numbers). The geometry adapter reads the tags so (listed), and what a scene's writing makes of them, a face at a time (the
faces of each material, their Cryptomatte IDs, their smoothing limits, the list's hash), it makes of the run instead: the
names of a car's 1.5 million faces took half a second of each writing. The list stays, for whatever reads it as one.

A face Modo leaves out of a render (its polygon hidden, or render hidden: native-modo/hidden.h) wears its tag behind HIDDEN. It
stays in its mesh, since Modo smooths and subdivides what stands beside it as if it were there; it is worn by nothing (worn), and
a renderer is told of no material for it (parts), which leaves it out."""
import threading
from array import array
from hashlib import blake2b

HIDDEN = '|hidden|'
_held = {}      # by the list's id: [the list, its set, its names, each face's place among them, its hash, gone]
_lock = threading.Lock()
KEPT = 8192
FACES_KEPT = 1 << 21    # past this many faces in lists it has not, a new snapshot leaves those behind (prune)
# What others keep by a mesh's lists of names (its faces' tags, its instances' IDs), each {(the list's id, ...): (the list, ...)}:
# left behind the same way.
BESIDE = []


def _entry(tags):
    entry = _held.get(id(tags))
    if entry is None or entry[0] is not tags:
        entry = [tags, None, None, None, None, None]
        with _lock:
            if len(_held) > KEPT:
                _held.clear()
            _held[id(tags)] = entry
    return entry


def hidden(tag):
    """Whether a face with this tag is one left out of the render."""
    return isinstance(tag, str) and tag.startswith(HIDDEN)


def own(tag):
    """The tag a face would wear shown."""
    return tag[len(HIDDEN):] if hidden(tag) else tag


def hide(tags, runs, places=None):
    """A mesh's tags with some of its faces left out of the render. runs: the first of each row of those faces, and how many.
    places: where each tag's face is among the faces the runs count, in their order; None where the tags are all of those faces'.
    The same list where none of them is left out, and None where all of them are: there is then no mesh to render."""
    if not len(runs):
        return tags
    rows = list(zip(runs[::2], runs[1::2]))
    behind = {tag: HIDDEN + tag for tag in run(tags)[0]}
    if places is None or len(places) == len(tags) == places[-1] + 1:
        if sum(count for _, count in rows) == len(tags):
            return None
        made = list(tags)
        for first, count in rows:
            made[first:first + count] = map(behind.__getitem__, made[first:first + count])
        return made
    gone = bytearray(max(places[-1] + 1, *(first + count for first, count in rows)))
    for first, count in rows:
        gone[first:first + count] = b'\x01' * count
    left = [gone[place] for place in places]
    if not any(left):
        return tags
    return None if all(left) else [behind[tag] if gone else tag for tag, gone in zip(tags, left)]


def any_hidden(tags):
    """Whether any face of a list of tags is one left out of the render."""
    return bool(tags) and any(map(hidden, run(tags)[0]))


def gone(mesh):
    """A byte for each of a mesh's faces, 1 where it is left out of the render; None where none is."""
    tags = mesh.get('face_materials')
    if not any_hidden(tags):
        return None
    entry = _entry(tags)
    if entry[5] is None:
        names, places = run(tags)
        entry[5] = bytes(map(bytes(map(hidden, names)).__getitem__, places))
    return entry[5]


def first(mesh):
    """The material the first of a mesh's rendered faces that has one wears; None where none has."""
    tags = mesh.get('face_materials')
    return next((tag for tag in run(tags)[0] if tag and not hidden(tag)), None) if tags else None


def dress(mesh, tag):
    """Give a mesh one material all over. What it leaves out of the render stays out."""
    tags = mesh.pop('face_materials', None)
    mesh['material'] = tag
    if any_hidden(tags):
        names, places = run(tags)
        mesh['face_materials'] = listed([HIDDEN + tag if hidden(name) else tag for name in names], places)


def worn(mesh):
    """The tags a mesh's rendered faces wear (its one material where they carry none), as a frozenset."""
    faces = mesh.get('face_materials')
    if not faces:
        return frozenset((mesh.get('material', ''),))
    entry = _entry(faces)
    if entry[1] is None:
        found = frozenset(faces if entry[2] is None else entry[2])
        entry[1] = found if not any(map(hidden, found)) else frozenset(tag for tag in found if not hidden(tag))
    return entry[1]


def rendered(mesh):
    """The tags a mesh's rendered faces wear, in the order they first come (its one material where they carry none)."""
    faces = mesh.get('face_materials')
    return tuple(tag for tag in run(faces)[0] if not hidden(tag)) if faces else (mesh.get('material', ''),)


def shown(mesh):
    """How many of a mesh's faces are rendered."""
    left_out = gone(mesh)
    return len(mesh['faces']) - (left_out.count(1) if left_out is not None else 0)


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
    first come, and the faces left out of the render under HIDDEN; None where the geometry adapter cannot sort them."""
    from .rows import kinds
    names, places = run(tags)
    # Every tag that names no material counts as one of them, the '' of the result; and so do those left out.
    kind_of = [name if name in known else HIDDEN if hidden(name) else '' for name in names]
    made = kinds(places, len(names), [kind_of.index(kind) for kind in kind_of], sort=True)
    if made is None:
        return None
    order, _, starts, faces = made
    held = Parts((kind_of[kind], faces[starts[k]:starts[k + 1]]) for k, kind in enumerate(order))
    held.run = faces
    return held

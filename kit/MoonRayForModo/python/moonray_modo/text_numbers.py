# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The numbers a scene's meshes and materials have in its text (/modo/mesh/12, /modo/material/3), which name its objects.

A render or an export numbers them by their places. A preview of a scene open in Modo has each keep the number it was given first, by its
identity or its tag, for as long as the scene is open: by their places, one mesh added gave every mesh after it another name, so that
nothing told what was new from what was there, and XPU2 loaded the whole scene again (2026-12-31)."""
import itertools
import re
import threading

# {the open scene (_numbers): {'meshes' or 'materials': {what was numbered: its number}}}, the one asked for last at the end; how many numbers of
# each kind were given is under the kind and a mark of its own.
_held = {}
_lock = threading.Lock()
MOST = 4


def _apart(names):
    """Each name with how often it came before: a mesh written in pieces is the same item several times."""
    seen, made = {}, []
    for name in names:
        count = seen[name] = seen.get(name, -1) + 1
        made.append((name, count))
    return made


def given(scene, kind, names):
    """The numbers of these, in their order."""
    names = _apart(names)
    held_by = scene.get('_numbers')
    if not held_by:
        return list(range(len(names)))
    with _lock:
        held = _held.pop(held_by, None) or {}
        _held[held_by] = held
        while len(_held) > MOST:
            _held.pop(next(iter(_held)))
        numbers = held.setdefault(kind, {})
        for name in names:
            if name not in numbers:
                numbers[name] = _next(held, kind)
        return [numbers[name] for name in names]


def _next(held, kind):
    number = held.get('%s given' % kind, 0)
    held['%s given' % kind] = number + 1
    return number


def places(scene, kind, names):
    """The places of these in a table, in their order: by it where nothing follows the scene. In a preview that does, each keeps the place it was
    given first for as long as it is there, and one that is gone leaves its to the next that comes, so that the table is never longer than the most
    there were at once."""
    names, held_by = list(names), scene.get('_numbers')
    if not held_by:
        return list(range(len(names)))
    with _lock:
        held = _held.pop(held_by, None) or {}
        _held[held_by] = held
        while len(_held) > MOST:
            _held.pop(next(iter(_held)))
        were = held.get(kind) or {}
        now = {name: were[name] for name in names if name in were}
        taken = set(now.values())
        free = (place for place in itertools.count() if place not in taken)
        for name in names:
            if name not in now:
                now[name] = next(free)
        held[kind] = now
        return [now[name] for name in names]


# A material's number in the name of an object of its: as it is, or as the maps of its layers and of its native shaders are named by it
# (moonshine.emit_stack's identity, rdla.NATIVE_SPAN, and 900000000 on for what a volume takes).
MATERIAL = re.compile(r'^"/modo/(?:material|graph|native|nodes|layers|stackDefault|displacement|absorption|normal|internal)/(?:[a-zA-Z_/]*/)?(\d+)(?=[/"])')


def material_number(name):
    """The number of the material that an object, by its name in the text, belongs to; None for any other's."""
    found = MATERIAL.match(name)
    if not found:
        return None
    number = int(found.group(1))
    if number >= 1000000000:
        from .rdla import NATIVE_SPAN
        return (number - 1000000000) // NATIVE_SPAN
    return number - 900000000 if number >= 900000000 else (number - 1000000) // 1000 if number >= 1000000 else number


def anew(scene, names):
    """Another number for the materials that these objects belong to: a layer put into one gives what comes after it the names of others, and a
    name stands for one kind of object as long as a scene is loaded. Whether all of them are materials' that were given one."""
    with _lock:
        held = _held.get(scene.get('_numbers')) or {}
        numbers = held.get('materials') or {}
        wanted = {material_number(name) for name in names}
        found = [name for name, number in numbers.items() if number in wanted]
        if not wanted or None in wanted or len(found) != len(wanted):
            return False
        for name in found:
            numbers[name] = _next(held, 'materials')
        return True


def of_meshes(scene, meshes):
    return given(scene, 'meshes', [str(mesh.get('identity') or mesh.get('name') or '') for mesh in meshes])


def of_materials(scene, tags):
    """Those of tags in the order they are written in, sorted."""
    return given(scene, 'materials', list(tags))

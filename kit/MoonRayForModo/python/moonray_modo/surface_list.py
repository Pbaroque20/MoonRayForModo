# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The surfaces of a scene without Modo's render cache (the adapter's MR_surface_list, native-modo/surface_list.cpp).

A reading whose meshes were all read straight from themselves (scene_meshes) asked that cache for one thing more: which
surfaces there are, where each stands, and which Shader Tree layers and UV maps it has. Making it has Modo evaluate all of
the scene's geometry once more: 7.4 of the 9 s of a palace's first reading, for a list of 382 surfaces. The adapter works
the same list out from the items, the meshes' tags and the Shader Tree (tools/probe_cl_surface_list.py holds it against
Modo's own, field by field). It does so only where everything in the scene is known to make no other surface; else it says
what it met (LAST['listed'] of geometry_cache), and Modo's render cache is made as before.

MOONRAY_MODO_SURFACE_LIST=0 has it made always."""
import json
import os

# Kinds of item that make no surface of their own, beside those incremental knows (own_geometry): what rigs, assemblies and
# presets leave in a scene. Deformers are each a kind by themselves for Modo (its type 'deform' is a Morph Mix's and an MDD
# cache's alone): they move a mesh's points, and it is read as they leave it.
KINDS = frozenset(('genInfluence', 'deformGroup', 'deformFolder', 'ikFullBody', 'backdropSchm', 'preset', 'weightContainer',
                   'morphContainer', 'morphDeform', 'softLag', 'deformMDD2', 'ABCStreamingDeformer'))
BEGINNINGS = ('material.', 'moonray.', 'cm', 'deform.')
# Every kind of these families: a mesh is read as they leave it, and one that they change otherwise is not read straight.
FAMILIES = ('light', 'textureLayer', 'videoClip', 'deform', 'itemInfluence', 'falloff', 'chanModify', 'chanEffect',
            'meshoperation', 'selectionoperation', 'tooloperation')
# In a reading: what split its meshes into surfaces as the list was made (the masks' tags), for the adapter to tell which of
# those kept from it have other surfaces now.
SPLIT = '_split'


def _plain(text):
    return '\t' not in text and '\n' not in text


def asked(read, before=None, only=()):
    """What the adapter is told: the kinds of item, and each mesh read with its UV maps and its surfaces' tags; those of before
    (a reading) that are not in only as kept, each surface with the UV maps it was listed with. None where a name holds what
    parts the names, or a kept mesh's surfaces are not its own."""
    from . import geometry_cache, scene_meshes
    from .incremental import NEUTRAL, STEADY
    lines = [('K',) + tuple(sorted((STEADY | NEUTRAL | KINDS) - {'mesh', 'meshInst', 'replicator'})),
             ('B',) + BEGINNINGS, ('F',) + FAMILIES]
    held = {}
    for prototype in ((before or {}).get('prototypes') or {}).values():
        if prototype.get('item') not in only and prototype.get('item') not in read:
            maps = tuple(str(f.get('name')) for f in prototype.get('features') or () if f.get('type') == scene_meshes.UV)
            held.setdefault(prototype.get('item'), []).append(scene_meshes.tags(prototype) + maps)
    direct = (before or {}).get(geometry_cache.DIRECT) or {}
    lines += [('O', mark) for mark in (before or {}).get(SPLIT) or ()]
    for item, surfaces in held.items():
        if item not in direct:
            return None
        lines.append(('M', item, '1') + tuple(direct[item].get('maps') or ()))
        lines += [('S',) + tags for tags in surfaces]
    for item, mesh in read.items():
        lines.append(('M', item, '2') + tuple(mesh.maps))
        lines += [('S',) + tags for tags in mesh.surfaces]
    if not all(_plain(name) for line in lines for name in line):
        return None
    return '\n'.join('\t'.join(line) for line in lines).encode('utf-8')


def given(read, before, only, time, displaced):
    """The list as evaluated.capture takes Modo's, with each surface to be filled in ('kept': 2 from read, 1 from before), or
    None where Modo's render cache is to give it. before: a reading to keep the meshes of that are not in only. Meshes that
    had to be read again for it are in read after it."""
    from time import perf_counter
    from . import geometry_cache
    report, began = geometry_cache.LAST, perf_counter()

    def refuse(why):
        report['listed'] = why
        return None
    if os.environ.get('MOONRAY_MODO_SURFACE_LIST') == '0':
        return refuse('switched off')
    try:
        import ctypes
        import lx
        import modo
        from . import changes, evaluated
        try:
            call = evaluated._load().MR_surface_list
        except AttributeError:
            return refuse('an adapter without it')
        if changes.hiding() is not False:
            return refuse('something may be hidden by a command')
        if before is not None and SPLIT not in before:
            return refuse('a reading Modo\'s render cache listed')
        scene = modo.Scene()
        camera = scene.renderCamera
        blurred = camera is not None and bool(int(camera.channel('motionBlur').get()))
        held = lx.object.Scene(scene)
        call.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_double, ctypes.c_int, ctypes.c_char_p]
        call.restype = ctypes.c_char_p
        found, again = dict(read), set()
        for turn in (0, 1):
            told = asked(found, before, set(only) | again)
            if told is None:
                return refuse('surfaces from Modo\'s render cache kept')
            text = (call(held.__peekobj__(), float(time), evaluated.shutter_open(time), int(blurred), told) or b'').decode('utf-8')
            if not text.startswith('{'):
                return refuse(text or 'nothing given')
            data = json.loads(text)
            again = set(data.get('_again') or ())
            if not again:
                break
            # Kept meshes whose surfaces are others now (a mask made for a tag of theirs), and ones shown since.
            found.update(geometry_cache.straight(again, time, displaced))
            if turn or not again <= set(found):
                return refuse('to be read again: %s' % ', '.join(sorted(again)[:4]))
        layers = geometry_cache.displacing(scene) if displaced else ()
        if layers and any(layers.intersection(surface['layers']) for surface in data['surfaces']):
            return refuse('a surface Modo displaces')
    except Exception as exc:
        return refuse('%s: %s' % (type(exc).__name__, exc))
    read.update(found)
    report['listed'] = True
    report['listed_seconds'] = round(perf_counter() - began, 3)
    return data


def in_order(data):
    """The surfaces of each mesh in the order of their tags (material, part, selection sets), each followed by its copies, and
    numbered anew. Modo's render cache gives a mesh's several surfaces by where the names of their materials lie in its
    memory: another order each time Modo is started, and not the one they are listed in here. A scene shaded by Scene
    Proxies' own is left as it came."""
    surfaces, prototypes = data.get('surfaces') or [], data.get('prototypes') or {}
    if any(surface.get('shading_scene') is not None for surface in surfaces):
        return data
    runs = []
    for surface in surfaces:
        source = surface.get('source_id')
        if not runs or runs[-1][0] != source:
            runs.append((source, []))
        runs[-1][1].append(surface)

    def tags(run):
        held = prototypes.get(str(run[0])) or {}
        return tuple(str(held.get(name) or '').encode('utf-8', 'surrogatepass') for name in ('material', 'part', 'pick'))
    ordered, start = [], 0
    while start < len(runs):
        end, item = start + 1, (prototypes.get(str(runs[start][0])) or {}).get('item')
        while end < len(runs) and item and (prototypes.get(str(runs[end][0])) or {}).get('item') == item:
            end += 1
        ordered += sorted(runs[start:end], key=tags)
        start = end
    ordered = [surface for _, run in ordered for surface in run]
    numbers = {surface.get('id'): place for place, surface in enumerate(ordered)}
    for key in [surface.get('source_id') for surface in ordered] + [int(key) for key in prototypes]:
        numbers.setdefault(key, len(numbers))
    for surface in ordered:
        surface['id'], surface['source_id'] = numbers[surface.get('id')], numbers[surface.get('source_id')]
    data['surfaces'] = ordered
    data['prototypes'] = {str(number): prototypes[str(key)] for key, number in sorted(numbers.items(), key=lambda pair: pair[1])
                          if str(key) in prototypes}
    return data

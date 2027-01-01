# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Meshes' surfaces read straight from the meshes, by all of the processor's threads (the geometry adapter's
MR_scene_meshes, native-modo/scene_meshes.cpp), as Modo's render cache would hand them over.

The render cache cuts a scene into triangles on one thread: a car of 213 meshes and ten million triangles took it 50 s
of a first reading's 114. Read so, the cache is asked only for what it alone knows: which surfaces Modo renders, where,
under which layers and with which UV maps (evaluated.capture's read, the adapter's MR_geometry_snapshot_but). A mesh
whose surfaces it lists otherwise than they were read is loaded from it as before.

A mesh edited later is read so again, with no render cache made at all (geometry_cache.bypass)."""
import ctypes
import math
import os
from array import array

from .geometry_cache import adapter_text
from .rows import Faces, Rows

# A vertex feature that is a UV map ('TXUV'), as the render cache lists what a surface's points hold.
UV = 0x54585556
# As many polygons as are read at one go: what is read is held twice while it is taken over.
BATCH = 8000000
# How many threads read them; 0: as many as the processor has.
THREADS = 0
# A new material's weighting, normals and creasing (by angle, smoothing groups and hard edges), as Modo holds them.
AS_MODO_MAKES_THEM = [0, 0, 11]
# Shader Tree layers that may set smoothing themselves.
SMOOTHING_SHADERS = ('AxFShader', 'unityShader', 'unrealShader', 'glTFShader')


class _Run(ctypes.Structure):
    _fields_ = [('data', ctypes.c_void_p), ('bytes', ctypes.c_longlong), ('mark', ctypes.c_ulonglong * 2)]


class _Surface(ctypes.Structure):
    _fields_ = [('material', ctypes.c_char_p), ('part', ctypes.c_char_p), ('pick', ctypes.c_char_p), ('points', ctypes.c_longlong),
                ('triangles', ctypes.c_longlong), ('subdivided', ctypes.c_int), ('box', ctypes.c_float * 6), ('inner', ctypes.c_float * 6),
                ('runs', ctypes.POINTER(_Run))]


class _Mesh(ctypes.Structure):
    _fields_ = [('refused', ctypes.c_char_p), ('maps', ctypes.c_int), ('names', ctypes.POINTER(ctypes.c_char_p)),
                ('count', ctypes.c_int), ('surfaces', ctypes.POINTER(_Surface)), ('sampled', ctypes.c_int)]


class _Meshes(ctypes.Structure):
    _fields_ = [('count', ctypes.c_int), ('meshes', ctypes.POINTER(_Mesh)), ('seconds', ctypes.c_double * 5)]


def _adapter():
    """The geometry adapter where it reads meshes so, else None."""
    from . import evaluated
    try:
        bridge = evaluated._load()
        read, done, free = bridge.MR_scene_meshes, bridge.MR_scene_mesh_done, bridge.MR_scene_meshes_free
        bridge.MR_geometry_snapshot_but
    except (AttributeError, ValueError, OSError):
        return None
    read.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
    read.restype = ctypes.POINTER(_Meshes)
    done.argtypes, done.restype = [ctypes.c_void_p, ctypes.c_int], None
    free.argtypes, free.restype = [ctypes.c_void_p], None
    return bridge


def _spelled(tag):
    """A tag as a polygon may hold it: UTF-8, or Windows' own code page where that is another (geometry_cache.adapter_text)."""
    found = {tag.encode('utf-8', errors='replace')}
    try:
        found.add(tag.encode('mbcs', errors='strict'))
    except (LookupError, UnicodeEncodeError):
        pass
    return found


def _source(item):
    """The mesh an instance is a copy of, by way of others; any other item as it is."""
    met = set()
    while item.type == 'meshInst' and item.id not in met:
        met.add(item.id)
        item = (list(item.itemGraph('source').forward()) + [item])[0]
    return item


def _within(mask, first=False):
    """A group mask and those it is in, from the innermost out: the meshes they can all be for (None: any mesh; a mask for a
    group of items counts as for every mesh), and the polygon tags they ask for, each as (tag, its kind's letter or None);
    '' for one that asks for none. first: as Modo's render cache has a mask for several items, for the first of them alone, and
    one for a copy (an instance) for the mesh it is of."""
    from .mask_types import mask_items, tag_kind
    meshes, tags = None, []
    while mask is not None and mask.type == 'mask':
        tag = str(mask.channel('ptag').get() or '')
        kind = tag_kind(mask.channel('ptyp').get()) or 'material'
        tags.append(('' if tag == '(all)' else tag, {'material': 'M', 'part': 'P', 'selection set': 'S', 'pick': 'S'}.get(kind)))
        linked = mask_items(mask)
        if first:
            linked = [_source(item) for item in linked[:1]]
        if linked and all(item.type == 'mesh' for item in linked):
            named = {item.id for item in linked}
            meshes = named if meshes is None else meshes & named
        mask = mask.parent
    return meshes, tags


def splitting(scene):
    """The polygon tags that split meshes' surfaces, as the adapter takes them (scene_meshes.cpp's Named): (the lines for
    every mesh, {mesh: the lines for it besides}). The render cache makes a surface of its own for every material, part
    and selection set a group mask names, whether the mask is on or anything in it, but not on a mesh the mask cannot be
    for: where it, or one it is in, is for other meshes (one for a group of items counts for every mesh), or is in a mask
    for another material or part (tools/probe_cl_made_meshes.py, masks)."""
    everyone, alone = set(), {}
    for mask in scene.items('mask'):
        try:
            meshes, tags = _within(mask, first=True)
        except (AttributeError, LookupError, RuntimeError, TypeError):
            continue
        tag, letter = tags[0]
        if not tag or letter is None or '\n' in tag or '\t' in tag:
            continue
        if letter != 'S' and any(other and kind == letter and other != tag for other, kind in tags[1:]):
            continue
        lines = {letter.encode('ascii') + spelled for spelled in _spelled(tag)}
        if meshes is None:
            everyone |= lines
        else:
            for identity in meshes:
                alone.setdefault(identity, set()).update(lines)
    return everyone, alone


def smoothing(scene, channels):
    """What the adapter needs to work out Modo's own normals (native-modo/smoothing.h), as lines of Named: for each of the
    scene's materials, from the top of the Shader Tree down, N, its place, its Smoothing Angle (-1 where it smooths otherwise
    than Modo makes a material, or where it is not plain which polygons it is for: their meshes are left to Modo), and the
    tags it is for. In that order when sorted. One that is switched off, or in a group that is, is not gone by; opacity and
    a group's Invert change nothing, and one above the Base Shader counts too (tools/probe_cl_own_normals.py). None at all
    where a layer of another kind may smooth, or with MOONRAY_MODO_OWN_NORMALS=0."""
    import lx
    from .layers import ordered
    from .mask_types import mask_items, tag_kind
    if os.environ.get('MOONRAY_MODO_OWN_NORMALS') == '0':
        return set()
    lines = set()
    for place, layer in enumerate(ordered(scene.renderItem)):
        if layer.type in SMOOTHING_SHADERS:
            return set()
        raw = lx.object.Item(layer)
        try:
            angle = channels.Double(raw, raw.ChannelLookup('smAngle'))
        except (LookupError, RuntimeError):
            continue        # no material
        value = lambda item, name: channels.Integer(item, item.ChannelLookup(name))
        on = value(raw, 'enable')
        plain = channels.Double(raw, raw.ChannelLookup('smooth')) == 1.0 and 0.0 <= angle <= math.pi and [
            value(raw, name) for name in ('smoothWeight', 'normalMethod', 'smoothCrease')] == AS_MODO_MAKES_THEM
        asked, mask = [b''], layer.parent
        while on and mask is not None and mask.type == 'mask':
            on = value(lx.object.Item(mask), 'enable')
            tag = str(mask.channel('ptag').get() or '')
            letter = {'material': b'M', 'part': b'P', 'selection set': b'S', 'pick': b'S'}.get(tag_kind(mask.channel('ptyp').get()) or 'material')
            if mask_items(mask):
                plain = False
            if tag and tag != '(all)':
                if letter is None or '\n' in tag or '\t' in tag:
                    plain = False
                else:
                    asked = [b'%s\t%s%s' % (one, letter, spelled) for one in asked for spelled in sorted(_spelled(tag))]
            mask = mask.parent
        if not on:
            continue
        lines |= {b'N%06d %.17g%s' % (place, angle if plain else -1.0, one) for one in asked}
        if asked == [b'']:
            break           # it is for everything: none beneath it is gone by
    return lines


def _reach(scene, layers):
    """What the Shader Tree's layers named may reach, each as _within has it: the meshes, and the tags of the polygons."""
    found = []
    for identity in layers:
        try:
            found.append(_within(scene.item(identity).parent))
        except (AttributeError, LookupError, RuntimeError, TypeError):
            found.append((None, []))
    return found


def _reached(identity, mesh, reach):
    """Whether any of reach (_reach) may be for polygons of the mesh: said to be where it cannot be told."""
    held = {}

    def bears(tag, letter):
        if not tag or letter is None:
            return True
        if letter not in held:
            import lx
            kind = {'M': lx.symbol.i_POLYTAG_MATERIAL, 'P': lx.symbol.i_POLYTAG_PART, 'S': lx.symbol.i_POLYTAG_PICK}[letter]
            try:
                held[letter] = {str(mesh.PTagByIndex(kind, i)) for i in range(mesh.PTagCount(kind))}
            except (AttributeError, LookupError, RuntimeError, TypeError, UnicodeError):
                held[letter] = None
        return held[letter] is None or tag in held[letter]
    return any((meshes is None or identity in meshes) and all(bears(tag, letter) for tag, letter in tags) for meshes, tags in reach)


def cut_by_the_view(scene):
    """Whether Modo's renderer cuts subdivision surfaces by their size in the render camera's view (the Render item's Adaptive
    Subdivision, off in a new scene): how fine, its render cache alone knows, and such meshes are left to it."""
    try:
        return bool(scene.renderItem.channel('subdAdapt').get())
    except (AttributeError, LookupError, RuntimeError, TypeError):
        return True


class Surface:
    """A surface as read: the tags its polygons bear (material, part, sets) as Modo spells them, its box (six numbers, those of its
    polygons' corners; six more, those of its points, where any polygon is subdivided; None where it has no triangle), and its
    numbers."""
    __slots__ = ('tags', 'box', 'points', 'faces', 'normals', 'uvs')

    def segment(self, names, old=None):
        """It as the adapter gives a surface's joined segments (evaluated.capture), with a value of each of the UV maps
        named at each corner (0 where the mesh has not the map). Rows that are as old's, a segment, are the very ones."""
        if not len(self.faces):
            return None
        corners = 3 * len(self.faces)
        made = {'face_varying': True, 'joined': True, 'vertices': self.points, 'faces': self.faces, 'radii': [], 'velocities': [],
                'normals': self.normals, 'uv_sets': [self.uvs.get(name) or _none(corners) for name in names]}
        if old:
            same = {rows.digest: rows for rows in [old.get('vertices'), old.get('faces'), old.get('normals')] + list(old.get('uv_sets') or ())
                    if isinstance(rows, Rows)}
            for name in ('vertices', 'faces', 'normals'):
                made[name] = same.get(made[name].digest, made[name])
            made['uv_sets'] = [same.get(rows.digest, rows) for rows in made['uv_sets']]
        return made


class Mesh:
    """A mesh as read: the names of its UV maps, in its own order, and its surfaces by their tags."""
    __slots__ = ('maps', 'surfaces')


def _none(corners):
    return Rows(array('f', bytes(8 * corners)), 2, 'none:2:%d' % corners)


def _numbers(run, kind):
    values = array(kind)
    if run.bytes:
        values.frombytes((ctypes.c_char * run.bytes).from_address(run.data))
    return values, '%016x%016x' % tuple(run.mark)


def _taken(one):
    """A mesh's numbers taken over from the adapter."""
    made = Mesh()
    made.maps = [adapter_text(one.names[u]) for u in range(one.maps)]
    made.surfaces = {}
    for s in range(one.count):
        each, surface = one.surfaces[s], Surface()
        surface.tags = (each.material, each.part, each.pick)
        surface.box = tuple(each.box) + (tuple(each.inner) if each.subdivided else ()) if each.triangles else None
        values, mark = _numbers(each.runs[0], 'f')
        surface.points = Rows(values, 3, 'run:3:' + mark)
        values, mark = _numbers(each.runs[1], 'i')
        surface.faces = Faces(values, array('i', [3]) * each.triangles, 'run-faces:' + mark)
        values, mark = _numbers(each.runs[2], 'f')
        surface.normals = Rows(values, 3, 'run:3:' + mark)
        surface.uvs = {}
        for u, name in enumerate(made.maps):
            values, mark = _numbers(each.runs[3 + u], 'f')
            surface.uvs[name] = Rows(values, 2, 'run:2:' + mark)
        made.surfaces[tuple(adapter_text(tag) for tag in surface.tags)] = surface
    return made


def read(identities, time, displacing=()):
    """Those of the mesh items that can be read straight from their meshes, so read: {identity: Mesh}. Not for those left to
    Modo's render cache (geometry_cache._left_to_the_cache). displacing
    (geometry_cache.displacing): layers Modo displaces by; the meshes one reaches are left to it."""
    from . import geometry_cache
    from time import perf_counter as clock
    bridge = _adapter() if identities else None
    if bridge is None:
        return {}
    import lx
    import modo
    from . import scene_reading, unfinished
    began = clock()
    scene = modo.Scene()
    adapter, file = scene_reading.adapter_mark(), scene.filename
    why = unfinished.refused(adapter, file)
    geometry_cache.LAST['straight_unfinished'] = why
    if why:
        return {}
    channels = lx.object.Scene(scene).Channels(None, float(time))
    everyone, alone = splitting(scene)
    try:
        everyone |= smoothing(scene, channels)
    except (AttributeError, LookupError, RuntimeError, TypeError, ValueError):
        pass        # asked of Modo
    if cut_by_the_view(scene):
        everyone.add(b'V')
    common = b'\n'.join(sorted(everyone))
    reach, displaced = _reach(scene, displacing), []
    batches, held, polygons = [], 0, 0
    for identity in identities:
        try:
            raw = lx.object.Item(scene.item(identity))
            mesh = modo.meshgeometry.MeshProvider.meshFromMeshChannel(raw, 'deformed', float(time))
            size = mesh.PolygonCount()
            mesh.__peekobj__(), raw.__peekobj__()
        except (LookupError, RuntimeError, TypeError, ValueError, AttributeError):
            continue
        if not size:
            continue
        if reach and _reached(identity, mesh, reach):
            displaced.append(identity)
            continue
        if not batches or held + size > BATCH:
            batches.append([])
            held = 0
        held += size
        polygons += size
        batches[-1].append((identity, raw, mesh, b'\n'.join(sorted(everyone | alone[identity])) if identity in alone else common))
    found, refused, sampled, parts = {}, {}, 0, [clock() - began, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    from . import scene_steps
    whole = sum(map(len, batches))
    scene_steps.step('Reading the meshes', ': %d, %s polygons' % (whole, counted(polygons)))
    for batch in batches:
        count = len(batch)
        addresses = ctypes.c_void_p * count
        with unfinished.under_way(adapter, file):
            given = bridge.MR_scene_meshes(addresses(*[mesh.__peekobj__() for _, _, mesh, _ in batch]), addresses(*[raw.__peekobj__() for _, raw, _, _ in batch]),
                                           count, channels.__peekobj__(), (ctypes.c_char_p * count)(*[lines for _, _, _, lines in batch]), THREADS)
        parts[1:6] = [spent + more for spent, more in zip(parts[1:6], given.contents.seconds)]
        taking = clock()
        try:
            for i, (identity, _, _, _) in enumerate(batch):
                one = given.contents.meshes[i]
                if one.refused:
                    refused[identity] = one.refused.decode('utf-8', errors='replace')
                    continue
                found[identity] = _taken(one)
                sampled += one.sampled
                bridge.MR_scene_mesh_done(given, i)
        finally:
            bridge.MR_scene_meshes_free(given)
        parts[6] += clock() - taking
        if len(batches) > 1:
            scene_steps.further('Reading the meshes: %d of %d' % (len(found) + len(refused), whole))
    # straight_parts: the meshes asked for, their accessors made, readied, read, sampled, sorted out after it, and taken over here.
    geometry_cache.LAST.update(straight=len(found), straight_seconds=round(clock() - began, 3), straight_sampled=sampled,
                               straight_refused=refused, straight_displaced=len(displaced), straight_parts=[round(spent, 3) for spent in parts])
    return found


def counted(polygons):
    """A number of polygons as it is said."""
    return '%.1f million' % (polygons / 1e6) if polygons >= 1e6 else '{:,}'.format(polygons)


def told(meshes, kept=(), displacing=()):
    """What the kit holds before a reading of the render cache, as the adapter takes it (MR_geometry_snapshot_but): the
    meshes read, the items kept from the reading before, and the Shader Tree's displacement layers, where Modo displaces
    (the surfaces under one are not as their mesh alone says)."""
    lines = [identity.encode('utf-8') for identity in sorted(kept) if identity]
    lines += [b'\t' + identity.encode('utf-8') for identity in sorted(displacing)]
    for identity, mesh in meshes.items():
        for surface in mesh.surfaces.values():
            box = b' '.join(b'%.9g' % v for v in surface.box) if surface.box else b''
            lines.append(b'\t'.join((identity.encode('utf-8'),) + surface.tags + (box,)))
    return b'\n'.join(lines)


def tags(prototype):
    """Which of its item's surfaces a prototype is, as Mesh.surfaces has them."""
    return tuple(str(prototype.get(name) or '') for name in ('material', 'part', 'pick'))


def filled(prototype, mesh, old=None):
    """A surface as the render cache lists it (a prototype) with the numbers read from its mesh; old: the prototype it had
    in the reading before."""
    names = [feature.get('name') for feature in prototype.get('features') or () if feature.get('type') == UV]
    before = (old or {}).get('segments') or ()
    segment = mesh.surfaces[tags(prototype)].segment(names, before[0] if len(before) == 1 else None)
    made = {name: value for name, value in prototype.items() if name != 'kept'}
    made['segments'] = [segment] if segment else []
    return made

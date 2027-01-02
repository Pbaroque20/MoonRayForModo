# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Translate Modo Render Cache surfaces without modifying the current scene."""
from array import array
import ctypes
import math
from collections import Counter
from hashlib import blake2b
import json
import tempfile
from pathlib import Path
from .rows import Rows, Faces, within

_bridge = None
# Each Shader Tree stack's material as the last reading made it (assign_materials), with its tag and what was said of it, for a
# reading of a scene Modo told of nothing in since. An edit takes them from the reading it goes on from (_evaluated_data's '_stacks').
_kept_stacks = {}


def _adapter():
    """The geometry adapter (_load), or None where it is not there."""
    try:
        return _load()
    except (ValueError, OSError):
        return None


def native_stacks(scene, surfaces):
    """The layers that apply to each surface (as matches in assign_materials decides), all asked of the adapter in one
    call (MR_shader_stacks): Python's rule asked Modo for 30,000 channels, 1.6 s of a car's every reading. None where
    the adapter cannot say (an older one, or a failure), and Python's rule is used."""
    try:
        bridge = _adapter()
        call = bridge.MR_shader_stacks if bridge is not None else None
        import lx
        held = scene.scene if hasattr(scene, 'scene') else scene
        address = held.__peekobj__()
    except (AttributeError, OSError, ImportError):
        return None
    call.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_char_p]
    call.restype = ctypes.c_char_p
    request = '\n'.join('\t'.join((surface['source_item'], surface['source_material'] or '', surface.get('part') or '',
                                   ';'.join(surface['source_layers']))) for surface in surfaces)
    answer = call(ctypes.c_void_p(address), float(lx.service.Selection().GetTime()), request.encode('utf-8'))
    answer = (answer or b'').decode('utf-8', errors='replace')
    if answer.startswith('!'):
        return None
    lines = answer.split('\n')
    if len(lines) < len(surfaces):
        return None
    return [[layer for layer in line.split(';') if layer] for line in lines[:len(surfaces)]]


# The scenes the scene's Scene Proxies load, for the reading in progress (proxies). A proxy's surfaces are shaded by the
# Shader Tree of the scene it loads, as Modo renders them, and Modo keeps that scene out of every list of scenes Python
# can read: the adapter gives it to a listener as the reading is made (_Catching). A surface shaded so has its scene's
# place here as 'shading_scene'.
_FOREIGN = []


def shading_scene(surface, scene):
    """The scene whose Shader Tree shades a surface: a Scene Proxy's own, or the scene rendered."""
    place = surface.get('shading_scene')
    return _FOREIGN[place] if place is not None and place < len(_FOREIGN) else scene


def _shading_key(surface):
    """Which Shader Tree a surface's stack is of, for its material's tag to be kept by: None for the scene rendered,
    the file of a Scene Proxy's scene."""
    place = surface.get('shading_scene')
    if place is None or place >= len(_FOREIGN):
        return None
    return _FOREIGN[place].scene.Filename() or 'proxy %d' % place


def _as_in_own_scene(surface, scene):
    """A surface as its own Shader Tree knows it: a Scene Proxy's has the item the proxy renders (its Render Item, by
    name in the proxy's scene) for its item, for item masks there to find; any other, itself."""
    where = shading_scene(surface, scene)
    if where is scene:
        return surface
    key = ('render_item', surface['source_item'], _shading_key(surface))
    if key not in _RENDER_ITEMS:
        found = surface['source_item']
        try:
            name = str(scene.item(surface['source_item']).channel('itemRender').get() or '')
            found = next((item.id for item in where.iterItems() if item.name == name), found)
        except Exception:
            pass
        _RENDER_ITEMS[key] = found
    return dict(surface, source_item=_RENDER_ITEMS[key])


def source_of(surface, scene):
    """A surface's item: in the scene rendered, or, for a Scene Proxy's, in the scene the proxy loads, which the render
    cache can name it by. None where neither has it."""
    for where in (scene, shading_scene(surface, scene)):
        try:
            return where.item(surface['source_item'])
        except (LookupError, RuntimeError, TypeError):
            pass
    return None


# What each Scene Proxy renders, as its own scene names it, for the reading in progress.
_RENDER_ITEMS = {}


def release_proxies():
    """Let go of the scenes Scene Proxies load, once a reading is done with them: held on, Modo crashed as it quit."""
    global _FOREIGN, _CAUGHT
    _FOREIGN = []
    _CAUGHT = None
    _RENDER_ITEMS.clear()


def _scene_catcher():
    import lx
    import lxifc

    class Catcher(lxifc.SceneItemListener):
        """Takes the scenes the adapter gives it (MR_geometry_foreign_catcher), as a scene item listener's SceneCreate. Only that
        one call is ever made of it; it is never added to Modo's listeners."""
        def __init__(self):
            self.scenes = []

        def sil_SceneCreate(self, scene):
            self.scenes.append(lx.object.Scene(scene))
    return Catcher


def _SceneCatcher():
    global _catcher_class
    if _catcher_class is None:
        _catcher_class = _scene_catcher()
    return _catcher_class()


_catcher_class = None


def _proxied(scene):
    """The identifiers of a scene's Scene Proxies (none where it has none or cannot say)."""
    try:
        return {item.id for item in scene.items('proxy', superType=False)}
    except (LookupError, RuntimeError, TypeError, ValueError, AttributeError):
        return set()


class _Catching:
    """While a reading (capture) is made of a scene with Scene Proxies: the adapter notes each surface shaded by a
    proxy's own scene and gives that scene to a listener (MR_geometry_foreign_catcher); the scenes are kept for
    proxies to take (_CAUGHT). An adapter older than the kit notes nothing, and proxies says so."""
    def __init__(self, bridge):
        self.bridge, self.set = bridge, None

    def __enter__(self):
        global _CAUGHT
        try:
            import modo
            scene = modo.Scene()
            if not _proxied(scene):
                return self
            self.set = self.bridge.MR_geometry_foreign_catcher
        except (AttributeError, ImportError, LookupError, RuntimeError):
            self.set = None
            return self
        import lx
        self.set.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self.set.restype = None
        self.catcher = _SceneCatcher()
        self.handle = lx.object.Unknown(self.catcher)
        _CAUGHT = None
        self.set(ctypes.c_void_p(self.handle.__peekobj__()), ctypes.c_void_p(scene.scene.__peekobj__()))
        return self

    def __exit__(self, *exc):
        global _CAUGHT
        if self.set is not None:
            self.set(None, None)
            _CAUGHT = list(self.catcher.scenes)
            del self.handle, self.catcher
        return False


# The scenes the last reading's Scene Proxies load, in the order the adapter gave them (_Catching), or None where that
# reading noted none (no proxies, or an adapter older than the kit).
_CAUGHT = None


def proxies(data, scene, time, warnings, displaced=True):
    """Ready a render cache reading (capture) for its Scene Proxies, where the scene has any: each proxy's surfaces
    once (Modo's render cache gives them twice in the same place: as the proxy's source, and as the instance of it
    that Modo renders), and shaded by the proxy's own scene, as the reading noted ('shading_scene'). Without proxies,
    nothing is done."""
    global _FOREIGN
    _FOREIGN = []
    _RENDER_ITEMS.clear()
    kept = _proxied(scene)
    if not kept:
        for surface in data['surfaces']:
            surface.pop('shading_scene', None)
        return
    instanced = {surface['source_id'] for surface in data['surfaces']
                 if surface.get('instanced') and surface['source_item'] in kept}
    data['surfaces'] = [surface for surface in data['surfaces']
                        if surface.get('instanced') or surface['source_item'] not in kept or surface['id'] not in instanced]
    # A proxy with a Render Item is given a third time: an instance named for that item in the proxy's own scene (not an
    # item of this one), where the proxy's own instance of the same surface already stands. It is that one again.
    placed = {(surface['source_id'], tuple(round(v, 6) for v in surface.get('matrix') or ()))
              for surface in data['surfaces'] if surface.get('instanced') and surface['source_item'] in kept}

    def ours(identity):
        try:
            scene.item(identity)
            return True
        except (LookupError, RuntimeError, TypeError):
            return False
    data['surfaces'] = [surface for surface in data['surfaces']
                        if not surface.get('instanced') or surface['source_item'] in kept
                        or (surface['source_id'], tuple(round(v, 6) for v in surface.get('matrix') or ())) not in placed
                        or ours(surface['source_item'])]
    import modo
    if _CAUGHT is None:
        for surface in data['surfaces']:
            surface.pop('shading_scene', None)
        warnings.append("Scene Proxies are shaded by the scene's own Shader Tree: the geometry adapter is older than "
                        'the kit. Install the kit again to shade them by their own scenes.')
        return
    _FOREIGN = [modo.Scene(found) for found in _CAUGHT]
    for surface in data['surfaces']:
        if surface.get('shading_scene') is not None and surface['shading_scene'] >= len(_FOREIGN):
            surface.pop('shading_scene')


def _source_ids(surface, scene):
    """A surface's item and, for an instance, the items it is an instance of (as far as one source leads)."""
    source_ids={surface['source_item'],_as_in_own_scene(surface,scene)['source_item']}
    source=source_of(surface,scene)
    while source is not None and source.type=='meshInst':
        links=source.itemGraph('source').forward()
        if len(links)!=1 or links[0].id in source_ids: break
        source=links[0];source_ids.add(source.id)
    return source_ids


def _applies(item, surface, scene, source_ids, coverage):
    """Python's rule for whether a layer the render cache lists for a surface (surface['material'] its own material
    tag) applies to it: every mask above it on, and for this surface's tag, part and items (assign_materials)."""
    from .host import channel
    from .mask_types import tag_kind, mask_items, covered
    parent=item if item.type=='mask' else item.parent
    while parent and parent.type!='polyRender':
        if not channel(parent,'enable',1) or not channel(parent,'render',1): return False
        if parent.type=='mask':
            kind,value=tag_kind(channel(parent,'ptyp','')),channel(parent,'ptag','')
            if kind=='material' and value and value!=surface['material']:
                return False
            if kind=='part' and value and value != surface.get('part',''):
                return False
            # Other tag/selection mask types are resolved by the native
            # Render Cache. Only candidates in this surface's host stack
            # reach this function; never widen membership to all layers.
            # A mask for items: one of them is this surface's, or holds it (mask_types.covered).
            targets=mask_items(parent)
            applicable_ids=source_ids if channel(parent,'instApply',False) else {surface['source_item'],_as_in_own_scene(surface,scene)['source_item']}
            if targets and not any(applicable_ids & covered(i,coverage) for i in targets): return False
        parent=parent.parent
    return True


def applying_stacks(data, scene):
    """The layers that apply to each surface of a reading (the identities in its own Shader Tree, as assign_materials
    finds them: the adapter's MR_shader_stacks for each Shader Tree's surfaces, else Python's rule), without making
    any material; data is not changed. Read after proxies, so that a Scene Proxy's surfaces go by its own scene."""
    from .layers import ordered_items
    surfaces=[dict(surface,source_material=surface.get('source_material',surface['material']),
                   source_layers=list(surface.get('source_layers',surface['layers']))) for surface in data['surfaces']]
    shaded={}
    for index,surface in enumerate(surfaces):
        shaded.setdefault(_shading_key(surface),[]).append(index)
    found=[None]*len(surfaces)
    coverage={}
    for indices in shaded.values():
        where=shading_scene(surfaces[indices[0]],scene)
        asked=native_stacks(where,[_as_in_own_scene(surfaces[i],scene) for i in indices])
        if asked is not None:
            for i,layers in zip(indices,asked):
                found[i]=list(layers)
            continue
        by_id={item.id:item for item in ordered_items(where.renderItem)}
        for i in indices:
            surface=dict(surfaces[i],material=surfaces[i]['source_material'])
            ids=_source_ids(surface,scene)
            found[i]=[identity for identity in surface['source_layers'] if identity in by_id and _applies(by_id[identity],surface,scene,ids,coverage)]
    return found


def assign_materials(data, scene, warnings, shading_kept=False, before=None, edited=None):
    """Use host-resolved Shader Tree membership for each evaluated surface. shading_kept: the Shader Tree is as it was at
    the last reading (an edit of meshes alone), and each stack's material as it was made then is taken again. before: that
    reading's _evaluated_data. edited: the layers and materials edited since it was read (material_edit.layers_edited), and
    nothing else: the stacks without any of them are taken again, the others' materials made anew under the tags they had."""
    from .host import material_values, channel
    from .materials import active as material_active
    from .layers import ordered_items, collect
    from .mask_types import tag_kind, mask_items, covered
    from .material_edit import copied
    global _kept_stacks
    coverage={}
    # Each Shader Tree's items, their order and themselves by identifier: the scene's, and a Scene Proxy's own (proxies).
    trees={}
    def tree(surface):
        key=_shading_key(surface)
        if key not in trees:
            items=list(ordered_items(shading_scene(surface,scene).renderItem))
            trees[key]=({item.id:index for index,item in enumerate(items)},{item.id:item for item in items})
        return trees[key]
    materials={}
    tags={}
    # Read displaced (Modo's cut and moved for it), a material's Displacement layers are in the geometry and left out of
    # it; read undisplaced (host.by_engine, MoonLightIPR), they are kept for the renderer to displace by.
    from .host import displaced_by_modo
    baked=('displace',) if displaced_by_modo() else ()
    kept=((before.get('_stacks') if before else _kept_stacks) or {}).get(baked,{}) if shading_kept or edited is not None else {}
    made={}
    def again(stack):
        """A stack's material as the last reading made it: the same tag, the same material, and what was said of it."""
        if stack in tags or stack not in kept or not kept[stack][0] or (edited and not edited.isdisjoint(stack)):return
        tag,material,said=made[stack]=kept[stack]
        tags[stack]=tag;materials[tag]=copied(material);warnings.extend(said)
    for surface in data['surfaces']:
        surface.setdefault('source_material',surface['material'])
        surface.setdefault('source_layers',list(surface['layers']))
    # The layers applying to each surface, asked of the adapter for each Shader Tree's surfaces together.
    shaded={}
    for index,surface in enumerate(data['surfaces']):
        shaded.setdefault(_shading_key(surface),[]).append(index)
    applying=[None]*len(data['surfaces'])
    for indices in shaded.values():
        found=native_stacks(shading_scene(data['surfaces'][indices[0]],scene),
                            [_as_in_own_scene(data['surfaces'][i],scene) for i in indices])
        if found is None:
            applying=None
            break
        for i,layers in zip(indices,found):
            applying[i]=layers
    numbered=[int(held[0].rsplit('_',1)[1]) for held in kept.values() if held[0].rsplit('_',1)[-1].isdigit()]
    following=max(numbered)+1 if numbered else 0
    for index,surface in enumerate(data['surfaces']):
        surface['material']=surface['source_material']
        surface['layers']=list(surface['source_layers'])
        where=shading_scene(surface,scene)
        order,by_id=tree(surface)
        # A stack of a Scene Proxy's Shader Tree is told from the same stack of another's by its scene's file.
        tagged=lambda stack,key=_shading_key(surface):stack if key is None else (('@scene',key),)+stack
        if applying is not None:
            stack=tagged(tuple(identity for identity in applying[index] if identity in by_id))
            surface['layers']=[identity for identity in stack if isinstance(identity,str)]
            again(stack)
            if stack in tags:
                surface['material']=tags[stack]
                continue
        source_ids=_source_ids(surface,scene)
        matches=lambda item:_applies(item,surface,scene,source_ids,coverage)
        # In 16.1 the returned stack may include item masks that still need to
        # be evaluated against the particular instance (not just its prototype).
        if applying is None:
            stack=tagged(tuple(identity for identity in surface['layers'] if identity in by_id and matches(by_id[identity])))
            surface['layers']=[identity for identity in stack if isinstance(identity,str)]
            again(stack)
        if stack not in tags:
            from . import properties
            candidates=[by_id[identity] for identity in stack if isinstance(identity,str) and identity in by_id
                        and properties.is_material(by_id[identity]) and material_active(by_id[identity]) and channel(by_id[identity],'enable',1)]
            if not candidates:
                tags[stack]='';made[stack]=('',None,[]);following+=1
                warnings.append('Evaluated surface has no supported material: '+surface['source_item'])
                continue
            base=min(candidates,key=lambda item:order[item.id])
            # Numbered on from the stacks kept, which keep theirs (as the count of stacks, where none are kept). One read again
            # for an edit has the tag it had: under another its surfaces were others, and the scene was loaded whole.
            tag=kept[stack][0] if stack in kept else ''
            if not tag:tag='evaluated_material_%d' % following;following+=1
            tags[stack]=tag;told=len(warnings)
            materials[tag]=material_values(base,warnings)
            if channel(base,'subsAmt',0) or channel(base,'aniso',0):
                materials[tag]['shader']='DwaBaseMaterial'
            collect(where,{tag:materials[tag]},warnings,baked_effects=baked,
                    layer_filter=set(stack),material_key=tag)
            if candidates:
                from .layers import material_stack
                materials[tag]['material_stack']=material_stack(where,candidates,warnings,tag,set(stack),baked_effects=baked)
            made[stack]=(tag,copied(materials[tag]),warnings[told:])
        surface['material']=tags[stack]
    _kept_stacks=data['_stacks']={baked:made}
    return materials

def _coordinates():
    """coordinates, imported once: under Modo every import statement runs through PySide's import hook."""
    global _coordinates
    from . import coordinates
    _coordinates = lambda: coordinates
    return coordinates


# The rows of geometry Modo hands over, kept by their bytes from one reading to the next: an unchanged mesh's lists are
# then the very ones the last reading made, so what was worked out from them, and what was written of them
# (serialization.array keeps that by the lists it came from), is used again. Kept for one reading back.
_ROWS_BEFORE, _ROWS_NOW = {}, {}
# What is worked out from a reading's lists (_derived), the same way: from one round of a scene's surfaces to the next (meshes),
# whichever way they were read. (Begun anew with the render cache's readings alone, all of it stayed where meshes were read
# straight from themselves: 56 MB with each edit of one of 250,000 polygons in three materials.)
_DERIVED_BEFORE, _DERIVED_NOW = {}, {}


def _new_reading():
    global _ROWS_BEFORE, _ROWS_NOW
    _ROWS_BEFORE, _ROWS_NOW = _ROWS_NOW, {}


def _new_round():
    global _DERIVED_BEFORE, _DERIVED_NOW
    _DERIVED_BEFORE, _DERIVED_NOW = _DERIVED_NOW, {}


def forget():
    """Let go of all that was kept from one reading for the next: the scene is closed."""
    global _ROWS_BEFORE, _ROWS_NOW, _DERIVED_BEFORE, _DERIVED_NOW
    _ROWS_BEFORE, _ROWS_NOW, _DERIVED_BEFORE, _DERIVED_NOW = {}, {}, {}, {}


def flat(rows):
    """The numbers of a list made from a row handed over (rows.Rows), flat, as an array, and a digest of them: what
    MoonLightIPR packs and how a list is known (scene_digest.flat) without walking its numbers again. None for others."""
    return (rows.data, rows.digest) if isinstance(rows, Rows) else None


from . import scene_digest as _scene_digest
# Once, though the module be loaded again.
_scene_digest.FLAT[:] = [each for each in _scene_digest.FLAT if getattr(each, '__module__', None) != __name__] + [flat]


def _derived(kind, sources, build):
    """What is worked out from a reading's lists, kept for the next while those stay the same lists (_new_round)."""
    key = (kind,) + tuple(id(source) for source in sources)
    held = _DERIVED_NOW.get(key) or _DERIVED_BEFORE.get(key)
    if held is not None and all(a is b for a, b in zip(held[0], sources)):
        _DERIVED_NOW[key] = held
        return held[1]
    value = build()
    _DERIVED_NOW[key] = (sources, value)
    return value


def flat_normals(vertices, faces, normals):
    """Whether a mesh's corner normals (one a corner, in the faces' order) are only its faces' own: every corner of a
    face along that face's normal, as Modo's render cache hands over a surface its material smooths at render time."""
    from .rows import flat_shaded
    said = flat_shaded(vertices, faces, normals)
    if said is not None:
        return said
    k = 0
    for face in faces:
        if len(face) < 3:
            return False
        a, b, c = vertices[face[0]], vertices[face[1]], vertices[face[2]]
        e1 = [b[i] - a[i] for i in range(3)]
        e2 = [c[i] - a[i] for i in range(3)]
        n = (e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0])
        length = math.sqrt(sum(v * v for v in n))
        for _ in face:
            if k >= len(normals):
                return False
            m = normals[k]; k += 1
            if length > 0.0 and abs(sum(x * y for x, y in zip(n, m))) < 0.9999 * length * math.sqrt(sum(v * v for v in m)):
                return False
    return k == len(normals)


# As many faces as host's own smoothing by angle takes on (host.SMOOTHING_ANGLE_FACES).
SMOOTHED_FACES = 300000


def smoothed_by_material(mesh, material, tag):
    """An evaluated mesh smoothed as its material says, as Modo smooths it when it renders: Modo's render cache hands its
    faces' own normals over (the geometry soak's Smoothing Angle cells: 10 and 90 degrees drew alike, flat), so where
    the normals are only those, they are let go and the material's Smoothing Angle smooths the mesh (geometry.prepare,
    material_smoothing), as a mesh read in the plain way is. Normals of any other kind (a normal map, Modo's own
    smoothing) are kept."""
    said = material.get('smoothing_angle')
    if said is None:
        said = material.get('modo_smoothing_angle')
    faces = mesh.get('faces') or []
    if said is None or said >= 179.0 or not mesh.get('normals') or len(faces) > SMOOTHED_FACES:
        return
    if not _derived('flat-normals', (mesh['normals'], faces), lambda: flat_normals(mesh['vertices'], faces, mesh['normals'])):
        return
    # The render cache gives each face its own corner points, so no two faces share one and smoothing by shared points
    # found nothing to smooth across (10 and 90 degrees still alike, round 54). The points at one place are taken as one
    # for the smoothing alone; the mesh keeps its own points, UVs and order, and gets a normal for each corner.
    smoothed = _derived('angle-normals:%r' % float(said), (mesh['vertices'], faces),
                        lambda: angle_normals(mesh['vertices'], faces, float(said)))
    if smoothed is None:
        return
    mesh['normals'] = smoothed


def angle_normals(vertices, faces, degrees):
    """A normal for each corner, smoothed across the faces that meet at a place within degrees of each other, as
    geometry.prepare smooths a mesh by its material's angle, with the points that lie at one place taken as one."""
    from . import geometry
    places, joined = {}, []
    for face in faces:
        joined.append([places.setdefault(tuple(vertices[i][:3]), len(places)) for i in face])
    points = [list(place) for place in places]
    made = geometry.prepare({'vertices': points, 'faces': joined, 'material': 'm', 'material_smoothing': {'m': degrees}})
    return made.get('normals') or None


def _gather(values, faces, indices, face_varying):
    """A mesh's values at each corner: its own row where Modo gives one value a corner, else picked by the corners."""
    if face_varying:
        return _derived('corners', (values, faces),
                        lambda: values if len(values) == len(indices) else [values[i] for i in range(len(indices))])
    return _derived('points', (values, faces), lambda: [values[i] for i in indices])


def _first_uvs(names, uv_sets, faces, indices, face_varying):
    """An evaluated surface's UVs for an image that names no UV map (First UV map), at each corner: of the maps Modo gives
    it, chosen as for a mesh read directly (mesh_reader.first_of). A polygon without a map comes with 0 at its corners. []
    where it has none."""
    if not uv_sets:
        return []
    corners, names = [_gather(values, faces, indices, face_varying) for values in uv_sets], names[:len(uv_sets)]
    if len(corners) == 1:
        return corners[0]

    def choose():
        from .mesh_reader import first_of
        from .rows import counts, numbers, worn
        sizes = counts(faces)
        sizes = sizes if sizes is not None else [len(face) for face in faces]
        held = []
        for values in corners:
            flat = numbers(values, 2)
            held.append(Rows(flat if flat is not None else array('f', (v for uv in values for v in uv)), 2, ''))
        valid = []
        for values in held:
            told = worn(values, 2, sizes)
            if told is not None:
                valid.append(told)
                continue
            raw, at, has = values.data.tobytes(), 0, bytearray()
            for size in sizes:
                has.append(1 if raw[at:at + 8 * size].strip(b'\0') else 0)
                at += 8 * size
            valid.append(bytes(has))
        first, _ = first_of(names, valid, held, sizes, bytes(len(sizes)))
        # One of Modo's own as it came, for what is kept by it.
        return next((own for own, values in zip(corners, held) if values is first), first if first is not None else corners[0])
    return _derived('first-uvs', tuple(corners) + (faces,), choose)


def _merged_segments(segments):
    """A surface's segments joined, one for each kind there is (with or without normals, the number of UV sets, a
    value at each corner or at each point): Modo's render cache cuts a mesh into many (41,940 for the 16 surfaces of
    one test scene), and each was a MoonRay object of its own, with all that costs for every one. The same
    polygons, points, normals and UVs, in the same order; kept by its segments' lists, as they are by their bytes."""
    usable = [s for s in segments if s['faces'] and len(s['faces'][0]) >= 3]
    if len(usable) <= 1:
        return usable
    sources = tuple(held for s in usable for held in [s['vertices'], s['faces'], s['normals']] + list(s['uv_sets']))

    def merge():
        kinds = {}
        for segment in usable:
            kind = (bool(segment['normals']), len(segment['uv_sets']), bool(segment.get('face_varying')))
            kinds.setdefault(kind, []).append(segment)
        result = []
        for (normals_held, uv_count, face_varying), members in kinds.items():
            if len(members) == 1:
                result.append(members[0])
                continue
            vertices, faces, normals, uvs = [], [], [], [[] for _ in range(uv_count)]
            for segment in members:
                offset = len(vertices)
                vertices.extend(segment['vertices'])
                faces.extend([[i + offset for i in face] for face in segment['faces']] if offset else segment['faces'])
                if normals_held:
                    normals.extend(segment['normals'])
                for u in range(uv_count):
                    uvs[u].extend(segment['uv_sets'][u])
            result.append(dict(vertices=vertices, faces=faces, normals=normals, uv_sets=uvs, face_varying=face_varying))
        return result
    return _derived('merged', sources, merge)


def _row(entry,held):
    """One row of numbers out of the file they were handed over in: 32-bit floats or whole numbers, `count` entries
    of `width` each, read as the lists the rest of the plugin works with (rows.Rows: the numbers as they came, made
    into lists only where something walks them)."""
    count,width=int(entry['count']),int(entry['width'])
    whole=bool(entry.get('whole'))
    if not count*width:return []
    at=int(entry['at'])
    data=held[at:at+count*width*4]   # held is a memoryview: no copy of the bytes first
    key=(whole,width,blake2b(data,digest_size=16).digest())
    rows=_ROWS_NOW.get(key) or _ROWS_BEFORE.get(key)
    if rows is None:
        values=array('i' if whole else 'f')
        values.frombytes(data)
        rows=Rows(values,width,'row:%d:%d:%s'%(whole,width,key[2].hex()))
    _ROWS_NOW[key]=rows
    return rows


def _faces(corners,sizes,held):
    """A joined segment's faces: its row of corners cut by its row of corner counts. Kept by the bytes of both."""
    row,counts=_row(corners,held),_row(sizes,held)
    if not row or not counts:
        return []
    # The faces' corners flat are the row of corners as it came (rows.Faces).
    return _derived('faces',(row,counts),lambda:Faces(row.data,counts.data,'faces:%s:%s'%(row.digest,counts.digest)))


def _unpack(data,held):
    _new_reading()
    for prototype in data.get('prototypes',{}).values():
        for segment in prototype.get('segments',[]):
            segment.pop('skip',None)
            if isinstance(segment.get('sizes'),dict):
                segment['faces']=_faces(segment['faces'],segment.pop('sizes'),held)
            for key in ('vertices','faces','radii','velocities','normals'):
                if isinstance(segment.get(key),dict):segment[key]=_row(segment[key],held)
            segment['uv_sets']=[_row(entry,held) if isinstance(entry,dict) else entry for entry in segment.get('uv_sets',[])]


def shutter_open(time):
    """When Modo's render cache places the surfaces it gives for the scene at time (seconds): with Motion Blur on on
    Modo's render camera, where they stand as that camera's shutter opens, time + (Blur Offset - Blur Length / 2)
    frames (its endpoint T0, which the adapter reads as each surface's matrix), not at time itself; else time. The
    cache evaluates the scene at its current time whatever time it is updated to (tools/probe_cl_tire_direct.py).
    tools/probe_cl_tire_cache.py: a tyre turning 182 degrees a frame stood 45.5 degrees early with a half-frame
    shutter, 91 with a whole one, exact with Motion Blur off."""
    try:
        import modo
        scene = modo.Scene()
        camera = scene.renderCamera
        if camera is None or not int(camera.channel('motionBlur').get()):
            return float(time)
        early = float(camera.channel('blurOff').get()) - float(camera.channel('blurLen').get()) / 2
        fps = float(scene.fps)
        if not (math.isfinite(early) and math.isfinite(fps) and fps > 0):
            return float(time)
        return float(time) + early / fps
    except Exception:
        return float(time)


def _product(a, b):
    """Two row-major 4x4 matrices (row vectors, as the adapter and worldMatrix give them) multiplied, a then b."""
    return [sum(a[r * 4 + k] * b[k * 4 + c] for k in range(4)) for r in range(4) for c in range(4)]


def _inverse(m):
    """The inverse of an affine row-major 4x4 matrix (row vectors: translation in its last row); None where singular."""
    a = [m[0:3], m[4:7], m[8:11]]
    det = (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1]) - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
           + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))
    if not det or not math.isfinite(det):
        return None
    inv = [[(a[(c + 1) % 3][(r + 1) % 3] * a[(c + 2) % 3][(r + 2) % 3] - a[(c + 1) % 3][(r + 2) % 3] * a[(c + 2) % 3][(r + 1) % 3]) / det
            for c in range(3)] for r in range(3)]
    t = m[12:15]
    moved = [-sum(t[k] * inv[k][c] for k in range(3)) for c in range(3)]
    return [inv[0][0], inv[0][1], inv[0][2], 0, inv[1][0], inv[1][1], inv[1][2], 0, inv[2][0], inv[2][1], inv[2][2], 0,
            moved[0], moved[1], moved[2], 1]


def placed_at_time(data, time):
    """The surfaces of a render cache reading put where they stand at time, where the cache placed them as the render
    camera's shutter opened (shutter_open): each moved as its item moved between the two, its world matrix read at
    both (Modo gives an item's world matrix at any time). The kit reads the shutter's ends itself (animation.
    capture_frame), so a reading half a shutter early blurred a turning tyre before the frame, its frame standing where
    it was a moment before (the user, 2026-12-17: "The labeling on the tires should be unreadable when downing the
    shutter speed"). Points a deformer moves stay as the cache gives them. Returns how many were moved."""
    opened = shutter_open(time)
    if abs(opened - float(time)) < 1e-9 or not data.get('surfaces'):
        return 0
    import modo
    from .host import world_matrix
    scene = modo.Scene()
    turns, moved = {}, 0
    for surface in data['surfaces']:
        identity = surface.get('source_item') or ''
        if not surface.get('matrix') or not identity:
            continue
        if identity not in turns:
            try:
                item = scene.item(identity)
                back = _inverse(world_matrix(item, opened))
                turns[identity] = _product(back, world_matrix(item, float(time))) if back else None
            except Exception:
                turns[identity] = None
        turn = turns[identity]
        if turn is None:
            continue
        surface['matrix'] = _product(surface['matrix'], turn)
        moved += 1
    return moved


def lost_curves(scene):
    """The scene's Alembic curves that render without their file: [(name, the path that is not there, '' for none)]. Modo cannot
    make its render cache over such an item, and until the adapter caught what it does then (native-modo/guard.h) a scene
    brought from another computer without its .abc took Modo with it as the preview started."""
    from .extra_geometry import alembic_path
    from .host import render_visible
    lost = []
    try:
        for item in scene.items('AlembicCurves', superType=False):
            beside = item.parent.children() if item.parent else scene.items('AlembicFile', superType=False)
            paths = [alembic_path(each.channel('filePath').get()) for each in beside if each.type == 'AlembicFile']
            if not any(each.is_file() for each in paths) and render_visible(item):
                lost.append((item.name, str(paths[0]) if paths and str(paths[0]) != '.' else ''))
    except (AttributeError, LookupError, RuntimeError, TypeError, ValueError):  # no Alembic loader in this Modo, or not to be told
        pass
    return lost


def given_up():
    """What to say where Modo gave up on something in the scene as it evaluated it: why, as far as it can be told."""
    try:
        import modo
        lost = lost_curves(modo.Scene())
    except (AttributeError, ImportError, LookupError, RuntimeError):
        lost = ()
    if lost:
        name, file = lost[0]
        return ('Modo cannot evaluate this scene: the Alembic curves %s have no file to be read from%s. Put the file back, set the '
                'item not to render, or delete it.' % (name, ' (%s is not there)' % file if file else ''))
    return 'Modo gave up on an item of this scene as it evaluated the geometry. Hide or delete what was added last to find which.'


def _render_cache(time,path,displaced,only,before,partial,read):
    """Modo's render cache made and read: (the reading; of read (capture), the meshes the adapter could be told of; whether it
    names what it was told of in place of giving it: 'kept')."""
    from . import geometry_cache, scene_meshes
    bridge=_load(path)
    with tempfile.TemporaryDirectory(prefix='MoonRay-geometry-') as folder, _Catching(bridge):
        output=Path(folder)/'geometry.json'
        # Each surface's segments joined by the adapter where it can (MR_geometry_snapshot_merged), else one by one.
        try:rows=_bridge.MR_geometry_snapshot_merged
        except AttributeError:rows=None
        some=None;live=None;but=None
        if read:
            try:but=_bridge.MR_geometry_snapshot_but
            except AttributeError:read={}
        if partial and but is None:
            try:some=_bridge.MR_geometry_snapshot_some
            except AttributeError:some=None
        if but is not None:
            but.argtypes=[ctypes.c_double,ctypes.c_int,ctypes.c_char_p,ctypes.c_char_p,ctypes.c_char_p];but.restype=ctypes.c_char_p
            held_items={held['item'] for held in before['prototypes'].values()}-set(only) if partial else ()
            told=scene_meshes.told(read,held_items,geometry_cache.displacing() if displaced else ())
            rows=lambda moment,flag,out,held:but(moment,flag,out,held,told)
        if some is not None:
            some.argtypes=[ctypes.c_double,ctypes.c_int,ctypes.c_char_p,ctypes.c_char_p,ctypes.c_char_p];some.restype=ctypes.c_char_p
            listed='\n'.join(sorted(only)).encode('utf-8')
            rows=lambda moment,flag,out,held:some(moment,flag,out,held,listed)
            # From the live cache, where it has said that every item asked for changed since the last reading.
            live=_live_reading(only,displaced)
        if rows is None:
            try:rows=_bridge.MR_geometry_snapshot_binary
            except AttributeError:rows=None
        held=Path(folder)/'geometry.rows'
        error=None
        moment=float(time)
        if live is not None:
            error=live(moment,int(displaced),str(output).encode('utf-8'),str(held).encode('utf-8'),listed)
            if error:
                # Not to be read now (Modo updating it, another time, gone, a surface's segments not given) or failed:
                # a cache made anew, as before. A render never fails on the live cache's account.
                LIVE['last_error']=error.decode('utf-8',errors='replace')[:200]
                live=None;error=None
                _note_live(False)
            else:
                _note_live(not error)
        if live is None and rows is not None:
            # The meshes' long rows of numbers come as they are, in a file of their own: written out as text and
            # read back, they were most of what a reading took.
            if some is None and but is None:
                rows.argtypes=[ctypes.c_double,ctypes.c_int,ctypes.c_char_p,ctypes.c_char_p];rows.restype=ctypes.c_char_p
            error=rows(moment,int(displaced),str(output).encode('utf-8'),str(held).encode('utf-8'))
        elif live is None:
            error=_bridge.MR_geometry_snapshot_file(moment,int(displaced),str(output).encode('utf-8'))
        if error:
            text=error.decode('utf-8',errors='replace')
            raise ValueError(given_up() if 'Modo gave up' in text else 'Modo evaluated geometry: '+text)
        # A polygon tag in Windows' own code page read as such (geometry_cache.adapter_text).
        data=json.loads(geometry_cache.adapter_text(output.read_bytes()))
        if rows is not None:_unpack(data,memoryview(held.read_bytes()))
    return data,read,some is not None or but is not None


def capture(time, path=None, displaced=True, only=None, before=None, kept=True, direct=True, read=None, stands=False):
    """Modo's render cache read: every surface, and each surface's segments. only (item identifiers) and before (the
    reading before): the segments of those items' surfaces alone, the others' taken from before by their item and tags;
    read whole where any is not there to take, or the adapter cannot. read (scene_meshes.read): meshes read straight from
    themselves, whose segments are not asked of Modo either where it lists their surfaces just so. A whole reading takes,
    where it can, the reading kept on disk by the Scene cache for the meshes whose fingerprints are as they were
    (geometry_cache), and keeps itself for the next; kept=False reads whole from Modo. stands: every surface of before
    was found to stand where its item does (incremental.standing), so that the items tell where each stands now."""
    if only is None and before is None and kept:
        return _capture_kept(time, path, displaced)
    from . import geometry_cache, scene_meshes
    read = dict(read or {})
    if only and before and before.get('prototypes') and direct:
        # Edited meshes read directly where they can be (geometry_cache.bypass), the others left to the render cache.
        # Where every one could and the items tell where each surface stands (geometry_cache.placed), none is made; else
        # it lists them anew: an edited mesh may have a replicator's copies on its points, and what was moved since
        # before was read is not in its places.
        try:
            made, left, others = geometry_cache.bypass(set(only) - {NO_ITEM}, before, time, displaced)
            if made is not None and not left and stands and geometry_cache.placed(made, time):
                return made
        except Exception as exc:
            geometry_cache.LAST['straight_error'] = str(exc)[:200]
            made, left, others = None, set(only), {}
        read.update(others)
        if made is not None:
            only, before = left or {NO_ITEM}, made
    partial = bool(only and before and before.get('prototypes') and all('item' in held for held in before['prototypes'].values()))
    if partial:
        # An item two of whose surfaces bear the same tags (a mesh and the fur on it) is read again: which of the two is
        # which nothing here tells.
        counted = Counter((held['item'],) + scene_meshes.tags(held) for held in before['prototypes'].values())
        only = set(only) | {key[0] for key, count in counted.items() if count > 1}
    from . import surface_list
    # Which surfaces there are: worked out from the scene where that can be done (surface_list), else asked of Modo's render
    # cache, which evaluates all of the scene's geometry for it.
    data=surface_list.given(read,before if partial else None,set(only) if partial else (),time,displaced) if read or partial else None
    joined=data is not None
    if data is None:
        data,read,joined=_render_cache(time,path,displaced,only,before,partial,read)
    if 'error' in data:
        raise ValueError('Modo evaluated geometry: ' + data['error'])
    surface_list.in_order(data)
    # Where the surfaces stand at time, not as the render camera's shutter opens (placed_at_time).
    try:placed_at_time(data,time)
    except Exception:pass
    others=data.pop('not_as_read',None) or {}
    if joined:
        earlier={(held.get('item'),)+scene_meshes.tags(held):held for held in ((before or {}).get('prototypes') or {}).values()}
        for key,held in list(data.get('prototypes',{}).items()):
            if not held.get('kept'):continue
            taken=earlier.get((held.get('item'),)+scene_meshes.tags(held))
            if held['kept']==2:
                data['prototypes'][key]=scene_meshes.filled(held,read[held['item']],taken)
                continue
            if taken is None or taken.get('kept'):
                return capture(time,path,displaced,kept=False,read=read)
            data['prototypes'][key]=taken
    # The meshes whose surfaces are their mesh's own, for a later edit of one (geometry_cache.bypass).
    noted={item:value for item,value in (((before or {}).get(geometry_cache.DIRECT) or {}) if partial else {}).items() if item not in only}
    noted.update({item:{'maps':mesh.maps} for item,mesh in read.items() if item not in others})
    data[geometry_cache.DIRECT]=noted
    geometry_cache.LAST['not_as_read']=others
    _after_reading(not partial,displaced)
    try:particle_ids(data,time)
    except Exception:pass
    return data


NO_ITEM = '<no item>'


def _standing(geometry_cache, data, time):
    try:
        return geometry_cache.standing(data, time)
    except Exception as exc:
        geometry_cache.LAST['standing_error'] = str(exc)[:200]
        return None


def _straight(geometry_cache, identities, time, displaced):
    """geometry_cache.straight, none where it fails: a reading never fails on its account."""
    try:
        return geometry_cache.straight(identities, time, displaced) if identities is None or identities else {}
    except Exception as exc:
        geometry_cache.LAST['straight_error'] = str(exc)[:200]
        return {}


def _capture_kept(time, path, displaced):
    """A whole reading, by way of the one kept on disk (geometry_cache): the surfaces of meshes changed since read
    again, the others taken from it; then kept for the next cold start. Read whole from Modo where none is kept."""
    import time as clock
    from . import geometry_cache
    began = clock.perf_counter()
    report = geometry_cache.LAST
    report.clear()
    _load(path)
    held_key = prints = held = None
    memory = None
    # Nothing told of by Modo since the last reading of this open scene, at the same moment and for the same engine's
    # rule: that reading as it is, with nothing asked of the scene (geometry_cache._Heard.quiet).
    try:
        memory = geometry_cache.session(bool(displaced))
    except Exception:
        memory = None
    if memory and memory.get('held') is not None and memory.get('time') == float(time) and \
            memory.get('moment') == geometry_cache._moment(time) and \
            memory.get('displaced') == bool(displaced) and geometry_cache._EDITS.quiet(memory):
        report.update(quiet=True, in_memory=True, render_cache=False)
        report['seconds'] = round(clock.perf_counter() - began, 3)
        held = memory['held'][1]
        return dict(held, surfaces=[dict(surface) for surface in held.get('surfaces') or ()])
    try:
        held_key = geometry_cache.key(time, displaced)
        # What is held in memory for the open scene (geometry_cache.session): its meshes' trackers, and its last
        # reading where it was made under the same key, taken in place of the one on disk.
        memory = geometry_cache.session(bool(displaced)) if held_key is not None else None
        prints = geometry_cache.fingerprints(time, watched=memory) if held_key is not None else None
        # Till this reading is whole (_remember) anything may have been edited: what was told of has been taken off the list, and one that
        # fails on its way leaves the reading before it standing.
        if memory is not None:
            memory['everything'] = True
        report['fingerprint_seconds'] = round(clock.perf_counter() - began, 3)
        report['fingerprints'] = None if prints is None else len(prints)
        if prints is not None and memory and memory['key'] == held_key and memory['held'] is not None:
            held = memory['held']
            report['in_memory'] = True
        else:
            held = geometry_cache.load(held_key) if prints is not None else None
    except Exception as exc:
        report['refused'] = 'fingerprints: %s' % exc
        held_key = prints = held = None
    report['load_seconds'] = round(clock.perf_counter() - began, 3)
    data = None
    if held is not None and isinstance(held[2], dict):
        # Meshes shown or hidden since it was kept (geometry_cache.shown): read whole. A mesh shown again is in no kept
        # surface, so nothing else here tells of it (the user's tester, 2026-12-14). Kept by an older kit (no 'shown'):
        # read whole once.
        try:
            now_shown = geometry_cache.shown()
        except Exception:
            now_shown = None
        if now_shown is None or held[2].get('shown') != now_shown:
            report['refused'] = 'meshes shown or hidden since it was kept'
            held = None
    if held is not None:
        again = geometry_cache.changed(held[0], prints, held[1])
        report['read_again'] = len(again)
        report['kept'] = len(held[1].get('prototypes', {}))
        if not again:
            stood = _standing(geometry_cache, held[1], time)
            report['standing_seconds'] = round(clock.perf_counter() - began, 3)
            if stood is not None and stood == held[2]:
                # Nothing changed: no render cache made, the kept surfaces taken whole.
                report['render_cache'] = False
                _remember(memory, held_key, held)
                report['seconds'] = round(clock.perf_counter() - began, 3)
                return dict(held[1], surfaces=[dict(surface) for surface in held[1].get('surfaces') or ()])
        # Edited meshes read directly where they can be (capture's bypass). The render cache is made only for what is
        # left, or where the items stand otherwise than when kept (their places are then read from it).
        # Nothing to read again: one name no item has, so that every surface is taken from the kept reading.
        # (Not a NUL, which ends the adapter's text: an empty list there reads every surface.)
        stood = _standing(geometry_cache, held[1], time) if again else held[2]
        # Not known (a replicator's copies, on the points of a mesh that may be the one edited): read from it too.
        moved = stood is None or stood != held[2]
        try:
            made, left, read = geometry_cache.bypass(again, held[1], time, displaced)
        except Exception as exc:
            report['straight_error'] = str(exc)[:200]
            made, left, read = None, again, {}
        report['render_cache'] = bool(made is None or left or moved)
        if report['render_cache']:
            # What is left of plain meshes read straight from them as well, for the render cache to tell which surfaces
            # they have.
            read.update(_straight(geometry_cache, (left & set(prints)) - set(read), time, displaced))
            data = capture(time, path, displaced, only=left or {NO_ITEM}, before=made or held[1], kept=False, direct=False, read=read)
            report['render_cache'] = report.get('listed') is not True
        else:
            data = made
        report['direct_meshes'] = len(data.get(geometry_cache.DIRECT) or ())
        stood_now = _standing(geometry_cache, data, time)
        # Kept again where a plain mesh was read anew, or where the items stand otherwise: what is not a plain mesh is
        # read again every time.
        if not (again & set(prints)) and stood_now == held[2]:
            _remember(memory, held_key, (held[0], data, stood_now))
            report['seconds'] = round(clock.perf_counter() - began, 3)
            return data
    else:
        report.setdefault('refused', 'none kept' if held_key is not None else 'no key')
        read = _straight(geometry_cache, None if prints is None else set(prints), time, displaced)
        data = capture(time, path, displaced, kept=False, read=read)
        report['render_cache'] = report.get('listed') is not True
        report['direct_meshes'] = len(data.get(geometry_cache.DIRECT) or ())
        stood_now = _standing(geometry_cache, data, time)
    geometry_cache.keep(held_key, prints, data, stood_now)
    _remember(memory, held_key, (prints, data, stood_now) if prints is not None else None)
    report['seconds'] = round(clock.perf_counter() - began, 3)
    return data


def _remember(memory, held_key, held):
    """The reading just made or taken held in memory for the open scene, for the next start of a preview."""
    if memory is not None and held is not None:
        memory['everything'] = False
        memory['key'], memory['held'] = held_key, (held[0], held[1], held[2])
        memory['displaced'] = bool(held_key[3]) if held_key and len(held_key) > 3 else None


def copy_key(surface, default=0):
    """Which copy a surface is among its item's copies: its particle's ID ('p' and the ID) where its replicator's point
    source gives one (particle_ids), else its place among them (Modo's instance_index). Motion blur pairs a copy at the
    shutter's ends by it: a particle's place changes as others are born and die, its ID does not."""
    held=surface.get('particle_id')
    return 'p'+held if held is not None else str(surface.get('instance_index',default))


def assign_particle_ids(data, enumerated, owner=None):
    """Give each copy of a replicator (an instanced surface of data, its source_item the replicator) its particle's ID,
    'particle_id', from enumerated: {replicator: [(prototype item, particle ID), ...]} in Modo's replicator enumerator's
    order. The render cache numbers a replicator's copies of each prototype in that order (instance_index, numbered on
    across the replicators that copy the same prototype; seen in tools/probe_cl_replicator_particle_ids.py at the frame
    and both shutter ends). owner(item, known): the prototype item among known that a surface's own item (its
    prototype's 'item') belongs to, a group's mesh its group; by default the item itself. A replicator whose copies
    cannot all be told apart so (not one run of places, not as many as its particles, two particles of one ID) keeps
    its places for all its copies."""
    if owner is None:owner=lambda item,known:item if item in known else None
    prototypes=data.get('prototypes') or {}
    given=0
    for replicator,rows in enumerated.items():
        ids={}
        for item,number in rows:ids.setdefault(item,[]).append('%.9g'%float(number))
        if any(len(set(values))!=len(values) for values in ids.values()):continue
        runs={}
        for surface in data.get('surfaces',[]):
            if surface.get('instanced') and surface.get('source_item')==replicator:
                runs.setdefault(surface.get('source_id'),[]).append(surface)
        found=[]
        for source,surfaces in runs.items():
            item=(prototypes.get(str(source)) or {}).get('item')
            held=owner(item,ids) if item else None
            indices=sorted(s.get('instance_index') for s in surfaces if isinstance(s.get('instance_index'),int))
            # Modo numbers the copies of a prototype on, from one replicator to the next that copies it: this
            # replicator's are a run of them, as many as its particles of that prototype.
            if held is None or len(indices)!=len(surfaces) or len(surfaces)!=len(ids[held]) or indices!=list(range(indices[0],indices[0]+len(indices))):
                found=None;break
            found.extend((s,ids[held][s['instance_index']-indices[0]]) for s in surfaces)
        for surface,number in found or ():
            surface['particle_id']=number;given+=1
    return given


def particle_ids(data, time):
    """Each copy a replicator makes over particles (a particle simulation, a cache, a generator: any point source but a
    mesh) is given its particle's ID (assign_particle_ids), as Modo's replicator enumerator tells it. Copies over a
    mesh's points keep their places, as before: a mesh's points do not come and go."""
    replicators={s.get('source_item') for s in data.get('surfaces',[]) if s.get('instanced')}
    if not replicators:return 0
    import lx,lxifc,modo
    scene=modo.Scene()

    class Visitor(lxifc.Visitor):
        def __init__(self,enumerator):
            self.enumerator=enumerator;self.rows=[]
        def vis_Evaluate(self):
            self.rows.append((lx.object.Item(self.enumerator.Item()).Ident(),self.enumerator.Id()))

    enumerated={}
    for identity in replicators:
        try:item=scene.item(identity)
        except LookupError:continue
        if item.type!='replicator':continue
        try:sources=item.itemGraph('particle').reverse()
        except Exception:continue
        if not sources or all(source.type in ('mesh','meshInst') for source in sources):continue
        enumerator=lx.object.ReplicatorEnumerator(lx.service.Particle().GetReplicatorEnumerator(lx.object.Item(item)))
        visitor=Visitor(enumerator)
        raw=lx.object.Scene(lx.object.Item(item).Context())
        enumerator.Enumerate(visitor,lx.object.ChannelRead(raw.Channels(None,float(time))),0)
        enumerated[identity]=visitor.rows
    if not enumerated:return 0

    def owner(held,known):
        # A group's meshes are copied as the group: the group is what the enumerator names.
        try:current=scene.item(held)
        except LookupError:return None
        while current is not None:
            if current.id in known:return current.id
            current=current.parent
        return None
    return assign_particle_ids(data,enumerated,owner)


def _load(path=None):
    """The geometry adapter, loaded and set up once, for capture and native_stacks alike."""
    global _bridge
    if _bridge is None:
        from .plugin_folder import held
        path = Path(path) if path else held('MoonRayGeometry.lx')
        if not path.is_file():
            raise ValueError('Modo evaluated geometry requires MoonRayGeometry.lx. Build/install the geometry adapter and restart Modo.')
        bridge = ctypes.CDLL(str(path))
        bridge.MR_geometry_snapshot_file.argtypes = [ctypes.c_double,ctypes.c_int,ctypes.c_char_p]
        bridge.MR_geometry_snapshot_file.restype = ctypes.c_char_p
        _bridge = bridge
        from . import rows
        rows.adapter(bridge)
    return _bridge


# The live render cache (the adapter's MR_geometry_live_*): started by a whole reading, read in place of a cache made
# anew where it has said that every item asked for changed since the last reading (_heard), stopped with the preview.
# LIVE counts the readings it served and those it could not, for probes.
_heard = set()
LIVE = {'served': 0, 'refused': 0, 'started': False}


def _changes():
    try:
        call = _bridge.MR_geometry_live_changes
    except AttributeError:
        return {}
    call.restype = ctypes.c_char_p
    try:
        from .geometry_cache import adapter_text
        return json.loads(adapter_text(call() or b'{}'))
    except ValueError:
        return {}


def _live_reading(only, displaced):
    """The adapter's live reading where it can serve this one (every item of only heard to change since the last
    reading, nothing lost, Modo not updating it), else None."""
    global _heard
    if not LIVE['started']:
        return None
    try:
        call = _bridge.MR_geometry_snapshot_live
    except AttributeError:
        return None
    heard = _changes()
    if not heard.get('live') or heard.get('lost') or heard.get('updating'):
        return None
    for kind in ('shaped', 'placed', 'shaded', 'added', 'removed'):
        _heard.update(heard.get(kind) or ())
    if not set(only) <= _heard:
        LIVE['refused'] += 1
        return None
    call.argtypes = [ctypes.c_double, ctypes.c_int, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
    call.restype = ctypes.c_char_p
    return call


def _note_live(served):
    LIVE['served' if served else 'refused'] += 1


def _after_reading(whole, displaced):
    """After a reading: what the live cache heard before it is spent; a whole reading starts the live cache, for Modo
    to keep up to date from then on (where the adapter has one)."""
    global _heard
    # Off unless MOONRAY_MODO_LIVE_CACHE=1: Modo has not given an edited mesh's segments from it yet (2026-10-29), so
    # every edit fell back to a cache made anew, while Modo kept the live one up to date besides.
    import os
    if whole and not LIVE['started'] and os.environ.get('MOONRAY_MODO_LIVE_CACHE') == '1':
        try:
            start = _bridge.MR_geometry_live_start
            start.argtypes = [ctypes.c_int]
            start.restype = ctypes.c_char_p
            LIVE['started'] = not start(int(displaced))
        except AttributeError:
            pass
    if LIVE['started']:
        _changes()
    _heard = set()


def stop_live():
    """The live render cache let go (the preview stopped following the scene): Modo no longer keeps it up to date."""
    global _heard
    if LIVE['started'] and _bridge is not None:
        try:
            _bridge.MR_geometry_live_stop()
        except AttributeError:
            pass
    LIVE['started'] = False
    _heard = set()

def casts_shadow(scene, layers, known):
    """Whether the Shader over a surface has Cast Shadows on. Modo's own six switches for a surface have none for
    shadows (the last is for occlusion rays), so the Shader is asked: of those among the surface's layers, the one
    highest in the Shader Tree, which is the one Modo goes by."""
    return shader_switches(scene, layers, known)[4]


# The Shader's own visibility switches, as the evaluated surface's flags are laid out (camera, indirect, reflection,
# refraction), and its Cast Shadows: a Shader put above a surface's base Shader with Visible to Camera off hides the
# surface from the camera and keeps it in reflections, as Modo renders it (a tester's report: the surface flags Modo
# hands over do not carry them).
SHADER_SWITCHES = ('visCam', 'visInd', 'visRefl', 'visRefr', 'shadCast')


# Which of a Shader's Control switches lets it decide each of SHADER_SWITCHES: a Shader with Control Visibility off
# leaves the visibility to the Shaders under it, one with Control Lighting off its Cast Shadows.
SHADER_CONTROLS = ('visEnable', 'visEnable', 'visEnable', 'visEnable', 'lgtEnable')


def shader_switches(scene, layers, known):
    """Each of a surface's switches (SHADER_SWITCHES) as the Shader highest in the Shader Tree among its layers that
    controls it (SHADER_CONTROLS) has it, on where no Shader says otherwise."""
    key = ('switches', layers)
    if key not in known:
        if 'order' not in known:
            order = known['order'] = {}

            def walk(item):
                for child in item.children():
                    walk(child)
                    order[child.id] = len(order)
            try:
                walk(scene.renderItem)
            except Exception:
                pass
        switches, best = [True] * len(SHADER_SWITCHES), [-1] * len(SHADER_SWITCHES)

        def read(layer, name, default=True):
            try:
                return bool(layer.channel(name).get())
            except Exception:
                return default
        top, top_place = None, -1
        for identity in layers:
            try:
                layer = scene.item(identity)
                if layer.type != 'defaultShader':
                    continue
                place = known['order'].get(layer.id, 0)
                if place > top_place:
                    top, top_place = layer, place
                for index, (name, control) in enumerate(zip(SHADER_SWITCHES, SHADER_CONTROLS)):
                    if place > best[index] and read(layer, control, False):
                        best[index], switches[index] = place, read(layer, name)
            except Exception:
                continue
        # Where no Shader over the surface controls a switch, the highest Shader's own, as Cast Shadows was read before.
        for index, name in enumerate(SHADER_SWITCHES):
            if best[index] < 0 and top is not None:
                switches[index] = read(top, name)
        known[key] = tuple(switches)
    return known[key]


def meshes(data, materials, warnings, scene=None):
    """Group identical evaluated prototypes while retaining per-surface transforms."""
    _new_round()
    if data.get('skipped'):
        warnings.append('Modo gave %d piece(s) of geometry the adapter could not read; they are left out.' % data['skipped'])
    groups = {}
    settings_cache = {}
    shadows = {}
    from . import options
    if scene is not None:
        from . import properties
    for surface in data['surfaces']:
        visibility = tuple(bool(v) for v in surface['visibility'])
        # Nothing of it rendered by Modo (a replicator's hidden prototype, at the origin with every flag off): left out
        # before the shadow flag is worked out anew below, which brought a tester's hidden teapot back as a caster.
        if not any(visibility):
            continue
        if scene is not None:
            # The sixth is what shadow rays go by; Modo's own sixth, for occlusion rays, is not that. The first four are
            # also the Shader's own (shader_switches): Modo's surface flags do not carry them.
            camera, indirect, reflection, refraction, cast = shader_switches(shading_scene(surface, scene), tuple(surface['layers']),
                                                                             shadows.setdefault(_shading_key(surface), {}))
            visibility = (visibility[0] and camera, visibility[1] and indirect, visibility[2] and reflection,
                          visibility[3] and refraction, visibility[4], cast)
        if not any(visibility):
            continue
        tag = surface['material']
        material = materials.get(tag, materials.get('', {}))
        base = material.get('base_layer_id')
        if base and base not in surface['layers']:
            warnings.append('Evaluated surface %s has a Shader Tree override that is not yet translated.' % surface['source_item'])
        identity=surface['source_item']
        if identity not in settings_cache:
            held=source_of(surface,scene) if scene else None
            settings=options.object_values(properties.read(held)) if held is not None else options.object_values({})
            settings_cache[identity]=settings if settings['override'] else options.object_values({})
        settings=settings_cache[identity]
        if settings['override'] and (settings['angular_tessellation'] or settings['adaptive_error'] or settings['dynamic_tessellation']):
            warning='Evaluated geometry keeps Modo tessellation; MoonRay angular/screen tolerances are bypassed: '+surface['source_item']
            if warning not in warnings: warnings.append(warning)
        key = (surface['source_id'], tag, visibility, tuple(surface['layers']), tuple(sorted(settings.items())))
        groups.setdefault(key, []).append(surface)
    result = []
    readings = {}
    # Each mesh's identity once: an item whose surfaces fall in two groups (a replicator of several prototypes, or parts
    # seen differently) gave two meshes one identity, which motion blur and MoonLightIPR's motion vectors refuse.
    used = set()
    for (source, tag, visibility, layers, settings), surfaces in groups.items():
        prototype = data['prototypes'][str(source)]
        if not prototype['segments']:
            warnings.append('Modo returned no mesh segments for evaluated surface ' + surfaces[0]['source_item'])
        if not any(segment['faces'] and len(segment['faces'][0])>=3 for segment in prototype['segments']):continue
        material = materials.get(tag, materials.get('', {}))
        if scene is not None and not any(f['type'] == 0x54585556 for f in prototype['features']):
            # Modo gives a surface the UV maps its own Shader Tree textures read, none for a MoonRay graph's (an
            # Ocean): its mesh's own, carried over (evaluated_uvs).
            from . import evaluated_uvs
            if evaluated_uvs.wanted(material):
                held = source_of(surfaces[0], scene)
                if held is not None:
                    prototype = _derived('borrowed-uvs:' + held.id, (prototype['segments'],),
                                         lambda: evaluated_uvs.fill(prototype, held, readings))
        uv_name = material.get('uv_map', '')
        uv_names = [f['name'] for f in prototype['features'] if f['type'] == 0x54585556]
        if uv_name and uv_name not in uv_names:
            # A material whose texture names a UV map the mesh has not (one of another mesh's): rendered without it, said.
            missing_uv_map(warnings, item_name(scene, surfaces[0]['source_item']), uv_name, tag)
            uv_name = ''
            uv_index = len(uv_names) + 1
        else:
            uv_index = uv_names.index(uv_name) if uv_name else None   # none named: the first (_first_uvs)
        surfaces.sort(key=lambda s:(s['source_item'],s.get('instance_index',0)))
        for segment_index,segment in enumerate(_merged_segments(prototype['segments'])):
            if not segment['faces'] or len(segment['faces'][0])<3: continue
            # The corners flat: the run they came in where they did (rows.Faces).
            indices = _derived('indices', (segment['faces'],), lambda: segment['faces'].data if isinstance(segment['faces'], Faces)
                               else [i for face in segment['faces'] for i in face])
            uv_sets = segment['uv_sets']
            if uv_name and uv_index >= len(uv_sets):
                raise ValueError('Modo did not supply UV values for ' + uv_name)
            vertices = segment['vertices']
            if not _derived('within', (indices, vertices), lambda: within(indices, len(vertices))):
                raise ValueError('Invalid evaluated geometry index')
            attribute_indices = range(len(indices)) if segment.get('face_varying') else indices
            identity = surfaces[0]['source_item']+'|'+tag+'|'+str(segment_index)
            if identity in used:
                identity += '|%s|%d' % (source, sum(1 for held in used if held.startswith(identity)))
            used.add(identity)
            mesh = dict(name=surfaces[0]['source_item'], identity=identity, vertices=vertices,
                        faces=segment['faces'], matrix=surfaces[0]['matrix'], material=tag,
                        normals=_gather(segment['normals'], segment['faces'], indices, segment.get('face_varying')) if segment['normals'] else [],
                        uvs=_first_uvs(uv_names, uv_sets, segment['faces'], indices, segment.get('face_varying')) if uv_index is None else
                            _gather(uv_sets[uv_index], segment['faces'], indices, segment.get('face_varying')) if uv_index < len(uv_sets) else [],
                        subdivision=False, subdivision_level=1, smooth=True,
                        object_override=True, evaluated_geometry=True, geometry_settings=dict(settings), visibility=list(visibility))
            # Its Part and its own material's tag, for a graph's Modo Mask by Part or Material Tag (shader_tree_masks).
            mesh.update(_part=surfaces[0].get('part') or '', _source_material=surfaces[0].get('source_material', surfaces[0].get('material')))
            if 'displace' in (material.get('baked_effects') or ()):
                # Displaced by Modo (host.by_engine): Modo's render cache gives the normals of the surface before it was
                # displaced, which lit its bumps flat (they showed only in its outline). Worked out from the displaced
                # points instead, smooth across them (rows.joined_normals); where the adapter cannot, MoonRay's own.
                from .rows import joined_normals
                mesh['normals'] = _derived('displaced-normals', (vertices, segment['faces']),
                                           lambda: joined_normals(vertices, segment['faces'])) or []
            else:
                smoothed_by_material(mesh, material, tag)
            # Its points' velocities, where Modo gives them (an Alembic mesh's .velocities): what blurs a mesh whose
            # points and faces change during the shutter, as a fluid mesher's do (motion.py, policy auto).
            if segment.get('velocities') and len(segment['velocities']) == len(vertices):
                mesh['velocities'] = segment['velocities']
            coordinates = _coordinates()
            descriptors = coordinates.descriptors({tag:material})
            # A projection that differs from one copy to the next: one in the world's space (a copy stands elsewhere in
            # it), or Front (the camera sees each copy elsewhere). One in the object's own space is the same on every
            # copy, so such copies are still one mesh and its instances (the user, 2026-12-16: a replicator's 2,652
            # copies of 7 meshes went to XPU2 each a mesh of its own, past its count budget).
            projected = any(_per_copy(d) for d in descriptors.values())
            named_values = {}
            for key, descriptor in descriptors.items():
                if descriptor.get('projection','uv') != 'uv':
                    continue
                source_name = descriptor.get('uv_map','')
                if not source_name or source_name == '@index:0':
                    # None named (First UV map).
                    if not uv_names:
                        missing_uv_map(warnings, item_name(scene, surfaces[0]['source_item']), '', tag)
                        continue
                    first = _first_uvs(uv_names, uv_sets, segment['faces'], indices, segment.get('face_varying'))
                    named_values[key] = _derived('named:'+key, (first, segment['faces']),
                        lambda: coordinates.mesh_corners(descriptor,vertices,segment['faces'],first,mesh['matrix']))
                    continue
                if source_name.startswith('@index:'):
                    names=sorted(uv_names);which=int(source_name.split(':',1)[1])
                    source_name=names[which] if which<len(names) else source_name
                if source_name not in uv_names:
                    missing_uv_map(warnings, item_name(scene, surfaces[0]['source_item']), source_name, tag)
                    continue
                source_index = uv_names.index(source_name)
                if source_index >= len(uv_sets):
                    raise ValueError('Missing evaluated UV values: '+source_name)
                # A UV map's corners, moved as its layer moves them (the key names how): only the map and the faces
                # come into it, so it holds from one reading to the next while they are the same lists.
                named_values[key] = _derived('named:'+key, (uv_sets[source_index], segment['faces']),
                    lambda: coordinates.mesh_corners(descriptor,vertices,segment['faces'],
                        _gather(uv_sets[source_index], segment['faces'], indices, segment.get('face_varying')),mesh['matrix']))
            # World/locator projections differ for every transformed replica.
            # Share vertex arrays in the snapshot, but emit separate assignments.
            separate=projected or not dict(settings)['share_instances']
            for surface in (surfaces if separate else surfaces[:1]):
                value = dict(mesh,uv_sets=dict(named_values),matrix=surface['matrix'])
                if not separate:
                    # The object's own space's projections, once for the mesh and all its instances.
                    for key,descriptor in descriptors.items():
                        if descriptor.get('projection','uv') != 'uv':
                            value['uv_sets'][key] = _derived('projected:%s:%s' % (key, None), (vertices, segment['faces']),
                                lambda descriptor=descriptor, matrix=value['matrix']: coordinates.mesh_corners(descriptor,
                                    vertices,segment['faces'],[],matrix))
                if separate:
                    value['name'] = surface['source_item']
                    value['identity'] = surface['source_item']+'|'+copy_key(surface)+'|'+tag+'|'+str(segment_index)
                    for key,descriptor in descriptors.items():
                        if descriptor.get('projection','uv') != 'uv':
                            # A projection's corners hold from one reading to the next while the mesh's points and
                            # faces are the same lists, the projection the same (its key names it) and, in the
                            # world's space, the mesh stands where it stood.
                            where = None if descriptor.get('object_space') else repr(list(value['matrix']))
                            value['uv_sets'][key] = _derived('projected:%s:%s' % (key, where), (vertices, segment['faces']),
                                lambda descriptor=descriptor, matrix=value['matrix']: coordinates.mesh_corners(descriptor,
                                    vertices,segment['faces'],[],matrix))
                elif len(surfaces) > 1 or any(s.get('instanced') for s in surfaces):
                    value['instances'] = [s['matrix'] for s in surfaces]
                    value['instance_ids'] = [s['source_item']+'|'+copy_key(s) for s in surfaces]
                result.append(value)
    return result


def _per_copy(descriptor):
    """Whether a texture's projection differs for each copy of a mesh placed elsewhere: any but UV that is in the
    world's space, and Front (the render camera's) in either."""
    projection = descriptor.get('projection','uv')
    return projection != 'uv' and (projection == 'front' or not descriptor.get('object_space'))


def extra_geometry(data,warnings):
    """SDK segments explicitly use 2 vertices for hair/curves, 1 for particles."""
    result=[]
    for surface in data['surfaces']:
        if not any(surface['visibility']):continue
        prototype=data['prototypes'][str(surface['source_id'])]
        for index,segment in enumerate(prototype['segments']):
            faces=segment['faces'];per_face=len(faces[0]) if faces else 0
            if per_face>=3 or not segment['vertices']:continue
            indices=[v for face in faces for v in face] if faces else list(range(len(segment['vertices'])))
            if any(v<0 or v>=len(segment['vertices']) for v in indices):raise ValueError('Invalid curve/particle vertex index')
            kind='curves' if per_face==2 else 'points'
            item=dict(kind=kind,identity=surface['source_item']+'|'+copy_key(surface,-1)+'|'+surface['material']+'|extra|'+str(index),source_item=surface['source_item'],name=surface['source_item'],material=surface['material'],matrix=surface['matrix'],visibility=list(surface['visibility']),vertices=[segment['vertices'][i] for i in indices])
            radii=segment.get('radii',[])
            item['radii']=[radii[i] for i in indices] if radii else [.001]*len(indices)
            if not radii:warnings.append('Modo did not provide curve/particle radii; using 1 mm: '+surface['source_item'])
            if segment.get('velocities'):item['velocities']=[segment['velocities'][i] for i in indices]
            if kind=='curves':
                item.update(counts=[2]*len(faces),curve_type=0)
                if segment.get('uv_sets'):
                    uvs=segment['uv_sets'][0]
                    item['uvs']=[uvs[2*i if segment.get('face_varying') else face[0]] for i,face in enumerate(faces)]
            result.append(item)
    return result


def missing_uv_map(warnings, item, name, tag):
    """Say once that a mesh has not the UV map its material reads (a texture set up on another mesh's map): it renders
    without it, where it stopped the render."""
    said = ('Mesh %s has no UV map %s, which material %s reads: it is rendered without it. Give the mesh that UV map, or '
            'the texture a UV map the mesh has.' % (item, name, tag or '(base)')) if name else (
            'Mesh %s has no UV map, which the First UV map of material %s needs: its images are one flat colour there. Give '
            'the mesh a UV map.' % (item, tag or '(base)'))
    if said not in warnings:
        warnings.append(said)


def item_name(scene, identity):
    """An item's name for a notice, or its id where the scene cannot say."""
    try:
        return scene.item(identity).name
    except Exception:
        return identity
